"""Data Update Agent — extracts profile updates from natural language and applies them.

Uses structured output (POWER model) for reliable field identification.
Always recomputes metrics after any update, even when no prior report exists.
Falls back to a plain confirmation message if extraction fails.
"""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, SystemMessage
from pydantic import BaseModel, Field

from agents.business_reporter import PERCENTAGE_FIELDS, metric_improved, normalize_percentage, success_message
from core.llm_utils import invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

POWER = "llama-3.3-70b-versatile"

_KNOWN_FIELDS = {
    # Revenue
    "monthly_revenue": "Monthly revenue in dollars",
    "annual_revenue": "Annual revenue in dollars",
    # Transactions
    "orders_per_day": "Orders per day",
    "average_order_value": "Average order value in dollars (also called average ticket, average spend per visit)",
    "new_customers_per_day": "New customers per day",
    "days_open_per_week": "Days open per week",
    # Retention — either field works; churn_rate is preferred when user says 'churn'
    "repeat_customer_percentage": "Percentage of repeat customers (0-100); churn = 100 - this value",
    "churn_rate": "Monthly churn rate as a percentage (0-100); repeat_pct = 100 - this value",
    # Profitability — use gross_profit_margin when user states GPM directly
    "gross_profit_margin": "Gross profit margin as a percentage (0-100); use when user states GPM directly",
    "cogs_estimate": "Cost of goods sold as a decimal (0.0-1.0); use when user gives a cost percentage",
    "monthly_ingredient_cost": "Monthly ingredient/food cost in dollars",
    "direct_labor_cost": "Monthly direct labor cost in dollars",
    "monthly_overhead_costs": "Monthly overhead/rent/utilities in dollars",
    # Acquisition
    "marketing_spend": "Monthly marketing spend in dollars",
    # Lifetime
    "average_customer_lifetime_months": "Average customer lifetime in months",
    "average_visit_frequency": "Average visits per month per customer",
    # Computed ratios — accepted directly when user states them
    "ltgp_cac": "LTGP:CAC ratio as a single number (e.g. '5:1' → 5.0, '3:1' → 3.0)",
    # Vertical-specific capacity (numeric updates the user may report)
    "active_students": "Active members or enrolled students (boutique fitness; 'active clients', 'enrolled members')",
    "classes_per_week": "Number of classes or sessions per week (boutique fitness; 'sessions per week')",
    "room_lane_count": "Number of rooms, lanes, bays, or stations (LBE; 'rooms', 'lanes', 'simulator bays')",
    "avg_group_size": "Average group or party size per booking (LBE; 'party size', 'group size')",
    "provider_count": "Licensed providers on staff (med spa; 'injectors', 'nurses', 'aestheticians on staff')",
    "treatment_rooms": "Treatment rooms or injection stations (med spa; 'IV chairs', 'treatment suites')",
    "daily_capacity": "Pets or clients served per day (pet care; 'dogs per day', 'daily spots', 'daily appointments')",
    "kennel_count": "Kennel spots or boarding suites (pet boarding; 'boarding spots')",
    "grooming_stations": "Grooming stations or tables (pet grooming; 'grooming tables', 'grooming bays')",
    "trial_conversion_rate": "Trial-to-membership conversion rate 0-100 (boutique fitness; 'trial conversion', 'trial-to-member rate')",
    "returning_customers_per_day": "Returning or repeat customers per day ('daily returning', 'repeat visits per day')",
}


_TEXT_FIELDS = {
    "business_name":     "Business name (text)",
    "business_type":     "Type of business e.g. pizza shop, cafe (text)",
    "business_location": "City/state/country where business operates (text)",
    "main_problem":      "The owner's main business problem (text)",
}

class _HistoricalEntry(BaseModel):
    month: str = Field(description="Month in YYYY-MM format (e.g. '2024-03' for March 2024)")
    revenue: float | None = Field(default=None, description="Monthly revenue in dollars")
    new_customers: int | None = Field(default=None, description="New customers that month")
    returning_customers: int | None = Field(default=None, description="Returning customers that month")


class _UpdateResult(BaseModel):
    reasoning: str = Field(
        description=(
            "Step-by-step reasoning (1-3 sentences): what value is the owner stating, "
            "which known field (if any) it maps to, and why. If nothing matches a known "
            "field, say so explicitly here before setting field=null."
        )
    )
    field: str | None = Field(
        default=None,
        description=(
            "The exact profile field key being updated. "
            "Must be one of the known field names listed, or null if unclear."
        ),
    )
    new_value: float | None = Field(
        default=None,
        description="The new numeric value for the field, or null for text fields or if unclear",
    )
    new_text_value: str | None = Field(
        default=None,
        description="The new text value for text fields (business_name, business_location, business_type, main_problem), or null for numeric fields",
    )
    historical_entry: _HistoricalEntry | None = Field(
        default=None,
        description=(
            "Set this when the user provides data for a specific past month "
            "(e.g. 'in January I had $30k revenue and 80 new customers'). "
            "Leave null for current metric updates. "
            "Takes priority over field/new_value when both could apply."
        ),
    )
    response: str = Field(
        description=(
            "Confirmation message to the user. If updated: confirm the change. "
            "If unclear: ask exactly what changed and to what value. "
            "Plain text, no markdown, under 60 words."
        )
    )


