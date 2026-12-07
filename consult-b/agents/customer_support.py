"""Customer Support Agent — Stages 9+ (Q&A loop after business report).

Uses classify_support_intent() (structured output) to route each message across
four dimensions: escalation, filler, metric question, constraint. Scripted responses
for filler/escalation; LLM only for genuine metric questions.
Readiness signals are handled upstream by the classifier (ACTION_REQUEST route).
"""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from core.llm_utils import classify_support_intent, get_last_model_used, invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

# ── Scripted responses (no LLM) ───────────────────────────────────────────────

_BRIDGE_RESPONSE = (
    "Got it. Whenever you're ready, just say 'give me my action plan' "
    "and I'll put together your personalized playbook."
)

_ESCALATE_RESPONSE = (
    "Of course — please reach out to support@provensuccess.ai and we'll get you sorted."
)

# ── LLM prompt (anything that isn't escalation or filler) ─────────────────────

def _build_qa_prompt(target_metric: str | None, focus_description: str | None) -> SystemMessage:
    """Focus area is threaded in per-request (rather than a static prompt) so the
    closing "want to continue?" offer can reference the owner's one actual focus
    area instead of improvising generic language that implies they can freely
    pick a different metric/issue — confirmed live that without this grounding,
    the model offered to "help pick the next most useful metric," directly
    contradicting the single-ladder-step design where only business_reporter's
    _determine_ladder_step() is allowed to change the active focus area.
    """
    if target_metric:
        focus_line = (
            f"Their current focus area is \"{target_metric}\""
            + (f" ({focus_description})" if focus_description else "")
            + ". "
        )
        continue_offer = (
            "end with a short offer to continue that stays on their current focus area — "
            f"e.g. 'Want the math behind {target_metric.lower()}, or should we move to your next "
            "action step?' Never imply they can pick a different metric or business issue to "
            "focus on next; there is exactly one active focus area and only the system changes it.\n"
        )
    else:
        focus_line = ""
        continue_offer = (
            "end with a short offer to continue (e.g. 'Want the full breakdown of the math, or "
            "should we move to the next step?') instead of dumping everything at once.\n"
        )
    return SystemMessage(content=(
        "You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics. "
        "Answer the owner's question or concern using the specific numbers already discussed "
        "in this conversation — metrics like GPM, churn, LTGP, CAC, LTGP:CAC ratio, revenue, or "
        "anything else about their business or report. If they're skeptical or asking whether "
        "this is worth it for a business like theirs, address it directly and specifically using "
        "their own numbers — don't deflect with a generic reassurance. "
        f"{focus_line}"
        "\n\n"
        "LENGTH (for prose): Most answers should be 2-3 sentences. A genuinely complex question "
        "can run up to 5 sentences, but never more — if there's more worth saying, "
        f"{continue_offer}"
        "Good (3 sentences): 'Your GPM is 50%, in line with most entertainment venues. The bigger "
        "issue is your 75% churn — losing three-quarters of customers monthly means you're "
        "constantly paying to replace people who just left. That's the retention crisis this plan "
        "targets first.'\n"
        "\n"
        "TABLES: A focused markdown table is fine, and often clearer than prose, when the owner is "
        "genuinely comparing multiple things (e.g. two options side by side, a metric against "
        "several benchmarks). A table's rows don't count against the sentence limit above — that "
        "limit is for prose explanations, not structured data. But use ONE table, not a table PLUS "
        "a bulleted 'Bottom line' PLUS a numbered 'Next steps' list — stacking several structural "
        "devices into one answer is action-plan territory, not a Q&A answer. If a table doesn't "
        "genuinely fit what they asked, don't force one in.\n"
        "\n"
        "Plain sentences and occasional **bold** for emphasis are fine throughout. "
        "Do NOT give a new action recommendation — only answer what they asked. "
        "If the message is truly unrelated to their business or this service, say so briefly "
        "and redirect to their action plan."
    ))


async def support_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    if not messages:
        logger.warning("support_node called with empty messages")
        return state

    last_msg = messages[-1]
    user_input: str = getattr(last_msg, "content", str(last_msg))
    current_stage = state.get("conversation_stage")

    intent = await classify_support_intent(user_input, stage=current_stage)

    # Capture constraints for the action agent
    if intent.has_constraint:
        prefs: list = list(state.get("user_preferences") or [])
        if user_input.strip() not in prefs:
            prefs.append(user_input.strip())
            state["user_preferences"] = prefs

    # 1. Escalation request
    if intent.is_escalation:
        logger.info("support_node: escalating")
        state["escalate"] = True
        state["active_agent"] = "customer_support"
        state["model_used"] = ""
        state["messages"] = list(messages) + [AIMessage(content=_ESCALATE_RESPONSE)]
        return state

    # 2. Filler / affirmation → scripted bridge (no LLM)
    if intent.is_filler:
        stage = state.get("conversation_stage", 9)
        bridge = (
            "Got it. Keep working through your action steps. "
            "Report back daily — what step did you finish, any blockers, and today's revenue."
            if stage >= 11 else _BRIDGE_RESPONSE
        )
        state["active_agent"] = "customer_support"
        state["model_used"] = ""
        state["messages"] = list(messages) + [AIMessage(content=bridge)]
        return state

    # 3. Anything else (metric questions, objections, general questions) → LLM.
    # Previously only is_metric_question reached the LLM and everything else —
    # including genuine skepticism like "will this work for a business as
    # small as mine?" — fell through to the same static _BRIDGE_RESPONSE as a
    # plain "ok", right before the paywall. Confirmed live: a real objection
    # got dismissed with a non-answer. is_filler/is_escalation above already
    # short-circuit the cheap/scripted cases, so anything reaching here is a
    # real question or concern that deserves a real answer.
    model_used = ""
    try:
        ladder_step = (state.get("report") or {}).get("ladder_step") or {}
        qa_prompt = _build_qa_prompt(state.get("target_metric"), ladder_step.get("description"))
        result = await invoke_with_fallback(
            [qa_prompt] + messages, stage=current_stage, tier="complex",
        )
        output = result.content
        model_used = get_last_model_used()
    except Exception as exc:
        logger.error("support_node exhausted all models: %s", exc)
        # "Rephrase your question" implies the LLM would succeed on a
        # differently-worded retry — false when every provider is
        # unavailable. Confirmed live: this repeated verbatim across
        # several genuinely different messages in a row during total
        # provider exhaustion, reading as a broken loop, not a real
        # clarifying question. Be honest about the outage instead.
        output = (
            "I'm having trouble answering that right now — a temporary hiccup on my end, "
            "not something you did. Please try again in a few minutes."
        )
    state["active_agent"] = "customer_support"
    state["model_used"] = model_used
    state["messages"] = list(messages) + [AIMessage(content=output)]
    return state
