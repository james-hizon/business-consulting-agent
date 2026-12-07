"""Intent Classifier — routes post-profiling messages to the right specialist agent.

Uses structured output with chain-of-thought reasoning so the model thinks
through the classification before committing to a label.
"""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from core.llm_utils import invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

POWER = "llama-3.3-70b-versatile"

_INTENTS = frozenset(["METRICS_QUERY", "DATA_UPDATE", "ACTION_REQUEST", "SUPPORT", "CUSTOM_METRIC"])


class _Classification(BaseModel):
    reasoning: str = Field(
        description=(
            "Step-by-step reasoning (2-4 sentences): "
            "What is the owner saying? Are they stating a fact/value, asking a question, "
            "requesting an action, or just reacting? Which signals apply?"
        )
    )
    intent: str = Field(
        description="One of: DATA_UPDATE, METRICS_QUERY, ACTION_REQUEST, SUPPORT, CUSTOM_METRIC"
    )


_PROMPT_TEMPLATE = """\
You are a routing classifier for an AI for Business Consulting & Analytics.
The business owner has completed their profile and is in an ongoing conversation.
CONVERSATION STAGE: {stage}
{stage_context_block}
Classify their latest message. Think step by step in 'reasoning', then output 'intent'.

━━━ DATA_UPDATE ━━━
The owner is TELLING you a new or corrected value — a numeric metric OR a text profile detail.

Numeric signals:
• "update my X to Y", "change X to Y", "my X is now Y"
• States a number as fact with no question mark: "churn is 20%", "revenue dropped to $30k"
• Bare number answering a prior metric question: "60%", "$40,000"

Text / profile detail signals:
• Location: "we moved to LA", "our location is now NYC", "please change our location to X"
• Name: "we renamed to X", "our name is now X"
• Concept/type: "we're actually a burger shop", "changed to a cafe"
• Problem: "our real problem is retention, not acquisition"

DATA_UPDATE examples (with reasoning):
  "update my churn rate to 12%"
  → Explicit update verb + metric name + number. DATA_UPDATE.

  "yes my churn rate is 12% please update"
  → States churn = 12%, asks to update it. Number + metric + update request. DATA_UPDATE.

  "now it is 60%"
  → Short answer providing updated numeric value. No question mark. DATA_UPDATE.

  "we moved to Los Angeles, CA"
  → Stating a new business location (text profile detail). DATA_UPDATE.

  "please change our location to Los Angeles"
  → Explicit update request for location field. DATA_UPDATE.

  "ok but now we moved to LA to sell our food"
  → Casual statement of location change. DATA_UPDATE.

  "our business name is now Mario's Kitchen"
  → Stating updated business name. DATA_UPDATE.

  "revenue dropped to $30k"
  → States updated revenue figure as fact. DATA_UPDATE.

━━━ METRICS_QUERY ━━━
The owner is ASKING about their metrics or what a number means — not providing a new value.

Signals:
• Question words: "what is", "what's", "how is", "why is", "explain"
• Asking for evaluation: "is X% good?", "what does X% mean for my business?"
• Requesting existing values: "what's my current margin?", "tell me my numbers"

METRICS_QUERY examples:
  "what's my churn rate?" → Requesting existing value. METRICS_QUERY.
  "is 65% margin good?"   → Asking for evaluation, not providing new value. METRICS_QUERY.
  "explain LTGP to me"    → Requesting explanation. METRICS_QUERY.
  "why is my LTGP:CAC low?" → Asking why, not updating. METRICS_QUERY.

━━━ AMBIGUOUS — ruling ━━━
  "my churn is 50%"     → DATA_UPDATE  (stating fact, no question mark)
  "what is my churn?"   → METRICS_QUERY (asking for existing value)
  "is 50% churn bad?"   → METRICS_QUERY (asking for evaluation)
  "we moved to LA"      → DATA_UPDATE  (text profile update)
  "where are we?"       → METRICS_QUERY

TIEBREAKER: If the message states a new fact (number OR profile detail) without a question mark → DATA_UPDATE — UNLESS the numbers describe internal resources/capacity (budget, team size, hours available) rather than a business performance metric (revenue, churn, margin, etc.); those are SUPPORT (see the "Answers to the consultant's follow-up questions about resources/constraints" rule below).

COMPOUND MESSAGES: A real message can carry two signals at once — e.g. "ok yes let's go, but my revenue is actually $50k not $40k" mixes a readiness cue with a numeric correction. When that happens, the CORRECTION always wins: classify as DATA_UPDATE so the number gets saved, even if the message also contains an affirmation, readiness phrase, or emotional reaction. A stated fact needs to be captured before anything else happens with it — an agreement/reaction that isn't acted on this turn costs nothing, but a correction that gets silently dropped means the business is now tracked on the wrong number.
  "yes let's do the plan, also my churn is 30% not 20%"    → DATA_UPDATE (correction present)
  "sounds good — by the way we moved to LA"                → DATA_UPDATE (correction present)
  "ok, what should I do next?"                              → no correction present, use the normal rules above

━━━ ACTION_REQUEST ━━━
The owner is asking for a new recommendation, action plan, or next steps.

General signals:
• "what should I do?", "give me another idea", "suggest something"
• "ready", "yes let's go", "I want a plan"
• After receiving a plan: "give me a different option", "that won't work, something else"

STAGE 9-10 RULE — post-report, no action plan delivered yet:
The owner has just seen their business metrics for the first time and has NOT received
any action recommendations. Any readiness signal or simple agreement means they want
their action playbook. Classify ALL of the following as ACTION_REQUEST at stage 9-10:
"ok", "yes", "sure", "alright", "yes please", "no questions", "sounds good",
"I'm ready", "let's go", "what do I do next", "what's next".

ACTION_REQUEST examples:

  [Stage 9 — owner received metrics report, no action plan yet]

  "ok"
  Stage: 9
  Reasoning: At stage 9 the owner has seen their metrics but has no action plan yet.
  A short affirmation at this stage signals readiness to proceed to the action playbook,
  not mere acknowledgment of something in progress. At stage 9, "ok" = ACTION_REQUEST.
  Intent: ACTION_REQUEST

  "yes please"
  Stage: 9
  Reasoning: At stage 9, "yes please" is a readiness signal — the owner is confirming
  they want to move forward to their personalized action recommendations, not giving
  a conversational affirmation mid-plan.
  Intent: ACTION_REQUEST

  "I'm ready"
  Stage: 9
  Reasoning: Explicit readiness at stage 9. The owner wants their action plan now.
  Intent: ACTION_REQUEST

  "no questions"
  Stage: 9
  Reasoning: The owner has no metric questions outstanding. At stage 9 this signals
  they are ready to proceed to action recommendations.
  Intent: ACTION_REQUEST

  "alright, what do I do?"
  Stage: 9
  Reasoning: Asking for next steps at stage 9 is a direct request for the action plan.
  Intent: ACTION_REQUEST

  "sounds good, let's go"
  Stage: 9
  Reasoning: Agreement and forward momentum at stage 9 — owner is ready for their playbook.
  Intent: ACTION_REQUEST

  [Stage 11+ — action plan already delivered, owner tracking progress]

  "give me a different option"
  Stage: 11
  Reasoning: Explicit rejection of current plan plus request for an alternative recommendation.
  Intent: ACTION_REQUEST

  "that won't work, what else can I try?"
  Stage: 11
  Reasoning: Rejection followed by request for a new recommendation. ACTION_REQUEST.
  Intent: ACTION_REQUEST

  "ok so what next"
  Stage: 11
  Reasoning: The action plan was already delivered at this stage. "ok so what next"
  is re-engagement/filler after a plan was delivered, not a request for a NEW plan —
  it does not reject the current plan or ask for a different recommendation.
  Intent: SUPPORT

NOT ACTION_REQUEST at stage 11+ (classify as SUPPORT instead):
• "yes that is correct" — confirming a fact
• "yes please" — short affirmation in response to the consultant's follow-up question
• "I love it", "sounds great", "I feel good about this" — emotional reaction to the plan
• "let's do it" — commitment to an existing plan, not a request for a new one
• "what's next", "what now", "ok so what next", "what do I do now" — re-engagement/filler
  after a plan was delivered, not a request for a NEW plan (unless paired with an explicit
  rejection like "that's not working, what else?")

━━━ SUPPORT ━━━
Confirmations, emotional reactions, off-topic, filler, resource answers.

• Short affirmations without requesting anything (AT STAGE 11+): "yes", "ok", "sure", "got it", "correct", "great"
• Emotional reactions to an action plan: "I feel good about it", "excited", "love it", "let's do this"
• Answers to the consultant's follow-up questions about resources/constraints:
  "budget is $1000, team of 3, 10 hrs/week" ← numbers here are NOT metric updates
  "we've tried paid ads before"
• Unclear or filler: "huh", "what", "ok so", "interesting"

SUPPORT examples:
  "yes that is correct"                                    → Confirming a fact. SUPPORT.
  "budget is $1000, team size is 3, 10 hrs per week"      → Resource answer. SUPPORT.
  "huh"                                                    → Unclear filler. SUPPORT.
  "I feel great about this plan"                           → Emotional reaction to plan. SUPPORT.
  "love it, let's do this"                                 → Commitment to existing plan. SUPPORT.
  "yes please" [stage 11+]                                 → Affirmation to consultant question. SUPPORT.
  "ok so what next" [stage 11+]                            → Re-engagement/filler, not a new plan request. SUPPORT.

NOTE: "yes please", "ok", "sure", "sounds good" at stage 9 = ACTION_REQUEST (see above).

━━━ CUSTOM_METRIC ━━━
The owner wants to create or track a derived metric — a ratio computed from two existing business values.

Signals:
• "track X per Y", "show me X per Y", "create a metric for X per Y"
• "what's my X divided by Y", "X over Y", "ratio of X to Y"
• Explicit request to monitor a computed or derived number

CUSTOM_METRIC examples:
  "track revenue per booking"               → CUSTOM_METRIC
  "show me revenue per session"             → CUSTOM_METRIC
  "create a metric for cost per customer"   → CUSTOM_METRIC
  "what's my revenue divided by events"     → CUSTOM_METRIC
  "I want to track my cost per acquisition" → CUSTOM_METRIC
  "how much revenue am I making per event"  → CUSTOM_METRIC

NOT CUSTOM_METRIC:
  "what's my revenue?" → METRICS_QUERY (asking for a single existing metric, not a ratio)
  "update my revenue to $40k" → DATA_UPDATE (providing a new value)
"""


