"""Custom Metrics Agent — creates user-defined derived metrics on demand.

Receives requests like "track revenue per booking" or "show me revenue divided by events per month",
extracts numerator/denominator field names from the business profile, computes the derived metric,
and stores it in state["custom_metrics"] for ongoing tracking.
"""

from __future__ import annotations

import datetime
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from core.llm_utils import get_last_model_used, invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Known profile field names — used in the extraction system prompt
# ---------------------------------------------------------------------------

_KNOWN_FIELDS = [
    "monthly_revenue", "events_per_month", "avg_attendance_per_event",
    "orders_per_day", "days_open_per_week", "clients_per_day",
    "sessions_per_week", "avg_membership_price", "avg_session_price",
    "avg_ticket_price", "marketing_spend", "monthly_ingredient_cost",
    "direct_labor_cost", "monthly_overhead_costs", "repeat_customer_percentage",
    "new_customers_per_day", "returning_customers_per_day", "average_order_value",
]

_DOLLAR_FIELDS = frozenset([
    "monthly_revenue", "avg_membership_price", "avg_session_price",
    "avg_ticket_price", "marketing_spend", "monthly_ingredient_cost",
    "direct_labor_cost", "monthly_overhead_costs", "average_order_value",
])

_PERCENT_FIELDS = frozenset([
    "repeat_customer_percentage",
])


# ---------------------------------------------------------------------------
# Pydantic model for structured extraction
# ---------------------------------------------------------------------------

class _MetricRequest(BaseModel):
    reasoning: str = Field(
        description=(
            "Step-by-step reasoning (1-3 sentences): what is the owner asking to track, "
            "which two known fields (if any) form the numerator/denominator, and why. "
            "If nothing in the known field list confidently matches, say so explicitly "
            "here before setting numerator_key/denominator_key to null."
        )
    )
    label: str = Field(
        description="Human-readable metric name in Title Case, e.g. 'Revenue per Booking'"
    )
    numerator_key: str | None = Field(
        default=None,
        description="Profile field name for the numerator, e.g. 'monthly_revenue' — null if no known field confidently matches",
    )
    numerator_label: str = Field(
        description="Human-readable label for the numerator, e.g. 'monthly revenue'"
    )
    denominator_key: str | None = Field(
        default=None,
        description="Profile field name for the denominator, e.g. 'events_per_month' — null if no known field confidently matches",
    )
    denominator_label: str = Field(
        description="Human-readable label for the denominator, e.g. 'events per month'"
    )


_EXTRACTION_SYSTEM = f"""\
You are a metric extraction assistant for a business consulting AI.
The business owner wants to track a derived metric (numerator ÷ denominator).

Your job: map the owner's description to known business profile field names.

Known field names:
{", ".join(_KNOWN_FIELDS)}

Rules:
- numerator_key and denominator_key MUST be chosen from the known field names above,
  or null if nothing confidently matches — do NOT force a guess onto an unrelated field
- label: Title Case using natural English, e.g. "Revenue per Booking", "Cost per New Customer"
- numerator_label / denominator_label: lowercase English phrase, e.g. "monthly revenue"
- Infer sensible labels using "per" between the two concepts
- If the owner says "cost per customer", map to marketing_spend ÷ (new_customers_per_day * days_open_per_week)
  — but since that requires multiplication, just use the closest single field for the denominator

Worked examples (reason first, then answer):

  "track revenue per booking"
  → Owner wants revenue divided by bookings. For an events business, "booking" maps to
  events_per_month. numerator_key=monthly_revenue, denominator_key=events_per_month,
  label="Revenue per Booking".

  "show me cost per new customer"
  → Owner wants an acquisition-cost metric: cost maps to marketing_spend, "new customer"
  maps to new_customers_per_day. numerator_key=marketing_spend, denominator_key=new_customers_per_day,
  label="Cost per New Customer".

  "track customer satisfaction per dollar spent"
  → No known field represents "customer satisfaction" — nothing in the list measures
  satisfaction/sentiment. Forcing a guess here would silently track the wrong thing.
  numerator_key=null, denominator_key=null.
"""


# ---------------------------------------------------------------------------
# LLM factory + fallback chain
# ---------------------------------------------------------------------------

async def _extract_metric_request(user_text: str, stage: int | None = None) -> _MetricRequest | None:
    """Use structured output to extract numerator/denominator field names."""
    try:
        return await invoke_with_fallback([
            SystemMessage(content=_EXTRACTION_SYSTEM),
            HumanMessage(content=user_text),
        ], schema=_MetricRequest, stage=stage, tier="default")
    except Exception as exc:
        logger.error("_extract_metric_request: all models failed — %s", exc)
        return None


