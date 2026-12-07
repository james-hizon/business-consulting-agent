"""Cancellation agent — conversational churn-reduction flow before subscription cancel.

Step flow:
  0 — Acknowledge + ask reason (4 labeled options)
  1 — Receive reason, ask targeted follow-up; store reason in profile
  2 — One honest LLM-personalised save attempt, then ask for final decision
  3 — User confirms cancel → Stripe cancel_at_period_end; or user stays → clear state

No dark patterns. If the user says yes at step 3, we cancel immediately.
"""

from __future__ import annotations

import asyncio
import datetime
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from config import settings
from core import profile_store
from core.llm_utils import classify_cancellation_reason, classify_confirmation, invoke_with_fallback as _invoke
from core.state import AgentState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Step 0 — intro message
# ---------------------------------------------------------------------------

_STEP0_MSG = (
    "Before I cancel, I want to make sure I'm not missing something. "
    "What's the main reason you're thinking of leaving?\n\n"
    "1. Not seeing value / metrics not moving\n"
    "2. Too expensive\n"
    "3. Not using it enough\n"
    "4. Found something else"
)

# ---------------------------------------------------------------------------
# Step 1 — targeted follow-up per reason
# ---------------------------------------------------------------------------

_FOLLOW_UPS: dict[str, str] = {
    "not_seeing_value": (
        "Which area feels stuck — your margins, customer retention, or acquisition costs? "
        "I can take a look and tell you what I'm seeing in your data."
    ),
    "too_expensive": (
        "Would a 30-day pause help, or is the price the core issue regardless?"
    ),
    "not_using": (
        "What got in the way — too busy, not sure where to start, or something else?"
    ),
    "found_alternative": (
        "What does it do that you feel RevSharrk doesn't? That's genuinely useful for me to know."
    ),
}

# ---------------------------------------------------------------------------
# Step 2 — LLM save attempt prompt (one call, personalised)
# ---------------------------------------------------------------------------

_SAVE_SYSTEM = SystemMessage(content=(
    "You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics. "
    "The business owner is about to cancel their subscription. "
    "Write ONE honest, short save attempt (2-3 sentences max) that references their specific situation. "
    "No pressure tactics, no desperation. Be genuine and empathetic. "
    "Do NOT use asterisks, markdown, or bullet points. Plain text only. "
    "End with: 'Still want me to cancel? Just say yes and I'll take care of it.'"
))

def _save_attempt_context(profile: dict, reason: str, follow_up_answer: str) -> str:
    """Build a context string to pass to the LLM for the save attempt."""
    business = profile.get("business_type", "your business")
    revenue   = profile.get("monthly_revenue")
    target    = profile.get("target_metric") or profile.get("target_metric", "")
    action    = profile.get("current_action_name", "")

    lines = [f"Business: {business}"]
    if revenue:
        lines.append(f"Monthly revenue: ${revenue:,.0f}")
    if target:
        lines.append(f"Current focus: {target}")
    if action:
        lines.append(f"Current action: {action}")
    lines.append(f"Cancellation reason: {reason}")
    lines.append(f"Follow-up answer: {follow_up_answer}")

    return "\n".join(lines)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _last_human(state: AgentState) -> str:
    for msg in reversed(list(state.get("messages", []))):
        if isinstance(msg, HumanMessage):
            return getattr(msg, "content", "")
    return ""


def _fmt_end_date(unix_ts: int) -> str:
    """Convert Unix timestamp to human-readable date string."""
    try:
        dt = datetime.datetime.fromtimestamp(unix_ts, tz=datetime.timezone.utc)
        return dt.strftime("%B %d, %Y")
    except Exception:
        return "the end of your billing period"