_EXTRACT_PROMPT = """\
The user is reporting an update to their business profile or metrics. Extract the field and new value.

Known numeric fields (use exact key names — set new_value, leave new_text_value null):
{fields}

Known text fields (use exact key names — set new_text_value, leave new_value null):
- business_name: Business name (text)
- business_type: Type of business e.g. pizza shop, cafe (text)
- business_location: City/state/country (text) — "we moved to LA" / "our location is now NYC"
- main_problem: Owner's main business problem (text)

Current profile values:
{profile_text}

Extraction rules:
- Match the user's description to the closest known field key
- "monthly revenue" → monthly_revenue | "daily orders" / "orders per day" → orders_per_day
- "gpm" / "gross margin" / "profit margin" → gross_profit_margin
- "churn" / "churn rate" → churn_rate
- "repeat customers" / "returning customers" → repeat_customer_percentage
- "marketing spend" / "ad spend" / "ads budget" → marketing_spend
- "new customers per day" / "daily new customers" → new_customers_per_day
- "average order" / "average ticket" / "average spend" → average_order_value
- "lifetime" / "customer lifetime" → average_customer_lifetime_months
- Strip $, commas, % from numeric values
- For cogs_estimate: convert percentage to decimal (e.g. "30%" → 0.30)
- "active members" / "active students" / "enrolled students" / "active clients" → active_students
- "classes per week" / "sessions per week" → classes_per_week
- "rooms" / "lanes" / "simulator bays" / "bays" / "stations" → room_lane_count
- "group size" / "party size" / "avg party" → avg_group_size
- "providers" / "injectors" / "nurses on staff" / "aestheticians" → provider_count
- "treatment rooms" / "injector pods" / "IV chairs" / "suites" → treatment_rooms
- "dogs per day" / "pets per day" / "daily spots" / "daily appointments" → daily_capacity
- "kennel spots" / "boarding spots" / "suites" → kennel_count
- "grooming stations" / "grooming tables" / "grooming bays" → grooming_stations
- "trial conversion" / "trial-to-member" / "intro offer conversion" → trial_conversion_rate
- "returning customers per day" / "daily returning" / "repeat visits per day" → returning_customers_per_day

LTGP:CAC handling — the user can state the ratio directly:
- "ltgp:cac" / "ltgp/cac" / "ltgp ratio" / "lifetime value ratio" → field = "ltgp_cac"
- For ratio format: "5:1" → new_value = 5.0 | "3:1" → 3.0 | "10:1" → 10.0
- Extract only the left-hand number from "X:1" notation
- A plain number also works: "my ltgp:cac is 5" → new_value = 5.0

Historical month data — use historical_entry (NOT field/new_value):
- "in January I had $30k revenue" → historical_entry.month="2024-01", revenue=30000
- "last March: 80 new customers, 40 returning" → historical_entry with month, new_customers, returning_customers
- "add my Feb 2024 data: $25k revenue, 60 new, 50 returning" → historical_entry
- Convert month names to YYYY-MM using the current or most recent plausible year
- Set only the fields the user mentioned; leave others null
- Prefer historical_entry over field/new_value whenever a specific past month is referenced

If you cannot confidently identify both field and value for other metrics, set both to null
and ask exactly which metric changed and to what number.

Worked examples (reason first, then answer):

  "update my churn rate to 12%"
  → States an explicit field name and value. field=churn_rate, new_value=12.

  "we moved to Los Angeles, CA"
  → Text profile detail, not numeric. field=business_location, new_text_value="Los Angeles, CA".

  "in January I had $30k revenue and 80 new customers"
  → A specific past month is named — use historical_entry, not field/new_value.
  historical_entry={{month: "2024-01", revenue: 30000, new_customers: 80}}.

  "my ltgp:cac is 5:1"
  → Ratio notation naming the field directly. field=ltgp_cac, new_value=5.0 (left-hand number only).

  "our cost percentage is 30%"
  → Maps to cogs_estimate, which is stored as a decimal, not a percentage. field=cogs_estimate, new_value=0.30.

  "We're at about 80% capacity most days, no formal waitlist — our biggest bottleneck is provider time, 3 providers and 4 rooms"
  → Describes utilization and a staffing bottleneck, not a value for any known field (no "capacity_percentage"
  or "bottleneck" field exists). Forcing a match here would silently corrupt an unrelated field.
  field=null, new_value=null, response should ask what specific number changed.\
"""


