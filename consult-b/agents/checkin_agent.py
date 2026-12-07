"""Periodic check-in agent — monthly, quarterly, annual structured conversations.

Step numbering: each question occupies an ODD step (confirmation/receive phase).
The supervisor sets checkin_step=0 to kick off. Step 0 is the special intro+ask turn.
Numeric questions wait for confirmation before advancing; text questions advance immediately.
"""

from __future__ import annotations

import datetime
import logging

from langchain_core.messages import AIMessage, HumanMessage

from agents.business_reporter import (
    _compute_metrics,
    _determine_ladder_step,
    get_ladder_step_by_name,
    metric_improved,
    success_message,
)
from core.llm_utils import classify_confirmation, extract_number
from core.state import AgentState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Question definitions
# ---------------------------------------------------------------------------

# field: key in checkin_data
# q: question template — {month}, {quarter}, {year}, {action}, {goal} available
# extract: 'money' | 'int' | 'text'

_MONTHLY_QS = [
    {"field": "revenue",             "q": "What was your total revenue for {month}?",               "extract": "money"},
    {"field": "new_customers",       "q": "How many new customers did you get in {month}?",         "extract": "int"},
    {"field": "returning_customers", "q": "And how many returning customers?",                       "extract": "int"},
    {"field": "action_progress",     "q": "How did you do with {action} — completed, in progress, or stalled?", "extract": "text"},
]

_QUARTERLY_QS = _MONTHLY_QS + [
    {"field": "total_costs",     "q": "What were your total operating costs this quarter (labor, rent, supplies)?", "extract": "money"},
    {"field": "marketing_spend", "q": "And your marketing spend for the quarter?",                              "extract": "money"},
]

_ANNUAL_QS = _QUARTERLY_QS + [
    {"field": "goals_review",
     "q": "Last year's focus was {goal}. Did you hit it — and what's your number one priority this year?",
     "extract": "text"},
]

_QUESTIONS = {"monthly": _MONTHLY_QS, "quarterly": _QUARTERLY_QS, "annual": _ANNUAL_QS}

# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------

async def _extract(text: str, kind: str, stage: int | None = None):
    """Extract a value from natural language. Uses LLM for money/int to handle words and approximations."""
    if kind == "text":
        return text.strip()
    val = await extract_number(text, kind, stage=stage)
    if val is None:
        return None
    return int(round(val)) if kind == "int" else val


def _fmt(val, kind: str) -> str:
    if val is None:
        return "?"
    if kind == "money":
        return f"${float(val):,.0f}"
    return str(val)


def _last_human(state: AgentState) -> str:
    for msg in reversed(list(state.get("messages", []))):
        if isinstance(msg, HumanMessage):
            return getattr(msg, "content", "")
    return ""


# ---------------------------------------------------------------------------
# Period label helpers
# ---------------------------------------------------------------------------

def _period_labels() -> dict:
    today = datetime.date.today()
    lm_end = today.replace(day=1) - datetime.timedelta(days=1)
    month = lm_end.strftime("%B %Y")

    # Last full quarter
    q = (today.month - 1) // 3  # current quarter 0-indexed
    if q == 0:
        q_num, qyear = 4, today.year - 1
    else:
        q_num, qyear = q, today.year
    quarter = f"Q{q_num} {qyear}"

    return {"month": month, "quarter": quarter, "year": str(today.year - 1)}


# ---------------------------------------------------------------------------
# Post-check-in analysis
# ---------------------------------------------------------------------------

