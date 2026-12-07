"""LangChain @tool definitions for business metric calculation, RAG action retrieval,
and human escalation flagging.

These tools are imported by every agent node.  They are intentionally kept
stateless so they can be shared safely across async tasks.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# calculate_business_metrics
# ---------------------------------------------------------------------------

@tool
def calculate_business_metrics(
    monthly_revenue: float,
    customers_per_day: int,
    days_open_per_week: int,
    cogs_estimate: float = 0.0,
    marketing_spend: float = 0.0,
) -> str:
    """Calculate key business performance metrics for any small business.

    Args:
        monthly_revenue: Total monthly revenue in dollars.
        customers_per_day: Average number of customers served per day.
        days_open_per_week: Number of days the business operates per week.
        cogs_estimate: Estimated cost of goods sold as a fraction (0-1). Defaults to 0.
        marketing_spend: Monthly marketing spend in dollars. Defaults to 0.

    Returns:
        JSON string containing calculated metrics.
    """
    try:
        if cogs_estimate > 1:  # user supplied percentage (e.g. 32 for 32%)
            cogs_estimate /= 100
        days_per_month = days_open_per_week * (52 / 12)
        avg_ticket = (
            monthly_revenue / (customers_per_day * days_per_month)
            if customers_per_day > 0 and days_per_month > 0
            else 0.0
        )
        gross_profit_margin = max(0.0, 1.0 - cogs_estimate)
        gross_profit = monthly_revenue * gross_profit_margin
        net_margin = (
            (gross_profit - marketing_spend) / monthly_revenue
            if monthly_revenue > 0
            else 0.0
        )
        revenue_per_day = monthly_revenue / days_per_month if days_per_month > 0 else 0.0

        metrics = {
            "avg_ticket_size": round(avg_ticket, 2),
            "gross_profit_margin": round(gross_profit_margin * 100, 1),
            "gross_profit_monthly": round(gross_profit, 2),
            "net_margin_estimate": round(net_margin * 100, 1),
            "revenue_per_day": round(revenue_per_day, 2),
            "customers_per_month": round(customers_per_day * days_per_month),
            "marketing_as_pct_revenue": (
                round(marketing_spend / monthly_revenue * 100, 1)
                if monthly_revenue > 0
                else 0.0
            ),
        }
        return json.dumps(metrics)
    except Exception as exc:
        logger.error("calculate_business_metrics error: %s", exc)
        return json.dumps({"error": str(exc)})


# ---------------------------------------------------------------------------
# get_business_actions
# ---------------------------------------------------------------------------

_CURATED_PATH = Path(__file__).parent.parent / "data" / "curated_actions.json"

# Canonical vertical → curated_actions.json key
_VERTICAL_TO_CURATED = {
    "med_spa":          "med_spa",
    "lbe":              "lbe",
    "boutique_fitness": "boutique_fitness",
    "pet_care":         "pet_care",
}


def _load_curated() -> dict:
    try:
        with open(_CURATED_PATH) as f:
            return json.load(f)
    except Exception as exc:
        logger.warning("curated_actions load failed: %s", exc)
        return {}


_CURATED: dict = _load_curated()

# vertical -> {title (lowercased) -> set(action_types)}, built once from every
# ladder step so a title served under one step can be traced back to its
# category regardless of which step's bucket it originally came from.
_TITLE_TYPES_BY_VERTICAL: dict[str, dict[str, set[str]]] = {
    vert: {
        a.get("title", "").strip().lower(): set(a.get("action_types", []))
        for step_actions in steps.values()
        for a in step_actions
    }
    for vert, steps in _CURATED.items()
}


@tool
def get_business_actions(
    query: str,
    business_type: str = "",
    vertical: str = "",
    ladder_step_name: str = "",
    top_k: int = 5,
    rejected_titles: list[str] | None = None,
) -> str:
    """Retrieve curated action recommendations and business framework insights.

    First checks the curated vertical + ladder-step action library, then
    supplements with BM25 retrieval over the business frameworks knowledge base.

    Args:
        query: Natural-language description of the business problem or goal.
        business_type: Canonical vertical key (med_spa, lbe, boutique_fitness, pet_care).
        vertical: Canonical vertical key — same as business_type, preferred if both provided.
        ladder_step_name: Current 8-step ladder target name (e.g. "Fix Profitability").
        top_k: Maximum number of knowledge chunks to return.
        rejected_titles: Action titles already suggested — excluded from curated results so
            the LLM isn't re-anchored on the same catalog entry every round. A "DO NOT repeat"
            text instruction alone isn't reliable (confirmed live: the model re-suggested the
            same action in 3 of 5 consecutive rounds when the catalog kept surfacing it).
            Also used to exclude any *other* catalog entry sharing an action_type with an
            already-served title (e.g. don't serve a second pricing_increase action from a
            different ladder step just because its exact title differs) — a business moving
            from "Fix Profitability" to "Optimize Revenue" over time shouldn't get the same
            lever pitched twice under different wording.

    Returns:
        JSON string containing relevant action recommendations and insights.
    """
    from tools.framework_retriever import search as framework_search

    _vert = vertical or business_type or ""
    _rejected = {t.strip().lower() for t in (rejected_titles or [])}

    # Categories already served (in any ladder step), derived from rejected_titles —
    # no separate persisted field needed.
    _title_types = _TITLE_TYPES_BY_VERTICAL.get(_VERTICAL_TO_CURATED.get(_vert, ""), {})
    _served_types: set[str] = set()
    for t in _rejected:
        _served_types |= _title_types.get(t, set())

    # Primary: curated vertical-keyed action library
    curated_results: list[dict] = []
    _curated_key = _VERTICAL_TO_CURATED.get(_vert)
    if _curated_key and ladder_step_name:
        _actions = [
            a for a in _CURATED.get(_curated_key, {}).get(ladder_step_name, [])
            if a.get("title", "").strip().lower() not in _rejected
            and not (_served_types & set(a.get("action_types", [])))
        ]
        for a in _actions:
            notes = f" Notes: {a['playbook_notes']}." if a.get("playbook_notes") else ""
            metrics_str = ", ".join(m["label"] for m in a.get("tracked_metrics", []))
            # Surface the friction signal already in the data — dropping it meant the LLM
            # had no way to prefer the lower-friction option between multiple curated actions.
            friction = " Requires additional staff/coverage." if a.get("requires_staff_data") else " Low friction — owner can run this solo, no extra staff needed."
            curated_results.append({
                "principle": a.get("title", ""),
                "insight": (
                    f"{a.get('title', '')}. "
                    f"Impact: {a.get('benchmark_impact', '')}."
                    f"{notes}"
                    + (f" Track: {metrics_str}." if metrics_str else "")
                    + friction
                ),
                "tracked_metrics": a.get("tracked_metrics", []),
                "requires_staff_data": a.get("requires_staff_data", False),
                "source": "curated",
            })

    # Supplement: in-memory BM25 over the frameworks knowledge base
    enriched_query = f"{_vert} {query}"
    framework_chunks = framework_search(enriched_query, top_k=top_k)
    framework_results = [
        {"principle": c["framework_name"], "insight": c["text"], "source": "framework"}
        for c in framework_chunks
    ]

    combined = curated_results + framework_results
    if combined:
        return json.dumps(combined[: top_k + len(curated_results)])

    return json.dumps([])


# ---------------------------------------------------------------------------
# flag_for_human
# ---------------------------------------------------------------------------

@tool
def flag_for_human(reason: str, session_id: str = "") -> str:
    """Flag a conversation for human agent escalation.

    Call this tool when:
    - The user explicitly asks for a human or to escalate.
    - The query is outside the scope of Revi (e.g. legal, medical).
    - Repeated failures to understand the user.
    - The user expresses significant distress or frustration.

    Args:
        reason: Short explanation of why escalation is needed.
        session_id: The active session ID for routing purposes.

    Returns:
        Confirmation string that the escalation flag was set.
    """
    logger.info(
        "Human escalation flagged | session=%s | reason=%s", session_id or "unknown", reason
    )
    # In production this would enqueue a ticket in the support system.
    return (
        f"Escalation flagged: {reason}. "
        "A human support agent will be with you shortly."
    )