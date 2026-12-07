"""RAG Action Agent — Stage 11+ (single action recommendation with self-healing).

Decision engine:
1. Ask 2 follow-up questions (one at a time) before the first recommendation
2. Call get_business_actions tool directly in Python → pass JSON context to LLM
3. LLM formats response in strict Revi template (no ReAct freestyle)
4. Self-healing: rejects tracked, user preferences respected across turns
"""

from __future__ import annotations

import datetime
import json
import logging
import os

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from agents.business_reporter import STEP_METRIC_INFO
from core.llm_utils import classify_support_intent, get_last_model_used, invoke_with_fallback, recent_messages
from core.state import AgentState
from tools import get_business_actions

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Rejection detection
# ---------------------------------------------------------------------------

_REJECTION_PHRASES = [
    "something else", "different option", "another option", "another idea",
    "not interested", "don't want that", "won't work", "can't do that",
    "already tried", "not relevant", "give me another", "other ideas",
    "prefer not", "not for us", "not suitable", "doesn't apply",
    "not possible", "we don't have", "we can't", "that won't", "not right",
    "can't afford", "no budget",
]
_SHORT_NO_WORDS = frozenset(["no", "nope", "nah", "nay"])


def _is_rejection(text: str) -> bool:
    t = text.lower().strip()
    if any(p in t for p in _REJECTION_PHRASES):
        return True
    words = t.split()
    return bool(words and words[0] in _SHORT_NO_WORDS and len(words) <= 8)


# ---------------------------------------------------------------------------
# Constraint capture from Q&A messages
# ---------------------------------------------------------------------------

_CONSTRAINT_SIGNALS = [
    "we only", "we don't have", "we can't", "our budget", "no budget",
    "small team", "just me", "only two", "only one staff", "seasonal",
    "part time", "can't afford", "already tried", "tried before",
    "we prefer", "i prefer", "i'd rather", "don't want to",
]


def _extract_preferences_from_messages(messages: list) -> list[str]:
    prefs = []
    for msg in messages:
        if getattr(msg, "type", "") != "human":
            continue
        content = getattr(msg, "content", "")
        if any(sig in content.lower() for sig in _CONSTRAINT_SIGNALS):
            prefs.append(content.strip())
    return prefs


# ---------------------------------------------------------------------------
# Strict Revi format prompt — LLM receives retrieved actions as context
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Structured output model — replaces regex parsing
# ---------------------------------------------------------------------------

class _TrackedMetric(BaseModel):
    key: str = Field(
        description=(
            "Snake_case metric key, unique per metric. Use an existing profile field when the "
            "metric is already tracked (e.g. rebooking_rate, monthly_revenue, new_customers_per_day). "
            "For action-specific metrics not in the profile, invent a descriptive snake_case key "
            "(e.g. referrals_sent, corporate_pitches_made, trials_booked_this_week)."
        )
    )
    label: str = Field(description="Short human-readable label shown in the sidebar, e.g. 'Referrals Sent'")
    unit: str = Field(description="One of: '$', '%', or '' (empty string for raw counts)")
    question: str = Field(
        description=(
            "The exact question to ask the owner at each check-in to collect this metric value. "
            "Be specific and action-linked. Examples: "
            "'How many referrals did you receive this week?', "
            "'What is your rebooking rate this month (%)?', "
            "'How many trial classes did you book this week?'"
        )
    )


class _Playbook(BaseModel):
    acknowledgment: str = Field(
        default="",
        description=(
            "One sentence acknowledging the user's rejection if they rejected the previous "
            "recommendation. Leave empty string if no rejection."
        ),
    )
    action_name: str = Field(
        description=(
            "Short action name, lowercase, 5-10 words, written as a COMPLETE verb "
            "phrase — e.g. 'launch a referral program', 'launch high-margin treatment "
            "bundles'. It gets slotted directly into the fixed sentence "
            "'The easiest way for {business_name} to make more revenue is to "
            "ACTION_NAME.' — read your action_name inside that exact sentence before "
            "finalizing it. Never end on a dangling preposition or bare noun fragment "
            "(e.g. 'launch high-margin treatment bundles for spa' is WRONG — 'for spa' "
            "is a fragment, not a complete phrase; just end at 'bundles')."
        ),
    )
    why_this_action: str = Field(
        description=(
            "One sentence stating WHY this specific action, grounded ONLY in this business's own "
            "numbers, situation, or stated problem — e.g. 'Your repeat customer rate of 40% "
            "confirms retention is your biggest lever right now.' NEVER cite an industry average, "
            "competitor benchmark, or 'typical' range — none has been verified, so stating one "
            "would be a fabricated fact. If there isn't a specific number to point to, ground it "
            "in what the owner told us directly (main_problem, past_attempts, stated goal) instead."
        ),
    )
    steps: list[str] = Field(
        description="Exactly 3 action steps. Each 15-30 words, concrete and executable with current resources.",
        min_length=3,
        max_length=3,
    )
    expected_result: str = Field(
        description="'[Action Name] → [Expected Outcome] → Net Profit improves'",
    )
    tracked_metrics: list[_TrackedMetric] = Field(
        default_factory=list,
        description=(
            "1-3 metrics the owner must measure to know if this action is working. "
            "Pick the metrics most directly moved by the specific action steps above. "
            "Examples: referral program → new_customers_per_day. "
            "Rebooking protocol → rebooking_rate. "
            "Membership launch → monthly_revenue + repeat_customer_percentage. "
            "Off-peak promo → online_booking_pct. "
            "Only include metrics clearly tied to the action — do not add generic ones."
        ),
    )
    metric_suggestion: str = Field(
        default="",
        description=(
            "Optional: if the action maps to a vertical-specific software metric not in the "
            "tracked_metrics list above, suggest it in plain text. Leave empty if not applicable."
        ),
    )
    catalog_title_used: str | None = Field(
        default=None,
        description=(
            "If your action_name is based on one of the curated catalog entries above, copy that "
            "entry's exact 'principle' title here verbatim (not your paraphrased action_name) — "
            "this is how the system tracks which catalog entries you've already drawn from, "
            "independent of how you word action_name. Null if you drew on your own expertise "
            "instead of a catalog entry."
        ),
    )


