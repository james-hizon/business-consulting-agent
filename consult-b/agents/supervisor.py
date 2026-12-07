"""Supervisor node and graph builder for the Consult-B LangGraph multi-agent system.

Routing logic:
  stages 1-7  → business_profiler
  stage  8    → business_reporter
  pending_checkin set → checkin_agent  (periodic monthly/quarterly/annual check-ins)
  stage  > 8  → classifier  (LLM classifies intent, then routes to specialist)

Classifier routes:
  METRICS_QUERY  → metrics_analysis_agent
  DATA_UPDATE    → data_update_agent
  ACTION_REQUEST → rag_action_agent
  SUPPORT        → customer_support
"""

from __future__ import annotations

import datetime
import logging
import re
import uuid

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, StateGraph

from agents.business_profiler import profiler_node
from agents.business_reporter import get_ladder_step_by_name, reporter_node
from agents.cancellation_agent import cancellation_node
from agents.checkin_agent import checkin_node
from agents.classifier import classifier_node
from agents.custom_metrics_agent import custom_metrics_node
from agents.customer_support import support_node
from agents.data_update import data_update_node
from agents.metrics_agent import metrics_node
from agents.metrics_analysis_agent import metrics_analysis_node
from agents.rag_action_agent import rag_node
from core.state import AgentState

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 25

_OPT_OUT_RE = re.compile(
    r"\b(stop|unsubscribe|opt.?out|don.?t (message|contact|text|email|ping|bother) me"
    r"|leave me alone|no more (messages|check.?ins|follow.?ups)|stop (messaging|contacting|texting))\b",
    re.IGNORECASE,
)

_OPT_OUT_REPLY = (
    "Got it — no more check-ins or follow-ups from me. "
    "Everything we built is still here whenever you're ready. "
    "Just come back and pick up where you left off. Take care."
)

_GOODBYE_RE = re.compile(
    r"\b(bye|goodbye|see you( later)?|see ya|farewell|"
    r"thanks? (so much|for everything|for your help|again)|"
    r"end (the )?conversation|all done|that'?s all|no more help|signing off)\b",
    re.IGNORECASE,
)

_GOODBYE_REPLY = (
    "It was great working with you. Your progress and plan are saved — "
    "come back anytime to pick up where we left off. Good luck out there!"
)

_PAYWALL_REPLY = (
    "You've already got your free diagnostic report and action playbook — nice work. "
    "Catching problems before they cost you revenue, and staying on track without doing it "
    "yourself, is what RevSharrk Pro ($497/mo) is for. Subscribe to keep going."
)


async def payment_required_node(state: AgentState) -> AgentState:
    """Hard gate: stage >= 9 content requires an active subscription."""
    state["messages"] = list(state.get("messages", [])) + [AIMessage(content=_PAYWALL_REPLY)]
    state["active_agent"] = "payment_required"
    state["paywall_triggered"] = True
    return state

# Days between each check-in cadence
_CHECKIN_DAYS = {"annual": 365, "quarterly": 90, "monthly": 30}

_SHIFT_YES_RE = re.compile(
    r"\b(yes|yeah|yep|yup|sure|ok|okay|switch|move|let'?s do it|go ahead|sounds good|makes sense)\b",
    re.IGNORECASE,
)
_SHIFT_NO_RE = re.compile(
    r"\b(no|nope|keep|stay|continue|stick|not yet|don'?t|let me finish)\b",
    re.IGNORECASE,
)

# Deterministic escape hatch for an active check-in — confirmed via code audit
# that route_from_supervisor sends EVERY message straight to checkin_agent's
# number-extractor while pending_checkin is set, with no gate at all. A user
# asking to cancel or talk to a human mid-check-in got silently swallowed:
# extract_number found nothing, so the bot just re-asked the same check-in
# question forever. This catches the clearest, highest-stakes cases (a
# customer trying to cancel must never get trapped answering revenue
# questions) without adding an LLM call to every ordinary check-in turn.
_CHECKIN_ESCAPE_RE = re.compile(
    r"\b(cancel( my)? (subscription|account|plan)|"
    r"(talk|speak) to (a |someone|somebody)?\s*(human|person|agent|rep)|"
    r"(customer )?support|human (help|agent)|real person|"
    r"(this is|that's) not what i (meant|asked|wanted))\b",
    re.IGNORECASE,
)

