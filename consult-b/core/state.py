"""AgentState definition for the Consult-B LangGraph multi-agent system."""

from __future__ import annotations

from typing import Annotated, Optional, Sequence

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class AgentState(TypedDict):
    """Shared state that flows through all nodes in the LangGraph graph.

    Fields
    ------
    messages:
        Full conversation history.  LangGraph merges new messages via
        ``add_messages`` so nodes only need to append, not replace.
    session_id:
        Unique identifier for this conversation session (UUID string).
    user_id:
        Authenticated user id (proxy-verified — never trust for identity
        decisions if it ever reaches state some other way). None for
        anonymous/pre-auth sessions.
    business_profile:
        Incrementally populated dict of extracted business facts.
        Keys: business_type, monthly_revenue, customers_per_day,
        days_open_per_week, main_problem, business_goal,
        cogs_estimate, marketing_spend.
    conversation_stage:
        Current stage in the 16-stage system (1-16).
    active_agent:
        Name of the node that last processed state.
    report:
        Structured report dict produced by business_reporter.
        None until stages 11-13 generate one.
    cache_hit:
        True when a RAG result was served from cache.
    model_used:
        Model ID string of the last model invoked.
    trace_id:
        Langfuse / observability trace ID (UUID string).
    iteration_count:
        Number of times the supervisor node has run in this turn.
        Guards against infinite loops (MAX_ITERATIONS = 10).
    escalate:
        True when the conversation should be handed to a human agent.
    error:
        Non-None when a recoverable error occurred (e.g. max_iterations_exceeded).
    vertical:
        Industry vertical of the business.  One of: med_spa, lbe,
        boutique_fitness, pet_care, or None when not yet determined.
    business_subtype:
        Canonical subtype key within the vertical (e.g. 'pilates',
        'iv_drip_bar'), or None when not yet determined.
    """

    messages: Annotated[Sequence[BaseMessage], add_messages]
    session_id: str
    user_id: Optional[str]
    business_profile: dict
    conversation_stage: int  # 1-16
    active_agent: str
    report: dict | None
    cache_hit: bool
    model_used: str
    trace_id: str
    iteration_count: int
    escalate: bool
    error: str | None
    target_metric: str | None
    user_preferences: list        # constraints captured from rejections and Q&A
    rejected_actions: list        # action titles the user has rejected
    routing_intent: str           # classifier output: METRICS_QUERY | DATA_UPDATE | ACTION_REQUEST | SUPPORT
    action_follow_up_step: int    # 0=ask Q1, 1=ask Q2, 2+=recommend
    pending_checkin: str | None   # 'monthly' | 'quarterly' | 'annual' | None
    checkin_step: int             # which question we're on within the check-in
    checkin_data: dict            # accumulated answers for current check-in session
    cancellation_step: int        # 0=not cancelling, 1=reason asked, 2=save attempt made, 3=awaiting final confirm
    cancellation_data: dict       # accumulated reason/follow-up for current cancellation flow
    priority_shifted: bool        # True when supervisor confirmed a priority switch this turn
    paywall_triggered: bool | None  # True when user hits the post-metric success gate
    custom_metrics: list          # user-defined derived metrics [{id, label, numerator_key, denominator_key, unit, readings}]
    ui_context: dict              # what's currently visible on the user's screen (unit_economics, playbook_metrics, custom_metrics)
    vertical: Optional[str]       # one of: med_spa, lbe, boutique_fitness, pet_care, or None
    business_subtype: Optional[str]  # canonical subtype key (e.g. 'pilates', 'iv_drip_bar') or None
    is_subscribed: bool           # Stripe subscription_status == 'active'; gates stage >= 9 access