def _infer_unit(numerator_key: str) -> str:
    """Infer the display unit from the numerator field name."""
    if numerator_key in _DOLLAR_FIELDS:
        return "$"
    if numerator_key in _PERCENT_FIELDS:
        return "%"
    return "x"


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def custom_metrics_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = dict(state.get("business_profile") or {})
    custom_metrics: list = list(state.get("custom_metrics") or [])

    # Get the latest human message
    last_user_msg = next(
        (getattr(m, "content", "") for m in reversed(messages) if getattr(m, "type", "") == "human"),
        "",
    )

    if not last_user_msg:
        logger.warning("custom_metrics_node: called with no human message")
        state["conversation_stage"] = state.get("conversation_stage", 11)
        state["active_agent"] = "custom_metrics_agent"
        return state

    # Step 1: Extract the metric definition from the user's request
    metric_req = await _extract_metric_request(last_user_msg, stage=state.get("conversation_stage"))

    # metric_req is None: every LLM provider failed outright.
    # numerator_key/denominator_key null: the LLM understood the request but
    # nothing in the known field list confidently matches (e.g. "customer
    # satisfaction" — no such field exists) — the schema now lets it say so
    # explicitly instead of being forced to guess an unrelated field.
    if metric_req is None or metric_req.numerator_key is None or metric_req.denominator_key is None:
        output = (
            "I wasn't able to understand which metric you'd like to track. "
            "Could you describe it as 'X divided by Y'? For example: "
            "\"track revenue per booking\" or \"show me cost per new customer\"."
        )
        state["messages"] = list(messages) + [AIMessage(content=output)]
        state["conversation_stage"] = state.get("conversation_stage", 11)
        state["active_agent"] = "custom_metrics_agent"
        state["model_used"] = ""
        return state

    num_key = metric_req.numerator_key
    den_key = metric_req.denominator_key

    # Step 2: Check if both keys exist in the profile
    missing_keys = [k for k in (num_key, den_key) if profile.get(k) is None]

    if missing_keys:
        missing_labels = []
        if num_key in missing_keys:
            missing_labels.append(metric_req.numerator_label)
        if den_key in missing_keys:
            missing_labels.append(metric_req.denominator_label)

        if len(missing_labels) == 1:
            ask = f"I just need one more value to track that — what is your {missing_labels[0]}?"
        else:
            ask = (
                f"I need two values to track that. "
                f"What is your {missing_labels[0]}, and what is your {missing_labels[1]}?"
            )

        output = (
            f"Great idea — I'll set up {metric_req.label} as a tracked metric. "
            f"{ask}"
        )
        state["messages"] = list(messages) + [AIMessage(content=output)]
        state["conversation_stage"] = state.get("conversation_stage", 11)
        state["active_agent"] = "custom_metrics_agent"
        state["model_used"] = ""
        # Store pending metric request so a follow-up DATA_UPDATE can retry
        profile["_pending_custom_metric"] = metric_req.model_dump()
        state["business_profile"] = profile
        return state

    # Step 3: Compute the derived value
    try:
        numerator_val = float(profile[num_key])
        denominator_val = float(profile[den_key])
        if denominator_val == 0:
            output = (
                f"I can't calculate {metric_req.label} because {metric_req.denominator_label} "
                f"is zero. Please update that value and I'll track the metric for you."
            )
            state["messages"] = list(messages) + [AIMessage(content=output)]
            state["conversation_stage"] = state.get("conversation_stage", 11)
            state["active_agent"] = "custom_metrics_agent"
            state["model_used"] = ""
            return state
        value = round(numerator_val / denominator_val, 2)
    except (TypeError, ValueError) as exc:
        logger.error("custom_metrics_node: arithmetic failed — %s", exc)
        output = (
            "I ran into an issue computing that metric. "
            "Please make sure both values are numbers and try again."
        )
        state["messages"] = list(messages) + [AIMessage(content=output)]
        state["conversation_stage"] = state.get("conversation_stage", 11)
        state["active_agent"] = "custom_metrics_agent"
        state["model_used"] = ""
        return state

    # Step 4: Build the metric entry and upsert into custom_metrics
    metric_id = f"{num_key}_per_{den_key}"
    today_str = datetime.date.today().isoformat()
    new_reading = {"value": value, "date": today_str}

    # _infer_unit is fully deterministic given num_key is always one of the
    # known fields at this point — no need for (and no risk from) an LLM
    # opinion on unit that could silently disagree with the actual field type.
    unit = _infer_unit(num_key)

    existing_idx = next(
        (i for i, m in enumerate(custom_metrics) if m.get("id") == metric_id),
        None,
    )

    if existing_idx is not None:
        # Update existing metric — append a new reading
        entry = dict(custom_metrics[existing_idx])
        readings = list(entry.get("readings") or [])
        readings.append(new_reading)
        entry["readings"] = readings
        custom_metrics[existing_idx] = entry
        action_word = "updated"
    else:
        # New metric — create full entry
        entry = {
            "id": metric_id,
            "label": metric_req.label,
            "numerator_key": num_key,
            "numerator_label": metric_req.numerator_label,
            "denominator_key": den_key,
            "denominator_label": metric_req.denominator_label,
            "unit": unit,
            "readings": [new_reading],
        }
        custom_metrics.append(entry)
        action_word = "now tracked"

    # Step 5: Format the response
    if unit == "$":
        value_str = f"${value:,.2f}"
    elif unit == "%":
        value_str = f"{value:.2f}%"
    else:
        value_str = f"{value:.2f}x"

    output = (
        f"{metric_req.label} is {action_word} at {value_str}. "
        f"I'll update this at every check-in so you can see the trend over time."
    )

    # Clear any pending metric request now that we've resolved it
    if "_pending_custom_metric" in profile:
        del profile["_pending_custom_metric"]

    state["custom_metrics"] = custom_metrics
    state["business_profile"] = profile
    state["messages"] = list(messages) + [AIMessage(content=output)]
    state["conversation_stage"] = state.get("conversation_stage", 11)
    state["active_agent"] = "custom_metrics_agent"
    state["model_used"] = get_last_model_used()
    return state