def _recompute_report(profile: dict, current_report: dict | None) -> dict:
    """Always recompute metrics from the updated profile.

    Builds a fresh minimal report if no prior report exists so the sidebar
    always reflects the latest numbers regardless of session state.
    """
    try:
        from agents.business_reporter import _compute_metrics, _determine_ladder_step
        new_metrics = _compute_metrics(profile)
        if current_report:
            refreshed = dict(current_report)
            refreshed["metrics"] = new_metrics
            return refreshed
        # No prior report — build a minimal one so the sidebar can display metrics
        ladder_step = _determine_ladder_step(new_metrics)
        return {
            "metrics": new_metrics,
            "target_metric": ladder_step["name"],
            "ladder_step": ladder_step,
        }
    except Exception as exc:
        logger.error("_recompute_report failed: %s", exc)
        return current_report or {}


async def data_update_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = dict(state.get("business_profile", {}))

    if not messages:
        return state

    fields_text = "\n".join(f"- {k}: {desc}" for k, desc in _KNOWN_FIELDS.items())
    profile_text = "\n".join(f"- {k}: {v}" for k, v in profile.items() if v) or "No data yet."

    output = ""
    try:
        result: _UpdateResult = await invoke_with_fallback([
            SystemMessage(content=_EXTRACT_PROMPT.format(
                fields=fields_text,
                profile_text=profile_text,
            )),
            *messages,
        ], schema=_UpdateResult)
        if result.historical_entry and result.historical_entry.month:
            entry = {k: v for k, v in result.historical_entry.model_dump().items() if v is not None}
            months = list(profile.get("historical_months") or [])
            months = [m for m in months if m.get("month") != entry["month"]]
            months.append(entry)
            months.sort(key=lambda x: x.get("month", ""))
            profile["historical_months"] = months
            logger.info("data_update (historical): %s → %r", entry.get("month"), entry)
        elif result.field in _TEXT_FIELDS and result.new_text_value:
            profile[result.field] = result.new_text_value
            logger.info("data_update (text): %s → %r", result.field, result.new_text_value)
        elif result.field in _KNOWN_FIELDS and result.new_value is not None:
            val = result.new_value
            if result.field == "cogs_estimate" and val > 1:
                val /= 100
            elif result.field in PERCENTAGE_FIELDS:
                val = normalize_percentage(val)
            profile[result.field] = val
            # Keep churn / repeat_pct in sync so _compute_metrics always sees consistent data
            if result.field == "churn_rate":
                profile["repeat_customer_percentage"] = round(100 - val, 1)
            elif result.field == "repeat_customer_percentage":
                profile["churn_rate"] = round(100 - val, 1)
            # When GPM is stated directly, clear cogs so the explicit value takes effect
            elif result.field == "gross_profit_margin":
                profile.pop("cogs_estimate", None)
            logger.info("data_update: %s → %s", result.field, val)
        output = result.response
    except Exception as exc:
        logger.error("data_update_node structured extraction failed: %s", exc)
        try:
            r = await invoke_with_fallback([
                SystemMessage(content=(
                    "You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics. "
                    f"The user shared a business update. Current profile:\n{profile_text}\n\n"
                    "Ask what specific metric changed and to what number. "
                    "Plain text, under 40 words."
                )),
                *messages,
            ])
            output = r.content
        except Exception:
            # Both LLM attempts failed (not just malformed output — the model
            # was unreachable). Re-asking "which metric changed?" here reads
            # as a normal clarifying question, but it depends on the exact
            # same unavailable LLM to interpret the answer — confirmed live
            # to loop indefinitely under total provider exhaustion, since
            # every retry hits the same outage. Be honest about the outage
            # instead of repeating a question that can't actually be acted on.
            output = (
                "I'm having trouble processing updates right now — a temporary hiccup on my end, "
                "not something you did. Nothing was changed. Please try again in a few minutes."
            )

    # Always recompute and update report so sidebar stays current
    old_metrics = (state.get("report") or {}).get("metrics", {})
    updated_report = _recompute_report(profile, state.get("report"))
    new_metrics = updated_report.get("metrics", {})

    # Advance target_metric when the ladder step changes (OKR was met)
    old_target = state.get("target_metric")
    new_target = updated_report.get("target_metric") or old_target

    # Detect post-metric success: user updated a metric and it improved toward target
    paywall_triggered = False
    if old_target and metric_improved(old_metrics, new_metrics, old_target):
        output = output + "\n\n" + success_message(profile, old_target, old_metrics, new_metrics)
        paywall_triggered = True
        logger.info("success_gate: %s improved → paywall_triggered", old_target)

    state["business_profile"] = profile
    state["report"] = updated_report
    state["target_metric"] = new_target
    state["paywall_triggered"] = paywall_triggered
    # Reset Q&A flow when the focus area advances so the new area gets its own follow-ups
    if new_target and old_target and new_target != old_target:
        state["action_follow_up_step"] = 0
        logger.info("target_metric advanced: %s → %s, resetting follow-up step", old_target, new_target)
    state["active_agent"] = "data_update_agent"
    state["model_used"] = POWER
    state["messages"] = list(messages) + [AIMessage(content=output)]
    return state