_CHECKIN_ESCAPE_REPLY = (
    "No problem — let's pause the check-in for that. Email support@provensuccess.ai and "
    "we'll take care of it. Whenever you're ready, just answer the check-in question "
    "above and we'll pick back up right where we left off."
)

# Cancellation intent — deterministic, no LLM (same style as goodbye/opt-out
# above). Previously "SUPPORT" caught cancellation requests and gave the
# generic email-escalation response — cancellation_agent.py's full
# reason-capture/save-attempt flow existed but was never wired into the
# graph. Reused from _CHECKIN_ESCAPE_RE's cancel-phrase clause, which already
# proved this pattern catches real cancellation phrasing.
# Also matches "cancel ... refund" phrasing (either order) — e.g. "I want to
# cancel and get a refund" has the same intent as "cancel my subscription"
# but doesn't contain a subscription/account/plan/membership token. Kept
# narrow: bare "cancel" alone (e.g. "cancel this recommendation") must not
# match, only cancel+refund co-occurrence.
_CANCEL_INTENT_RE = re.compile(
    r"\bcancel( my)? (subscription|account|plan|membership)\b|"
    r"\bcancel\b.*\brefund\b|\brefund\b.*\bcancel\b",
    re.IGNORECASE,
)


def _last_human_text(state: AgentState) -> str:
    for msg in reversed(list(state.get("messages", []))):
        if isinstance(msg, HumanMessage):
            return getattr(msg, "content", "")
    return ""


def _overdue_checkin(profile: dict) -> str | None:
    """Return the highest-priority overdue cadence, or None."""
    schedule = profile.get("checkin_schedule", {})
    if not schedule:
        return None
    today = datetime.date.today()
    # Priority: annual > quarterly > monthly
    for cadence in ("annual", "quarterly", "monthly"):
        last_str = schedule.get(f"last_{cadence}_date")
        if not last_str:
            continue
        try:
            last = datetime.date.fromisoformat(last_str)
        except ValueError:
            continue
        if (today - last).days >= _CHECKIN_DAYS[cadence]:
            return cadence
    return None


# ---------------------------------------------------------------------------
# Supervisor node
# ---------------------------------------------------------------------------