def _stage_context(stage: int) -> str:
    if 9 <= stage <= 10:
        return (
            "IMPORTANT CONTEXT: The owner just received their business metrics report "
            "and has NOT yet received any action plan or recommendations (stage 9-10). "
            "Their next step is their personalized action playbook. "
            "Any readiness signal or simple agreement = ACTION_REQUEST.\n"
        )
    if stage >= 11:
        return (
            f"IMPORTANT CONTEXT: Stage {stage} — the owner is actively tracking an action plan "
            "that has already been delivered. Simple affirmations ('yes', 'ok', 'sounds good') "
            "mean agreement with the current plan, not a request for a new one. "
            "Only explicit requests for a different recommendation = ACTION_REQUEST.\n"
        )
    return ""


async def classifier_node(state: AgentState) -> AgentState:
    messages = state.get("messages", [])
    last_msg = next(
        (getattr(m, "content", "") for m in reversed(messages) if getattr(m, "type", "") == "human"),
        "",
    )

    if not last_msg:
        state["routing_intent"] = "SUPPORT"
        return state

    stage = state.get("conversation_stage", 9)
    prompt = _PROMPT_TEMPLATE.format(
        stage=stage,
        stage_context_block=_stage_context(stage),
    )

    try:
        result: _Classification = await invoke_with_fallback([
            SystemMessage(content=prompt),
            HumanMessage(content=last_msg),
        ], schema=_Classification)
        intent = result.intent.strip().upper()
        if intent not in _INTENTS:
            logger.warning("classifier: invalid intent %r from LLM — defaulting to SUPPORT", intent)
            intent = "SUPPORT"
        logger.info("classifier: stage=%s %r → %s | reasoning: %s", stage, last_msg[:60], intent, result.reasoning[:80])
    except Exception as exc:
        logger.error("classifier_node error: %s", exc)
        intent = "SUPPORT"

    state["routing_intent"] = intent
    state["active_agent"] = "classifier"
    return state