async def _stripe_cancel(email: str) -> tuple[bool, str]:
    """Cancel the Stripe subscription at period end. Returns (success, end_date_str)."""
    import stripe  # type: ignore
    stripe.api_key = settings.stripe_restricted_api_key
    if not stripe.api_key:
        return False, ""

    try:
        customers = await asyncio.to_thread(stripe.Customer.list, email=email, limit=1)
        if not customers.data:
            logger.warning("cancellation_agent: no Stripe customer found for email %s", email)
            return False, ""

        customer_id = customers.data[0].id
        subscriptions = await asyncio.to_thread(
            stripe.Subscription.list,
            customer=customer_id,
            status="active",
            limit=1,
        )
        if not subscriptions.data:
            logger.warning("cancellation_agent: no active subscription for customer %s", customer_id)
            return False, ""

        sub = subscriptions.data[0]
        end_ts = sub.current_period_end
        await asyncio.to_thread(
            stripe.Subscription.modify,
            sub.id,
            cancel_at_period_end=True,
        )
        logger.info("cancellation_agent: subscription %s set to cancel_at_period_end for %s", sub.id, email)
        return True, _fmt_end_date(end_ts)

    except Exception as exc:
        logger.error("cancellation_agent: Stripe cancel failed: %s", exc)
        return False, ""


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def cancellation_node(state: AgentState) -> AgentState:
    step: int   = state.get("cancellation_step", 0)
    data: dict  = dict(state.get("cancellation_data") or {})
    profile: dict = dict(state.get("business_profile") or {})
    messages: list = list(state.get("messages", []))

    user_text = _last_human(state)

    # ── Step 0: intro + reason question ──────────────────────────────────────
    if step == 0:
        state["cancellation_step"] = 1
        state["cancellation_data"] = data
        state["active_agent"] = "cancellation_agent"
        state["response_options"] = [
            "Not seeing value / metrics not moving",
            "Too expensive",
            "Not using it enough",
            "Found something else",
        ]
        state["messages"] = messages + [AIMessage(content=_STEP0_MSG)]
        return state

    # ── Step 1: receive reason, ask follow-up ─────────────────────────────────
    if step == 1:
        reason = await classify_cancellation_reason(user_text)
        data["reason"] = reason
        data["reason_raw"] = user_text.strip()

        # Persist reason in profile
        profile["cancellation_reason"] = reason
        state["business_profile"] = profile

        follow_up = _FOLLOW_UPS.get(reason, _FOLLOW_UPS["not_seeing_value"])

        state["cancellation_step"] = 2
        state["cancellation_data"] = data
        state["active_agent"] = "cancellation_agent"
        state["messages"] = messages + [AIMessage(content=follow_up)]
        return state

    # ── Step 2: save attempt (one LLM call) ──────────────────────────────────
    if step == 2:
        data["follow_up_answer"] = user_text.strip()
        reason = data.get("reason", "not_seeing_value")

        # Build personalised save attempt via LLM
        context_text = _save_attempt_context(profile, reason, data["follow_up_answer"])
        save_msg = ""
        try:
            result = await _invoke([
                _SAVE_SYSTEM,
                HumanMessage(content=context_text),
            ])
            save_msg = result.content.strip()
        except Exception as exc:
            logger.error("cancellation_agent: LLM save attempt failed: %s", exc)
            # Fallback deterministic save attempts
            _fallbacks: dict[str, str] = {
                "not_seeing_value": (
                    "I can walk you through your numbers right now and show you exactly what to focus on. "
                    "Want to give it one more look before you go? "
                    "Still want me to cancel? Just say yes and I'll take care of it."
                ),
                "too_expensive": (
                    "I can note that feedback. If cost is the issue, I want you to know you can come back anytime "
                    "— your data stays saved. "
                    "Still want me to cancel? Just say yes and I'll take care of it."
                ),
                "not_using": (
                    "Totally fair. If you ever want to pick it back up, everything will be right where you left it. "
                    "Still want me to cancel? Just say yes and I'll take care of it."
                ),
                "found_alternative": (
                    "Makes sense. Good luck with it — and if it doesn't work out, you know where to find me. "
                    "Still want me to cancel? Just say yes and I'll take care of it."
                ),
            }
            save_msg = _fallbacks.get(reason, _fallbacks["not_seeing_value"])

        state["cancellation_step"] = 3
        state["cancellation_data"] = data
        state["active_agent"] = "cancellation_agent"
        state["messages"] = messages + [AIMessage(content=save_msg)]
        return state

    # ── Step 3: final decision ────────────────────────────────────────────────
    if step == 3:
        confirmed = await classify_confirmation(user_text)
        wants_cancel = confirmed is True
        wants_stay   = confirmed is False

        if wants_cancel:
            # Attempt Stripe cancellation — email MUST come from the trusted users
            # table via the proxy-verified user_id, never from business_profile
            # (client-suppliable; no legitimate code path ever writes an email there).
            user_id = state.get("user_id")
            email = await profile_store.get_user_email(user_id) if user_id else None
            if email:
                success, end_date = await _stripe_cancel(email)
            else:
                success, end_date = False, ""

            if success:
                reply = (
                    f"Done. Your subscription is cancelled — you'll have access until {end_date}. "
                    "If you change your mind before then, just say the word."
                )
            else:
                # Stripe failed — acknowledge gracefully, route to support
                reply = (
                    "I wasn't able to process the cancellation automatically right now. "
                    "Please email support@provensuccess.ai and we'll take care of it for you right away."
                )
                state["escalate"] = True

            # Clear cancellation state regardless of Stripe outcome
            state["cancellation_step"] = 0
            state["cancellation_data"] = {}
            state["routing_intent"] = "_CANCEL_SUBSCRIPTION_DONE"
            state["active_agent"] = "cancellation_agent"
            state["messages"] = messages + [AIMessage(content=reply)]
            return state

        if wants_stay:
            # User decided to stay — clear state and return to normal flow
            reply = "Glad to keep going. What would you like to work on?"
            state["cancellation_step"] = 0
            state["cancellation_data"] = {}
            state["routing_intent"] = ""
            state["active_agent"] = "cancellation_agent"
            state["messages"] = messages + [AIMessage(content=reply)]
            return state

        # Ambiguous response — nudge for clarity
        nudge = (
            "Just to confirm — do you want me to cancel your subscription? "
            "Say yes to cancel, or no to keep it going."
        )
        # Stay on step 3
        state["cancellation_data"] = data
        state["active_agent"] = "cancellation_agent"
        state["messages"] = messages + [AIMessage(content=nudge)]
        return state

    # Safety net: unknown step — clear state, route back
    logger.warning("cancellation_agent: unexpected step %s, resetting", step)
    state["cancellation_step"] = 0
    state["cancellation_data"] = {}
    state["routing_intent"] = ""
    state["active_agent"] = "cancellation_agent"
    state["messages"] = messages + [AIMessage(content="Something went wrong. What can I help you with?")]
    return state