def _format_playbook(
    p: _Playbook,
    business_name: str,
    step_name: str,
    main_problem: str,
    metric_question: str = "What is your revenue today?",
) -> str:
    prefix = f"{p.acknowledgment}\n\n" if p.acknowledgment else ""
    steps_text = "\n".join(f"Step {i + 1}: {s}" for i, s in enumerate(p.steps))
    # Every ladder step name is already a verb phrase ("Fix Profitability", "Optimize
    # Revenue", "Refine Retention", "Maximize Margins", ...) — lowercased after "to" it
    # reads as a natural infinitive ("to fix profitability") for every current and future
    # step, unlike "for {step_name}" which forces it to be read as a proper-noun label.
    # Only append main_problem when it's real data, not the generic fallback default —
    # otherwise this produces "...and solve improving revenue".
    problem_clause = f" — built to tackle {main_problem}" if main_problem and main_problem != "improving revenue" else ""
    return (
        f"{prefix}"
        f"The easiest way for {business_name} to make more revenue is to {p.action_name}.\n\n"
        f"Why this: {p.why_this_action}\n\n"
        f"Your 3-Step Playbook to {step_name.lower()}{problem_clause}:\n\n"
        f"{steps_text}\n"
        "Step 4: Report to me daily by answering these three questions:\n"
        "- What step have you finished?\n"
        "- What can I help with?\n"
        f"- {metric_question}\n\n"
        f"Expected Result (After You Finish The Action Steps Successfully): {p.expected_result}\n\n"
        "NOTE: I am not guaranteeing positive results. This is a guide that will bring changes "
        "to your business. You control your actions and results as the business owner.\n\n"
        + (f"{p.metric_suggestion}\n\n" if p.metric_suggestion else "")
        + "Last question for now: How do you feel about this whole plan?"
    )



_PLAYBOOK_SYSTEM = """\
You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics.

Pick the SINGLE BEST action for this business. Be concrete — reference specific numbers
from the business profile where possible.

CORE RULE — minimize friction. This governs BOTH which action you pick and how you word
each step:
- If the catalog below offers more than one option for this ladder step, prefer whichever
  needs the least new setup, cost, staff time, or tooling — UNLESS the higher-friction
  option is clearly and substantially more impactful for this specific business. A curated
  entry's "Low friction" / "Requires additional staff/coverage" note tells you which is which.
- The owner is busy and not technical. Every step must be startable TODAY with what they
  already have — no new software, no hiring, no ad-campaign setup, no "dashboards" or
  "cheat sheets". Only reference a specific paid channel (e.g. Instagram/Google ads) if the
  business profile already shows spend on it (marketing_spend, paid_ads_monthly, or
  similar); otherwise default to referrals, in-person asks, and simple texts/calls.
- Name the exact, plain action instead of jargon: "text your last 20 clients" not
  "launch an SMS campaign"; "ask each client at checkout" not "leverage your CRM";
  "write the two bundles on a sticky note by the register" not "update your POS system".

Rules for each field:
- action_name: lowercase, 5-10 words, a COMPLETE verb phrase — no dangling
  preposition or bare noun fragment. It gets slotted directly into the fixed
  sentence "The easiest way for {business_name} to make more revenue is to
  ACTION_NAME." — read it inside that sentence before finalizing.
  GOOD: "launch high-margin treatment bundles" →
    "The easiest way for your business to make more revenue is to launch
    high-margin treatment bundles." (complete, reads naturally)
  BAD: "launch high-margin treatment bundles for spa" →
    "...is to launch high-margin treatment bundles for spa." ("for spa" is a
    dangling fragment — cut it, or if you need to name the business type,
    say "for your spa" only when business_name is unknown, never bare "spa")
- why_this_action: one sentence, grounded ONLY in this business's own numbers or their own
  stated problem/goal. NEVER state or imply an industry average, competitor comparison, or
  "typical" benchmark — none has been verified, and an invented one is a fabricated fact the
  owner has no way to check. If no specific number fits, ground it in what they told us
  directly (main_problem, past_attempts, short_term_goal) instead of a number.
- steps: exactly 3 items, each 15-30 words, executable with current resources
  - MUST address: {main_problem}
  - MUST fit ladder step: {step_name}
  - MUST follow the CORE RULE above
- expected_result: "[Action Name] → [Expected Outcome] → Net Profit improves"
- tracked_metrics: 1-3 metrics the owner must measure to know if this specific action is working.
  Choose the metric(s) most directly moved by the action steps above.
  TWO cases:
  1. If the metric already exists in the business profile (e.g. rebooking_rate, monthly_revenue,
     new_customers_per_day, repeat_customer_percentage, trial_conversion_rate, active_students,
     online_booking_pct, average_order_value), use that exact snake_case key.
  2. If the action requires tracking something not in the profile (e.g. referrals sent, corporate
     pitches made, punch cards sold, trials booked this week), INVENT a clear snake_case key
     (e.g. referrals_sent, corporate_pitches_made, punch_cards_sold, trials_booked).
  Write a specific check-in question for each metric — tied directly to the action steps.
  Do NOT add generic health metrics (gross_profit_margin, churn) unless they are the direct target.
{rejection_block}{preferences_block}{rejected_block}
{vertical_subtype_block}
Business profile:
{profile_text}

{catalog_block}
"""