async def supervisor_node(state: AgentState) -> AgentState:
    state["iteration_count"] = state.get("iteration_count", 0) + 1
    if not state.get("trace_id"):
        state["trace_id"] = str(uuid.uuid4())

    profile: dict = dict(state.get("business_profile") or {})
    follow_up: dict = profile.get("follow_up") or {}

    # Goodbye check — deterministic, no LLM (stage 16 terminal). A "?" in the
    # message is a simple, deterministic signal (same style as
    # route_from_classifier's mid_followup guard below) that this is a
    # compound message with a genuine question embedded — e.g. "Thanks for
    # your help! What should I do next?" must not be silently ended; the
    # real trailing question needs to reach the classifier.
    if _GOODBYE_RE.search(_last_human_text(state)) and "?" not in _last_human_text(state):
        state["conversation_stage"] = 16
        state["messages"] = list(state.get("messages", [])) + [AIMessage(content=_GOODBYE_REPLY)]
        state["active_agent"] = "supervisor"
        state["routing_intent"] = "_GOODBYE"
        return state

    # Opt-out check — deterministic, no LLM. Same "?" guard as goodbye above.
    if (
        follow_up.get("state") != "OPTED_OUT"
        and _OPT_OUT_RE.search(_last_human_text(state))
        and "?" not in _last_human_text(state)
    ):
        follow_up["state"] = "OPTED_OUT"
        profile["follow_up"] = follow_up
        state["business_profile"] = profile
        state["messages"] = list(state.get("messages", [])) + [AIMessage(content=_OPT_OUT_REPLY)]
        state["active_agent"] = "supervisor"
        state["escalate"] = False
        state["routing_intent"] = "_OPT_OUT"
        return state

    # Check-in escape hatch — deterministic, no LLM. Must run before the
    # unconditional pending_checkin routing below sends every message straight
    # to checkin_agent's number-extractor regardless of what it actually says.
    # pending_checkin/checkin_step/checkin_data are left untouched so the
    # check-in resumes correctly once the user answers the pending question —
    # EXCEPT when the match is specifically a cancellation intent (a superset
    # of _CHECKIN_ESCAPE_RE). A real cancellation must reach cancellation_agent's
    # full reason-capture/save-attempt flow, not the generic escape reply,
    # which is a dead end for cancellation (route_from_supervisor's
    # cancellation branch requires pending_checkin to be unset). So for that
    # case we abandon the pending check-in and fall through (no early
    # return) so the rest of supervisor_node / route_from_supervisor can
    # route it to cancellation_agent naturally.
    if state.get("pending_checkin") and _CHECKIN_ESCAPE_RE.search(_last_human_text(state)):
        if _CANCEL_INTENT_RE.search(_last_human_text(state)):
            state["pending_checkin"] = None
            state["checkin_step"] = 0
            state["checkin_data"] = {}
        else:
            state["messages"] = list(state.get("messages", [])) + [AIMessage(content=_CHECKIN_ESCAPE_REPLY)]
            state["active_agent"] = "supervisor"
            state["escalate"] = True
            state["routing_intent"] = "_CHECKIN_ESCAPE"
            return state

    # Priority shift yes/no handling — deterministic, no LLM
    state["priority_shifted"] = False
    pending_shift = profile.get("pending_priority_shift")
    if pending_shift:
        human_text = _last_human_text(state)
        # A "?" means the message contains a genuine question (e.g. "ok, but
        # what happens to my other action?") rather than a plain yes/no —
        # treat neither regex as a match so it falls through to the
        # "ambiguous" branch below instead of force-matching "ok" as yes.
        has_question = "?" in human_text
        is_yes = (
            not has_question
            and bool(_SHIFT_YES_RE.search(human_text))
            and not bool(_SHIFT_NO_RE.search(human_text))
        )
        is_no = not has_question and bool(_SHIFT_NO_RE.search(human_text))

        if is_yes:
            # Move current action to backlog
            current_action = profile.get("current_action_name", "")
            backlog = list(profile.get("backlog_actions", []))
            if current_action:
                backlog.append({
                    "title": current_action,
                    "paused_reason": pending_shift.get("reason", ""),
                    "paused_date": datetime.date.today().isoformat(),
                })
            profile["backlog_actions"] = backlog
            profile["current_action_name"] = None
            profile["target_metric"] = pending_shift["to_target"]
            profile["pending_priority_shift"] = None
            state["target_metric"] = pending_shift["to_target"]
            state["action_follow_up_step"] = 0  # reset so rag_action_agent asks fresh Q&A
            state["priority_shifted"] = True
            # Keep report["ladder_step"] in lockstep with the just-confirmed
            # target_metric — rag_action_agent trusts report["ladder_step"], not
            # target_metric, so leaving it stale here meant a plan requested right
            # after confirming a shift could still target the old focus area.
            new_ladder = get_ladder_step_by_name(pending_shift["to_target"])
            if new_ladder:
                report = dict(state.get("report") or {})
                report["target_metric"] = pending_shift["to_target"]
                report["ladder_step"] = new_ladder
                state["report"] = report

            to_target = pending_shift["to_target"]
            reply = (
                f"Done — {current_action or 'your current action'} is now in your backlog. "
                f"Your new focus is {to_target}.\n"
                "Whenever you're ready, just ask me for the action plan and I'll put one together."
            )
            state["messages"] = list(state.get("messages", [])) + [AIMessage(content=reply)]
            state["business_profile"] = profile
            state["active_agent"] = "supervisor"
            state["routing_intent"] = "_PRIORITY_SWITCHED"
            return state

        elif is_no:
            profile["pending_priority_shift"] = None
            from_target = pending_shift.get("from_target", "your current focus")
            reply = (
                f"Got it — staying focused on {from_target}. "
                "Just keep that trend in mind as you go."
            )
            state["messages"] = list(state.get("messages", [])) + [AIMessage(content=reply)]
            state["business_profile"] = profile
            state["active_agent"] = "supervisor"
            state["routing_intent"] = "_PRIORITY_KEPT"
            return state
        # else: ambiguous — fall through to normal routing, shift stays pending

    # Periodic check-in detection (only when fully onboarded and active)
    # Never interrupt mid-action follow-up (steps 1-2 are unanswered Q&A turns)
    # or a mid-progress cancellation flow. Also never re-arm on the SAME turn a
    # cancellation escape hatch just abandoned pending_checkin above (line ~212)
    # — confirmed live that without this guard, an overdue checkin_schedule
    # makes this block immediately re-set pending_checkin before route_from_supervisor
    # runs, so a subscribed user asking to cancel mid-check-in gets silently
    # routed back to checkin_agent instead of cancellation_agent every time.
    stage = state.get("conversation_stage", 1)
    mid_followup = state.get("action_follow_up_step", 0) in (1, 2)
    mid_cancellation = state.get("cancellation_step", 0) > 0
    if (
        stage >= 9
        and state.get("is_subscribed", False)
        and not state.get("pending_checkin")
        and not mid_followup
        and not mid_cancellation
        and not _CANCEL_INTENT_RE.search(_last_human_text(state))
        and follow_up.get("state") == "ACTIVE"
    ):
        overdue = _overdue_checkin(profile)
        if overdue:
            state["pending_checkin"] = overdue
            state["checkin_step"] = 0
            state["checkin_data"] = {}

    return state


