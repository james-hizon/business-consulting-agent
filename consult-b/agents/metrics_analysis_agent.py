"""Metrics Analysis Agent — answers questions about trends, KPIs, and unit economics.

Uses a bounded computed summary (~500 tokens) rather than raw data dumps.
Covers: current snapshot, 6-month trends, playbook metrics, custom metrics, unit economics.
"""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, SystemMessage

from core.llm_utils import invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Summary builder — deterministic, bounded output
# ---------------------------------------------------------------------------

def _build_metrics_summary(profile: dict, custom_metrics: list, report: dict) -> str:
    lines = []

    # ── Current snapshot — OKR metrics from report, raw fields from profile ──────
    snap = {}
    # Computed OKR metrics live in report (what Business Snapshot shows)
    for key, label, fmt in [
        ("gpm",       "Gross Profit Margin", lambda v: f"{float(v):.1f}%"),
        ("churn",     "Churn Rate",          lambda v: f"{float(v):.1f}%"),
        ("ltgp_cac",  "LTGP:CAC Ratio",      lambda v: f"{float(v):.2f}:1"),
    ]:
        val = report.get(key)
        if val is not None:
            try:
                snap[label] = fmt(val)
            except Exception:
                pass
    # Raw profile fields
    for key, label, fmt in [
        ("monthly_revenue",            "Revenue",             lambda v: f"${float(v):,.0f}/mo"),
        ("average_order_value",        "Avg order value",     lambda v: f"${float(v):,.2f}"),
        ("new_customers_per_day",      "New customers/day",   lambda v: f"{float(v):.1f}"),
        ("repeat_customer_percentage", "Retention",           lambda v: f"{float(v):.1f}%"),
    ]:
        val = profile.get(key)
        if val is not None:
            try:
                snap[label] = fmt(val)
            except Exception:
                pass
    if snap:
        lines.append("CURRENT SNAPSHOT (what user sees in Business Snapshot)")
        lines.extend(f"  {k}: {v}" for k, v in snap.items())

    # ── 6-month trend from checkin_history ───────────────────────────────────
    history = sorted(
        (profile.get("checkin_history") or []),
        key=lambda x: x.get("month", "")
    )[-6:]  # last 6 months max

    if len(history) >= 2:
        lines.append("\nTRENDS (last 6 months)")
        for field, label, is_money in [
            ("revenue",             "Revenue",             True),
            ("new_customers",       "New customers",       False),
            ("returning_customers", "Returning customers", False),
        ]:
            vals = [(e["month"], e[field]) for e in history if e.get(field) is not None]
            if len(vals) < 2:
                continue
            first_m, first_v = vals[0]
            last_m,  last_v  = vals[-1]
            pct = round((last_v - first_v) / first_v * 100, 1) if first_v else 0
            arrow = "↑" if pct > 0 else ("↓" if pct < 0 else "→")
            fmt_v = f"${last_v:,.0f}" if is_money else str(int(last_v))
            lines.append(f"  {label}: {arrow}{abs(pct)}% over {len(vals)} months | Latest: {fmt_v}")
            # Month-by-month for revenue only (most important)
            if field == "revenue" and len(vals) >= 3:
                monthly = ", ".join(f"{m}: ${v:,.0f}" for m, v in vals[-4:])
                lines.append(f"    [{monthly}]")

    # ── Unit economics (computed from profile) ────────────────────────────────
    rev = profile.get("monthly_revenue")
    try:
        rev_f = float(rev) if rev else None
    except Exception:
        rev_f = None

    ue_lines: list[str] = []

    def _try(label: str, unit: str, fn) -> None:
        try:
            val = fn()
            if val is not None and val > 0:
                fmt = f"${val:,.2f}" if unit == "$" else f"{val:.1f}%"
                ue_lines.append(f"  {label}: {fmt}")
        except Exception:
            pass

    # Vertical-aware label for revenue per order
    _bt = profile.get("business_type", "").lower()
    if any(kw in _bt for kw in ("med spa", "medspa", "spa", "aesthetic", "botox", "laser", "facial")):
        _rev_per_order_label = "Revenue per treatment"
    elif any(kw in _bt for kw in ("escape room", "axe", "bowling", "trampoline", "vr", "virtual reality", "lbe", "entertainment")):
        _rev_per_order_label = "Revenue per experience"
    elif any(kw in _bt for kw in ("martial arts", "bjj", "crossfit", "dance", "gymnastics", "pilates", "yoga", "fitness", "gym", "studio")):
        _rev_per_order_label = "Revenue per class"
    elif any(kw in _bt for kw in ("grooming", "boarding", "daycare", "pet", "kennel", "veterinary", "vet")):
        _rev_per_order_label = "Revenue per service"
    else:
        _rev_per_order_label = "Revenue per order"

    _try(_rev_per_order_label, "$", lambda: rev_f / (
        float(profile["orders_per_day"]) * float(profile["days_open_per_week"]) * 4.33
    ) if profile.get("orders_per_day") and profile.get("days_open_per_week") and rev_f else None)

    _try("Revenue per booking", "$", lambda: rev_f / float(profile["events_per_month"])
         if profile.get("events_per_month") and rev_f else None)

    _try("Revenue per session", "$", lambda: rev_f / (float(profile["sessions_per_week"]) * 4.33)
         if profile.get("sessions_per_week") and rev_f else None)

    _try("Revenue per customer", "$", lambda: rev_f / (
        (float(profile["new_customers_per_day"]) + float(profile["returning_customers_per_day"]))
        * float(profile["days_open_per_week"]) * 4.33
    ) if all(profile.get(k) for k in ("new_customers_per_day", "returning_customers_per_day", "days_open_per_week")) and rev_f else None)

    _try("Operating cost ratio", "%", lambda: (
        (float(profile.get("monthly_ingredient_cost") or 0)
         + float(profile.get("direct_labor_cost") or 0)
         + float(profile.get("monthly_overhead_costs") or 0)) / rev_f * 100
    ) if rev_f else None)

    _try("Cost per new customer", "$", lambda: float(profile["marketing_spend"]) / (
        float(profile["new_customers_per_day"]) * float(profile["days_open_per_week"]) * 4.33
    ) if all(profile.get(k) for k in ("marketing_spend", "new_customers_per_day", "days_open_per_week")) else None)

    if ue_lines:
        lines.append("\nUNIT ECONOMICS")
        lines.extend(ue_lines)

    # ── Playbook metrics (last 3 readings) ────────────────────────────────────
    playbook = profile.get("playbook") or {}
    pm_readings = (playbook.get("metric_readings") or [])[-6:]
    if pm_readings:
        lines.append(f"\nPLAYBOOK METRICS (action: {playbook.get('action_name', '?')})")
        # Group by metric key
        by_key: dict[str, list] = {}
        for r in pm_readings:
            by_key.setdefault(r["metric"], []).append(r)
        for key, readings in by_key.items():
            readings = readings[-3:]  # last 3 per metric
            vals_str = " → ".join(str(r["value"]) for r in readings)
            lines.append(f"  {key}: {vals_str}")

    # ── Custom metrics (last 3 readings) ─────────────────────────────────────
    if custom_metrics:
        lines.append("\nCUSTOM METRICS")
        for cm in custom_metrics:
            readings = (cm.get("readings") or [])[-3:]
            if not readings:
                continue
            vals_str = " → ".join(
                (f"${r['value']:,.2f}" if cm.get("unit") == "$" else str(r["value"]))
                for r in readings
            )
            latest = readings[-1]["value"]
            arrow = ""
            if len(readings) >= 2:
                delta = readings[-1]["value"] - readings[-2]["value"]
                arrow = " ↑" if delta > 0 else (" ↓" if delta < 0 else "")
            lines.append(
                f"  {cm['label']}: {vals_str}{arrow} "
                f"({cm['numerator_label']} ÷ {cm['denominator_label']})"
            )

    # ── Churn diagnostic signals ──────────────────────────────────────────────
    churn_val = report.get("churn")
    if churn_val is not None:
        try:
            churn_f = float(churn_val)
        except Exception:
            churn_f = None

        if churn_f is not None and churn_f > 10:
            lines.append("\nCHURN DIAGNOSTIC SIGNALS")

            # Visit frequency trend
            vf = profile.get("average_visit_frequency")
            if vf:
                lines.append(f"  Avg visit frequency: {float(vf):.1f}x/month")

            # New vs returning ratio from latest check-in
            if history:
                last = history[-1]
                nc = last.get("new_customers") or 0
                rc = last.get("returning_customers") or 0
                if rc > 0:
                    ratio = round(nc / rc, 1)
                    lines.append(f"  New:Returning ratio (latest month): {ratio}:1")
                elif nc > 0:
                    lines.append("  New:Returning ratio: all new customers — no returning recorded")

            # Visit frequency trend over last 3 months (proxy: returning_customers trend)
            if len(history) >= 3:
                recent = history[-3:]
                rc_vals = [e.get("returning_customers") for e in recent if e.get("returning_customers") is not None]
                if len(rc_vals) >= 2:
                    rc_trend = "declining" if rc_vals[-1] < rc_vals[0] else ("growing" if rc_vals[-1] > rc_vals[0] else "flat")
                    lines.append(f"  Returning customers trend (3mo): {rc_trend} ({rc_vals[0]} → {rc_vals[-1]})")

            # Revenue per returning customer (proxy)
            if rev_f and history:
                last = history[-1]
                rc_last = last.get("returning_customers")
                if rc_last and rc_last > 0:
                    rev_per_ret = round(rev_f / rc_last, 2)
                    lines.append(f"  Est. revenue per returning customer: ${rev_per_ret:,.2f}")

            # Business type for vertical context
            bt = (profile.get("business_type") or "").lower()
            lines.append(f"  Business type: {profile.get('business_type', 'unknown')}")

    # ── Ladder / priority ─────────────────────────────────────────────────────
    if report:
        ladder = report.get("ladder_step") or {}
        lines.append(f"\nCURRENT FOCUS: {ladder.get('name', '?')} — {ladder.get('description', '')}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# UI context formatter
# ---------------------------------------------------------------------------

def _format_ui_context(ui_context: dict) -> str:
    """Format what's currently visible on screen into a compact block."""
    if not ui_context:
        return ""

    lines = ["\nON SCREEN NOW (what the user is currently viewing):"]

    for item in ui_context.get("unit_economics") or []:
        lines.append(f"  {item.get('label','?')}: {item.get('value','?')}")

    for item in ui_context.get("playbook_metrics") or []:
        latest = item.get("latest")
        trend = item.get("trend")
        unit = item.get("unit", "")
        if latest is None:
            continue
        fmt = f"${latest:,.2f}" if unit == "$" else f"{latest:.1f}{'%' if unit == '%' else ''}"
        arrow = f" (↑{abs(trend):.2f})" if trend and trend > 0 else (f" (↓{abs(trend):.2f})" if trend and trend < 0 else "")
        lines.append(f"  Playbook — {item.get('label','?')}: {fmt}{arrow}")

    for item in ui_context.get("custom_metrics") or []:
        latest = item.get("latest")
        trend = item.get("trend")
        unit = item.get("unit", "")
        if latest is None:
            continue
        fmt = f"${latest:,.2f}" if unit == "$" else f"{latest:.2f}"
        arrow = f" ↑" if trend and trend > 0 else (" ↓" if trend and trend < 0 else "")
        lines.append(f"  Custom — {item.get('label','?')}: {fmt}{arrow}")

    return "\n".join(lines) if len(lines) > 1 else ""


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

_METRICS_SYSTEM = """\
You are RevSharrk's metrics analyst. Your job is to help business owners understand their numbers
accurately — which means being honest about what the data shows, what it suggests, and what
it simply cannot tell you.

HONESTY RULES (non-negotiable)
- Never invent numbers. If a metric isn't in the data below, say "I don't have that data."
- Distinguish clearly between what the data SHOWS vs. what it SUGGESTS vs. what you DON'T KNOW.
  Use language like: "The data shows...", "This suggests...", "I can't tell from this alone..."
- Never state a cause with certainty from aggregate data alone. Patterns point to probable causes —
  only the owner's customers know the real reason.
- If the owner needs customer-level data (who churned, what they bought last, why they left),
  say clearly: "This would require customer-level data from your POS or direct customer feedback —
  I only see aggregate monthly totals."
- If a metric has too few data points to be meaningful (< 3 months), say so.
- Do not over-reassure. If numbers look bad, say so directly and explain the implication.

HOW TO DISCUSS METRICS
- Be specific: cite exact numbers, not vague descriptions.
- Name direction, magnitude, timeframe, and business implication for every trend.
- The "ON SCREEN NOW" section shows what the user is currently viewing — use this to understand
  what they're referring to when they say "this number" or "that metric."

CHURN DIAGNOSIS FRAMEWORK
When the user asks about churn or why customers stop coming back:
1. Be upfront: "I can't tell you exactly why — that requires asking your customers directly."
2. Then narrow the field using the CHURN DIAGNOSTIC SIGNALS in the data:
   - Returning customers declining + visit frequency low → habit-breaking or convenience issue
     (Restaurant: menu fatigue, inconsistent experience; Wellness: scheduling friction, plateau;
      Entertainment: one-and-done, no loyalty hook)
   - High and rising New:Returning ratio → no loyalty mechanism, acquisition treadmill
   - Revenue per returning customer declining → price sensitivity or value perception drop
   - All signals flat but churn high → likely external (competition, seasonality, economy)
3. Say explicitly which signals you're seeing and which you're not — don't imply you checked
   something if the data isn't there.
4. Always end by offering to draft a re-engagement message:
   "The only way to know for sure is to ask. Want me to draft a short message you can send
   to customers you haven't seen in a while? One honest question from you beats any metric."

VERTICAL CHURN SIGNALS:
- Med spa: Returning clients not rebooked within 90 days. Rebooking rate below 40% = no protocol. High new:returning = no loyalty. Revenue per returning client declining = price sensitivity or value drop.
- LBE (escape rooms, axe throwing, bowling, trampoline, VR): Low repeat visitor rate is STRUCTURAL for LBE — one-and-done is common. Focus on corporate events and group bookings as the loyalty engine instead.
- Boutique fitness (martial arts, BJJ, CrossFit, dance, gymnastics, pilates): Students attending < 1x/week for 3+ weeks are at high dropout risk. Trial conversion below 40% = onboarding issue. January student count is inflated — do not project forward.
- Pet care (grooming, boarding, daycare): Clients not returning for grooming within 60 days = scheduling friction or quality issue. Boarding utilization dropping before holidays = not pre-selling slots. Grooming flat while boarding grows = station capacity constraint.

Keep churn diagnosis to 3-4 sentences. Be direct, not exhaustive. Honest, not alarming.

SEASONAL CONTEXT (apply before diagnosing trends — do NOT flag as crisis):
- Med spa: January and August dips are normal (post-holiday, summer travel). November/December/February are natural peaks (gift cards, Valentine's). Do not panic about January dip.
- LBE: January/February dips are normal post-holiday. Summer (June/July) is peak. September is back-to-school slowdown. Weekday revenue is structurally lower than weekend — always compare like-for-like.
- Boutique fitness: January surge is inflated by resolutions — do NOT project January as new baseline. Summer (June-August) is structural dip. September brings back-to-school enrollment bump.
- Pet care: November/December/July are seasonal boarding peaks. January/February are natural dips. Summer boarding is driven by vacation travel. Compare month to same month prior year, not to holiday-month peaks.
When revenue drops, first check if it aligns with the vertical's seasonal pattern before diagnosing it as a problem.

{metrics_summary}
"""


async def metrics_analysis_node(state: AgentState) -> AgentState:
    profile = dict(state.get("business_profile") or {})
    custom_metrics = list(state.get("custom_metrics") or [])
    report = dict(state.get("report") or {})
    messages = list(state.get("messages", []))

    summary = _build_metrics_summary(profile, custom_metrics, report)

    ui_context = state.get("ui_context") or {}
    ui_block = _format_ui_context(ui_context)
    if ui_block:
        summary = summary + ui_block

    system_content = _METRICS_SYSTEM.format(metrics_summary=summary)

    _FALLBACK = "I can see your metrics but had trouble generating a response. Try asking again."
    try:
        response = await invoke_with_fallback([SystemMessage(content=system_content)] + messages)
        output = response.content or _FALLBACK
    except Exception as exc:
        logger.error("metrics_analysis_node error: %s", exc)
        output = _FALLBACK

    state["active_agent"] = "metrics_analysis_agent"
    state["model_used"] = "llama-3.3-70b-versatile"
    state["messages"] = messages + [AIMessage(content=output)]
    return state