# ---------------------------------------------------------------------------
# Vertical/subtype context — keyed lookup, not inlined into _PLAYBOOK_SYSTEM.
#
# Every business only ever needs its OWN vertical + subtype guidance, but the
# old design inlined all 4 verticals and ~30 subtypes into every single call
# (measured: 65% of the prompt, ~1600 of ~2470 tokens, recurring on every
# action-recommendation call for a customer's entire lifetime). _playbook_context()
# below selects just the relevant slice at runtime; the full text is preserved
# here verbatim and still used in full as a fallback for the rare case where
# vertical isn't yet classified (defensive — matches the old always-inclusive
# behavior rather than guessing).
# ---------------------------------------------------------------------------

_VERTICAL_CONTEXT: dict[str, str] = {
    "med_spa": "Med spa: Focus on rebooking protocols, treatment bundles, membership programs (Botox clubs), off-peak fills (Mon/Tue specials), before/after referral programs. Providers: RNs/NPs. Revenue model: cash-pay, $1.4M avg.",
    "lbe": "LBE (escape rooms, axe throwing, bowling, trampoline, VR, laser tag): Focus on corporate team-building packages, birthday event bundles, off-peak weekday promos, loyalty passes, food+experience upsells. Revenue: group bookings.",
    "boutique_fitness": "Boutique fitness (martial arts, BJJ, CrossFit, dance, gymnastics, pilates, barre, boxing): Focus on trial-to-membership funnels, family package discounts, early-warning re-engagement for absent students, belt/milestone ceremonies, competition teams as retention anchors. Revenue: monthly membership.",
    "pet_care": "Pet care (grooming, boarding, daycare): Focus on holiday boarding pre-sales (sell October for December), grooming punch card bundles (5-groom), unlimited weekday daycare memberships, birthday packages, overdue grooming reminders (6-8 week cadence).",
}