def _analyze(profile: dict, entry: dict) -> dict:
    historical = profile.get("historical_months", [])
    prior = profile.get("checkin_history", [])
    all_months = sorted(historical + prior, key=lambda x: x.get("month", ""))

    prev_rev = all_months[-1].get("revenue") if all_months else None
    new_rev  = entry.get("revenue")
    mom_delta = None
    if prev_rev and new_rev and prev_rev > 0:
        mom_delta = round((new_rev - prev_rev) / prev_rev * 100, 1)

    ret_c = entry.get("returning_customers") or 0
    last_total = None
    if all_months:
        lm = all_months[-1]
        lm_total = (lm.get("new_customers") or 0) + (lm.get("returning_customers") or 0)
        if lm_total > 0:
            last_total = lm_total
    churn = max(0, round((1 - ret_c / last_total) * 100, 1)) if last_total else None

    total_months = len(all_months) + 1  # including this check-in
    if total_months >= 6:
        ml_status = "full"
    elif total_months >= 3:
        ml_status = "basic"
    else:
        ml_status = "insufficient"

    return {
        "mom_delta": mom_delta,
        "churn": churn,
        "total_months": total_months,
        "ml_status": ml_status,
    }


def _summary_message(profile: dict, entry: dict, analysis: dict) -> str:
    name = profile.get("user_first_name", "")
    lines = [f"Check-in complete{', ' + name if name else ''}. Here's the snapshot:"]

    rev = entry.get("revenue")
    if rev:
        lines.append(f"Revenue: ${rev:,.0f}")

    if analysis["mom_delta"] is not None:
        sign = "+" if analysis["mom_delta"] >= 0 else ""
        lines.append(f"Month-over-month: {sign}{analysis['mom_delta']}%")

    if analysis["churn"] is not None:
        flag = " — keep an eye on that" if analysis["churn"] > 20 else ""
        lines.append(f"Estimated churn: {analysis['churn']}%{flag}")

    t = analysis["total_months"]
    if analysis["ml_status"] == "full":
        lines.append(f"With {t} months of data I can now track your revenue trend and churn risk.")
    elif analysis["ml_status"] == "basic":
        lines.append(f"You have {t} months of data. {6 - t} more and I can surface stronger forecasts.")
    else:
        lines.append(f"I need {3 - t} more check-in(s) before predictions kick in.")

    lines.append("Anything else on your mind, or want to look at your next action?")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Item-level tracking nudge (one-time, vertical-aware)
# ---------------------------------------------------------------------------

_ITEM_NUDGE_MAP = [
    (("medspa", "medical spa", "aesthetics", "botox", "filler", "laser", "injector", "aesthetic",
      "iv drip", "iv therapy", "hormone", "trt", "semaglutide", "weight loss", "body contouring",
      "med spa", "skin care", "skincare", "coolsculpting", "medspa"),
     "treatment or service", "your booking system (Aesthetic Record, Boulevard, or Vagaro)"),
    (("escape room", "axe throwing", "bowling", "trampoline", "vr arcade", "laser tag", "mini golf",
      "lbe", "fec", "entertainment", "go kart", "go-kart", "golf sim", "golf simulator",
      "barcade", "rage room", "batting cage", "climbing gym", "paintball", "airsoft"),
     "experience type", "your booking system (ROLLER, Lightspeed, or FareHarbor)"),
    (("martial arts", "karate", "bjj", "jiu-jitsu", "crossfit", "dance", "gymnastics", "pilates",
      "barre", "boxing", "kickboxing", "mma", "dojo", "yoga", "spin", "cycling", "cheer", "tumbling"),
     "class type", "your studio software (Zen Planner, Jackrabbit, or RainMaker)"),
    (("grooming", "boarding", "daycare", "kennel", "dog", "cat", "pet",
      "mobile grooming", "dog training", "puppy", "doggy"),
     "service type", "your pet care software (Gingr, PetExec, or DaySmart Pet)"),
]


def _item_level_nudge(profile: dict) -> str:
    if profile.get("_item_nudge_sent"):
        return ""
    bt = (profile.get("business_type") or "").lower()
    for keywords, unit_label, system in _ITEM_NUDGE_MAP:
        if any(k in bt for k in keywords):
            return (
                f"\n\nTip: To track revenue per {unit_label}, pull the number from your {system}. "
                f"Then ask me to set up a '{unit_label} revenue' custom metric so we can watch the trend over time."
            )
    return ""


# ---------------------------------------------------------------------------
# Vertical detection
# ---------------------------------------------------------------------------

