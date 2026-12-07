"""Business Reporter Agent — Stage 8 (SUCCESS GATE).

Auto-generates a business metrics summary after profile collection is complete.
Deterministically picks the weakest metric as the target, presents the report,
and advances the conversation to stage 9 (Q&A loop).
"""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, SystemMessage

from core.llm_utils import invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

POWER = "llama-3.3-70b-versatile"


# ---------------------------------------------------------------------------
# Metric computation — deterministic Python, no LLM tool call
# ---------------------------------------------------------------------------

def _safe_float(val) -> float:
    try:
        return float(val or 0)
    except (ValueError, TypeError):
        return 0.0


def _safe_float_or_none(val) -> float | None:
    """Like _safe_float, but preserves the distinction between "not provided"
    (None) and "explicitly zero". _safe_float's `float(val or 0)` collapses
    both cases to 0.0, which is fine for fields being summed (missing = 0
    contributes nothing), but wrong for fields where 0 is itself a real,
    meaningful answer — a business truly reporting 0% margin (break-even) or
    a perfect 0% churn. Confirmed live: this collapsing caused an explicit 0%
    GPM to be silently overridden by a cost-based estimate instead, and a
    genuine 0% churn improvement to go unrecognized by metric_improved()."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


# Profile fields that are documented as a 0-100 percentage. Structured-output
# models (especially smaller/faster ones) sometimes ignore that and return a
# 0-1 fraction instead (e.g. 0.68 for "68%") — normalize_percentage() is the
# single guard all write and read paths run values through.
PERCENTAGE_FIELDS = frozenset({
    "gross_profit_margin", "net_profit_margin",
    "repeat_customer_percentage", "churn_rate",
    "organic_reviews_percentage", "word_of_mouth_percentage", "paid_ads_percentage",
    "rebooking_rate", "new_client_pct",
    "corporate_event_pct", "online_booking_pct",
    "trial_conversion_rate",
})


def normalize_percentage(value):
    """Rescale a 0-1 fraction to 0-100. Values already >1 pass through unchanged.
    ponytail: a genuine sub-1% value (e.g. 0.5 meaning "0.5%") is indistinguishable
    from a mis-scaled fraction and gets rescaled too — acceptable since these fields
    are never realistically that low, and the far more common failure is 100x off.
    """
    if value is None:
        return value
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    return round(v * 100, 6) if 0 < v <= 1 else v


def _compute_metrics(profile: dict) -> dict:
    # ── Revenue ───────────────────────────────────────────────────────────────
    monthly_revenue = _safe_float(profile.get("monthly_revenue"))
    annual_revenue = _safe_float(profile.get("annual_revenue"))
    if not monthly_revenue and annual_revenue:
        monthly_revenue = annual_revenue / 12

    # ── Gross Profit Margin ───────────────────────────────────────────────────
    # Priority: explicit gross_profit_margin > cogs_estimate > cost breakdown.
    # When the user directly states their GPM (e.g. "my margin is 65%"), that
    # value takes precedence — the cost fields are used only as fallbacks.
    explicit_gpm = normalize_percentage(_safe_float_or_none(profile.get("gross_profit_margin")))
    if explicit_gpm is not None:
        gpm = round(explicit_gpm, 1)
    else:
        cogs = _safe_float(profile.get("cogs_estimate"))
        if cogs > 1:  # user gave a percentage (e.g. 32) rather than a decimal
            cogs /= 100
        if not cogs and monthly_revenue > 0:
            ingredient = _safe_float(profile.get("monthly_ingredient_cost"))
            labor = _safe_float(profile.get("direct_labor_cost"))
            overhead = _safe_float(profile.get("monthly_overhead_costs"))
            if ingredient or labor or overhead:
                cogs = (ingredient + labor + overhead) / monthly_revenue
        gpm = round((1 - cogs) * 100, 1) if cogs else None

    # ── Churn & Customer Lifetime ─────────────────────────────────────────────
    # Priority: explicit churn_rate (e.g. "we lose 15% of clients a month") beats
    # a value derived from repeat_customer_percentage, mirroring the GPM priority
    # above — a directly-stated number is more trustworthy than a derived one.
    repeat_pct = normalize_percentage(_safe_float_or_none(profile.get("repeat_customer_percentage")))
    churn_direct = normalize_percentage(_safe_float_or_none(profile.get("churn_rate")))
    if churn_direct is not None:
        churn = round(churn_direct, 1)
    elif repeat_pct is not None:
        churn = round(100 - repeat_pct, 1)
    else:
        churn = None

    # Derive lifetime mathematically from churn when repeat_pct is available.
    # This keeps lifetime consistent with churn: lifetime = 1 / monthly_churn_rate.
    # The stated average_customer_lifetime_months is often an over-estimate and
    # is inconsistent with repeat_pct, which inflates LTGP by 8-10x.
    if churn and churn > 0:
        lifetime = round(1.0 / (churn / 100.0), 2)
    else:
        lifetime = _safe_float(profile.get("average_customer_lifetime_months"))

    # ── LTGP & CAC ────────────────────────────────────────────────────────────
    aov = _safe_float(profile.get("average_order_value"))
    visit_freq = _safe_float(profile.get("average_visit_frequency"))
    gpm_dec = gpm / 100.0 if gpm else None
    ltgp = round(aov * visit_freq * lifetime * gpm_dec, 2) if (aov and visit_freq and lifetime and gpm_dec) else None

    mktg = _safe_float(profile.get("marketing_spend"))
    if not mktg:
        mktg = sum(_safe_float(profile.get(k)) for k in (
            "paid_ads_monthly", "social_media_monthly", "influencer_monthly", "other_marketing_monthly"
        ))

    new_cust_day = _safe_float(profile.get("new_customers_per_day"))
    days_open = _safe_float(profile.get("days_open_per_week")) or 5
    days_per_month = days_open * (52.0 / 12.0)
    new_per_month = new_cust_day * days_per_month
    cac = round(mktg / new_per_month, 2) if (mktg and new_per_month) else None

    ltgp_cac_direct = _safe_float_or_none(profile.get("ltgp_cac"))
    if ltgp_cac_direct is not None:
        ltgp_cac = round(ltgp_cac_direct, 2)
    else:
        ltgp_cac = round(ltgp / cac, 2) if (ltgp and cac and cac > 0) else None

    return {
        "gpm": gpm,
        "churn": churn,
        "ltgp": ltgp,
        "cac": cac,
        "ltgp_cac": ltgp_cac,
        "monthly_revenue": monthly_revenue if monthly_revenue else None,
        # Pass-through, optional Q14 field — only driver for the "Enhance Experience"
        # ladder step (see STEP_METRIC_INFO / _determine_ladder_step below).
        "avg_wait_time_peak": _safe_float_or_none(profile.get("avg_wait_time_peak")),
    }


# ---------------------------------------------------------------------------
# 8-step ladder (ported from simulate-rag-action-generation.ts)
# ---------------------------------------------------------------------------

_EIGHT_STEP_LADDER = [
    {
        "step": 1, "name": "Fix Profitability",
        "description": "Gross margins too low — need immediate profit improvement.",
        "action_types": ["pricing_increase", "cost_reduction", "service_streamlining", "offer_simplification"],
    },
    {
        "step": 2, "name": "Fix Retention Crisis",
        "description": "Churn above 20% — bleeding customers, must stop the leak before acquiring more.",
        "action_types": ["retention_system", "loyalty_program", "quality_improvement", "customer_feedback"],
    },
    {
        "step": 3, "name": "Fix Acquisition Efficiency",
        "description": "LTGP:CAC below 3:1 — spending too much to acquire customers.",
        "action_types": ["referral_system", "organic_marketing", "review_generation", "local_seo"],
    },
    {
        "step": 4, "name": "Optimize Revenue",
        "description": "Healthy fundamentals — focus on revenue optimization.",
        "action_types": ["upselling", "package_bundling", "premium_offerings", "add_on_services"],
    },
    {
        "step": 5, "name": "Refine Retention",
        "description": "Good retention — make it great.",
        "action_types": ["advanced_loyalty", "personalization", "vip_programs", "community_building"],
    },
    {
        "step": 6, "name": "Maximize Margins",
        "description": "Excellent operations — focus on margin expansion.",
        "action_types": ["service_mix_optimization", "supplier_negotiation", "waste_reduction", "labor_optimization"],
    },
    {
        "step": 7, "name": "Enhance Experience",
        "description": "Margins excellent — focus on customer experience, flow, and staffing efficiency.",
        "action_types": ["experience_upgrades", "staff_training", "queue_reduction", "staffing_optimization", "ambiance_improvements", "service_excellence"],
    },
    {
        "step": 8, "name": "Scale / Innovate",
        "description": "All metrics excellent — ready for expansion or innovation.",
        "action_types": ["multi_location", "franchising", "product_line_expansion", "market_expansion"],
    },
]


def get_ladder_step_by_name(name: str | None) -> dict | None:
    """Look up a ladder step dict by its `name` field.

    Used to keep `report["ladder_step"]` consistent with `report["target_metric"]`
    wherever a caller only has the target_metric name in hand (e.g. after
    confirming a priority shift) — confirmed live that writing target_metric
    and ladder_step independently lets them drift out of sync, which
    rag_action_agent trusts blindly since it reads ladder_step, not
    target_metric.
    """
    if not name:
        return None
    return next((s for s in _EIGHT_STEP_LADDER if s["name"] == name), None)


def _determine_ladder_step(metrics: dict) -> dict:
    """Deterministic 8-step ladder: metrics → action category.

    scripts/simulate-rag-action-generation.ts defined gpm/churn/ltgp_cac range
    bands for all 8 steps but only ever branched on the first 4 (everything
    past "Fix Acquisition Efficiency" silently defaulted to "Optimize
    Revenue") — that gap is ported faithfully into this function's history,
    so this cascade completes it rather than replicating the gap:

    1-3 (crisis fixes, checked first, unchanged from the original):
      gpm < 50 → Fix Profitability; churn > 20 → Fix Retention Crisis;
      ltgp_cac < 3.0 → Fix Acquisition Efficiency.
    4-5 (original ranges for these two were identical — gpm [50,80],
      churn [10,20], ltgp_cac >= 3.0 — so they're disambiguated here by
      churn, the metric STEP_METRIC_INFO declares "Refine Retention" tracks;
      15 is the midpoint of that original churn band):
      churn > 15 → Refine Retention; else → Optimize Revenue.
    6 Maximize Margins: gpm [80,90) or ltgp_cac [5,10) — good but not elite.
    7 Enhance Experience: only reachable once gpm/ltgp_cac clear the elite
      bar (gpm >= 90 and ltgp_cac >= 10) — STEP_METRIC_INFO ties this step to
      avg_wait_time_peak specifically, an optional Q14 field, so it only
      fires when that data exists and flags a real wait-time problem.
    8 Scale / Innovate: the remaining top tier — gpm >= 90, ltgp_cac >= 10,
      no wait-time complaint.
    """
    gpm = metrics.get("gpm") or 0
    churn = metrics.get("churn") or 0
    ltgp_cac = metrics.get("ltgp_cac")
    avg_wait = metrics.get("avg_wait_time_peak")

    if gpm < 50:
        return _EIGHT_STEP_LADDER[0]   # Fix Profitability
    if churn > 20:
        return _EIGHT_STEP_LADDER[1]   # Fix Retention Crisis
    if ltgp_cac is not None and ltgp_cac < 3.0:
        return _EIGHT_STEP_LADDER[2]   # Fix Acquisition Efficiency
    if churn > 15:
        return _EIGHT_STEP_LADDER[4]   # Refine Retention
    if gpm < 80 or ltgp_cac is None or ltgp_cac < 5.0:
        return _EIGHT_STEP_LADDER[3]   # Optimize Revenue
    if gpm < 90 or ltgp_cac < 10.0:
        return _EIGHT_STEP_LADDER[5]   # Maximize Margins
    if avg_wait is not None and avg_wait > 15:
        return _EIGHT_STEP_LADDER[6]   # Enhance Experience
    return _EIGHT_STEP_LADDER[7]       # Scale / Innovate


# ---------------------------------------------------------------------------
# Shared metric info — used by data_update, checkin_agent, rag_action_agent
# ---------------------------------------------------------------------------

# (metric_key, display_label, suffix) per ladder step name
STEP_METRIC_INFO: dict[str, tuple[str, str, str]] = {
    "Fix Profitability":          ("gpm",            "gross profit margin", "%"),
    "Fix Retention Crisis":       ("churn",           "churn rate",          "%"),
    "Fix Acquisition Efficiency": ("ltgp_cac",        "LTGP:CAC ratio",      "x"),
    "Optimize Revenue":           ("monthly_revenue", "monthly revenue",      "$"),
    "Refine Retention":           ("churn",           "churn rate",          "%"),
    "Maximize Margins":           ("gpm",             "gross profit margin", "%"),
    "Enhance Experience":         ("avg_wait_time_peak", "peak wait time",    "min"),
    "Scale / Innovate":           ("monthly_revenue", "monthly revenue",      "$"),
}


# Metrics where a LOWER value is the improvement (everything else is higher-is-better).
_LOWER_IS_BETTER = frozenset({"churn", "avg_wait_time_peak"})


def metric_improved(old_metrics: dict, new_metrics: dict, target_name: str) -> bool:
    """Return True if the target metric moved in the right direction."""
    entry = STEP_METRIC_INFO.get(target_name)
    if not entry:
        return False
    key, _, _ = entry
    old_val = old_metrics.get(key)
    new_val = new_metrics.get(key)
    if old_val is None or new_val is None or old_val == new_val:
        return False
    return new_val < old_val if key in _LOWER_IS_BETTER else new_val > old_val


def success_message(profile: dict, target_name: str, old_metrics: dict, new_metrics: dict) -> str:
    """Congratulatory message shown when user achieves target metric improvement."""
    entry = STEP_METRIC_INFO.get(target_name, ("monthly_revenue", "monthly revenue", "$"))
    key, label, suffix = entry
    old_val = old_metrics.get(key, 0) or 0
    new_val = new_metrics.get(key, 0) or 0
    action = profile.get("current_action_name", "your action")
    name = profile.get("user_first_name", "")

    if suffix == "$":
        old_str, new_str = f"${old_val:,.0f}", f"${new_val:,.0f}"
    elif suffix == "%":
        old_str, new_str = f"{old_val:.1f}%", f"{new_val:.1f}%"
    elif suffix == "min":
        old_str, new_str = f"{old_val:.1f} min", f"{new_val:.1f} min"
    else:
        old_str, new_str = f"{old_val:.1f}x", f"{new_val:.1f}x"

    greeting = f"{name}, that" if name else "That"
    return (
        f"{greeting}'s a real win. Your {label} moved from {old_str} to {new_str} — "
        f"that's exactly the kind of progress {action} was designed to create.\n\n"
        "You've taken your business one step closer to your goal. "
        "To keep this momentum going with deeper analysis and more tools, "
        "check out RevSharrk Pro.\n\n"
        "Want to keep pushing on this metric, or tackle the next one?"
    )


def _format_metrics_text(metrics: dict) -> str:
    lines = []
    if metrics.get("monthly_revenue"):
        lines.append(f"Monthly revenue: ${metrics['monthly_revenue']:,.0f}")
    if metrics.get("gpm") is not None:
        lines.append(f"Gross profit margin: {metrics['gpm']}%")
    if metrics.get("churn") is not None:
        lines.append(f"Churn rate: {metrics['churn']}%")
    if metrics.get("ltgp") is not None:
        lines.append(f"Lifetime gross profit per customer (LTGP): ${metrics['ltgp']:,.2f}")
    if metrics.get("cac") is not None:
        lines.append(f"Customer acquisition cost (CAC): ${metrics['cac']:,.2f}")
    if metrics.get("ltgp_cac") is not None:
        lines.append(f"LTGP:CAC ratio: {metrics['ltgp_cac']:.1f}x")
    return "\n".join(lines) if lines else "Insufficient data to compute full metrics."


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

_SYSTEM_TEMPLATE = (
    "You are RevSharrk, a direct, sharp business consultant talking to a client — not a form letter. "
    "The business profile is complete. Deliver a short spoken-style summary, the way a consultant would "
    "brief a client face to face: weave the 2-3 most relevant numbers into normal sentences, don't just "
    "recite a list of every metric back at them.\n\n"
    "Then explain, in your own words, why {target_metric} is where you're focusing first — ground it in "
    "the specific number that makes it the priority. Reason: {target_reason}. Do not use the stock phrase "
    "'biggest opportunity' — say why in plain language instead.\n\n"
    "Close by naturally inviting questions before you share your recommendation — vary the wording each "
    "time, don't repeat a fixed script.\n\n"
    "Plain text, no markdown, no asterisks. 4-6 sentences total, conversational, no jargon dump.\n\n"
    "EXAMPLE — same metrics, bad vs. good:\n"
    "BAD (data dump, banned phrase, not conversational):\n"
    "\"Your monthly revenue is $48,000, gross profit margin is 35%, and churn rate is 28%. "
    "I will focus on improving Fix Profitability because it is the biggest opportunity. "
    "Before I give you my recommendation, do you have any questions about this analysis?\"\n"
    "GOOD (numbers woven into sentences, reason stated in plain language, varied close):\n"
    "\"You're pulling in $48k a month, which is solid — but at a 35% margin you're keeping "
    "a lot less of that than you should be. That's actually your biggest constraint right now: "
    "with churn at 28%, fixing what you keep per customer matters more than chasing new ones "
    "you can't yet afford to lose. So that's where I want to start. Anything you want to ask "
    "before I walk you through what I'd do first?\"\n\n"
    "Metrics:\n{metrics_text}"
)


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def reporter_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = state.get("business_profile", {})

    if not messages:
        logger.warning("reporter_node called with empty messages")
        return state

    metrics = _compute_metrics(profile)
    ladder_step = _determine_ladder_step(metrics)
    target_metric = ladder_step["name"]
    metrics_text = _format_metrics_text(metrics)

    sys_msg = SystemMessage(content=_SYSTEM_TEMPLATE.format(
        target_metric=target_metric,
        target_reason=ladder_step["description"],
        metrics_text=metrics_text,
    ))

    try:
        result = await invoke_with_fallback([sys_msg] + list(messages))
        output: str = result.content
    except Exception as exc:
        logger.error("reporter_node error: %s", exc)
        output = (
            f"Here's where things stand.\n{metrics_text}\n\n"
            f"I'm going to focus on {target_metric.lower()} first — {ladder_step['description'].lower()} "
            "Any questions before I walk you through my recommendation?"
        )

    # Initialize check-in schedule on first report generation (stage 8 gate)
    import datetime
    if not profile.get("checkin_schedule"):
        today = datetime.date.today().isoformat()
        profile["checkin_schedule"] = {
            "first_session_date": today,
            "last_daily_date":    today,
            "last_monthly_date":  today,
            "last_quarterly_date": today,
            "last_annual_date":   today,
        }
        profile["follow_up"] = {
            "state": "ACTIVE",  # ACTIVE | DORMANT | GOODBYE | OPTED_OUT
        }

    state["report"] = {"metrics": metrics, "target_metric": target_metric, "ladder_step": ladder_step}
    state["target_metric"] = target_metric
    state["conversation_stage"] = 9
    state["business_profile"] = profile
    state["active_agent"] = "business_reporter"
    state["model_used"] = POWER
    state["messages"] = list(messages) + [AIMessage(content=output)]

    return state