_SUBTYPE_CONTEXT: dict[str, dict[str, str]] = {
    "med_spa": {
        "full_service": "Full-service aesthetic med spa: rebooking protocol (text 48h post-treatment), treatment bundles (e.g., Botox + filler combo), Botox membership club ($99/mo), seasonal promotions.",
        "injector_suite": "1-2 providers: maximize provider utilization — off-peak fill (Mon/Tue specials), referral program, mobile or pop-up injection events.",
        "laser_clinic": "package-based upsells (3-session or 6-session bundles), before/after referral program, skin care product add-on.",
        "iv_therapy": "IV therapy & wellness lounge: unlimited drips/month membership, corporate wellness packages (pitch to offices), seasonal immunity push (back-to-school, flu season).",
        "weight_loss_clinic": "semaglutide / Ozempic: 3-month bundles with accountability check-ins, before/after referral incentive, progress photo program to drive word-of-mouth.",
        "hormone_clinic": "Hormone / TRT: annual membership protocol (labs + consult bundled), lab-result follow-up outreach program, partner with gyms or wellness centers.",
    },
    "lbe": {
        "escape_room": "corporate team-building packages (pitch to HR teams), birthday party upsell (cake + private room), multi-room booking discounts.",
        "axe_throwing": "league programs (weekly recurring revenue), corporate buyouts for off-peak weeknights, late-night adult events (21+, BYOB where legal).",
        "bowling": "cosmic bowling nights (Fri/Sat 10pm+), league programs (recurring weekly), corporate events, lane utilization push on off-peak weekday afternoons.",
        "trampoline": "birthday party packages (anchor high-ticket), toddler time sessions (fill off-peak mornings), school group deals (field trips, PE classes).",
        "vr_arcade": "time-block packages (30/60/90 min bundles), corporate team events, monthly unlimited passes for local regulars.",
        "laser_tag": "birthday party packages, school group bookings, off-peak combo deals (laser tag + arcade credits).",
        "mini_golf": "family bundle pricing (2 adults + 2 kids flat rate), date-night promotions, corporate outings.",
        "paintball": "corporate team-building packages, private group buyouts, pre-book birthday and bachelor/bachelorette events.",
        "go_kart": "race league programs (recurring), corporate event buyouts, multi-race bundles (5-race punch card).",
        "rage_room": "birthday / bachelorette event packages, corporate stress-relief buyouts, upsell premium item packages (cars, electronics).",
        "sports_sim": "golf simulator league or monthly membership, corporate client entertainment packages, lesson add-ons with a local pro.",
    },
    "boutique_fitness": {
        "martial_arts": "Martial arts / BJJ / Jiu-jitsu: free trial class → 3-month intro contract funnel, belt ceremony as retention anchor, competition team as community driver. BJJ: track belt rank distribution to identify at-risk white belts.",
        "bjj": "Martial arts / BJJ / Jiu-jitsu: free trial class → 3-month intro contract funnel, belt ceremony as retention anchor, competition team as community driver. BJJ: track belt rank distribution to identify at-risk white belts.",
        "crossfit": "CrossFit / Functional fitness: 30-day challenge programs (drive trial-to-member conversion), referral buddy program, class fill-rate optimization (cap popular slots, open off-peak).",
        "pilates": "Pilates studio: IMPORTANT — revenue is PACK-based (5 or 10 sessions), NOT monthly membership. Intro 3-session pack as entry offer, pack expiry urgency (60-day expiry), private session upsell (1-on-1 for plateau clients).",
        "barre": "Barre studio: class pack vs. unlimited monthly conversion, drop-in to membership funnel (offer discount at 3rd visit), workshop or specialty class upsells.",
        "yoga_studio": "Yoga studio: class pack to unlimited monthly conversion, drop-in to membership funnel, workshop or retreat upsells, corporate yoga packages.",
        "cycling_spin": "Cycling / Spin studio: peak-vs-offpeak utilization (discount off-peak blocks), monthly unlimited pass, corporate wellness partnership.",
        "dance": "Dance studio: recital upsell (costumes, photos, video), family multi-student discount, summer intensive program.",
        "gymnastics": "Gymnastics / Tumbling: recital + costume upsells, team competition program (retention anchor), summer camp enrollment.",
        "boxing": "Boxing / Kickboxing / MMA: personal training upsell (private 1-on-1), fight-night / sparring event for community retention, couples class packages.",
    },
    "pet_care": {
        "grooming": "Dog grooming salon: 5-groom punch card bundle (pre-pay, lock in revenue), overdue reminder outreach at 8 weeks (text/email), upsell add-ons at checkout (teeth brushing, nail grinding, deshed treatment).",
        "boarding": "Pet boarding / Kennel: pre-sell holiday slots in October for Thanksgiving and December, airport shuttle or drop-off partnership, add daycare day-pass upsell for boarding guests.",
        "daycare": "Dog daycare: unlimited weekday membership (flat monthly fee), report card + photo share for retention and social proof, new puppy welcome package (first week free).",
        "mobile_grooming": "Mobile grooming: route optimization to cluster nearby clients on same day, subscription grooming (every 6 weeks auto-scheduled), referral bonus for neighborhood introductions.",
        "dog_training": "Dog training / obedience: group class → private session upsell, puppy class as acquisition funnel, board-and-train package (highest-ticket offer).",
    },
}


def _playbook_context(vertical: str, subtype: str) -> str:
    """Select just the relevant vertical + subtype guidance for this business,
    falling back to the full cross-vertical text when vertical isn't yet known
    (defensive — never silently drops guidance, just narrows it once we can)."""
    v = (vertical or "").lower()
    if v not in _VERTICAL_CONTEXT:
        # Unknown vertical — fall back to everything, same as the old always-inclusive behavior.
        all_verticals = "\n".join(f"- {text}" for text in _VERTICAL_CONTEXT.values())
        all_subtypes = "\n\n".join(
            f"{vert} subtypes:\n" + "\n".join(f"  - {key}: {text}" for key, text in subs.items())
            for vert, subs in _SUBTYPE_CONTEXT.items()
        )
        return (
            f"VERTICAL CONTEXT (use to tailor action steps to the specific business type):\n{all_verticals}\n\n"
            f"SUBTYPE-SPECIFIC ACTION CONTEXT (use business_subtype from profile when available — it overrides the generic vertical guidance above):\n{all_subtypes}\n\n"
            "Use profile.business_subtype (if present) first, then profile.business_type, to select the most specific playbook above."
        )

    lines = [
        "VERTICAL CONTEXT (use to tailor action steps to the specific business type):",
        f"- {_VERTICAL_CONTEXT[v]}",
    ]
    subtype_text = _SUBTYPE_CONTEXT.get(v, {}).get((subtype or "").lower())
    if subtype_text:
        lines += [
            "",
            "SUBTYPE-SPECIFIC ACTION CONTEXT (overrides the generic vertical guidance above):",
            f"- {subtype_text}",
        ]
    return "\n".join(lines)


