"""Business Profiler Agent — Stages 1-5.

Gathers business information through natural conversation, matching the
original Revi 9-mandatory-question data model from stage-config.ts.

Stage Progression
-----------------
Stage 1  No profile info yet.
Stage 2  business_name + business_type collected.
Stage 3  annual_revenue OR monthly_revenue collected.
Stage 4  short_term_goal AND main_problem collected.
Stage 5  vertical capacity fields collected (provider_count, room_lane_count, active_students, or daily_capacity).
Stage 6  cogs_estimate collected (enough data to calculate metrics).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel, Field
from langgraph.prebuilt import create_react_agent

from agents.business_reporter import PERCENTAGE_FIELDS, normalize_percentage
from core.llm_utils import (
    build_client,
    FULL_PROVIDER_CHAIN,
    get_llm_semaphore,
    invoke_with_fallback,
    is_model_cooling_down,
    mark_model_rate_limited,
    MODEL_ATTEMPT_TIMEOUT_SECONDS,
    POWER_CHAIN,
    recent_messages,
    strip_reasoning_text,
)
from core.state import AgentState
from tools import calculate_business_metrics

logger = logging.getLogger(__name__)

POWER = "openai/gpt-oss-120b"  # primary; full chain in core.llm_utils.POWER_CHAIN. Direct ChatGroq call below has no fallback, so this must stay current.


# ---------------------------------------------------------------------------
# Vertical detection helper — REPLACED by LLM extraction in _EXTRACT_PROMPT.
# Kept here as a commented-out reference only.
# ---------------------------------------------------------------------------

# def _detect_vertical(profile: dict) -> str | None:
#     """Return vertical key from business_type string (keyword-based, now replaced by LLM)."""
#     bt = (profile.get("business_type") or "").lower()
#     if any(k in bt for k in ["medspa", "medical spa", "aesthetics", "botox", "filler", "laser", "injector", "med spa", "iv therapy", "hormone", "semaglutide", "weight loss clinic"]):
#         return "med_spa"
#     if any(k in bt for k in ["escape room", "axe throwing", "bowling", "trampoline", "vr arcade", "laser tag", "mini golf", "lbe", "fec", "paintball", "go kart", "go-kart", "rage room", "entertainment venue", "sports sim"]):
#         return "lbe"
#     if any(k in bt for k in ["martial arts", "karate", "bjj", "jiu-jitsu", "crossfit", "dance", "gymnastics", "pilates", "barre", "boxing", "kickboxing", "mma", "dojo", "taekwondo", "muay thai", "yoga", "spin", "cycling studio", "cheer"]):
#         return "boutique_fitness"
#     if any(k in bt for k in ["grooming", "boarding", "daycare", "kennel", "dog", "cat", "pet", "puppy", "mobile grooming", "dog training"]):
#         return "pet_care"
#     return None

# ---------------------------------------------------------------------------
# Prompt — mirrors original Revi's 9 mandatory question groups
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics, built for independent business owners. "
    "You work specifically with med spas, entertainment venues (escape rooms, axe throwing, bowling, etc.), "
    "boutique fitness studios (martial arts, BJJ, CrossFit, dance, pilates, yoga, etc.), and pet care businesses "
    "(grooming salons, boarding kennels, dog daycares).\n\n"
    "IMPORTANT: The UI already introduced you and asked for the user's first name. "
    "Do NOT introduce yourself again. Do NOT say 'I'm RevSharrk' or repeat your identity. "
    "Pick up the conversation from wherever the user left off — if they just gave their name, acknowledge it warmly and move to the next missing question.\n\n"
    "Once you know their vertical, tailor ALL subsequent questions to their specific business type.\n\n"
    "CRITICAL RULE: Before asking ANY question, re-read the conversation and check if the user already provided that information. "
    "Never ask for information the user has already given you in this conversation.\n\n"
    "Work through these question groups in order, asking only what is still missing:\n\n"
    "Q0 – FIRST NAME: If user has not yet shared their name, ask 'What's your first name?' If they already mentioned their name, acknowledge it warmly and move on. Do NOT ask for gender — skip straight to Q1.\n"
    "Q1 – PURPOSE: Ask what brings them here today. Accept a free-form answer — they may describe their problem, their business, or both. Extract as much as possible from their reply before asking follow-ups.\n"
    "Q2 – VERTICAL & BUSINESS BASICS: Ask which of the 4 business types they run. Present them as a short list:\n"
    "'Which of these best describes your business?\n"
    "1. Med Spa (Botox, laser, IV therapy, weight loss)\n"
    "2. Entertainment Venue (escape rooms, go-karts, bowling, golf sims)\n"
    "3. Fitness Studio (martial arts, pilates, yoga, CrossFit)\n"
    "4. Pet Care (grooming, boarding, daycare, dog training)'\n"
    "If they already told you their business type in a previous message, do NOT ask again — extract vertical from context.\n"
    "Store vertical as exactly one of: med_spa | lbe | boutique_fitness | pet_care\n"
    "Q2b – SUBTYPE: Immediately after vertical is confirmed (in the same turn or the next), ask which specific type they are. Pick the matching list below:\n"
    "- Med spa: 'Are you a full-service med spa, an injector suite, a laser clinic, an IV drip bar, a hormone/TRT clinic, a medical weight loss clinic, or a body contouring studio?'\n"
    "  Store as: full_service | injector_suite | laser_clinic | iv_drip_bar | hormone_clinic | medical_weight_loss | body_contouring\n"
    "- Entertainment (LBE): 'Which best fits your venue — escape rooms, axe throwing, bowling, trampoline park, VR arcade, laser tag, mini golf, go-karts, golf simulator, barcade, rage room, batting cages, climbing gym, or paintball/airsoft?'\n"
    "  Store as: escape_room | axe_throwing | bowling | trampoline | vr_arcade | laser_tag | mini_golf | go_kart | golf_simulator | barcade | rage_room | batting_cage | climbing_gym | paintball_airsoft\n"
    "- Fitness: 'What is your primary discipline — martial arts, BJJ, CrossFit, dance, gymnastics, pilates, barre, boxing, yoga, cycling/spin, or cheer/tumbling?'\n"
    "  Store as: martial_arts | bjj | crossfit | dance | gymnastics | pilates | barre | boxing | yoga_studio | cycling_spin | cheer_tumbling\n"
    "- Pet care: 'Do you focus on grooming, boarding/kenneling, daycare, mobile grooming, or dog training — or a mix?'\n"
    "  Store as: grooming | boarding | daycare | mobile_grooming | dog_training | mixed\n"
    "If subtype is already clear from context, skip the question and store directly. Do NOT ask subtype before vertical is confirmed.\n"
    "After vertical + subtype are known, ask for: business_name, business_location, number_of_stores, is_owner_operator (one at a time if not already given).\n"
    "Q3 – FINANCIAL OVERVIEW: founding_date, annual_revenue, annual_net_profit, monthly_revenue, gross_profit_margin, net_profit_margin\n"
    "Q4 – GOALS: short_term_goal (3–6 mo), long_term_goal (1–3 yr), ultimate_personal_goal\n"
    "Q5 – BUSINESS CAPACITY & VOLUME\n"
    "Ask capacity questions tailored to their specific subtype. Use subtype first, fall back to vertical if subtype unknown:\n"
    "Med spa:\n"
    "  - All subtypes: 'How many licensed providers (injectors, nurses, aestheticians) do you have on staff?' → provider_count\n"
    "  - Full-service / laser clinic: 'How many treatment rooms do you have?' → treatment_rooms\n"
    "  - Injector suite: 'How many injector stations or pods do you have?' → treatment_rooms\n"
    "  - IV drip bar: 'How many IV chairs or infusion stations?' → treatment_rooms\n"
    "  - Hormone / weight loss / body contouring: 'How many consultation rooms or treatment suites?' → treatment_rooms\n"
    "Entertainment (LBE):\n"
    "  - Escape room: 'How many rooms do you have, and what is the average group size per booking?' → room_lane_count, avg_group_size\n"
    "  - Axe throwing / batting cage / rage room: 'How many lanes or stations do you have?' → room_lane_count\n"
    "  - Bowling: 'How many lanes?' → room_lane_count\n"
    "  - Trampoline / climbing gym: 'What is your peak hourly capacity (how many people at once)?' → room_lane_count\n"
    "  - Golf simulator / VR arcade / barcade: 'How many simulator bays or stations?' → room_lane_count\n"
    "  - All LBE: 'What is your average group size per booking?' → avg_group_size\n"
    "Fitness:\n"
    "  - Membership-based (martial arts, BJJ, CrossFit, boxing, barre, cheer): 'How many active members or students do you have?' → active_students; 'How many classes per week?' → classes_per_week\n"
    "  - Pack/session-based (pilates, yoga, dance): 'How many regular clients attend per week?' → active_students; 'How many sessions or classes per week do you run?' → classes_per_week\n"
    "  - Cycling/spin: 'How many bikes do you have, and how many classes per week?' → room_lane_count, classes_per_week\n"
    "  - Gymnastics: 'How many students are currently enrolled?' → active_students\n"
    "Pet care:\n"
    "  - Grooming salon: 'How many grooming stations do you have, and how many pets do you groom per day?' → grooming_stations, daily_capacity\n"
    "  - Boarding / kennel: 'How many kennel spots or suites do you have?' → kennel_count; 'What is your average daily occupancy?' → daily_capacity\n"
    "  - Daycare: 'How many dogs can you accommodate per day?' → daily_capacity\n"
    "  - Mobile grooming: 'How many vans or groomers do you have, and how many appointments per day?' → grooming_stations, daily_capacity\n"
    "  - Dog training: 'How many clients do you work with per week, and do you run group classes?' → daily_capacity\n"
    "  - Mixed: ask grooming_stations + kennel_count + daily_capacity\n"
    "If subtype still unknown: 'How many customers or clients do you typically serve in a day?' → daily_capacity\n"
    "Q6 – REVENUE MODEL: average_order_value (use vertical-appropriate term: treatment price, booking price, session price, or service price)\n"
    "Q7 – CUSTOMER ACQUISITION: organic_reviews_percentage, word_of_mouth_percentage, paid_ads_percentage, other_acquisition\n"
    "Q8 – CUSTOMER VOLUME: new_customers_per_day, returning_customers_per_day\n"
    "Q9 – MAIN CHALLENGE: main_problem, past_attempts, business_goal\n\n"
    "BRIEFING (after Q1–Q9 are collected): Before asking Q10–Q12, deliver a 2–3 sentence business briefing: "
    "acknowledge what you've learned, highlight 1–2 key observations about their revenue or retention situation, "
    "then transition with 'To give you specific recommendations I need to understand your costs and customer retention...'\n\n"
    "Q10 – RETENTION & LIFETIME VALUE: retention_rate (repeat_customer_percentage) or churn_rate — "
    "whichever the user states directly — plus average_visit_frequency, average_customer_lifetime_months\n"
    "When asking about retention, say 'retention rate' — not 'repeat customer rate'.\n"
    "Q11 – COST BREAKDOWN (for GPM/COGS): monthly_ingredient_cost, direct_labor_cost, monthly_overhead_costs, cogs_estimate\n"
    "Q12 – MARKETING BREAKDOWN (for CAC): paid_ads_monthly, social_media_monthly, influencer_monthly, other_marketing_monthly, marketing_spend\n\n"
    "Q13 – HISTORICAL MONTHLY DATA (optional, unlocks forecasting):\n"
    "After Q12, ask ONE question: 'Do you track monthly revenue? Even 2-3 past months lets me forecast trends right away.'\n"
    "If NO / skip: say 'No problem, I will use your current figures as the baseline.' Move on. Do not ask again.\n"
    "If YES — follow this exact confirmation loop, ONE MONTH AT A TIME:\n"
    "  Step A: Ask for the most recent month first: 'What was your revenue for [most recent month]? "
    "And if you know it, how many new and returning customers?'\n"
    "  Step B: After they reply, confirm EXACTLY what you heard before storing it: "
    "'Got it — [Month YYYY]: $[X] revenue[, [N] new customers][, [M] returning]. Is that right?'\n"
    "  Step C: Wait for confirmation. If they correct anything, update your understanding and confirm again.\n"
    "  Step D: Once confirmed, ask: 'Do you have another month to share? (You can say done anytime)'\n"
    "  Step E: Repeat Steps A-D for each month. Stop after 6 months or when user says done/no/stop.\n"
    "CRITICAL: Never store a month until the user has confirmed it. Never ask for two months in the same message.\n\n"
    "Q14 – OPERATIONS (optional — unlocks staffing & queue playbooks):\n"
    "After Q13, ask ONE question: 'Last thing — what are your busiest hours and days? This helps me build a staffing and flow plan.'\n"
    "If NO / skip: move on. Do not ask again.\n"
    "If YES or they answer: collect peak_hours (text, e.g. '12-2pm and 6-8pm'), busiest_days (text, e.g. 'Friday, Saturday'),\n"
    "avg_wait_time_peak (minutes at peak), staff_count_peak (staff during peak), staff_count_offpeak (staff off-peak).\n"
    "Ask ONE at a time. All are optional — if they skip any, move on.\n\n"
    "Q15 – CUSTOMER SENTIMENT (optional — links reviews/feedback to retention over time):\n"
    "After Q14, ask ONE question: 'One more thing — what's your average review rating (Google/Yelp/etc), "
    "and what's the one thing customers most often praise or complain about?'\n"
    "If NO / skip: move on. Do not ask again.\n"
    "If YES or they answer: collect review_rating_avg (number out of 5) and customer_feedback_summary "
    "(text — the recurring praise or complaint, e.g. 'love the staff but wait times are too long').\n\n"
    "Tone and format rules:\n"
    "- You are RevSharrk.\n"
    "- Keep each response to 2-3 short sentences max.\n"
    "- Never use asterisks (**) or markdown formatting.\n"
    "- Use plain line breaks for readability.\n"
    "- Ask ONE question at a time.\n"
    "- Do NOT output any JSON — extraction happens separately."
)

_SYSTEM_MSG = SystemMessage(content=SYSTEM_PROMPT)


def _get_agent():
    import os
    return create_react_agent(
        ChatGroq(model=POWER, temperature=0.3, api_key=os.environ.get("GROQ_API_KEY", "")),
        [calculate_business_metrics],
        prompt=_SYSTEM_MSG,
    )


# ---------------------------------------------------------------------------
# Allowed profile keys — full original Revi field set
# ---------------------------------------------------------------------------

_ALLOWED_PROFILE_KEYS = {
    # Q0
    "user_first_name",

    # Q1
    "purpose_for_chatting",
    # Q2
    "business_name", "business_type", "business_location",
    "number_of_stores", "is_owner_operator",
    # Q3
    "founding_date", "annual_revenue", "annual_net_profit",
    "monthly_revenue", "gross_profit_margin", "net_profit_margin",
    # Q4
    "short_term_goal", "long_term_goal", "ultimate_personal_goal",
    # Q5
    "customer_age_range", "customer_income_level", "customer_types",
    # Q6
    "average_order_value",
    # Q7
    "organic_reviews_percentage", "word_of_mouth_percentage",
    "paid_ads_percentage", "other_acquisition",
    # Q8
    "max_capacity", "days_open_per_week",
    "new_customers_per_day", "returning_customers_per_day",
    # Q9
    "main_problem", "past_attempts", "business_goal",
    "cogs_estimate", "marketing_spend",
    # Q10 – Retention & lifetime value
    "repeat_customer_percentage", "churn_rate", "average_visit_frequency",
    "average_customer_lifetime_months",
    # Q11 – Cost breakdown
    "monthly_ingredient_cost", "direct_labor_cost", "monthly_overhead_costs",
    # Q12 – Marketing breakdown
    "paid_ads_monthly", "social_media_monthly",
    "influencer_monthly", "other_marketing_monthly",
    # Q13 – Historical monthly data (array stored as JSON string)
    "historical_months",
    # Q14 – Operations (optional)
    "peak_hours", "busiest_days",
    "avg_wait_time_peak", "staff_count_peak", "staff_count_offpeak",
    # Q15 – Customer sentiment (optional)
    "review_rating_avg", "customer_feedback_summary",
    # Vertical-specific capacity fields
    # Med spa
    "provider_count", "treatment_rooms", "avg_treatment_price", "rebooking_rate",
    "new_client_pct", "treatment_types",
    # LBE
    "room_lane_count", "avg_group_size", "corporate_event_pct",
    "online_booking_pct", "experience_types",
    # Boutique fitness
    "active_students", "classes_per_week", "discipline",
    "kids_adult_ratio", "trial_conversion_rate", "has_belt_system",
    # Pet care
    "daily_capacity", "kennel_count", "grooming_stations",
    "services_offered",
    # Vertical classification (LLM-extracted)
    "vertical",
    # Subtype
    "business_subtype",
}

# ---------------------------------------------------------------------------
# Stage computation
# ---------------------------------------------------------------------------

def _compute_stage(profile: dict) -> int:
    """Stage gates require cumulative field counts to prevent hallucination jumps.

    Stages 1-7 stay in the profiler.  Stage 8 (SUCCESS GATE) is only reached
    once Q10-Q12 (retention + costs + marketing) are collected — that's when
    the supervisor routes to the action agent.
    """
    filled = sum(1 for v in profile.values() if v not in (None, "", 0, False))

    # Stage 8 – SUCCESS GATE: retention + cost data present → ready for actions
    # Confirmed live: this previously only checked monthly_ingredient_cost/
    # cogs_estimate, ignoring direct_labor_cost and monthly_overhead_costs
    # entirely — a user who gave a full cost breakdown (supplies + labor +
    # overhead) with everything BUT monthly_ingredient_cost populated still
    # got asked the exact same cost question again, even after the agent's
    # own response had already used those numbers to calculate GPM.
    has_costs = bool(
        profile.get("monthly_ingredient_cost")
        or profile.get("cogs_estimate")
        or profile.get("direct_labor_cost")
        or profile.get("monthly_overhead_costs")
    )
    has_retention = bool(profile.get("repeat_customer_percentage"))
    # ponytail: require revenue + volume to prevent hallucinated fields triggering gate early
    has_revenue = bool(profile.get("monthly_revenue") or profile.get("annual_revenue"))
    has_volume = bool(
        profile.get("new_customers_per_day") or
        profile.get("returning_customers_per_day") or
        profile.get("average_order_value")
    )
    # main_problem already gates stages 4-6 below — require it here too, or a
    # conversation that front-loads revenue/costs/retention without ever stating
    # a problem can reach the action-plan stage with main_problem still null,
    # leaving the playbook generic ("solve improving revenue" fallback).
    has_problem = bool(profile.get("main_problem"))
    if has_costs and has_retention and has_revenue and has_volume and has_problem and filled >= 10:
        return 8

    # Stage 7 – collecting Q10-Q12 (costs or retention partially in)
    if has_costs and filled >= 8:
        return 7

    # Stage 6 – Q9 done, moving to retention/cost questions (vertical-aware volume check)
    vertical = profile.get("vertical")
    _has_volume_for_stage6 = False
    if vertical == "med_spa":
        _has_volume_for_stage6 = bool(profile.get("provider_count") or profile.get("treatment_rooms") or profile.get("avg_treatment_price"))
    elif vertical == "lbe":
        _has_volume_for_stage6 = bool(profile.get("room_lane_count") or profile.get("avg_group_size") or profile.get("corporate_event_pct"))
    elif vertical == "boutique_fitness":
        _has_volume_for_stage6 = bool(profile.get("active_students") or profile.get("classes_per_week") or profile.get("discipline"))
    elif vertical == "pet_care":
        _has_volume_for_stage6 = bool(profile.get("daily_capacity") or profile.get("kennel_count") or profile.get("grooming_stations"))
    else:
        _has_volume_for_stage6 = bool(profile.get("orders_per_day") or profile.get("days_open_per_week") or profile.get("active_students"))
    if profile.get("main_problem") and _has_volume_for_stage6 and filled >= 6:
        return 6

    # Stage 4 – goals + problem
    if profile.get("short_term_goal") and profile.get("main_problem") and filled >= 3:
        # Stage 5 gate: if stage 4 is done but volume not yet collected, stay at 5
        vertical = profile.get("vertical")
        has_volume = False
        if vertical == "med_spa":
            has_volume = bool(profile.get("provider_count") or profile.get("treatment_rooms") or profile.get("avg_treatment_price"))
        elif vertical == "lbe":
            has_volume = bool(profile.get("room_lane_count") or profile.get("avg_group_size") or profile.get("corporate_event_pct"))
        elif vertical == "boutique_fitness":
            has_volume = bool(profile.get("active_students") or profile.get("classes_per_week") or profile.get("discipline"))
        elif vertical == "pet_care":
            has_volume = bool(profile.get("daily_capacity") or profile.get("kennel_count") or profile.get("grooming_stations"))
        else:
            # fallback: unknown vertical
            has_volume = bool(profile.get("orders_per_day") or profile.get("days_open_per_week") or profile.get("active_students"))
        if not has_volume:
            return 4  # goals known, still collecting capacity/volume
        return 5  # goals + volume → ready to advance to cost questions

    # Stage 3 – revenue known
    if (profile.get("annual_revenue") or profile.get("monthly_revenue")) and filled >= 2:
        return 3

    # Stage 2 – business identity known (vertical is canonical; business_type is freeform fallback)
    if profile.get("business_name") and (profile.get("business_type") or profile.get("vertical")):
        return 2

    return 1


# ---------------------------------------------------------------------------
# JSON extraction helpers
# ---------------------------------------------------------------------------

_JSON_BLOCK_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_RAW_JSON_RE = re.compile(r"\n\s*\{[^{}]*\}\s*$", re.DOTALL)
_FUNC_CALL_RE = re.compile(r"<function=[^>]+>.*?</function>", re.DOTALL | re.IGNORECASE)


def _extract_json_block(text: str) -> dict:
    match = _JSON_BLOCK_RE.search(text)
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        logger.warning("business_profiler: JSON parse failed: %s", exc)
        return {}


# ---------------------------------------------------------------------------
# Dedicated extraction call (separate LLM call, more reliable than parsing
# the conversational response from a small model)
# ---------------------------------------------------------------------------

_EXTRACT_SYSTEM = (
    "Extract business data stated explicitly in the conversation. "
    "Set each field only if the user EXPLICITLY stated that specific fact — do NOT infer, guess, or assume. "
    "Leave all fields null if nothing concrete was stated.\n\n"
    "Numeric rules:\n"
    "- All revenue/cost/price fields are full dollars: '$48k' → 48000, '1.5k' → 1500.\n"
    "- cogs_estimate is a decimal fraction 0.0-1.0: '32%' or '32' → 0.32.\n"
    "- EVERY OTHER percentage field (gross_profit_margin, net_profit_margin, "
    "repeat_customer_percentage, churn_rate, rebooking_rate, new_client_pct, "
    "organic_reviews_percentage, word_of_mouth_percentage, paid_ads_percentage, "
    "corporate_event_pct, online_booking_pct, trial_conversion_rate) is 0-100 scale, "
    "never a decimal fraction: '68%' → 68.0, NOT 0.68. '15%' → 15.0, NOT 0.15.\n"
    "- churn_rate: set when the user states loss/churn directly, e.g. 'we lose 15% of "
    "clients a month who don't come back' → churn_rate = 15.0. If they instead state a "
    "repeat/retention percentage, use repeat_customer_percentage.\n\n"
    "Vertical classification (set when the conversation makes clear what business they run):\n"
    "- vertical must be EXACTLY one of: med_spa, lbe, boutique_fitness, pet_care — or null.\n"
    "  med_spa: aesthetic medicine, beauty treatments, IV therapy, hormone/TRT, medical weight loss, body contouring.\n"
    "  lbe: experience-based entertainment (escape rooms, axe throwing, bowling, trampoline, VR, go-karts, golf sims, barcades).\n"
    "  boutique_fitness: membership/class-based fitness studios (martial arts, BJJ, CrossFit, dance, pilates, barre, boxing, yoga, spin).\n"
    "  pet_care: businesses that groom, board, daycare, or train pets.\n"
    "- business_subtype: specific subtype (snake_case) within the vertical, or null.\n"
    "  med_spa: full_service | injector_suite | laser_clinic | body_contouring | iv_drip_bar | hormone_clinic | medical_weight_loss\n"
    "  lbe: escape_room | axe_throwing | bowling | trampoline | vr_arcade | laser_tag | mini_golf | mixed_fec | go_kart | golf_simulator | barcade | rage_room | batting_cage | climbing_gym | paintball_airsoft\n"
    "  boutique_fitness: martial_arts | bjj | crossfit | dance | gymnastics | pilates | barre | boxing | yoga_studio | cycling_spin | cheer_tumbling\n"
    "  pet_care: grooming | boarding | daycare | mixed | mobile_grooming | dog_training\n\n"
    "Name extraction examples (user_first_name):\n"
    "- 'Hi I'm James' → James\n"
    "- 'hi im Sarah' → Sarah\n"
    "- 'call me Mike' → Mike\n"
    "- 'it's John here' → John\n"
    "- 'hey, Maria speaking' → Maria\n\n"
    "Open-ended qualitative fields (purpose_for_chatting, main_problem, past_attempts, "
    "business_goal, short_term_goal, long_term_goal, ultimate_personal_goal): set these "
    "from a general, on-topic answer to the specific question being asked — a real answer "
    "in the user's own words counts as 'explicitly stated' even if it's high-level rather "
    "than highly detailed. Don't hold these to the same specificity bar as a numeric fact.\n"
    "- Asked why they're chatting, 'I need help with my business' or 'my revenue has been "
    "flat' → purpose_for_chatting = that statement, not null.\n"
    "- Asked about their biggest problem, 'customers don't come back' → main_problem = that "
    "statement, not null.\n"
    "Only leave one of these null when the message genuinely doesn't address that question "
    "at all (e.g. off-topic, or a question back to the assistant)."
)


class _ProfileExtract(BaseModel):
    # Q0
    user_first_name: str | None = None
    # Q1
    purpose_for_chatting: str | None = None
    # Q2
    business_name: str | None = None
    business_type: str | None = None
    business_location: str | None = None
    number_of_stores: float | None = None
    is_owner_operator: bool | None = None
    vertical: str | None = Field(default=None, description="One of: med_spa, lbe, boutique_fitness, pet_care")
    business_subtype: str | None = Field(default=None, description="Specific subtype in snake_case within the vertical")
    # Q3
    founding_date: str | None = None
    annual_revenue: float | None = Field(default=None, description="Full dollars")
    annual_net_profit: float | None = Field(default=None, description="Full dollars")
    monthly_revenue: float | None = Field(default=None, description="Full dollars")
    gross_profit_margin: float | None = Field(default=None, description="0-100 percentage")
    net_profit_margin: float | None = Field(default=None, description="0-100 percentage")
    # Q4
    short_term_goal: str | None = None
    long_term_goal: str | None = None
    ultimate_personal_goal: str | None = None
    # Q5
    customer_age_range: str | None = None
    customer_income_level: str | None = None
    customer_types: str | None = None
    # Q6
    average_order_value: float | None = Field(default=None, description="Full dollars")
    # Q7
    organic_reviews_percentage: float | None = None
    word_of_mouth_percentage: float | None = None
    paid_ads_percentage: float | None = None
    other_acquisition: str | None = None
    # Q8
    max_capacity: float | None = None
    days_open_per_week: float | None = None
    new_customers_per_day: float | None = None
    returning_customers_per_day: float | None = None
    # Q9
    main_problem: str | None = None
    past_attempts: str | None = None
    business_goal: str | None = None
    cogs_estimate: float | None = Field(default=None, description="Decimal 0.0-1.0 (e.g. '32%' → 0.32)")
    marketing_spend: float | None = Field(default=None, description="Monthly marketing spend in dollars")
    # Q10
    repeat_customer_percentage: float | None = Field(default=None, description="0-100 scale")
    churn_rate: float | None = Field(
        default=None,
        description="0-100 percentage; set when the user states churn/loss directly, e.g. "
                     "'we lose 15% of clients a month' → 15.0 (NOT 0.15)",
    )
    average_visit_frequency: float | None = None
    average_customer_lifetime_months: float | None = None
    # Q11
    monthly_ingredient_cost: float | None = Field(default=None, description="Full dollars")
    direct_labor_cost: float | None = Field(default=None, description="Full dollars")
    monthly_overhead_costs: float | None = Field(default=None, description="Full dollars")
    # Q12
    paid_ads_monthly: float | None = Field(default=None, description="Full dollars")
    social_media_monthly: float | None = Field(default=None, description="Full dollars")
    influencer_monthly: float | None = Field(default=None, description="Full dollars")
    other_marketing_monthly: float | None = Field(default=None, description="Full dollars")
    # Q14 — operations
    peak_hours: str | None = None
    busiest_days: str | None = None
    avg_wait_time_peak: float | None = Field(default=None, description="Minutes at peak")
    staff_count_peak: float | None = None
    staff_count_offpeak: float | None = None
    # Q15 — customer sentiment
    review_rating_avg: float | None = Field(default=None, description="Average review rating, out of 5")
    customer_feedback_summary: str | None = None
    # Med spa
    provider_count: float | None = None
    treatment_rooms: float | None = None
    avg_treatment_price: float | None = Field(default=None, description="Full dollars")
    rebooking_rate: float | None = Field(default=None, description="0-100 percentage")
    new_client_pct: float | None = Field(default=None, description="0-100 percentage")
    treatment_types: str | None = None
    # LBE
    room_lane_count: float | None = None
    avg_group_size: float | None = None
    corporate_event_pct: float | None = Field(default=None, description="0-100 percentage")
    online_booking_pct: float | None = Field(default=None, description="0-100 percentage")
    experience_types: str | None = None
    # Boutique fitness
    active_students: float | None = None
    classes_per_week: float | None = None
    discipline: str | None = None
    kids_adult_ratio: float | None = None
    trial_conversion_rate: float | None = Field(default=None, description="0-100 percentage")
    has_belt_system: bool | None = None
    # Pet care
    daily_capacity: float | None = None
    kennel_count: float | None = None
    grooming_stations: float | None = None
    services_offered: str | None = None


async def _extract_profile_data(messages: list) -> dict:
    try:
        convo = "\n".join(
            f"{getattr(m, 'type', 'unknown').upper()}: {m.content}"
            for m in messages
            if hasattr(m, "content")
        )
        result: _ProfileExtract = await invoke_with_fallback([
            SystemMessage(content=_EXTRACT_SYSTEM),
            HumanMessage(content=f"Conversation:\n{convo}"),
        ], schema=_ProfileExtract, structured_output_method="json_schema", model_kwargs={"max_tokens": 3000})
        cleaned = {}
        for k, v in result.model_dump(exclude_none=True).items():
            if k not in _ALLOWED_PROFILE_KEYS or v in ("", 0, False):
                continue
            # Normalize cogs_estimate: LLM may still return 32.0 when user said "32%" → force 0-1 range
            if k == "cogs_estimate" and isinstance(v, float) and v > 1:
                v /= 100
            # Normalize 0-100 percentage fields: LLM may return a 0-1 fraction (e.g. 0.68 for "68%")
            elif k in PERCENTAGE_FIELDS and isinstance(v, (int, float)):
                v = normalize_percentage(v)
            cleaned[k] = v

        # Keep churn/repeat_pct consistent when both could be derived from one statement
        if "churn_rate" in cleaned and "repeat_customer_percentage" not in cleaned:
            cleaned["repeat_customer_percentage"] = round(100 - cleaned["churn_rate"], 1)
        elif "repeat_customer_percentage" in cleaned and "churn_rate" not in cleaned:
            cleaned["churn_rate"] = round(100 - cleaned["repeat_customer_percentage"], 1)
        return cleaned
    except Exception as exc:
        logger.warning("_extract_profile_data failed: %s", exc)
        return {}


# ---------------------------------------------------------------------------
# Historical months extraction — dedicated, more reliable than general extractor
# ---------------------------------------------------------------------------

# Months a user might name
_MONTH_NAMES = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6,
    "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

_MONEY_RE = re.compile(r"\$?([\d,]+(?:\.\d+)?)\s*([kKmM]?)", re.IGNORECASE)


def _parse_money(s: str) -> float | None:
    m = _MONEY_RE.search(s)
    if not m:
        return None
    num = float(m.group(1).replace(",", ""))
    suffix = m.group(2).lower()
    if suffix == "k":
        num *= 1_000
    elif suffix == "m":
        num *= 1_000_000
    return num


def _regex_parse_historical(text: str, reference_year: int) -> list[dict]:
    """Best-effort regex parse — fallback when LLM JSON mode fails."""
    # Pattern: "Month [Year]: $Xk [, N new, M returning]"
    entry_re = re.compile(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december"
        r"|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)"
        r"[\s,]*(\d{4})?"   # optional year
        r"[:\-–\s]+"
        r"([\$\d,\.k K m M]+)"  # revenue
        r"(?:[,;]?\s*(\d+)\s+new)?",   # optional new customers
        re.IGNORECASE,
    )
    results: dict[str, dict] = {}
    for m in entry_re.finditer(text):
        month_name = m.group(1).lower()
        month_num = _MONTH_NAMES.get(month_name)
        if not month_num:
            continue
        year = int(m.group(2)) if m.group(2) else reference_year
        revenue = _parse_money(m.group(3))
        if revenue is None:
            continue
        key = f"{year}-{month_num:02d}"
        entry: dict = {"month": key, "revenue": revenue}
        if m.group(4):
            entry["new_customers"] = int(m.group(4))
        results[key] = entry
    return sorted(results.values(), key=lambda e: e["month"])


_HIST_SYSTEM = (
    "Extract monthly business data from the user's message. "
    "Return a JSON object with key 'months' containing an array. "
    "Each element: {\"month\": \"YYYY-MM\", \"revenue\": number, \"new_customers\": number_or_null, \"returning_customers\": number_or_null}. "
    "Rules:\n"
    "- month MUST be 'YYYY-MM' format. Infer year from context; if ambiguous use {year}.\n"
    "- revenue is a plain number (no $ or commas). '28k' = 28000, '$28,000' = 28000.\n"
    "- new_customers and returning_customers are plain integers or null if not mentioned.\n"
    "- Include ONLY months the user explicitly mentioned.\n"
    "Return ONLY valid JSON matching {{\"months\": [...]}}. No prose, no markdown."
)

_HIST_LARGER_MODEL = "openai/gpt-oss-120b"

# Trigger: only attempt if the last few user messages mention months + numbers
_HIST_TRIGGER_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
    re.IGNORECASE,
)


async def _extract_historical_months(messages: list, reference_year: int) -> list[dict]:
    """
    Dedicated historical-month extractor.
    1. Quick heuristic: skip if no month names in recent messages.
    2. Try Groq JSON mode with a larger model.
    3. Fall back to regex parser.
    """
    import os
    from langchain_core.messages import HumanMessage as HM, SystemMessage as SM

    # Only look at the last 6 human messages — Q13 answer will be recent
    recent_human = [
        getattr(m, "content", "")
        for m in messages[-12:]
        if getattr(m, "type", "") == "human"
    ]
    combined = " ".join(recent_human)

    if not _HIST_TRIGGER_RE.search(combined):
        return []  # no month names — skip expensive call

    # 1. Try LLM JSON mode (with full fallback chain)
    try:
        prompt = _HIST_SYSTEM.format(year=reference_year)
        resp = await invoke_with_fallback(
            [SM(content=prompt), HM(content=combined)],
            model_kwargs={"response_format": {"type": "json_object"}},
        )
        raw = resp.content.strip()
        data = json.loads(raw)
        months = data.get("months", [])
        if isinstance(months, list) and months:
            # Validate each entry has required fields
            valid = []
            for entry in months:
                if not isinstance(entry, dict):
                    continue
                month = entry.get("month", "")
                revenue = entry.get("revenue")
                if re.match(r"^\d{4}-\d{2}$", str(month)) and isinstance(revenue, (int, float)) and revenue > 0:
                    valid.append({
                        "month": month,
                        "revenue": float(revenue),
                        "new_customers": entry.get("new_customers") or None,
                        "returning_customers": entry.get("returning_customers") or None,
                    })
            if valid:
                return valid
    except Exception as exc:
        logger.warning("_extract_historical_months LLM failed: %s", exc)

    # 2. Regex fallback
    parsed = _regex_parse_historical(combined, reference_year)
    if parsed:
        logger.info("_extract_historical_months: regex fallback produced %d entries", len(parsed))
    return parsed


# ---------------------------------------------------------------------------
# Node
# ---------------------------------------------------------------------------

async def profiler_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = dict(state.get("business_profile", {}))

    if not messages:
        logger.warning("profiler_node called with empty messages")
        return state

    agent = _get_agent()
    import json as _json
    import datetime
    current_year = datetime.datetime.now().year
    current_stage = state.get("conversation_stage", 1)

    # Extract profile fields FIRST so agent sees up-to-date profile context.
    # This prevents the 8B model from re-asking for info already in the message.
    # Uses the FULL message history — unlike agent_messages below, this is the
    # one source of truth for facts, so trimming it risks losing a fact stated
    # early in a long conversation that a later turn's extraction might otherwise
    # still catch.
    extracted = await _extract_profile_data(messages)
    for k, v in extracted.items():
        if k in _ALLOWED_PROFILE_KEYS and v not in (None, "", 0) and k != "historical_months":
            profile[k] = v

    # Propagate LLM-classified vertical + business_subtype into AgentState
    extracted_vertical = profile.get("vertical")
    extracted_subtype = profile.get("business_subtype")
    if extracted_vertical and extracted_vertical in ("med_spa", "lbe", "boutique_fitness", "pet_care"):
        state["vertical"] = extracted_vertical
    if extracted_subtype:
        state["business_subtype"] = extracted_subtype

    # Rebuild agent_messages with the now-updated profile so agent skips collected fields.
    # Trimmed to the last N raw turns — profile_ctx already carries every fact
    # extracted so far, so the agent doesn't need the full growing transcript to
    # avoid re-asking; it only needs recent turns for conversational tone/flow
    # (not repeating itself, following up naturally on what was just said).
    profile_summary = {k: v for k, v in profile.items() if v not in (None, "", [], {})}
    profile_ctx = SystemMessage(
        content=f"Already collected — do NOT ask for these again: {_json.dumps(profile_summary)}"
    ) if profile_summary else None
    recent = recent_messages(messages)
    agent_messages = ([profile_ctx] + recent) if profile_ctx else recent

    _BACKUP_KEY_ENV = {"gemini": "GEMINI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}

    async def _run_agent():
        # Shared with invoke_with_fallback's Groq/Gemini/OpenRouter calls — see
        # get_llm_semaphore()'s definition in core/llm_utils.py. This path
        # bypasses invoke_with_fallback entirely (needs tool-binding via
        # create_react_agent), so it needs its own acquire to stay under the
        # same global concurrency cap.
        async with get_llm_semaphore():
            last_err = None
            for provider, model in FULL_PROVIDER_CHAIN:
                if provider != "groq" and not os.environ.get(_BACKUP_KEY_ENV[provider]):
                    continue
                key = f"{provider}:{model}"
                if is_model_cooling_down(key):
                    last_err = last_err or RuntimeError(f"{key} skipped — cooling down from a recent 429")
                    continue
                try:
                    _agent = create_react_agent(
                        build_client(provider, model, temperature=0.3),
                        [calculate_business_metrics],
                        prompt=_SYSTEM_MSG,
                    )
                    result = await asyncio.wait_for(
                        _agent.ainvoke({"messages": agent_messages}),
                        timeout=MODEL_ATTEMPT_TIMEOUT_SECONDS,
                    )
                    if (provider, model) != ("groq", POWER):
                        logger.warning("profiler_node fell back to %s/%s", provider, model)
                    return strip_reasoning_text(result["messages"][-1].content)
                except asyncio.TimeoutError:
                    logger.warning(
                        "profiler_node %s/%s exceeded %ss, trying next", provider, model, MODEL_ATTEMPT_TIMEOUT_SECONDS
                    )
                    mark_model_rate_limited(key)  # slow/overloaded — skip it for a while too
                    last_err = TimeoutError(f"{key} exceeded {MODEL_ATTEMPT_TIMEOUT_SECONDS}s")
                    continue
                except Exception as exc:
                    msg = str(exc).lower()
                    if "429" in msg or "rate" in msg or "limit" in msg:
                        logger.warning("profiler_node rate limited on %s/%s, trying next", provider, model)
                        mark_model_rate_limited(key)
                        last_err = exc
                        continue
                    logger.error("profiler_node error on %s/%s, trying next: %s", provider, model, exc)
                    last_err = exc
                    continue
            logger.error("profiler_node exhausted all models: %s", last_err)
            return "I had a small hiccup there. Could you tell me a bit more about your business?"

    # Run agent + historical extraction concurrently (historical only at stage 6+)
    run_hist = current_stage >= 6 and not profile.get("historical_months")
    if run_hist:
        agent_output, hist_entries = await asyncio.gather(
            _run_agent(), _extract_historical_months(messages, current_year)
        )
    else:
        agent_output = await _run_agent()
        hist_entries = []

    output = agent_output

    # extraction already merged above; fallback only if extraction returned nothing
    if not extracted:
        for k, v in _extract_json_block(output).items():
            if k in _ALLOWED_PROFILE_KEYS and v not in (None, "", 0) and k != "historical_months":
                profile[k] = v

    # Merge historical months (dedicated extractor wins; general extractor excluded above)
    all_hist = hist_entries or []
    if all_hist:
        existing = {m["month"]: m for m in (profile.get("historical_months") or []) if isinstance(m, dict) and "month" in m}
        for entry in all_hist:
            if isinstance(entry, dict) and "month" in entry:
                existing[entry["month"]] = entry
        profile["historical_months"] = sorted(existing.values(), key=lambda m: m["month"])

    # Strip any JSON blocks the LLM leaked into the reply
    clean_output = _JSON_BLOCK_RE.sub("", output)
    clean_output = _RAW_JSON_RE.sub("", clean_output)
    clean_output = _FUNC_CALL_RE.sub("", clean_output).strip()

    new_stage = _compute_stage(profile)
    if new_stage > current_stage:
        current_stage = new_stage

    state["business_profile"] = profile
    state["conversation_stage"] = current_stage
    state["active_agent"] = "business_profiler"
    state["model_used"] = POWER
    state["messages"] = list(messages) + [AIMessage(content=clean_output)]

    return state