_VERTICAL_KEYWORDS = {
    "med_spa": (
        "medspa", "med spa", "medical spa", "aesthetics", "botox", "filler", "laser", "injector",
        "aesthetic", "iv drip", "iv therapy", "hormone", "trt", "semaglutide", "weight loss",
        "body contouring", "coolsculpting", "skincare", "skin care",
    ),
    "lbe": (
        "escape room", "axe throwing", "bowling", "trampoline", "vr arcade", "laser tag",
        "mini golf", "lbe", "fec", "entertainment", "go kart", "go-kart", "golf sim",
        "golf simulator", "barcade", "rage room", "batting cage", "climbing gym",
        "paintball", "airsoft",
    ),
    "boutique_fitness": (
        "martial arts", "karate", "bjj", "jiu-jitsu", "crossfit", "dance", "gymnastics",
        "pilates", "barre", "boxing", "kickboxing", "mma", "dojo", "yoga", "spin",
        "cycling", "cheer", "tumbling",
    ),
    "pet_care": (
        "grooming", "boarding", "daycare", "kennel", "dog", "cat", "pet",
        "mobile grooming", "dog training", "puppy", "doggy",
    ),
}


def detect_vertical(business_type: str) -> str | None:
    """Return the vertical key if business_type matches, else None."""
    bt = (business_type or "").lower()
    for vertical, keywords in _VERTICAL_KEYWORDS.items():
        if any(k in bt for k in keywords):
            return vertical
    return None


def _vertical_monthly_questions(vertical: str) -> list[dict]:
    """Return extra monthly check-in questions for the given vertical."""
    if vertical == "med_spa":
        return [
            {
                "field": "rebooking_rate",
                "q": "What was your rebooking rate this month? (% of clients who rebooked before leaving)",
                "extract": "int",
            },
        ]
    if vertical == "lbe":
        return [
            {
                "field": "total_bookings",
                "q": "How many total bookings did you have this month?",
                "extract": "int",
            },
            {
                "field": "corporate_events",
                "q": "How many corporate or private events did you host?",
                "extract": "int",
            },
        ]
    if vertical == "boutique_fitness":
        return [
            {
                "field": "active_members",
                "q": "How many active students/members do you have right now?",
                "extract": "int",
            },
            {
                "field": "new_trials",
                "q": "How many new trials came in this month?",
                "extract": "int",
            },
            {
                "field": "cancellations",
                "q": "How many students cancelled this month?",
                "extract": "int",
            },
        ]
    if vertical == "pet_care":
        return [
            {
                "field": "unique_pets",
                "q": "How many unique pets did you serve this month?",
                "extract": "int",
            },
            {
                "field": "new_pet_clients",
                "q": "How many new pet clients did you get?",
                "extract": "int",
            },
        ]
    return []


# ---------------------------------------------------------------------------
# Store helper
# ---------------------------------------------------------------------------

def _consecutive_revenue_declines(history: list, n: int = 2) -> int:
    """Return how many consecutive months of declining revenue at the end of history."""
    revs = [e.get("revenue") for e in sorted(history, key=lambda x: x.get("month", "")) if e.get("revenue")]
    if len(revs) < 2:
        return 0
    streak = 0
    for i in range(len(revs) - 1, 0, -1):
        if revs[i] < revs[i - 1]:
            streak += 1
        else:
            break
    return streak