# ---------------------------------------------------------------------------
# Routing functions
# ---------------------------------------------------------------------------

def route_from_supervisor(state: AgentState) -> str:
    if state.get("routing_intent") in (
        "_OPT_OUT", "_PRIORITY_SWITCHED", "_PRIORITY_KEPT", "_GOODBYE",
        "_CHECKIN_ESCAPE", "_CANCEL_SUBSCRIPTION_DONE",
    ):
        return END
    if state.get("iteration_count", 0) >= MAX_ITERATIONS:
        return "error_handler"
    # In-progress check-in takes priority over everything
    if state.get("pending_checkin"):
        return "checkin_agent"
    # In-progress cancellation flow, or fresh cancellation intent detected —
    # deterministic, no LLM (mirrors pending_checkin above). Only detects
    # FRESH intent when not already mid another flow, so it can't hijack an
    # active check-in (which has its own _CHECKIN_ESCAPE_RE) or action
    # follow-up. Once cancellation_step > 0, it continues regardless, same
    # as pending_checkin.
    if state.get("cancellation_step", 0) > 0 or (
        not state.get("pending_checkin")
        and state.get("action_follow_up_step", 0) not in (1, 2)
        and _CANCEL_INTENT_RE.search(_last_human_text(state))
    ):
        return "cancellation_agent"
    stage = state.get("conversation_stage", 1)
    if stage <= 7:
        return "business_profiler"
    if stage == 8:
        return "business_reporter"
    # Free tier gets exactly one action playbook (diagnostic report + plan) for free.
    # `business_profile["playbook"]` is only ever set once rag_action_agent delivers the
    # final recommendation — presence of it means the free allotment is spent. Everything
    # after that (trend analysis, further chat, revised plans, check-ins) needs a subscription.
    if (
        stage >= 9
        and not state.get("is_subscribed", False)
        and (state.get("business_profile") or {}).get("playbook")
    ):
        # ponytail: temporary diagnostic for a live bug — remove once root-caused.
        logger.warning(
            "route_from_supervisor: routing to payment_required — user_id=%s stage=%s is_subscribed=%s",
            state.get("user_id"), stage, state.get("is_subscribed"),
        )
        return "payment_required"
    return "classifier"