def _format_profile(profile: dict) -> str:
    # Universal fields shown for every vertical
    universal = {
        "business_name": "Business",
        "business_type": "Type",
        "business_subtype": "Subtype",
        "monthly_revenue": "Monthly revenue ($)",
        "main_problem": "Main problem",
        "short_term_goal": "Short-term goal",
    }
    # Med spa fields
    med_spa_fields = {
        "provider_count": "Providers",
        "treatment_rooms": "Treatment rooms",
        "avg_treatment_price": "Avg treatment price ($)",
        "rebooking_rate": "Rebooking rate (%)",
        "new_client_pct": "New client % (vs returning)",
        "treatment_types": "Treatment types",
    }
    # LBE fields
    lbe_fields = {
        "room_lane_count": "Rooms / lanes / stations",
        "avg_group_size": "Avg group size",
        "corporate_event_pct": "Corporate event revenue (%)",
        "online_booking_pct": "Online advance booking (%)",
        "experience_types": "Experience types",
    }
    # Boutique fitness fields
    fitness_fields = {
        "discipline": "Discipline",
        "active_students": "Active students / members",
        "classes_per_week": "Classes per week",
        "kids_adult_ratio": "Kids vs adult split",
        "trial_conversion_rate": "Trial conversion rate (%)",
        "has_belt_system": "Belt / progression system",
    }
    # Pet care fields
    pet_fields = {
        "services_offered": "Services offered",
        "daily_capacity": "Daily capacity (pets)",
        "kennel_count": "Kennel spots",
        "grooming_stations": "Grooming stations",
        "repeat_customer_percentage": "Repeat visit rate (%)",
    }
    # Universal cost / retention fields
    cost_fields = {
        "monthly_overhead_costs": "Monthly overhead ($)",
        "marketing_spend": "Monthly marketing spend ($)",
        "staff_count_peak": "Staff at peak",
        "past_attempts": "Already tried",
        "review_rating_avg": "Avg review rating (out of 5)",
        "customer_feedback_summary": "Recurring customer feedback",
    }

    vertical = (profile.get("vertical") or "").lower()
    bt = (profile.get("business_type") or "").lower()
    bst = (profile.get("business_subtype") or "").lower()
    combined = bt + " " + bst

    if vertical == "med_spa" or any(k in combined for k in [
        "med spa", "medspa", "medical spa", "botox", "filler", "injector", "aesthetic",
        "iv therapy", "hormone", "semaglutide", "weight loss",
    ]):
        extra = med_spa_fields
    elif vertical == "lbe" or any(k in combined for k in [
        "escape room", "axe", "bowling", "trampoline", "vr", "laser tag",
        "mini golf", "lbe", "fec", "entertainment", "paintball", "go kart",
        "go-kart", "rage room", "sports sim",
    ]):
        extra = lbe_fields
    elif vertical == "boutique_fitness" or any(k in combined for k in [
        "martial arts", "karate", "bjj", "jiu-jitsu", "crossfit", "dance",
        "gymnastics", "pilates", "barre", "boxing", "kickboxing", "mma",
        "yoga", "spin", "cycling",
    ]):
        extra = fitness_fields
    elif vertical == "pet_care" or any(k in combined for k in [
        "grooming", "boarding", "daycare", "kennel", "dog", "cat", "pet",
    ]):
        extra = pet_fields
    else:
        extra = {}

    all_labels = {**universal, **extra, **cost_fields}
    lines = []
    for key, label in all_labels.items():
        val = profile.get(key)
        if val is not None and val != "" and val != [] and val != {}:
            lines.append(f"- {label}: {val}")
    return "\n".join(lines) or "No profile data."


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def rag_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = dict(state.get("business_profile", {}))
    # Sync top-level state fields into profile (resilience for session reloads)
    profile.setdefault("vertical", state.get("vertical"))
    profile.setdefault("business_subtype", state.get("business_subtype"))
    user_preferences: list = list(state.get("user_preferences") or [])
    rejected_actions: list = list(state.get("rejected_actions") or [])
    follow_up_step: int = state.get("action_follow_up_step", 0)

    report = state.get("report") or {}
    ladder_step = report.get("ladder_step") or {
        "step": 1, "name": "Fix Profitability",
        "description": "Focus on improving gross profit margin.",
        "action_types": ["pricing_increase", "cost_reduction"],
    }
    _minfo = STEP_METRIC_INFO.get(ladder_step["name"], ("monthly_revenue", "monthly revenue", "$"))
    metric_question = f"What is your {_minfo[1]} ({_minfo[2]}) today? This is the number we are tracking."

    if not messages:
        logger.warning("rag_node called with empty messages")
        return state

    main_problem = profile.get("main_problem") or "improving revenue"
    business_name = profile.get("business_name") or "your business"

    # Follow-up questions — skip any question whose answer is already in the profile.
    focus_area = ladder_step.get("name") or main_problem

    # Q0: past attempts — skip if profiler already collected past_attempts (Q9),
    # or if the owner already described what they've tried anywhere else in the
    # conversation (e.g. answering a different profiling question with "we don't
    # have a loyalty program..."). Confirmed live: this previously only checked
    # the narrow profile.past_attempts field, so info volunteered under a
    # different question got asked again right before the action plan — a real
    # "you should already know this" moment for the user.
    if follow_up_step == 0:
        _already_described = _extract_preferences_from_messages(messages)
        if profile.get("past_attempts") or _already_described:
            # already collected — store as preference(s) and skip
            pa = profile.get("past_attempts")
            if isinstance(pa, str) and pa not in user_preferences:
                user_preferences.append(f"Already tried: {pa}")
            for pref in _already_described:
                if pref not in user_preferences:
                    user_preferences.append(pref)
            follow_up_step = 1
            state["action_follow_up_step"] = 1
        else:
            output = (
                f"Before I put your action plan together, I have a quick question:\n\n"
                f"What have you already tried to address {focus_area}?"
            )
            state["action_follow_up_step"] = 1
            state["conversation_stage"] = 11
            state["active_agent"] = "rag_action_agent"
            state["model_used"] = ""
            state["messages"] = list(messages) + [AIMessage(content=output)]
            return state

    # Q1: budget/resources — skip if cost + team data already in profile
    if follow_up_step == 1:
        # Check whether the reply to Q0 was actually an objection/rejection
        # ("actually, hold on, I don't think I need this right now") rather
        # than an answer. Confirmed via code audit: this block previously
        # only checked profile budget fields and would blindly ask Q1
        # regardless of what the user just said — the "?" guard in
        # route_from_classifier only catches questions, not statements like
        # this. _is_rejection is the same helper already used to catch
        # pushback on the final recommendation (below); applying it one step
        # earlier here too.
        _q0_reply = next(
            (getattr(m, "content", "") for m in reversed(messages) if getattr(m, "type", "") == "human"),
            "",
        )
        if _is_rejection(_q0_reply):
            output = (
                "No worries — totally your call. Whenever you're ready, "
                "just ask me for the action plan again and we'll pick up from there."
            )
            state["action_follow_up_step"] = 0  # reset so it starts fresh next time
            state["conversation_stage"] = 11
            state["active_agent"] = "rag_action_agent"
            state["model_used"] = ""
            state["messages"] = list(messages) + [AIMessage(content=output)]
            return state
        has_budget = bool(
            profile.get("marketing_spend")
            or profile.get("monthly_overhead_costs")
            or profile.get("monthly_ingredient_cost")
        )
        if has_budget:
            follow_up_step = 2
            state["action_follow_up_step"] = 2
        else:
            output = (
                "One quick question before I build your plan:\n\n"
                "What resources do you currently have available — "
                "budget range, team size, and how many hours per week "
                "you can dedicate to making changes?"
            )
            state["action_follow_up_step"] = 2
            state["conversation_stage"] = 11
            state["active_agent"] = "rag_action_agent"
            state["model_used"] = ""
            state["messages"] = list(messages) + [AIMessage(content=output)]
            return state

    # step >= 2: generate recommendation

    # Detect rejection and capture constraint
    last_user_msg = next(
        (getattr(m, "content", "") for m in reversed(messages) if getattr(m, "type", "") == "human"),
        "",
    )
    is_rejection = _is_rejection(last_user_msg)

    # Defense-in-depth guard: once a playbook has already been generated and
    # delivered (follow_up_step reaches 3 at the end of a successful run, see
    # bottom of this function), any later call that isn't a genuine rejection
    # or a request for something different should NOT silently regenerate (and
    # overwrite) it. Without this, a misclassified/ambiguous message routed
    # here as ACTION_REQUEST (e.g. "ok so what next") would build a fresh LLM
    # prompt, generate a brand-new playbook, and overwrite profile["playbook"]
    # — producing what looks like an intentional but subtly reworded duplicate
    # recommendation. _is_rejection already matches genuine "give me a
    # different option" / "another idea" phrasing, so those still fall
    # through to real regeneration below; this guard only short-circuits the
    # non-rejection, already-delivered case.
    already_delivered = follow_up_step >= 3 and bool(profile.get("playbook"))
    if already_delivered and not is_rejection:
        current_action = profile.get("current_action_name") or f"your plan for {focus_area}"
        output = (
            f"You've already got your action plan — {current_action}. Keep working "
            "through it and report back daily: what step you finished, any blockers, "
            "and today's revenue. Let me know if you want a different recommendation instead."
        )
        state["active_agent"] = "rag_action_agent"
        state["model_used"] = ""
        state["messages"] = list(messages) + [AIMessage(content=output)]
        return state

    if is_rejection and last_user_msg and last_user_msg not in user_preferences:
        user_preferences.append(last_user_msg.strip())

    for pref in _extract_preferences_from_messages(messages):
        if pref not in user_preferences:
            user_preferences.append(pref)

    # LLM-based constraint check on the current message — the keyword regex
    # above only catches fixed phrasings ("no budget", "small team"); a
    # softly-worded constraint stated in the SAME message that triggered this
    # ACTION_REQUEST route (so it never passed through customer_support.py's
    # own has_constraint classifier) would otherwise never reach this prompt.
    # Scoped to just the current message, not the full history, to avoid one
    # extra LLM call per historical turn on every playbook generation.
    _stripped_last = last_user_msg.strip() if last_user_msg else ""
    if _stripped_last and _stripped_last not in user_preferences:
        _intent = await classify_support_intent(_stripped_last, stage=state.get("conversation_stage"))
        if _intent.has_constraint:
            user_preferences.append(_stripped_last)

    # Build constraint blocks
    preferences_block = ""
    if user_preferences:
        prefs = "\n".join(f"- {p}" for p in user_preferences)
        preferences_block = f"User constraints (MUST RESPECT):\n{prefs}\n\n"

    rejected_block = ""
    if rejected_actions:
        rejected_block = f"Already suggested (DO NOT repeat): {', '.join(rejected_actions)}\n\n"

    rejection_block = (
        "The user rejected the previous recommendation — acknowledge their concern "
        "in the acknowledgment field in one sentence, then pick a DIFFERENT action.\n\n"
    ) if is_rejection else ""

    # Step 1: call tool directly — no ReAct agent
    _biz_type = profile.get("vertical") or profile.get("business_type", "")
    _subtype = profile.get("business_subtype") or ""
    try:
        actions_json = get_business_actions.invoke({
            "query": f"{main_problem} {ladder_step['name']} {' '.join(ladder_step.get('action_types', []))} {_subtype}".strip(),
            "business_type": _biz_type,
            "vertical": _biz_type,
            "ladder_step_name": ladder_step["name"],
            "top_k": 3,
            "rejected_titles": rejected_actions,
        })
    except Exception as exc:
        logger.warning("get_business_actions failed: %s", exc)
        actions_json = json.dumps([])

    _has_catalog = json.loads(actions_json) if actions_json else []
    catalog_block = (
        f"Relevant Hormozi framework insights (use these to inform and ground your recommendation):\n{actions_json}"
        if _has_catalog else
        "No catalog entries matched this query — use your own expertise along with the VERTICAL CONTEXT "
        "and SUBTYPE-SPECIFIC ACTION CONTEXT above to generate the best action for this business."
    )

    # Step 2: structured output — no regex needed
    system_content = _PLAYBOOK_SYSTEM.format(
        business_name=business_name,
        main_problem=main_problem,
        step_name=ladder_step["name"],
        rejection_block=rejection_block,
        preferences_block=preferences_block,
        rejected_block=rejected_block,
        vertical_subtype_block=_playbook_context(_biz_type, _subtype),
        profile_text=_format_profile(profile),
        catalog_block=catalog_block,
    )

    # Subtype-then-vertical fallback (only used when all models fail)
    _vertical_fb = profile.get("vertical", "")
    _subtype_fb = profile.get("business_subtype", "")
    _fb_by_subtype = {
        # Pilates is PACK-based, not membership — wrong to pitch a membership funnel
        "pilates": ("launch a session pack intro offer", [
            "Introduce a 3-session intro pack at a compelling price — pitch it to every new inquiry and drop-in this week.",
            "Set a 60-day expiry on all packs to create urgency and drive rebook cadence.",
            "Upsell private 1-on-1 sessions to any client who completes their pack — track packs sold weekly.",
        ], "Packs Sold", ""),
        "boarding": ("pre-sell holiday boarding slots", [
            "Email and text your entire client list this week with a holiday pre-booking offer (October for Dec/Jan).",
            "Offer a 10% discount for clients who pay in full by a deadline — creates urgency and locks in revenue.",
            "Track holiday slots booked and set a target of filling 80% capacity before the season.",
        ], "Holiday Slots Booked", ""),
        "mobile_grooming": ("launch a subscription grooming route", [
            "Identify clients within a 2-mile radius of each other — batch them onto the same day to cut drive time.",
            "Offer a 6-week auto-scheduled subscription with a 10% discount for clients who commit upfront.",
            "Track new subscription sign-ups weekly and aim for 50% of your client list on recurring schedules.",
        ], "Subscriptions Active", ""),
        "dog_training": ("launch a group class to private upsell funnel", [
            "Offer a free assessment call to every student completing a group class to identify private session candidates.",
            "Create a 4-session private training package at a premium price and present it at class graduation.",
            "Track group-to-private conversion rate — target 20% of group graduates converting monthly.",
        ], "Private Session Bookings", ""),
    }
    _fb_by_vertical = {
        "med_spa":          ("launch a rebooking protocol", [
            "Text every client 48 hours post-treatment with a rebooking link and a thank-you — make it personal.",
            "Train front desk to offer the next appointment at checkout before the client leaves the chair.",
            "Track rebooking rate weekly — set a 60% target and review with your team each Monday.",
        ], "Rebooking Rate", "%"),
        "lbe":              ("launch a corporate event package", [
            "Build a simple one-page corporate team-building package (private buyout, facilitator) with a flat rate.",
            "Email 20 local HR managers and office managers this week with the package and a booking link.",
            "Follow up with every inquiry within 2 hours — corporate bookings close fastest with fast response.",
        ], "Corporate Events Booked", ""),
        "boutique_fitness": ("launch a trial-to-membership funnel", [
            "Offer a 2-week unlimited trial for $30 — capture contact info and assign a staff member to follow up on day 3.",
            "Schedule a brief 1-on-1 goal-setting session with every trial member on day 7.",
            "Make the membership offer on day 10 with a first-month discount — track conversion rate weekly.",
        ], "Trial Conversion Rate", "%"),
        "pet_care":         ("launch a grooming punch card bundle", [
            "Create a 5-groom prepaid punch card at a 10% discount — present it at every checkout this week.",
            "Text your top 30 lapsed clients (60+ days) with the bundle offer and an easy reply link to book.",
            "Track punch cards sold and redemption rate monthly — target 30% of regulars on a card.",
        ], "Returning Customers / Day", ""),
    }
    _fb = (
        _fb_by_subtype.get(_subtype_fb)
        or _fb_by_vertical.get(_vertical_fb)
        or ("launch a referral program", [
            "Identify your top 10 clients by revenue — reach out personally this week with a thank-you and a referral ask.",
            "Create a simple incentive: one free service/session for each new client they bring in.",
            "Track referrals for 30 days — ask every new client who referred them.",
        ], "New Customers / Day", "")
    )
    _fb_why = (
        f"Based on what you told us, {main_problem} is your most pressing lever right now."
        if main_problem and main_problem != "improving revenue"
        else "This is the highest-leverage, lowest-cost move available with what you have today."
    )
    _FALLBACK = _Playbook(
        action_name=_fb[0],
        why_this_action=_fb_why,
        steps=_fb[1],
        expected_result=f"{_fb[0].title()} → more revenue at low cost → Net Profit improves",
        tracked_metrics=[_TrackedMetric(
            key=_fb[2].lower().replace(" ", "_").replace("/", "_").replace("%", "pct"),
            label=_fb[2],
            unit=_fb[3],
            question=f"What is your current {_fb[2].lower()} this week?",
        )],
    )

    model_used = ""
    try:
        # Trimmed to recent turns — system_content already carries every fact
        # that matters (profile_text, preferences_block, rejected_block), so the
        # full growing transcript isn't needed here, only enough recent turns
        # for conversational continuity (e.g. following the Q0/Q1 exchange).
        playbook: _Playbook = await invoke_with_fallback(
            [SystemMessage(content=system_content)] + recent_messages(messages),
            schema=_Playbook,
            stage=state.get("conversation_stage"),
            tier="default",
        )
        model_used = get_last_model_used()
    except Exception as exc:
        logger.error("rag_node LLM error (all models exhausted): %s", exc)
        playbook = _FALLBACK

    output = _format_playbook(playbook, business_name, ladder_step["name"], main_problem, metric_question)

    # ponytail: opt-in RAG retrieval trace for the lifecycle-simulation QA tool
    # (consult-b/dev/simulate_lifecycle.py) — only active when CONSULT_B_SIM_TRACE
    # points at a file; zero cost/behavior change otherwise.
    _trace_path = os.environ.get("CONSULT_B_SIM_TRACE")
    if _trace_path:
        try:
            with open(_trace_path, "a") as _f:
                _f.write(json.dumps({
                    "ladder_step": ladder_step["name"],
                    "vertical": _biz_type,
                    "subtype": _subtype,
                    "retrieved_chunks": _has_catalog,
                    "playbook": output,
                }) + "\n")
        except Exception as exc:
            logger.warning("sim trace write failed: %s", exc)

    # Track presented action; store playbook; log daily reports
    profile = dict(profile)
    today_str = datetime.date.today().isoformat()

    title = playbook.action_name.strip().rstrip(".")
    if title:
        if title not in rejected_actions:
            rejected_actions.append(title)
        profile["current_action_name"] = title

    # Also track the exact curated-catalog title (if any) the LLM drew from,
    # separate from its paraphrased action_name above. get_business_actions'
    # exclusion filter matches against the catalog's own "title" field, but
    # the LLM almost never repeats that exact wording in action_name — e.g.
    # catalog title "introduce a premium tier priced above your standard
    # menu to anchor value" became action_name "introduce a premium tier for
    # your top treatment". Filtering on action_name alone left that catalog
    # entry unexcluded and confirmed live: the LLM re-served the same
    # unexcluded entry, verbatim, on a later round. Recording the real title
    # here is what the filter actually needs to work.
    _catalog_title = (playbook.catalog_title_used or "").strip().rstrip(".")
    if _catalog_title and _catalog_title not in rejected_actions:
        rejected_actions.append(_catalog_title)

    # Always store playbook — overwrites stale entry after user rejections
    steps = [{"step": i + 1, "action": s} for i, s in enumerate(playbook.steps)]
    tracked_metrics = [
        {"key": m.key, "label": m.label, "unit": m.unit, "question": m.question}
        for m in playbook.tracked_metrics
    ]
    # Seed initial readings from profile for keys that already have a value
    existing_readings = list(profile.get("playbook", {}).get("metric_readings", []))
    already_seeded = {r["metric"] for r in existing_readings}
    for m in playbook.tracked_metrics:
        if m.key in already_seeded:
            continue
        raw = profile.get(m.key)
        if raw is not None and raw != "":
            try:
                existing_readings.insert(0, {"metric": m.key, "value": float(str(raw).replace(",", "")), "date": today_str})
            except (ValueError, TypeError):
                pass
    profile["playbook"] = {
        "generated_at": today_str,
        "action_name": title,
        "target_metric": ladder_step["name"],
        "main_problem": main_problem,
        "steps": steps,
        "tracked_metrics": tracked_metrics,
        "metric_readings": existing_readings,
    }

    # Log daily reports — only genuine progress updates, not action requests routed here
    is_action_request = state.get("routing_intent") == "ACTION_REQUEST"
    if follow_up_step >= 3 and last_user_msg and not is_rejection and not is_action_request:
        daily_logs = list(profile.get("daily_logs") or [])
        daily_logs.append({"date": today_str, "report": last_user_msg})
        profile["daily_logs"] = daily_logs

    state["business_profile"] = profile
    state["user_preferences"] = user_preferences
    state["rejected_actions"] = rejected_actions
    state["conversation_stage"] = 11
    state["active_agent"] = "rag_action_agent"
    state["model_used"] = model_used
    # Step 3+ means recommendation delivered — classifier runs normally on next turn
    state["action_follow_up_step"] = 3
    state["messages"] = list(messages) + [AIMessage(content=output)]
    return state