def _store_and_summarize(state: AgentState, data: dict, profile: dict, cadence: str, messages: list) -> AgentState:
    today_str = datetime.date.today().isoformat()
    lm_end = datetime.date.today().replace(day=1) - datetime.timedelta(days=1)
    month_key = lm_end.strftime("%Y-%m")

    entry = {"month": month_key}
    _standard_keys = (
        "revenue", "new_customers", "returning_customers", "action_progress",
        "total_costs", "marketing_spend", "goals_review",
    )
    _vertical_keys = (
        "rebooking_rate",       # med_spa
        "total_bookings", "corporate_events",  # lbe
        "active_members", "new_trials", "cancellations",  # boutique_fitness
        "unique_pets", "new_pet_clients",  # pet_care
    )
    for key in _standard_keys + _vertical_keys:
        if key in data:
            entry[key] = data[key]

    checkin_history = list(profile.get("checkin_history", []))
    checkin_history.append(entry)

    schedule = dict(profile.get("checkin_schedule", {}))
    schedule[f"last_{cadence}_date"] = today_str
    if cadence in ("quarterly", "annual"):
        schedule["last_monthly_date"] = today_str
    if cadence == "annual":
        schedule["last_quarterly_date"] = today_str

    analysis = _analyze(profile, entry)
    if analysis["churn"] is not None:
        profile["churn_rate"] = analysis["churn"]

    profile["checkin_history"] = checkin_history
    profile["checkin_schedule"] = schedule

    # Persist playbook tracked metric readings (pm_* fields)
    _playbook = dict(profile.get("playbook") or {})
    if _playbook:
        _pm_readings = list(_playbook.get("metric_readings") or [])
        for _k, _v in data.items():
            if _k.startswith("pm_") and _v is not None:
                _pm_readings.append({"metric": _k[3:], "value": _v, "date": today_str})
        _playbook["metric_readings"] = _pm_readings
        profile["playbook"] = _playbook

    # Persist item revenue + units readings into each group
    _item_groups = list(profile.get("tracked_item_groups") or [])
    for _i, _g in enumerate(_item_groups):
        _gid = _g.get("id", "")
        _rev = data.get(f"item_rev_{_gid}")
        _units = data.get(f"item_units_{_gid}") if _g.get("track_units") else None
        if _rev is not None:
            _reading: dict = {"date": today_str, "revenue": float(_rev)}
            if _units is not None:
                _reading["units"] = int(_units)
            _readings = list(_g.get("readings") or [])
            _readings.append(_reading)
            _item_groups[_i] = {**_g, "readings": _readings}
    if _item_groups:
        profile["tracked_item_groups"] = _item_groups

    # Recompute custom metrics using collected denominator values
    _custom_metrics = list(state.get("custom_metrics") or [])
    if _custom_metrics:
        for _i, _cm in enumerate(_custom_metrics):
            _den_key = _cm.get("denominator_key", "")
            _cm_field = f"cm_{_den_key}"
            _den_val = data.get(_cm_field)
            _num_key = _cm.get("numerator_key", "monthly_revenue")
            _num_val = (entry.get("revenue") if _num_key == "monthly_revenue" else None) or profile.get(_num_key)
            if _num_val and _den_val and float(_den_val) > 0:
                _new_val = round(float(_num_val) / float(_den_val), 2)
                _readings = list(_cm.get("readings") or [])
                _readings.append({"value": _new_val, "date": today_str})
                _custom_metrics[_i] = {**_cm, "readings": _readings}
        state["custom_metrics"] = _custom_metrics

    # ── Priority re-evaluation ───────────────────────────────────────────────
    # Update profile with latest check-in data before re-computing metrics
    old_metrics_snap = _compute_metrics(profile)

    if entry.get("revenue"):
        profile["monthly_revenue"] = entry["revenue"]

    new_metrics    = _compute_metrics(profile)
    new_ladder     = _determine_ladder_step(new_metrics)
    old_target     = profile.get("target_metric") or state.get("target_metric") or ""
    new_target     = new_ladder["name"]
    priority_alert = ""

    # Rule-based alert: 2+ consecutive months of revenue decline
    decline_streak = _consecutive_revenue_declines(
        list(profile.get("historical_months", [])) + checkin_history
    )

    if new_target != old_target and old_target:
        # Priority has shifted — ask the user
        current_action = profile.get("current_action_name", "your current action")
        profile["pending_priority_shift"] = {
            "from_target": old_target,
            "to_target": new_target,
            "reason": f"metrics now point to {new_target}",
        }
        priority_alert = (
            f"\n\nHeads up — based on these numbers, your most pressing issue has shifted "
            f"from {old_target} to {new_target}.\n"
            f"Want to move '{current_action}' to your backlog and focus on {new_target} instead?"
        )
    elif decline_streak >= 2:
        current_action = profile.get("current_action_name", "your current action")
        profile["pending_priority_shift"] = {
            "from_target": old_target,
            "to_target": "Fix Revenue",
            "reason": f"revenue has declined {decline_streak} months in a row",
        }
        priority_alert = (
            f"\n\nHeads up — revenue has dropped {decline_streak} months in a row. "
            f"That's worth prioritizing.\n"
            f"Want to move '{current_action}' to your backlog and focus on stabilizing revenue first?"
        )

    summary = _summary_message(profile, entry, analysis) + priority_alert

    # One-time item-level tracking nudge
    nudge = _item_level_nudge(profile)
    if nudge:
        summary = summary + nudge
        profile["_item_nudge_sent"] = True

    # Append custom metric update lines to summary
    _cm_updates = []
    for _cm in (state.get("custom_metrics") or []):
        _r = _cm.get("readings") or []
        if len(_r) >= 2:
            _latest = _r[-1]["value"]
            _prev   = _r[-2]["value"]
            _delta  = _latest - _prev
            _sign   = "↑" if _delta > 0 else "↓"
            _unit   = _cm.get("unit", "")
            _fmt_v  = f"${_latest:,.2f}" if _unit == "$" else f"{_latest:,.2f}"
            _fmt_d  = f"${abs(_delta):,.2f}" if _unit == "$" else f"{abs(_delta):,.2f}"
            _cm_updates.append(f"{_cm['label']} updated: {_fmt_v} ({_sign}{_fmt_d} vs last month)")
        elif len(_r) == 1:
            _latest = _r[-1]["value"]
            _unit   = _cm.get("unit", "")
            _fmt_v  = f"${_latest:,.2f}" if _unit == "$" else f"{_latest:,.2f}"
            _cm_updates.append(f"{_cm['label']}: {_fmt_v} (first reading)")

    if _cm_updates:
        summary = summary + "\n\n" + "\n".join(_cm_updates)

    # Post-metric success: action completed + target metric improved
    action_completed = data.get("action_progress", "").lower() in ("completed", "done", "finished", "complete")
    if action_completed and metric_improved(old_metrics_snap, new_metrics, old_target):
        summary = summary + "\n\n" + success_message(profile, old_target, old_metrics_snap, new_metrics)
        state["paywall_triggered"] = True
        logger.info("success_gate (checkin): %s improved → paywall_triggered", old_target)
    else:
        state["paywall_triggered"] = False

    state["business_profile"] = profile
    # Keep the sidebar/persisted report in sync with the numbers just submitted.
    # target_metric stays at old_target — a priority shift is offered above via
    # pending_priority_shift, not auto-applied — but the metric VALUES themselves
    # must always reflect the latest check-in, not whatever reporter_node last computed.
    # ladder_step must match old_target too, not the freshly-recomputed new_ladder —
    # otherwise rag_action_agent (which trusts report["ladder_step"]) would generate
    # a plan for the new, unconfirmed focus area before the user ever answers the
    # priority-shift prompt above, silently bypassing the confirmation gate.
    current_ladder = get_ladder_step_by_name(old_target) or new_ladder
    state["report"] = {"metrics": new_metrics, "target_metric": old_target, "ladder_step": current_ladder}
    state["pending_checkin"] = None
    state["checkin_step"] = 0
    state["checkin_data"] = {}
    state["active_agent"] = "checkin_agent"
    state["messages"] = messages + [AIMessage(content=summary)]
    return state


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def checkin_node(state: AgentState) -> AgentState:
    cadence: str = state.get("pending_checkin") or "monthly"
    step: int   = state.get("checkin_step") or 0
    data: dict  = dict(state.get("checkin_data") or {})
    profile: dict = dict(state.get("business_profile") or {})
    messages: list = list(state.get("messages", []))

    questions = list(_QUESTIONS.get(cadence, _MONTHLY_QS))

    # Inject vertical-specific questions after the standard monthly questions
    _vertical = profile.get("vertical") or detect_vertical(profile.get("business_type", ""))
    if _vertical:
        _vert_qs = _vertical_monthly_questions(_vertical)
        # Insert after the last standard question (action_progress is always the 4th)
        # Find the index after "action_progress" to preserve order
        _insert_idx = next(
            (i + 1 for i, q in enumerate(questions) if q["field"] == "action_progress"),
            len(_MONTHLY_QS),
        )
        for _vq in reversed(_vert_qs):
            questions.insert(_insert_idx, _vq)

    # Append playbook tracked metric questions
    playbook = profile.get("playbook") or {}
    _action_name = profile.get("current_action_name") or profile.get("target_metric") or "your playbook"
    for tm in playbook.get("tracked_metrics") or []:
        extract_kind = "money" if tm.get("unit") == "$" else "int"
        q_text = tm.get("question") or f"For your '{_action_name}' playbook — what's your current {tm['label']} right now?"
        questions.append({
            "field": f"pm_{tm['key']}",
            "q": q_text,
            "extract": extract_kind,
        })

    # Append revenue (+ optional units) questions per tracked item group
    for _g in (profile.get("tracked_item_groups") or []):
        _gid = _g.get("id", "")
        _glabel = _g.get("label", _gid)
        questions.append({
            "field": f"item_rev_{_gid}",
            "q": f"For {_glabel} — what was total revenue this month?",
            "extract": "money",
        })
        if _g.get("track_units"):
            questions.append({
                "field": f"item_units_{_gid}",
                "q": f"For {_glabel} — how many units did you sell (or sessions run / tickets sold)?",
                "extract": "int",
            })

    # Append denominator questions for any custom metrics
    custom_metrics_list = list(state.get("custom_metrics") or [])
    _asked_den = set()
    for _cm in custom_metrics_list:
        _den_key = _cm.get("denominator_key", "")
        if not _den_key or _den_key in _asked_den:
            continue
        _asked_den.add(_den_key)
        # Determine extract type: money if key contains cost/spend/price, else int
        _extract_kind = "money" if any(w in _den_key for w in ("cost", "spend", "price", "revenue")) else "int"
        questions.append({
            "field": f"cm_{_den_key}",
            "q": f"For tracking {_cm['label']} — what was your {_cm['denominator_label']} this month?",
            "extract": _extract_kind,
        })

    labels    = _period_labels()
    action    = profile.get("current_action_name") or profile.get("target_metric") or "your last focus"
    goal      = profile.get("annual_goal") or "growing revenue"

    def _q(template: str) -> str:
        return template.format(**labels, action=action, goal=goal)

    # ── Step 0: intro + first question ───────────────────────────────────────
    if step == 0:
        period_label = {"monthly": labels["month"], "quarterly": labels["quarter"], "annual": labels["year"]}[cadence]
        intro = f"Time for your {cadence} check-in — just a few quick questions about {period_label}."
        q0 = _q(questions[0]["q"])
        state["checkin_step"] = 1
        state["checkin_data"] = data
        state["active_agent"] = "checkin_agent"
        state["messages"] = messages + [AIMessage(content=f"{intro}\n\n{q0}")]
        return state

    # ── Determine current question from step (step 1 = q[0], step 3 = q[1], …) ──
    # Odd steps handle one question. Steps: 1, 3, 5, 7, ... → q_idx 0, 1, 2, 3, ...
    q_idx = (step - 1) // 2
    if q_idx >= len(questions):
        # Shouldn't happen; safety net
        return _store_and_summarize(state, data, profile, cadence, messages)

    q_def = questions[q_idx]
    field = q_def["field"]
    kind  = q_def["extract"]
    user_text = _last_human(state)
    pending_key = f"_p_{field}"

    # ── Text questions: store immediately, no numeric confirmation ────────────
    if kind == "text":
        if "?" in user_text:
            # A genuine question mid-check-in used to get stored verbatim as
            # the "answer" and the flow silently advanced — confirmed via code
            # audit. _CHECKIN_ESCAPE_RE (supervisor.py) only catches
            # cancel/human-agent phrasing, not an ordinary question like
            # "what's my current focus area?". Don't store or advance; just
            # re-present the pending question so data doesn't get corrupted.
            state["messages"] = messages + [AIMessage(content=f"I'll follow up on that separately — for now: {_q(q_def['q'])}")]
            return state
        data[field] = user_text.strip()
        next_q_idx = q_idx + 1
        if next_q_idx < len(questions):
            # Advance to next question — jump to its step (odd step for next q)
            next_step = (next_q_idx * 2) + 1
            next_text = _q(questions[next_q_idx]["q"])
            state["checkin_step"] = next_step
            state["checkin_data"] = data
            state["active_agent"] = "checkin_agent"
            state["messages"] = messages + [AIMessage(content=f"Got it.\n\n{next_text}")]
            return state
        # Last question — store now
        return _store_and_summarize(state, data, profile, cadence, messages)

    # ── Numeric questions: extract → confirm → advance ────────────────────────
    if pending_key not in data:
        # First time at this step: extract and show confirmation
        val = await _extract(user_text, kind, stage=state.get("conversation_stage"))
        if val is None:
            # Can't extract — re-ask. If it looks like the user asked a
            # question rather than attempting a garbled/ambiguous answer,
            # say so instead of "I didn't catch that" (which implies they
            # tried to answer and failed, not that they asked something else).
            reask = (
                f"I'll follow up on that separately — for now: {_q(q_def['q'])}"
                if "?" in user_text else
                f"Sorry, I didn't catch that. {_q(q_def['q'])}"
            )
            state["checkin_step"] = step - 1  # back to just before (will re-generate question)
            state["checkin_data"] = data
            state["active_agent"] = "checkin_agent"
            state["messages"] = messages + [AIMessage(content=reask)]
            # ponytail: set step back to the ASK step so next call re-asks
            state["checkin_step"] = (q_idx * 2)  # even step = ASK
            return state
        data[pending_key] = val
        state["checkin_step"] = step  # stay here for confirmation
        state["checkin_data"] = data
        state["active_agent"] = "checkin_agent"
        state["messages"] = messages + [AIMessage(content=f"Got it — {_fmt(val, kind)}. Is that right?")]
        return state

    # We showed confirmation — check user's response
    confirmation = await classify_confirmation(user_text, stage=state.get("conversation_stage"))
    if confirmation is True:
        # Store confirmed value
        data[field] = data.pop(pending_key)
        next_q_idx = q_idx + 1
        if next_q_idx < len(questions):
            next_step = (next_q_idx * 2) + 1
            next_text = _q(questions[next_q_idx]["q"])
            state["checkin_step"] = next_step
            state["checkin_data"] = data
            state["active_agent"] = "checkin_agent"
            state["messages"] = messages + [AIMessage(content=next_text)]
            return state
        # Last confirmed — store now
        return _store_and_summarize(state, data, profile, cadence, messages)

    if confirmation is None:
        # Ambiguous reply (or classify_confirmation itself failed, e.g. every
        # provider unavailable) — this is NOT the same as the user saying the
        # value is wrong. Re-ask the same confirmation instead of discarding
        # an already-correctly-extracted value and forcing a full re-entry.
        # Confirmed live: a genuinely ambiguous "hmm"/"what do you mean?"
        # reply was previously treated identically to an explicit "no",
        # silently losing a value the user had already given correctly.
        state["checkin_data"] = data
        state["active_agent"] = "checkin_agent"
        state["messages"] = messages + [AIMessage(
            content=f"Sorry, just to confirm — {_fmt(data[pending_key], kind)}. Is that right? (yes/no)"
        )]
        return state

    # confirmation is False — user explicitly said it's wrong; re-extract new value
    new_val = await _extract(user_text, kind, stage=state.get("conversation_stage"))
    if new_val is not None:
        data[pending_key] = new_val
        confirm_text = f"Got it — {_fmt(new_val, kind)}. Is that right?"
    else:
        data.pop(pending_key, None)
        confirm_text = f"No worries. {_q(q_def['q'])}"
        state["checkin_step"] = (q_idx * 2)  # reset to ASK step
    state["checkin_data"] = data
    state["active_agent"] = "checkin_agent"
    state["messages"] = messages + [AIMessage(content=confirm_text)]
    return state