def route_from_classifier(state: AgentState) -> str:
    # Bypass classifier for mid-follow-up turns — but only when the message
    # actually looks like an answer to the pending follow-up question, not a
    # genuine question of its own. Confirmed live: this bypass previously
    # fired unconditionally, so classifier_node still ran and correctly
    # classified a real question ("wait, why is my gpm at 55%? And why do i
    # need to fix my churn rate, first?") — then route_from_classifier
    # discarded that result and forced rag_action_agent anyway, which
    # silently swallowed the question and jumped straight to generating the
    # full action plan instead of answering it. A "?" in the message is a
    # simple, deterministic signal (same style as _CHECKIN_ESCAPE_RE above)
    # that this is a question, not a short descriptive answer.
    mid_followup = state.get("action_follow_up_step", 0) in (1, 2)
    if mid_followup and "?" not in _last_human_text(state):
        return "rag_action_agent"
    return {
        "METRICS_QUERY": "metrics_analysis_agent",
        "DATA_UPDATE": "data_update_agent",
        "ACTION_REQUEST": "rag_action_agent",
        "CUSTOM_METRIC": "custom_metrics_agent",
        "SUPPORT": "customer_support",
    }.get(state.get("routing_intent", "SUPPORT"), "customer_support")


# ---------------------------------------------------------------------------
# Error handler node
# ---------------------------------------------------------------------------

async def error_node(state: AgentState) -> AgentState:
    state["messages"] = list(state["messages"]) + [
        AIMessage(content=(
            "I'm having trouble processing that right now. "
            "Let me connect you with our support team."
        ))
    ]
    state["escalate"] = True
    state["error"] = "max_iterations_exceeded"
    return state


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def build_graph(checkpointer=None) -> object:
    from langgraph.checkpoint.memory import MemorySaver

    g = StateGraph(AgentState)

    # Nodes
    g.add_node("supervisor", supervisor_node)
    g.add_node("classifier", classifier_node)
    g.add_node("business_profiler", profiler_node)
    g.add_node("business_reporter", reporter_node)
    g.add_node("checkin_agent", checkin_node)
    g.add_node("cancellation_agent", cancellation_node)
    g.add_node("metrics_agent", metrics_node)
    g.add_node("metrics_analysis_agent", metrics_analysis_node)
    g.add_node("data_update_agent", data_update_node)
    g.add_node("rag_action_agent", rag_node)
    g.add_node("custom_metrics_agent", custom_metrics_node)
    g.add_node("customer_support", support_node)
    g.add_node("error_handler", error_node)
    g.add_node("payment_required", payment_required_node)

    g.set_entry_point("supervisor")

    # Supervisor → stage-based routing
    g.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {
            END: END,
            "checkin_agent": "checkin_agent",
            "cancellation_agent": "cancellation_agent",
            "business_profiler": "business_profiler",
            "business_reporter": "business_reporter",
            "classifier": "classifier",
            "error_handler": "error_handler",
            "payment_required": "payment_required",
        },
    )

    # Classifier → specialist agents
    g.add_conditional_edges(
        "classifier",
        route_from_classifier,
        {
            "metrics_analysis_agent": "metrics_analysis_agent",
            "metrics_agent": "metrics_agent",
            "data_update_agent": "data_update_agent",
            "rag_action_agent": "rag_action_agent",
            "custom_metrics_agent": "custom_metrics_agent",
            "customer_support": "customer_support",
        },
    )

    # Auto-chain: profiler → reporter when all data collected (stage == 8)
    g.add_conditional_edges(
        "business_profiler",
        lambda s: "business_reporter" if s.get("conversation_stage", 1) == 8 else END,
        {"business_reporter": "business_reporter", END: END},
    )

    # All terminal nodes → END
    for node in [
        "checkin_agent",
        "cancellation_agent",
        "business_reporter",
        "metrics_agent",
        "metrics_analysis_agent",
        "data_update_agent",
        "rag_action_agent",
        "custom_metrics_agent",
        "customer_support",
        "error_handler",
        "payment_required",
    ]:
        g.add_edge(node, END)

    return g.compile(checkpointer=checkpointer or MemorySaver())
