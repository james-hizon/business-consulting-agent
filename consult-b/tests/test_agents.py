"""Tests for the Consult-B LangGraph multi-agent system.

Test strategy:
- Unit tests for all pure/deterministic functions (routing, stage computation,
  JSON parsing, profile formatting) — no LLM calls.
- Integration tests for node functions patch _get_agent and _extract_profile_data
  so no real network calls are made.
- All tests are async (pytest-asyncio, asyncio_mode = "auto" in pyproject.toml).
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(**overrides) -> dict:
    """Return a minimal valid AgentState dict for use in tests."""
    base = {
        "messages": [],
        "session_id": "test-session-123",
        "user_id": None,
        "business_profile": {},
        "conversation_stage": 1,
        "active_agent": "",
        "report": None,
        "cache_hit": False,
        "model_used": "",
        "trace_id": "",
        "iteration_count": 0,
        "escalate": False,
        "error": None,
        "routing_intent": None,
        "pending_checkin": None,
        "action_follow_up_step": 0,
        "vertical": None,
        "business_subtype": None,
        "is_subscribed": False,
    }
    base.update(overrides)
    return base


# ===========================================================================
# SUPERVISOR ROUTING TESTS
# ===========================================================================


class TestRouteFromSupervisor:
    """Unit tests for supervisor.route_from_supervisor — pure function, no LLM."""

    def test_routes_stage_1_to_profiler(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=1)
        assert route_from_supervisor(state) == "business_profiler"

    def test_routes_stage_3_to_profiler(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=3)
        assert route_from_supervisor(state) == "business_profiler"

    def test_routes_stage_7_to_profiler(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=7)
        assert route_from_supervisor(state) == "business_profiler"

    def test_routes_stage_8_to_reporter(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=8)
        assert route_from_supervisor(state) == "business_reporter"

    def test_routes_stage_9_to_classifier_when_subscribed(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=9, is_subscribed=True)
        assert route_from_supervisor(state) == "classifier"

    def test_routes_stage_11_to_classifier_when_subscribed(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=11, is_subscribed=True)
        assert route_from_supervisor(state) == "classifier"

    def test_routes_stage_9_to_classifier_when_free_and_playbook_not_yet_delivered(self):
        """Free users still working toward their one free playbook (no playbook stored yet)
        must reach the classifier — this is what lets rag_action_agent's Q&A + final
        recommendation run without hitting the paywall."""
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=9, is_subscribed=False, business_profile={})
        assert route_from_supervisor(state) == "classifier"

    def test_routes_stage_11_to_classifier_when_free_and_playbook_not_yet_delivered(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=11, is_subscribed=False, business_profile={})
        assert route_from_supervisor(state) == "classifier"

    def test_routes_to_payment_required_once_free_playbook_delivered(self):
        """Once business_profile['playbook'] exists, the free allotment is spent —
        any further request (trend analysis, more chat, revised plans) hits the paywall."""
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11,
            is_subscribed=False,
            business_profile={"playbook": {"action_name": "Raise prices"}},
        )
        assert route_from_supervisor(state) == "payment_required"

    def test_subscribed_user_bypasses_playbook_check(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11,
            is_subscribed=True,
            business_profile={"playbook": {"action_name": "Raise prices"}},
        )
        assert route_from_supervisor(state) == "classifier"


    def test_routes_to_error_handler_when_max_iterations_exceeded(self):
        from agents.supervisor import MAX_ITERATIONS, route_from_supervisor

        state = _make_state(conversation_stage=1, iteration_count=MAX_ITERATIONS)
        assert route_from_supervisor(state) == "error_handler"

    def test_pending_checkin_overrides_routing(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=5, pending_checkin="monthly")
        assert route_from_supervisor(state) == "checkin_agent"

    def test_goodbye_intent_returns_END(self):
        from langgraph.graph import END
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=5, routing_intent="_GOODBYE")
        assert route_from_supervisor(state) == END

    def test_checkin_escape_intent_returns_END(self):
        from langgraph.graph import END
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11, pending_checkin="monthly", routing_intent="_CHECKIN_ESCAPE"
        )
        assert route_from_supervisor(state) == END

    def test_cancellation_step_in_progress_overrides_routing(self):
        """cancellation_step > 0 continues the flow regardless of stage,
        mirroring pending_checkin's priority."""
        from agents.supervisor import route_from_supervisor

        state = _make_state(conversation_stage=11, cancellation_step=2)
        assert route_from_supervisor(state) == "cancellation_agent"

    def test_fresh_cancel_intent_routes_to_cancellation_agent(self):
        """Regression: cancellation_agent.py had a full reason-capture/save-
        attempt flow that was never wired in — 'cancel my subscription' used
        to fall through to the generic SUPPORT escalation response instead."""
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11,
            messages=[HumanMessage(content="I want to cancel my subscription")],
        )
        assert route_from_supervisor(state) == "cancellation_agent"

    def test_cancel_intent_does_not_hijack_pending_checkin(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11,
            pending_checkin="monthly",
            messages=[HumanMessage(content="cancel my subscription")],
        )
        assert route_from_supervisor(state) == "checkin_agent"

    def test_cancel_intent_does_not_hijack_mid_action_followup(self):
        from agents.supervisor import route_from_supervisor

        state = _make_state(
            conversation_stage=11,
            is_subscribed=False,
            business_profile={},
            action_follow_up_step=1,
            messages=[HumanMessage(content="cancel my subscription")],
        )
        assert route_from_supervisor(state) == "classifier"


class TestRouteFromClassifier:
    """Unit tests for supervisor.route_from_classifier — pure function, no LLM."""

    def test_routes_metrics_query(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="METRICS_QUERY")
        assert route_from_classifier(state) == "metrics_analysis_agent"

    def test_routes_action_request(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="ACTION_REQUEST")
        assert route_from_classifier(state) == "rag_action_agent"

    def test_routes_data_update(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="DATA_UPDATE")
        assert route_from_classifier(state) == "data_update_agent"

    def test_routes_support(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="SUPPORT")
        assert route_from_classifier(state) == "customer_support"

    def test_unknown_intent_defaults_to_support(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="UNKNOWN_GARBAGE")
        assert route_from_classifier(state) == "customer_support"

    def test_mid_followup_bypasses_classifier(self):
        """action_follow_up_step=1 or 2 goes directly to rag without classifier decision."""
        from agents.supervisor import route_from_classifier

        # step 1
        state = _make_state(routing_intent="SUPPORT", action_follow_up_step=1)
        assert route_from_classifier(state) == "rag_action_agent"

        # step 2
        state["action_follow_up_step"] = 2
        assert route_from_classifier(state) == "rag_action_agent"

    def test_followup_step_3_respects_intent(self):
        from agents.supervisor import route_from_classifier

        state = _make_state(routing_intent="METRICS_QUERY", action_follow_up_step=3)
        assert route_from_classifier(state) == "metrics_analysis_agent"

    def test_mid_followup_with_question_respects_classifier_intent(self):
        """Regression: a real question asked mid-followup ("wait, why is my
        gpm at 55%? And why do i need to fix my churn rate, first?") was
        previously swallowed by the unconditional bypass — classifier_node
        correctly classified it, but route_from_classifier discarded that
        and forced rag_action_agent anyway, which silently skipped the
        question and jumped straight to generating the full action plan.
        A "?" in the message must fall through to the classifier's intent."""
        from agents.supervisor import route_from_classifier

        state = _make_state(
            routing_intent="SUPPORT",
            action_follow_up_step=1,
            messages=[HumanMessage(content="wait, why is my gpm at 55%? And why do i need to fix my churn rate, first?")],
        )
        assert route_from_classifier(state) == "customer_support"

        state["routing_intent"] = "METRICS_QUERY"
        assert route_from_classifier(state) == "metrics_analysis_agent"


class TestSupervisorNode:
    """Unit tests for supervisor.supervisor_node."""

    async def test_increments_iteration_count(self):
        from agents.supervisor import supervisor_node

        state = _make_state(iteration_count=3, messages=[HumanMessage(content="hello")])
        result = await supervisor_node(state)
        assert result["iteration_count"] == 4

    async def test_assigns_trace_id_when_missing(self):
        from agents.supervisor import supervisor_node

        state = _make_state(trace_id="", messages=[HumanMessage(content="hello")])
        result = await supervisor_node(state)
        assert result["trace_id"] != ""
        assert len(result["trace_id"]) == 36  # UUID4 string length

    async def test_preserves_existing_trace_id(self):
        from agents.supervisor import supervisor_node

        existing_id = "aaaabbbb-cccc-dddd-eeee-ffffaaaabbbb"
        state = _make_state(trace_id=existing_id, messages=[HumanMessage(content="hello")])
        result = await supervisor_node(state)
        assert result["trace_id"] == existing_id

    async def test_no_free_checkin_for_lapsed_subscriber(self):
        """An overdue checkin_schedule must not grant check-in access once is_subscribed is False —
        otherwise a cancelled subscriber keeps getting free ongoing tracking forever."""
        from agents.supervisor import supervisor_node

        profile = {
            "follow_up": {"state": "ACTIVE"},
            "checkin_schedule": {"last_monthly_date": "2020-01-01"},
        }
        state = _make_state(
            conversation_stage=11,
            is_subscribed=False,
            business_profile=profile,
            messages=[HumanMessage(content="hi")],
        )
        result = await supervisor_node(state)
        assert not result.get("pending_checkin")

    async def test_checkin_escape_hatch_for_non_cancellation_request(self):
        """A non-cancellation escape phrase (e.g. asking for a human) pauses the
        check-in with a generic reply and preserves state so it resumes later."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            pending_checkin="monthly",
            checkin_step=1,
            checkin_data={"_p_revenue": 52000.0},
            messages=[HumanMessage(content="can I talk to a human")],
        )
        result = await supervisor_node(state)

        assert result["routing_intent"] == "_CHECKIN_ESCAPE"
        assert result["escalate"] is True
        # Check-in state must survive untouched so it resumes correctly later
        assert result["pending_checkin"] == "monthly"
        assert result["checkin_step"] == 1
        assert result["checkin_data"] == {"_p_revenue": 52000.0}

    async def test_checkin_escape_hatch_for_cancellation_request_reaches_cancellation_agent(self):
        """Regression: a cancellation-specific phrase mid-check-in must abandon
        the pending check-in and route to cancellation_agent's full
        reason-capture flow — not the generic pause reply (that's a dead end
        for cancellation, since route_from_supervisor's cancellation branch
        requires pending_checkin to be unset), and not get silently re-trapped
        by the periodic check-in re-arm below if the schedule is still overdue."""
        from agents.supervisor import route_from_supervisor, supervisor_node

        state = _make_state(
            pending_checkin="monthly",
            checkin_step=1,
            checkin_data={"_p_revenue": 52000.0},
            messages=[HumanMessage(content="can I cancel my subscription")],
            conversation_stage=11,
            is_subscribed=True,
            business_profile={"checkin_schedule": {"last_monthly_date": "2020-01-01"}, "follow_up": {"state": "ACTIVE"}},
        )
        result = await supervisor_node(state)

        assert result["pending_checkin"] is None
        assert result["checkin_step"] == 0
        assert result["checkin_data"] == {}
        assert route_from_supervisor(result) == "cancellation_agent"

    async def test_checkin_escape_hatch_does_not_fire_for_normal_answers(self):
        """A plain numeric check-in answer must not be misdetected as an escape."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            pending_checkin="monthly",
            checkin_step=1,
            messages=[HumanMessage(content="$52,000")],
        )
        result = await supervisor_node(state)

        assert result.get("routing_intent") != "_CHECKIN_ESCAPE"


class TestPaymentRequiredNode:
    """Unit tests for supervisor.payment_required_node."""

    async def test_appends_paywall_message_and_sets_flag(self):
        from agents.supervisor import payment_required_node

        state = _make_state(conversation_stage=9, messages=[HumanMessage(content="give me the plan")])
        result = await payment_required_node(state)
        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "Pro" in last_msg.content
        assert result["paywall_triggered"] is True


class TestErrorNode:
    """Unit tests for supervisor.error_node."""

    async def test_appends_escalation_message(self):
        from agents.supervisor import error_node

        state = _make_state(messages=[HumanMessage(content="hello")])
        result = await error_node(state)
        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "support team" in last_msg.content.lower()

    async def test_sets_escalate_true(self):
        from agents.supervisor import error_node

        state = _make_state()
        result = await error_node(state)
        assert result["escalate"] is True

    async def test_sets_error_field(self):
        from agents.supervisor import error_node

        state = _make_state()
        result = await error_node(state)
        assert result["error"] == "max_iterations_exceeded"


# ===========================================================================
# BUSINESS PROFILER TESTS
# ===========================================================================


class TestComputeStage:
    """Unit tests for business_profiler._compute_stage — pure function."""

    def test_stage_1_when_empty_profile(self):
        from agents.business_profiler import _compute_stage

        assert _compute_stage({}) == 1

    def test_stage_2_when_business_name_and_type_present(self):
        from agents.business_profiler import _compute_stage

        assert _compute_stage({"business_name": "Glow Spa", "business_type": "med spa"}) == 2

    def test_stage_2_when_business_name_and_vertical_present(self):
        """vertical is canonical — should satisfy stage 2 gate even without freeform business_type."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({"business_name": "Glow Pilates", "vertical": "boutique_fitness"}) == 2

    def test_stage_3_when_revenue_present(self):
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_name": "Glow Spa",
            "business_type": "med spa",
            "monthly_revenue": 30000,
        }) == 3

    def test_stage_4_when_goals_present_but_no_vertical_volume(self):
        """Goals known but no vertical-specific capacity field → stage 4."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_type": "escape room",
            "monthly_revenue": 20000,
            "short_term_goal": "increase bookings",
            "main_problem": "low weekday traffic",
            "vertical": "lbe",
        }) == 4

    def test_stage_5_when_med_spa_volume_present(self):
        """Med spa with provider_count and <6 total fields → stage 5 (not yet to 6)."""
        from agents.business_profiler import _compute_stage

        # 5 fields: business_type, short_term_goal, main_problem, vertical, provider_count
        # No monthly_revenue → stage 3 check won't trigger; filled=5 < 6 → stage 6 won't trigger
        assert _compute_stage({
            "business_type": "med spa",
            "short_term_goal": "grow revenue",
            "main_problem": "retention",
            "vertical": "med_spa",
            "provider_count": 3,
        }) == 5

    def test_stage_6_when_med_spa_volume_and_six_fields_present(self):
        """Med spa with 6+ filled fields + main_problem + volume → stage 6."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_type": "med spa",
            "monthly_revenue": 30000,
            "short_term_goal": "grow revenue",
            "main_problem": "retention",
            "vertical": "med_spa",
            "provider_count": 3,
        }) == 6

    def test_stage_5_when_lbe_volume_present(self):
        """LBE with room_lane_count and <6 fields → stage 5."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_type": "escape room",
            "short_term_goal": "grow bookings",
            "main_problem": "low weekday traffic",
            "vertical": "lbe",
            "room_lane_count": 5,
        }) == 5

    def test_stage_5_when_boutique_fitness_volume_present(self):
        """Boutique fitness with active_students and <6 fields → stage 5."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_type": "pilates studio",
            "short_term_goal": "grow members",
            "main_problem": "trial conversion",
            "vertical": "boutique_fitness",
            "active_students": 40,
        }) == 5

    def test_stage_5_when_pet_care_volume_present(self):
        """Pet care with daily_capacity and <6 fields → stage 5."""
        from agents.business_profiler import _compute_stage

        assert _compute_stage({
            "business_type": "dog grooming",
            "short_term_goal": "more clients",
            "main_problem": "retention",
            "vertical": "pet_care",
            "daily_capacity": 10,
        }) == 5

    def test_stage_4_not_5_when_volume_missing_for_med_spa(self):
        """Stage must not advance past 4 if med_spa volume fields absent."""
        from agents.business_profiler import _compute_stage

        result = _compute_stage({
            "business_type": "med spa",
            "short_term_goal": "grow",
            "main_problem": "retention",
            "vertical": "med_spa",
        })
        assert result == 4

    def test_stage_8_requires_main_problem(self):
        """Regression: a conversation that front-loads revenue/costs/retention/volume
        without ever stating the main problem must not reach the SUCCESS GATE — it
        used to, leaving main_problem null and the eventual playbook generic."""
        from agents.business_profiler import _compute_stage

        base = {
            "business_type": "med spa",
            "short_term_goal": "grow revenue",
            "vertical": "med_spa",
            "monthly_revenue": 48000,
            "cogs_estimate": 0.32,
            "repeat_customer_percentage": 62,
            "new_customers_per_day": 5,
            "provider_count": 3,
            "treatment_rooms": 4,
        }
        assert _compute_stage(base) < 8

        with_problem = {**base, "main_problem": "leaving money on the table"}
        assert _compute_stage(with_problem) == 8

    def test_stage_8_reachable_via_labor_or_overhead_alone(self):
        """Regression: has_costs previously only checked monthly_ingredient_cost
        and cogs_estimate, ignoring direct_labor_cost and monthly_overhead_costs
        entirely. A user who gave a full cost breakdown (supplies + labor +
        overhead) for a non-food vertical — where "ingredient" doesn't map
        naturally (e.g. an entertainment venue's "track maintenance and
        supplies") — could have direct_labor_cost/monthly_overhead_costs
        correctly extracted while monthly_ingredient_cost/cogs_estimate stayed
        null, and still get asked the same cost question again."""
        from agents.business_profiler import _compute_stage

        base = {
            "business_type": "go-kart venue",
            "short_term_goal": "grow revenue",
            "vertical": "lbe",
            "monthly_revenue": 85000,
            "repeat_customer_percentage": 25,
            "new_customers_per_day": 60,
            "main_problem": "low repeat visits",
            "room_lane_count": 3,
            "avg_group_size": 5,
        }
        assert _compute_stage(base) < 8  # no cost data at all yet

        labor_only = {**base, "direct_labor_cost": 24000}
        assert _compute_stage(labor_only) == 8

        overhead_only = {**base, "monthly_overhead_costs": 8500}
        assert _compute_stage(overhead_only) == 8


class TestExtractJsonBlock:
    """Unit tests for business_profiler._extract_json_block — pure function."""

    def test_extracts_valid_json(self):
        from agents.business_profiler import _extract_json_block

        text = 'Hello!\n```json\n{"business_type": "med spa", "monthly_revenue": 30000}\n```'
        result = _extract_json_block(text)
        assert result == {"business_type": "med spa", "monthly_revenue": 30000}

    def test_returns_empty_dict_when_no_block(self):
        from agents.business_profiler import _extract_json_block

        assert _extract_json_block("No JSON here.") == {}

    def test_returns_empty_dict_on_malformed_json(self):
        from agents.business_profiler import _extract_json_block

        assert _extract_json_block("```json\n{bad json\n```") == {}

    def test_handles_multiline_json(self):
        from agents.business_profiler import _extract_json_block

        text = 'Text.\n```json\n{\n  "vertical": "med_spa",\n  "provider_count": 3\n}\n```'
        result = _extract_json_block(text)
        assert result["vertical"] == "med_spa"
        assert result["provider_count"] == 3


class TestProfilerNode:
    """Integration tests for business_profiler.profiler_node with mocked LLM."""

    async def test_appends_ai_message(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={
            "messages": [AIMessage(content="What type of med spa do you run?")]
        })

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock, return_value={}):

            state = _make_state(messages=[HumanMessage(content="Hi, I run a med spa")])
            result = await profiler_node(state)

        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)

    async def test_updates_business_profile_from_extraction(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={
            "messages": [AIMessage(content="Great, a med spa!")]
        })

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock,
                   return_value={"business_type": "med spa", "monthly_revenue": 30000, "vertical": "med_spa"}):

            state = _make_state(messages=[HumanMessage(content="I run a med spa making $30k/month")])
            result = await profiler_node(state)

        assert result["business_profile"].get("business_type") == "med spa"
        assert result["business_profile"].get("monthly_revenue") == 30000

    async def test_stage_advances_when_vertical_known(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={
            "messages": [AIMessage(content="Got it.")]
        })

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock,
                   return_value={"business_name": "Glow", "business_type": "med spa"}):

            state = _make_state(messages=[HumanMessage(content="I own a med spa")], conversation_stage=1)
            result = await profiler_node(state)

        assert result["conversation_stage"] >= 2

    async def test_stage_never_regresses(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={"messages": [AIMessage(content="Tell me more.")]})

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock, return_value={}):

            state = _make_state(
                messages=[HumanMessage(content="Yes")],
                conversation_stage=3,
                business_profile={"business_type": "med spa", "monthly_revenue": 30000},
            )
            result = await profiler_node(state)

        assert result["conversation_stage"] >= 3

    async def test_sets_active_agent(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={"messages": [AIMessage(content="Hello!")]})

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock, return_value={}):

            state = _make_state(messages=[HumanMessage(content="Hi")])
            result = await profiler_node(state)

        assert result["active_agent"] == "business_profiler"

    async def test_ignores_disallowed_keys(self):
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={"messages": [AIMessage(content="Got it.")]})

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock,
                   return_value={"business_type": "med spa", "evil_key": "hack"}):

            state = _make_state(messages=[HumanMessage(content="I run a med spa")])
            result = await profiler_node(state)

        assert "evil_key" not in result["business_profile"]
        assert result["business_profile"].get("business_type") == "med spa"

    async def test_subtype_propagated_to_state(self):
        """business_subtype extracted by profiler should flow into AgentState top-level."""
        from agents.business_profiler import profiler_node

        mock_agent = MagicMock()
        mock_agent.ainvoke = AsyncMock(return_value={"messages": [AIMessage(content="Great.")]})

        with patch("agents.business_profiler._get_agent", return_value=mock_agent), \
             patch("agents.business_profiler._extract_profile_data", new_callable=AsyncMock,
                   return_value={"vertical": "med_spa", "business_subtype": "injector_suite"}):

            state = _make_state(messages=[HumanMessage(content="I run an injector suite")])
            result = await profiler_node(state)

        assert result.get("business_subtype") == "injector_suite"
        assert result.get("vertical") == "med_spa"


# ===========================================================================
# RAG ACTION AGENT TESTS
# ===========================================================================


class TestFormatPlaybook:
    """Unit tests for rag_action_agent._format_playbook — pure function.

    Regression: the header used to read "Your 3-Step Playbook to reach Fix
    Profitability and solve improving revenue:" — grammatically broken because
    ladder-step names are already imperative labels ("reach Fix Profitability"
    doesn't parse) and the generic main_problem fallback ("improving revenue")
    doesn't work as the object of "solve" either. Every ladder-step name is a
    verb phrase ("Fix X", "Optimize X", "Refine X", "Maximize X", ...), so
    lowercased after "to" it reads as a natural infinitive for all of them —
    "Your 3-Step Playbook to fix profitability:".
    """

    def _playbook(self):
        from agents.rag_action_agent import _Playbook

        return _Playbook(
            action_name="launch high-margin treatment bundles",
            why_this_action="Bundles raise average order value without discounting.",
            steps=["Step one.", "Step two.", "Step three."],
            expected_result="Bundles launched → higher AOV → Net Profit improves",
        )

    def test_header_omits_broken_solve_clause_for_generic_fallback(self):
        from agents.rag_action_agent import _format_playbook

        result = _format_playbook(self._playbook(), "Glow Aesthetics", "Fix Profitability", "improving revenue")
        assert "solve improving revenue" not in result
        assert "reach Fix Profitability" not in result
        assert "Your 3-Step Playbook to fix profitability:" in result

    def test_header_includes_real_main_problem_naturally(self):
        from agents.rag_action_agent import _format_playbook

        result = _format_playbook(
            self._playbook(), "Glow Aesthetics", "Fix Retention Crisis", "leaving money on the table",
        )
        assert "Your 3-Step Playbook to fix retention crisis — built to tackle leaving money on the table:" in result


class TestPlaybookContext:
    """Unit tests for rag_action_agent._playbook_context — pure function.

    Cost-control regression: this replaced inlining all 4 verticals + ~30
    subtypes into every single playbook-generation call (measured: 65% of
    the prompt, ~1600 of ~2470 tokens) with a runtime lookup that includes
    only the relevant vertical + subtype. Must never silently drop guidance
    when vertical isn't yet known — that's the one case where full content
    is still required, same as the old always-inclusive behavior.
    """

    def test_known_vertical_and_subtype_includes_only_that_slice(self):
        from agents.rag_action_agent import _playbook_context

        result = _playbook_context("med_spa", "laser_clinic")
        assert "package-based upsells" in result  # laser_clinic's own guidance
        assert "$99/mo" not in result  # full_service subtype's guidance — must be excluded
        assert "axe throwing" not in result  # a different vertical entirely — must be excluded

    def test_known_vertical_without_subtype_includes_only_vertical_block(self):
        from agents.rag_action_agent import _playbook_context

        result = _playbook_context("pet_care", "")
        assert "holiday boarding pre-sales" in result  # pet_care vertical guidance
        assert "SUBTYPE-SPECIFIC" not in result  # no subtype known — section omitted, not guessed
        assert "escape rooms" not in result  # a different vertical — must be excluded

    def test_unknown_vertical_falls_back_to_full_content(self):
        from agents.rag_action_agent import _playbook_context

        result = _playbook_context("", "")
        # Every vertical's guidance must still be present — never silently drop coverage
        assert "Med spa" in result
        assert "LBE" in result
        assert "Boutique fitness" in result
        assert "Pet care" in result
        assert "laser_clinic" in result

    def test_case_insensitive_vertical_and_subtype_lookup(self):
        from agents.rag_action_agent import _playbook_context

        result = _playbook_context("MED_SPA", "LASER_CLINIC")
        assert "package-based upsells" in result


class TestFormatProfile:
    """Unit tests for rag_action_agent._format_profile — pure function."""

    def test_empty_profile_returns_no_data_message(self):
        from agents.rag_action_agent import _format_profile

        result = _format_profile({})
        assert "No profile data" in result

    def test_formats_med_spa_vertical_fields(self):
        from agents.rag_action_agent import _format_profile

        profile = {
            "vertical": "med_spa",
            "monthly_revenue": 30000,
            "provider_count": 3,
            "rebooking_rate": 45,
        }
        result = _format_profile(profile)
        assert "30000" in result or "30,000" in result
        assert "3" in result

    def test_formats_lbe_vertical_fields(self):
        from agents.rag_action_agent import _format_profile

        profile = {
            "vertical": "lbe",
            "monthly_revenue": 25000,
            "room_lane_count": 6,
            "avg_group_size": 8,
        }
        result = _format_profile(profile)
        assert "6" in result
        assert "8" in result

    def test_skips_none_values(self):
        from agents.rag_action_agent import _format_profile

        profile = {"business_type": "med spa", "monthly_revenue": None}
        result = _format_profile(profile)
        assert "None" not in result
        assert "med spa" in result

    def test_skips_empty_string_values(self):
        from agents.rag_action_agent import _format_profile

        profile = {"business_type": "", "monthly_revenue": 50000}
        result = _format_profile(profile)
        assert "50000" in result  # monthly_revenue is in universal fields

    def test_no_restaurant_fields_in_output(self):
        """Restaurant-legacy fields must not appear in formatted output."""
        from agents.rag_action_agent import _format_profile

        profile = {
            "vertical": "med_spa",
            "monthly_revenue": 30000,
            "average_food_price": 15,  # should be ignored
            "dine_in_percentage": 60,  # should be ignored
        }
        result = _format_profile(profile)
        assert "food price" not in result.lower()
        assert "dine" not in result.lower()

    def test_repeat_customer_percentage_key(self):
        """repeat_customer_percentage must be recognized (not repeat_visit_rate)."""
        from agents.rag_action_agent import _format_profile

        profile = {
            "vertical": "pet_care",
            "repeat_customer_percentage": 65,
        }
        result = _format_profile(profile)
        assert "65" in result

    def test_includes_review_rating_and_feedback(self):
        """review_rating_avg / customer_feedback_summary must reach the action-playbook context."""
        from agents.rag_action_agent import _format_profile

        profile = {
            "vertical": "med_spa",
            "review_rating_avg": 3.2,
            "customer_feedback_summary": "customers complain about wait times",
        }
        result = _format_profile(profile)
        assert "3.2" in result
        assert "wait times" in result


# ===========================================================================
# BUSINESS REPORTER TESTS
# ===========================================================================


class TestComputeMetrics:
    """Unit tests for business_reporter._compute_metrics — pure function."""

    def test_computes_gpm_from_cogs_estimate(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 30000, "cogs_estimate": 0.35})
        assert result.get("gpm") == pytest.approx(65.0, abs=0.2)

    def test_uses_explicit_gpm_over_cogs(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({
            "monthly_revenue": 30000,
            "gross_profit_margin": 72.0,
            "cogs_estimate": 0.5,  # should be ignored
        })
        assert result.get("gpm") == pytest.approx(72.0, abs=0.1)

    def test_derives_churn_from_repeat_customer_percentage(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 20000, "repeat_customer_percentage": 75})
        assert result.get("churn") == pytest.approx(25.0, abs=0.1)

    def test_zero_revenue_does_not_raise(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 0})
        assert isinstance(result, dict)

    def test_annual_revenue_fallback(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"annual_revenue": 240000})
        assert result.get("monthly_revenue") == pytest.approx(20000, abs=1)

    def test_gpm_normalizes_fraction_returned_by_llm(self):
        """Regression: model sometimes returns 0.68 instead of 68 for '68% margin'."""
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 48000, "gross_profit_margin": 0.68})
        assert result.get("gpm") == pytest.approx(68.0, abs=0.1)

    def test_churn_normalizes_fraction_from_repeat_pct(self):
        """Regression: repeat_customer_percentage as 0.62 must not yield ~99% churn."""
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 48000, "repeat_customer_percentage": 0.62})
        assert result.get("churn") == pytest.approx(38.0, abs=0.1)

    def test_explicit_churn_rate_wins_over_derived_repeat_pct(self):
        """A directly-stated churn number should not be silently overridden by a
        churn value derived from repeat_customer_percentage (they can disagree
        when extracted from different parts of the conversation)."""
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({
            "monthly_revenue": 48000,
            "repeat_customer_percentage": 62,  # implies churn ~38
            "churn_rate": 15,                   # user stated this directly — should win
        })
        assert result.get("churn") == pytest.approx(15.0, abs=0.1)

    def test_explicit_zero_gpm_is_not_overridden_by_cogs(self):
        """Regression: a business explicitly reporting 0% margin (breaking
        even) must not have that value silently replaced by a cogs-based
        estimate — `if explicit_gpm:` treated 0 as "not provided"."""
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({
            "monthly_revenue": 10000,
            "gross_profit_margin": 0,
            "cogs_estimate": 0.5,  # would compute gpm=50.0 if the explicit 0 were ignored
        })
        assert result.get("gpm") == 0.0

    def test_explicit_zero_churn_is_preserved_not_none(self):
        """Regression: a business explicitly reporting a perfect 0% churn
        must not collapse to None (which then prevents metric_improved()
        from recognizing an achieved improvement to a perfect score)."""
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 10000, "churn_rate": 0})
        assert result.get("churn") == 0.0

    def test_explicit_zero_wait_time_is_preserved_not_none(self):
        from agents.business_reporter import _compute_metrics

        result = _compute_metrics({"monthly_revenue": 10000, "avg_wait_time_peak": 0})
        assert result.get("avg_wait_time_peak") == 0.0


class TestNormalizePercentage:
    """Unit tests for business_reporter.normalize_percentage — pure function."""

    def test_fraction_rescaled_to_0_100(self):
        from agents.business_reporter import normalize_percentage

        assert normalize_percentage(0.68) == pytest.approx(68.0)
        assert normalize_percentage(0.15) == pytest.approx(15.0)

    def test_already_0_100_scale_passes_through(self):
        from agents.business_reporter import normalize_percentage

        assert normalize_percentage(68.0) == pytest.approx(68.0)
        assert normalize_percentage(100.0) == pytest.approx(100.0)

    def test_zero_and_none_pass_through(self):
        from agents.business_reporter import normalize_percentage

        assert normalize_percentage(0) == 0
        assert normalize_percentage(None) is None


class TestDetermineLadderStep:
    """Unit tests for business_reporter._determine_ladder_step — pure function."""

    def test_low_gpm_routes_to_fix_profitability(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 40, "churn": 10})
        assert step["name"] == "Fix Profitability"

    def test_high_churn_routes_to_fix_retention(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 65, "churn": 25})
        assert step["name"] == "Fix Retention Crisis"

    def test_healthy_metrics_route_to_optimize_revenue(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 65, "churn": 15, "ltgp_cac": 5.0})
        assert step["name"] == "Optimize Revenue"

    def test_moderate_churn_routes_to_refine_retention(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 65, "churn": 18, "ltgp_cac": 5.0})
        assert step["name"] == "Refine Retention"

    def test_good_gpm_and_ltgp_cac_route_to_maximize_margins(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 85, "churn": 8, "ltgp_cac": 6.0})
        assert step["name"] == "Maximize Margins"

    def test_elite_metrics_with_wait_time_routes_to_enhance_experience(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({
            "gpm": 92, "churn": 1, "ltgp_cac": 12.0, "avg_wait_time_peak": 20,
        })
        assert step["name"] == "Enhance Experience"

    def test_elite_metrics_with_no_wait_time_issue_routes_to_scale_innovate(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 95, "churn": 1, "ltgp_cac": 15.0})
        assert step["name"] == "Scale / Innovate"

    def test_low_ltgp_cac_routes_to_fix_acquisition(self):
        from agents.business_reporter import _determine_ladder_step

        step = _determine_ladder_step({"gpm": 65, "churn": 15, "ltgp_cac": 1.5})
        assert step["name"] == "Fix Acquisition Efficiency"


class TestMetricImproved:
    """Unit tests for business_reporter.metric_improved — pure function.

    Regression: avg_wait_time_peak (the "Enhance Experience" target metric) is
    lower-is-better, same as churn — a shorter wait is the improvement. The
    original implementation only special-cased "churn" and treated every
    other metric as higher-is-better, which would have silently reported a
    wait-time improvement as a regression.
    """

    def test_lower_churn_is_improvement(self):
        from agents.business_reporter import metric_improved

        assert metric_improved({"churn": 20}, {"churn": 12}, "Fix Retention Crisis") is True

    def test_lower_wait_time_is_improvement(self):
        from agents.business_reporter import metric_improved

        assert metric_improved(
            {"avg_wait_time_peak": 25}, {"avg_wait_time_peak": 14}, "Enhance Experience"
        ) is True

    def test_higher_wait_time_is_not_improvement(self):
        from agents.business_reporter import metric_improved

        assert metric_improved(
            {"avg_wait_time_peak": 14}, {"avg_wait_time_peak": 25}, "Enhance Experience"
        ) is False

    def test_higher_gpm_is_improvement(self):
        from agents.business_reporter import metric_improved

        assert metric_improved({"gpm": 55}, {"gpm": 68}, "Fix Profitability") is True

    def test_improvement_to_a_perfect_zero_churn_is_recognized(self):
        """Regression: reaching a genuine 0% churn must count as an
        improvement, not silently fail to register because the metric
        collapsed to None upstream (see TestComputeMetrics's zero-value tests)."""
        from agents.business_reporter import metric_improved

        assert metric_improved({"churn": 15}, {"churn": 0}, "Fix Retention Crisis") is True


# ===========================================================================
# CUSTOMER SUPPORT TESTS
# ===========================================================================


class TestSupportNodeRouting:
    """Unit tests for customer_support.support_node's intent-based routing.

    Regression coverage for the a62d180c refactor (regex _is_metric_question()
    replaced by structured-output classify_support_intent()) — mocks the
    classification call so routing plumbing is tested without a real LLM call.
    """

    @pytest.mark.asyncio
    async def test_metric_question_routes_to_llm_explanation(self):
        from agents.customer_support import support_node
        from core.llm_utils import _SupportIntent

        state = {"messages": [HumanMessage(content="what does my churn rate mean?")]}
        intent = _SupportIntent(is_escalation=False, is_filler=False, has_constraint=False)
        # get_last_model_used() reads a ContextVar populated by the real
        # invoke_with_fallback internals — since that call is mocked above,
        # it must be mocked too, or model_used always comes back "" regardless
        # of what's asserted here (caught this while migrating off the
        # deprecated Groq models: the assertion was silently unfalsifiable).
        with patch("agents.customer_support.classify_support_intent", new_callable=AsyncMock, return_value=intent), \
             patch("agents.customer_support.invoke_with_fallback", new_callable=AsyncMock,
                   return_value=AIMessage(content="Churn rate is the % of customers who don't return.")), \
             patch("agents.customer_support.get_last_model_used", return_value="openai/gpt-oss-120b"):
            result = await support_node(state)

        assert result["model_used"] == "openai/gpt-oss-120b"
        assert result["messages"][-1].content == "Churn rate is the % of customers who don't return."

    @pytest.mark.asyncio
    async def test_non_metric_question_also_routes_to_llm_not_bridge(self):
        """Regression: is_metric_question used to gate the only LLM path —
        anything else (general questions, objections, skepticism) fell
        through to the same static _BRIDGE_RESPONSE as a plain "ok", right
        before the paywall. Confirmed live: a real "will this work for a
        business as small as mine?" got dismissed with a non-answer. Only
        is_filler/is_escalation should short-circuit to a scripted reply now —
        everything else must reach the LLM."""
        from agents.customer_support import support_node
        from core.llm_utils import _SupportIntent

        state = {"messages": [HumanMessage(content="will this actually work for a business as small as mine?")]}
        intent = _SupportIntent(is_escalation=False, is_filler=False, has_constraint=False)
        with patch("agents.customer_support.classify_support_intent", new_callable=AsyncMock, return_value=intent), \
             patch("agents.customer_support.invoke_with_fallback", new_callable=AsyncMock,
                   return_value=AIMessage(content="Yes — here's why, based on your numbers.")), \
             patch("agents.customer_support.get_last_model_used", return_value="openai/gpt-oss-120b"):
            result = await support_node(state)

        assert result["messages"][-1].content == "Yes — here's why, based on your numbers."

    @pytest.mark.asyncio
    async def test_filler_still_routes_to_scripted_bridge_no_llm(self):
        from agents.customer_support import _BRIDGE_RESPONSE, support_node
        from core.llm_utils import _SupportIntent

        state = {"messages": [HumanMessage(content="ok got it")]}
        intent = _SupportIntent(is_escalation=False, is_filler=True, has_constraint=False)
        with patch("agents.customer_support.classify_support_intent", new_callable=AsyncMock, return_value=intent):
            result = await support_node(state)

        assert result["model_used"] == ""
        assert result["messages"][-1].content == _BRIDGE_RESPONSE

    @pytest.mark.asyncio
    async def test_metric_question_llm_failure_is_honest_not_repetitive(self):
        """Regression: when every provider is exhausted, the old fallback
        ("Could you rephrase your question?") repeated verbatim across
        several genuinely different, unambiguous messages in a live test —
        reading as a broken loop since it implied a rephrase would help when
        no LLM was reachable at all. Must say it's a system issue, not ask
        the user to retry differently."""
        from agents.customer_support import support_node
        from core.llm_utils import _SupportIntent

        state = {"messages": [HumanMessage(content="what does my churn rate mean?")]}
        intent = _SupportIntent(is_escalation=False, is_filler=False, has_constraint=False)
        with patch("agents.customer_support.classify_support_intent", new_callable=AsyncMock, return_value=intent), \
             patch("agents.customer_support.invoke_with_fallback", new_callable=AsyncMock,
                   side_effect=RuntimeError("all models exhausted")):
            result = await support_node(state)

        output = result["messages"][-1].content
        assert "rephrase" not in output.lower()
        assert "trouble" in output.lower()


class TestStripReasoningText:
    """Regression: reasoning models (openai/gpt-oss-*, qwen3, etc.) sometimes
    emit their chain-of-thought inline as <think>...</think> instead of a
    separate reasoning_content field. Confirmed live: this leaked straight
    into a user-facing chat message after switching business_reporter.py's
    POWER model to openai/gpt-oss-120b."""

    def test_strips_think_block_and_leading_whitespace(self):
        from core.llm_utils import strip_reasoning_text

        raw = "<think>\nlet me work through this...\nokay, done.\n</think>\n\nHere's your answer."
        assert strip_reasoning_text(raw) == "Here's your answer."

    def test_no_think_tag_returns_text_unchanged(self):
        from core.llm_utils import strip_reasoning_text

        assert strip_reasoning_text("Just a normal answer.") == "Just a normal answer."

    def test_empty_string_is_safe(self):
        from core.llm_utils import strip_reasoning_text

        assert strip_reasoning_text("") == ""


class TestSemanticCacheUserIsolation:
    """Regression: SemanticCache.get()/set() used to only prepend user_id to
    the embedded TEXT ("user123:what's my gpm?"), with no real Redis-side
    filter — a global KNN search meant two different users asking
    near-identical questions could exceed the similarity threshold and one
    would get served the other's cached, business-specific answer. Confirmed
    via code read, fixed with a user_id TAG field. _tag_safe is the one pure,
    easily-testable piece of that fix — UUIDs are full of characters ('-')
    that are syntax-significant in RediSearch TAG queries."""

    def test_strips_uuid_hyphens_and_other_tag_special_chars(self):
        from core.semantic_cache import _tag_safe

        assert _tag_safe("a1b2c3d4-e5f6-7890-abcd-ef1234567890") == "a1b2c3d4e5f67890abcdef1234567890"
        assert "-" not in _tag_safe("user-with-hyphens")

    def test_empty_or_none_falls_back_to_anon(self):
        from core.semantic_cache import _tag_safe

        assert _tag_safe("") == "anon"
        assert _tag_safe(None) == "anon"

    def test_different_users_produce_different_tags(self):
        from core.semantic_cache import _tag_safe

        assert _tag_safe("user-aaa") != _tag_safe("user-bbb")


class TestDataUpdateFallback:
    """Regression: when both of data_update_node's LLM attempts fail (every
    provider exhausted), the old fallback ("Could you tell me which metric
    changed and the new number?") repeated verbatim on every subsequent
    message in a live test, regardless of how clear the message was — it
    depends on the exact same unavailable LLM to interpret any answer. Must
    say it's a system issue, not ask a question that can't be acted on."""

    @pytest.mark.asyncio
    async def test_both_llm_attempts_failing_is_honest_not_repetitive(self):
        from agents.data_update import data_update_node

        state = _make_state(messages=[HumanMessage(content="Annual revenue is around $576k")])
        with patch("agents.data_update.invoke_with_fallback", new_callable=AsyncMock,
                   side_effect=RuntimeError("all models exhausted")):
            result = await data_update_node(state)

        output = result["messages"][-1].content
        assert "which metric changed" not in output.lower()
        assert "trouble" in output.lower()


# ===========================================================================
# CHECKIN AGENT TESTS
# ===========================================================================


class TestCheckinReportFreshness:
    """Regression: _store_and_summarize must refresh state['report'] with the
    metrics just submitted — it used to update business_profile and the chat
    message but leave state['report'] frozen at whatever reporter_node/
    data_update last computed, so the sidebar and persisted report went stale
    after every check-in."""

    def test_report_metrics_reflect_new_checkin_revenue(self):
        from agents.checkin_agent import _store_and_summarize

        profile = {
            "monthly_revenue": 40000,
            "gross_profit_margin": 65,
            "target_metric": "Optimize Revenue",
        }
        state = {
            "messages": [],
            "report": {"metrics": {"monthly_revenue": 40000, "gpm": 65}, "target_metric": "Optimize Revenue"},
            "target_metric": "Optimize Revenue",
            "custom_metrics": [],
        }
        data = {
            "revenue": 55000,
            "new_customers": 10,
            "returning_customers": 40,
            "action_progress": "in progress",
        }

        result = _store_and_summarize(state, data, profile, "monthly", [])

        assert result["report"]["metrics"]["monthly_revenue"] == 55000
        assert result["business_profile"]["monthly_revenue"] == 55000
        # target_metric display stays put — a shift is offered via pending_priority_shift,
        # not silently applied
        assert result["report"]["target_metric"] == "Optimize Revenue"


class TestCheckinAmbiguousConfirmation:
    """Regression: an ambiguous reply to "Is that right?" (or classify_confirmation
    itself failing, e.g. every provider unavailable) was previously treated
    identically to an explicit "no" — re-extracting a number from the ambiguous
    reply itself (which usually has none), discarding the already-correctly-
    extracted value, and forcing the user to re-enter it from scratch."""

    async def test_ambiguous_reply_preserves_pending_value_and_reasks(self):
        from agents.checkin_agent import checkin_node

        state = {
            "pending_checkin": "monthly",
            "checkin_step": 1,  # confirmation step for question 0 (revenue)
            "checkin_data": {"_p_revenue": 52000.0},
            "business_profile": {},
            "messages": [HumanMessage(content="hmm what do you mean")],
            "custom_metrics": [],
        }
        with patch("agents.checkin_agent.classify_confirmation", new_callable=AsyncMock, return_value=None):
            result = await checkin_node(state)

        assert result["checkin_data"]["_p_revenue"] == 52000.0
        assert "52,000" in result["messages"][-1].content
        assert result["checkin_step"] == 1  # still at confirmation, not reset to re-ask from scratch

    async def test_explicit_no_still_re_extracts_as_before(self):
        """Explicit correction (confirmation=False) keeps its existing behavior
        — re-extract a new value from the correction text."""
        from agents.checkin_agent import checkin_node

        state = {
            "pending_checkin": "monthly",
            "checkin_step": 1,
            "checkin_data": {"_p_revenue": 52000.0},
            "business_profile": {},
            "messages": [HumanMessage(content="no it's actually $60,000")],
            "custom_metrics": [],
        }
        with patch("agents.checkin_agent.classify_confirmation", new_callable=AsyncMock, return_value=False), \
             patch("agents.checkin_agent.extract_number", new_callable=AsyncMock, return_value=60000.0):
            result = await checkin_node(state)

        assert result["checkin_data"]["_p_revenue"] == 60000.0


class TestDetectVertical:
    """Unit tests for checkin_agent.detect_vertical — pure function."""

    def test_detects_med_spa(self):
        from agents.checkin_agent import detect_vertical

        assert detect_vertical("medical spa") == "med_spa"
        assert detect_vertical("botox injector suite") == "med_spa"
        assert detect_vertical("iv drip bar") == "med_spa"
        assert detect_vertical("hormone clinic") == "med_spa"

    def test_detects_lbe(self):
        from agents.checkin_agent import detect_vertical

        assert detect_vertical("escape room") == "lbe"
        assert detect_vertical("axe throwing venue") == "lbe"
        assert detect_vertical("go kart track") == "lbe"
        assert detect_vertical("golf simulator") == "lbe"
        assert detect_vertical("rage room") == "lbe"
        assert detect_vertical("batting cage") == "lbe"

    def test_detects_boutique_fitness(self):
        from agents.checkin_agent import detect_vertical

        assert detect_vertical("pilates studio") == "boutique_fitness"
        assert detect_vertical("bjj gym") == "boutique_fitness"
        assert detect_vertical("yoga studio") == "boutique_fitness"
        assert detect_vertical("cycling spin studio") == "boutique_fitness"
        assert detect_vertical("cheer gym") == "boutique_fitness"

    def test_detects_pet_care(self):
        from agents.checkin_agent import detect_vertical

        assert detect_vertical("dog grooming salon") == "pet_care"
        assert detect_vertical("mobile grooming") == "pet_care"
        assert detect_vertical("dog training") == "pet_care"
        assert detect_vertical("puppy daycare") == "pet_care"

    def test_returns_none_for_unknown(self):
        from agents.checkin_agent import detect_vertical

        assert detect_vertical("random business") is None
        assert detect_vertical("") is None


# ===========================================================================
# TOOLS TESTS
# ===========================================================================


class TestCustomMetricsNode:
    """Regression tests for custom_metrics_agent.custom_metrics_node.

    Previously the extraction schema had no way to say "nothing matches" —
    numerator_key/denominator_key were required strings, so an unmappable
    request (e.g. "customer satisfaction", which has no corresponding known
    field) forced the model to silently guess an unrelated field instead of
    surfacing the ambiguity. Also previously trusted an LLM-declared `unit`
    that could disagree with the field's actual type; now always computed
    deterministically from the known field lists.
    """

    async def test_unmappable_request_says_so_instead_of_guessing(self):
        from agents.custom_metrics_agent import custom_metrics_node, _MetricRequest

        req = _MetricRequest(
            reasoning="No known field represents customer satisfaction.",
            label="Satisfaction per Dollar",
            numerator_key=None,
            numerator_label="customer satisfaction",
            denominator_key=None,
            denominator_label="dollar spent",
        )
        state = {
            "messages": [HumanMessage(content="track customer satisfaction per dollar spent")],
            "business_profile": {},
            "custom_metrics": [],
        }
        with patch("agents.custom_metrics_agent._extract_metric_request", new_callable=AsyncMock, return_value=req):
            result = await custom_metrics_node(state)

        output = result["messages"][-1].content
        assert "wasn't able to understand" in output
        assert result["custom_metrics"] == []

    async def test_unit_is_always_deterministic_not_llm_declared(self):
        """Even if extraction is otherwise fine, the resulting unit must come
        from _infer_unit given the numerator field, never a separate LLM guess
        (the field was removed from the schema entirely for this reason)."""
        from agents.custom_metrics_agent import custom_metrics_node, _MetricRequest, _infer_unit

        req = _MetricRequest(
            reasoning="Revenue divided by bookings.",
            label="Revenue per Booking",
            numerator_key="monthly_revenue",
            numerator_label="monthly revenue",
            denominator_key="events_per_month",
            denominator_label="events per month",
        )
        assert not hasattr(req, "unit")  # confirms the field is gone, not just unused
        assert _infer_unit("monthly_revenue") == "$"

        state = {
            "messages": [HumanMessage(content="track revenue per booking")],
            "business_profile": {"monthly_revenue": 40000, "events_per_month": 20},
            "custom_metrics": [],
        }
        with patch("agents.custom_metrics_agent._extract_metric_request", new_callable=AsyncMock, return_value=req):
            result = await custom_metrics_node(state)

        assert result["custom_metrics"][0]["unit"] == "$"


class TestCalculateBusinessMetrics:
    """Unit tests for tools.calculate_business_metrics — deterministic."""

    def test_calculates_avg_ticket_size(self):
        from tools import calculate_business_metrics

        result = json.loads(
            calculate_business_metrics.invoke({
                "monthly_revenue": 30000,
                "customers_per_day": 8,
                "days_open_per_week": 5,
            })
        )
        assert "avg_ticket_size" in result
        assert result["avg_ticket_size"] > 0

    def test_calculates_gross_profit_margin(self):
        from tools import calculate_business_metrics

        result = json.loads(
            calculate_business_metrics.invoke({
                "monthly_revenue": 30000,
                "customers_per_day": 8,
                "days_open_per_week": 5,
                "cogs_estimate": 0.35,
            })
        )
        assert result["gross_profit_margin"] == pytest.approx(65.0, abs=0.1)

    def test_zero_customers_per_day_does_not_raise(self):
        from tools import calculate_business_metrics

        result = json.loads(
            calculate_business_metrics.invoke({
                "monthly_revenue": 10000,
                "customers_per_day": 0,
                "days_open_per_week": 6,
            })
        )
        assert result["avg_ticket_size"] == 0.0

    def test_returns_all_expected_keys(self):
        from tools import calculate_business_metrics

        result = json.loads(
            calculate_business_metrics.invoke({
                "monthly_revenue": 30000,
                "customers_per_day": 8,
                "days_open_per_week": 5,
            })
        )
        expected_keys = {
            "avg_ticket_size", "gross_profit_margin", "gross_profit_monthly",
            "net_margin_estimate", "revenue_per_day", "customers_per_month",
            "marketing_as_pct_revenue",
        }
        assert expected_keys.issubset(result.keys())


class TestGetBusinessActions:
    """Unit tests for tools.get_business_actions — curated lookup + BM25."""

    def test_returns_list_for_med_spa_vertical(self):
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "improve retention",
                "vertical": "med_spa",
                "ladder_step_name": "Fix Retention Crisis",
            })
        )
        assert isinstance(result, list)
        assert len(result) >= 1

    def test_curated_result_has_principle_and_insight(self):
        """New schema uses principle/insight, not title/description/steps."""
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "increase profit",
                "vertical": "lbe",
                "ladder_step_name": "Fix Profitability",
            })
        )
        assert len(result) >= 1
        first = result[0]
        assert "principle" in first
        assert "insight" in first

    def test_curated_result_includes_tracked_metrics_for_known_vertical(self):
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "grow members",
                "vertical": "boutique_fitness",
                "ladder_step_name": "Fix Retention Crisis",
            })
        )
        curated = [r for r in result if r.get("source") == "curated"]
        assert len(curated) >= 1
        assert "tracked_metrics" in curated[0]

    def test_returns_list_for_pet_care_vertical(self):
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "increase repeat visits",
                "vertical": "pet_care",
                "ladder_step_name": "Fix Retention Crisis",
            })
        )
        assert isinstance(result, list)
        assert len(result) >= 1

    def test_unknown_vertical_falls_through_to_frameworks(self):
        """An unrecognized vertical should still return framework BM25 results."""
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "increase revenue",
                "vertical": "unknown_business",
                "ladder_step_name": "Fix Profitability",
            })
        )
        assert isinstance(result, list)

    def test_respects_top_k_upper_bound(self):
        """Result count must not exceed top_k + curated count by more than curated count."""
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "improve margins",
                "vertical": "med_spa",
                "ladder_step_name": "Maximize Margins",
                "top_k": 1,
            })
        )
        # curated adds its own entries on top of top_k; just verify it's bounded reasonably
        assert len(result) <= 10  # sanity upper bound

    def test_curated_result_surfaces_friction_signal(self):
        """Regression: requires_staff_data existed in curated_actions.json but was
        silently dropped before reaching the LLM, so it had no way to prefer the
        lower-friction option between multiple curated actions for the same step."""
        from tools import get_business_actions

        result = json.loads(
            get_business_actions.invoke({
                "query": "increase profit",
                "vertical": "med_spa",
                "ladder_step_name": "Fix Profitability",
            })
        )
        curated = [r for r in result if r.get("source") == "curated"]
        assert len(curated) >= 1
        for r in curated:
            assert "requires_staff_data" in r
            assert ("Low friction" in r["insight"]) or ("Requires additional staff/coverage" in r["insight"])


class TestFlagForHuman:
    """Unit tests for tools.flag_for_human."""

    def test_returns_confirmation_string(self):
        from tools import flag_for_human

        result = flag_for_human.invoke({"reason": "User requested escalation", "session_id": "abc-123"})
        assert isinstance(result, str)
        assert len(result) > 0

    def test_includes_reason_in_output(self):
        from tools import flag_for_human

        reason = "Technical issue reported"
        result = flag_for_human.invoke({"reason": reason, "session_id": ""})
        assert reason in result

    def test_works_without_session_id(self):
        from tools import flag_for_human

        result = flag_for_human.invoke({"reason": "No session"})
        assert isinstance(result, str)


# ===========================================================================
# CURATED ACTIONS DATA TESTS
# ===========================================================================


class TestCuratedActionsJson:
    """Verify curated_actions.json has the 4 required vertical keys."""

    def test_all_four_verticals_present(self):
        import json
        from pathlib import Path

        path = Path(__file__).parent.parent / "data" / "curated_actions.json"
        data = json.loads(path.read_text())
        for vertical in ("med_spa", "lbe", "boutique_fitness", "pet_care"):
            assert vertical in data, f"Missing vertical: {vertical}"

    def test_each_vertical_has_required_ladder_steps(self):
        import json
        from pathlib import Path

        path = Path(__file__).parent.parent / "data" / "curated_actions.json"
        data = json.loads(path.read_text())
        required_steps = {"Fix Profitability", "Fix Retention Crisis", "Fix Acquisition Efficiency", "Optimize Revenue"}
        for vertical in ("med_spa", "lbe", "boutique_fitness", "pet_care"):
            for step in required_steps:
                assert step in data[vertical], f"{vertical} missing step: {step}"
                assert len(data[vertical][step]) >= 1, f"{vertical}/{step} has no actions"

    def test_each_vertical_has_at_least_8_actions_per_all_8_ladder_steps(self):
        """All 8 ladder steps are reachable (business_reporter._determine_ladder_step
        completes the full ladder, not just the first 4) — every vertical needs real
        catalog coverage for all 8. 8 is sized to cover a ~1 year customer lifetime
        even in the worst case (a customer whose ladder step never changes), since
        each action's own benchmark_impact window (30-90 days) means a rational
        request cadence is ~every 1.5-2 months, not monthly — see conversation notes
        in gen_curated_actions_round2.py for the full sizing rationale.
        """
        import json
        from pathlib import Path

        path = Path(__file__).parent.parent / "data" / "curated_actions.json"
        data = json.loads(path.read_text())
        all_steps = {
            "Fix Profitability", "Fix Retention Crisis", "Fix Acquisition Efficiency",
            "Optimize Revenue", "Refine Retention", "Maximize Margins",
            "Enhance Experience", "Scale / Innovate",
        }
        for vertical in ("med_spa", "lbe", "boutique_fitness", "pet_care"):
            for step in all_steps:
                assert step in data[vertical], f"{vertical} missing step: {step}"
                assert len(data[vertical][step]) >= 8, (
                    f"{vertical}/{step} has only {len(data[vertical][step])} actions, need >= 8"
                )

    def test_each_action_has_tracked_metrics(self):
        import json
        from pathlib import Path

        path = Path(__file__).parent.parent / "data" / "curated_actions.json"
        data = json.loads(path.read_text())
        for vertical in ("med_spa", "lbe", "boutique_fitness", "pet_care"):
            for step, actions in data[vertical].items():
                for action in actions:
                    assert "tracked_metrics" in action, f"{vertical}/{step}/{action.get('action_id')} missing tracked_metrics"
                    assert len(action["tracked_metrics"]) >= 1


# ===========================================================================
# RECENT_MESSAGES — CONTEXT TRIMMING TESTS
# ===========================================================================


class TestRecentMessages:
    """Tests for core.llm_utils.recent_messages — the token-cost control that
    trims what's sent to conversational LLM calls (profiler agent, rag_action
    agent) to the last N turns, since structured state (profile_ctx,
    preferences_block, rejected_block) already carries every fact that
    matters. Fact-extraction calls (_extract_profile_data,
    _extract_preferences_from_messages) deliberately do NOT use this — they
    need the full transcript since it's the one source of truth for facts.
    """

    def _messages(self, n):
        from langchain_core.messages import HumanMessage
        return [HumanMessage(content=f"message {i}") for i in range(n)]

    def test_short_history_passes_through_unchanged(self):
        from core.llm_utils import recent_messages

        messages = self._messages(5)
        result = recent_messages(messages, keep_last=8)
        assert result == messages

    def test_long_history_trimmed_to_last_n(self):
        from core.llm_utils import recent_messages

        messages = self._messages(20)
        result = recent_messages(messages, keep_last=8)
        assert len(result) == 8
        assert result == messages[-8:]
        assert result[-1].content == "message 19"

    def test_exact_boundary_passes_through_unchanged(self):
        from core.llm_utils import recent_messages

        messages = self._messages(8)
        result = recent_messages(messages, keep_last=8)
        assert result == messages

    def test_empty_history_returns_empty(self):
        from core.llm_utils import recent_messages

        assert recent_messages([], keep_last=8) == []


class TestLLMConcurrencyLimit:
    """Tests for get_llm_semaphore() — the global concurrency throttle
    protecting Groq's shared 30-requests/minute organization-level rate limit
    from being exceeded by concurrent real customers (not just one customer's
    own retry chain). Reproduces the actual incident: running two
    demo-simulation instances at once caused cascading 429s that compounded
    into 504s, even with plenty of daily token quota remaining — the
    bottleneck was concurrent in-flight calls, not cumulative volume.
    """

    async def test_semaphore_caps_concurrent_holders(self):
        import asyncio
        from core.llm_utils import get_llm_semaphore, LLM_CONCURRENCY_LIMIT

        active = 0
        max_active = 0
        lock = asyncio.Lock()

        async def _hold():
            nonlocal active, max_active
            async with get_llm_semaphore():
                async with lock:
                    active += 1
                    max_active = max(max_active, active)
                await asyncio.sleep(0.05)
                async with lock:
                    active -= 1

        # Launch well more than the limit at once — max_active must never exceed it.
        await asyncio.gather(*[_hold() for _ in range(LLM_CONCURRENCY_LIMIT * 3)])
        assert max_active <= LLM_CONCURRENCY_LIMIT
        assert max_active == LLM_CONCURRENCY_LIMIT  # actually contended, not just passed by luck

    async def test_invoke_with_fallback_acquires_shared_semaphore(self):
        """Concurrent invoke_with_fallback calls must serialize through the
        same semaphore, not bypass it via a separate/unrelated lock."""
        import asyncio
        from core.llm_utils import invoke_with_fallback, LLM_CONCURRENCY_LIMIT

        active = 0
        max_active = 0
        lock = asyncio.Lock()

        async def _slow_ainvoke(*args, **kwargs):
            nonlocal active, max_active
            async with lock:
                active += 1
                max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            async with lock:
                active -= 1
            return MagicMock(decision="YES")

        llm = MagicMock()
        structured_llm = MagicMock()
        structured_llm.ainvoke = AsyncMock(side_effect=_slow_ainvoke)
        llm.with_structured_output = MagicMock(return_value=structured_llm)

        n_callers = LLM_CONCURRENCY_LIMIT + 2  # more concurrent callers than the semaphore allows
        with patch("core.llm_utils.ChatGroq", return_value=llm):
            await asyncio.gather(*[
                invoke_with_fallback([HumanMessage(content="hi")], schema=MagicMock(), chain=["model-a"])
                for _ in range(n_callers)
            ])

        assert max_active <= LLM_CONCURRENCY_LIMIT


class TestBackupProviderSafety:
    """$0-budget guarantee for the Gemini/OpenRouter backup providers (used
    only after every Groq model is exhausted). These must be structurally
    incapable of drawing from a paid balance, regardless of whether a payment
    method exists on the account — verified here as a standing invariant on
    the model lists themselves, not just current intent."""

    def test_gemini_chain_is_flash_tier_only(self):
        from core.llm_utils import GEMINI_CHAIN

        assert GEMINI_CHAIN, "GEMINI_CHAIN must not be empty"
        for model in GEMINI_CHAIN:
            assert "flash" in model.lower(), (
                f"{model} is not a Flash-tier model — only Flash tier has genuine free access; "
                "Pro-tier models can incur cost or fail unpredictably on a free-tier project"
            )
            assert "pro" not in model.lower()

    def test_openrouter_chain_is_free_suffixed_only(self):
        from core.llm_utils import OPENROUTER_CHAIN

        assert OPENROUTER_CHAIN, "OPENROUTER_CHAIN must not be empty"
        for model in OPENROUTER_CHAIN:
            assert model.endswith(":free"), (
                f"{model} is not \":free\"-suffixed — non-free OpenRouter models draw from account "
                "credit balance, breaking the $0-budget guarantee"
            )

    def test_build_client_gemini_uses_openai_compatible_endpoint(self):
        from core.llm_utils import build_client, GEMINI_BASE_URL

        with patch("core.llm_utils.ChatOpenAI") as mock_chat_openai:
            build_client("gemini", "gemini-2.0-flash")
            _, kwargs = mock_chat_openai.call_args
            assert kwargs["base_url"] == GEMINI_BASE_URL

    def test_build_client_openrouter_uses_openrouter_endpoint(self):
        from core.llm_utils import build_client, OPENROUTER_BASE_URL

        with patch("core.llm_utils.ChatOpenAI") as mock_chat_openai:
            build_client("openrouter", "meta-llama/llama-3.3-70b-instruct:free")
            _, kwargs = mock_chat_openai.call_args
            assert kwargs["base_url"] == OPENROUTER_BASE_URL

    def test_build_client_unknown_provider_raises(self):
        from core.llm_utils import build_client

        with pytest.raises(ValueError, match="unknown provider"):
            build_client("anthropic", "claude-3")


class TestInvokeWithFallback:
    """Tests for core.llm_utils.invoke_with_fallback's chain-advancement logic.

    Reproduces the cascading-failure bug seen against real Groq traffic:
    primary model rate-limited (429) -> first fallback fails tool-calling
    (400 tool_use_failed) -> chain must continue to a further fallback
    instead of aborting, since tool_use_failed is a per-model capability
    issue, not a fatal error for the whole request.
    """

    def _make_llm(self, *, structured_result=None, plain_result=None, error=None):
        """Build a mock ChatGroq instance supporting both plain .ainvoke and
        .with_structured_output(schema).ainvoke call shapes."""
        llm = MagicMock()
        if error is not None:
            llm.ainvoke = AsyncMock(side_effect=error)
            structured_llm = MagicMock()
            structured_llm.ainvoke = AsyncMock(side_effect=error)
            llm.with_structured_output = MagicMock(return_value=structured_llm)
        else:
            llm.ainvoke = AsyncMock(return_value=plain_result)
            structured_llm = MagicMock()
            structured_llm.ainvoke = AsyncMock(return_value=structured_result)
            llm.with_structured_output = MagicMock(return_value=structured_llm)
        return llm

    async def test_advances_past_rate_limit_to_next_model(self):
        """A 429-style error on the primary model should try the next model."""
        from core.llm_utils import invoke_with_fallback

        rate_limit_err = Exception("Error code: 429 - rate limit reached")
        success_result = MagicMock(decision="YES")

        llm_primary = self._make_llm(error=rate_limit_err)
        llm_fallback = self._make_llm(structured_result=success_result)

        with patch("core.llm_utils.ChatGroq", side_effect=[llm_primary, llm_fallback]):
            result = await invoke_with_fallback(
                [HumanMessage(content="yes")],
                schema=MagicMock(),
                chain=["model-a", "model-b"],
            )

        assert result is success_result

    async def test_tool_use_failed_advances_to_next_model_not_terminal(self):
        """Regression test: a 400 tool_use_failed error on a fallback model must
        NOT abort the whole chain — it should be treated as retryable and the
        loop should proceed to try the next model in the chain."""
        from core.llm_utils import invoke_with_fallback

        rate_limit_err = Exception("Error code: 429 - rate limit reached")
        tool_use_failed_err = Exception(
            "Error code: 400 - {'error': {'message': \"Failed to call a function. "
            "Please adjust your prompt.\", 'type': 'invalid_request_error', "
            "'code': 'tool_use_failed'}}"
        )
        success_result = MagicMock(vertical="med_spa")

        llm_primary = self._make_llm(error=rate_limit_err)          # 429 -> skip
        llm_fallback_1 = self._make_llm(error=tool_use_failed_err)  # tool_use_failed -> skip
        llm_fallback_2 = self._make_llm(structured_result=success_result)  # succeeds

        with patch(
            "core.llm_utils.ChatGroq",
            side_effect=[llm_primary, llm_fallback_1, llm_fallback_2],
        ):
            result = await invoke_with_fallback(
                [HumanMessage(content="I own a med spa")],
                schema=MagicMock(),
                chain=["model-a", "model-b", "model-c"],
            )

        assert result is success_result
        assert result.vertical == "med_spa"

    async def test_model_not_found_advances_to_next_model_not_terminal(self):
        """Regression test: a deprecated/removed model ID (404 "model does not
        exist") must NOT abort the whole chain — it should be treated as
        retryable and the loop should proceed to the next model.

        Reproduces a live incident (2026-07-18): Groq removed qwen/qwen3-32b
        and meta-llama/llama-4-scout-17b-16e-instruct from its catalog, and
        every call landed on one of these two right after the first model
        was rate-limited/slow. Before this fix, a 404 here was classified as
        non-retryable and raised immediately, skipping the rest of the Groq
        chain AND the Gemini/OpenRouter backup providers entirely — silently
        degrading every agent response to its hardcoded fallback template."""
        from core.llm_utils import invoke_with_fallback

        rate_limit_err = Exception("Error code: 429 - rate limit reached")
        model_not_found_err = Exception(
            "Error code: 404 - {'error': {'message': \"The model "
            "`qwen/qwen3-32b` does not exist or you do not have access to "
            "it.\", 'type': 'invalid_request_error', 'code': 'model_not_found'}}"
        )
        success_result = MagicMock(vertical="med_spa")

        llm_primary = self._make_llm(error=rate_limit_err)             # 429 -> skip
        llm_fallback_1 = self._make_llm(error=model_not_found_err)     # 404 -> skip
        llm_fallback_2 = self._make_llm(structured_result=success_result)  # succeeds

        with patch(
            "core.llm_utils.ChatGroq",
            side_effect=[llm_primary, llm_fallback_1, llm_fallback_2],
        ):
            result = await invoke_with_fallback(
                [HumanMessage(content="I own a med spa")],
                schema=MagicMock(),
                chain=["model-a", "model-b", "model-c"],
            )

        assert result is success_result
        assert result.vertical == "med_spa"

    async def test_all_models_exhausted_raises_with_details(self):
        """If every model in the chain fails, raise RuntimeError (not silently
        return None/empty) so callers' except-blocks can log/degrade explicitly."""
        from core.llm_utils import invoke_with_fallback

        tool_use_failed_err = Exception("Error code: 400 - tool_use_failed")
        llm_a = self._make_llm(error=tool_use_failed_err)
        llm_b = self._make_llm(error=tool_use_failed_err)

        with patch("core.llm_utils.ChatGroq", side_effect=[llm_a, llm_b]):
            with pytest.raises(RuntimeError, match="all 2 models exhausted"):
                await invoke_with_fallback(
                    [HumanMessage(content="hi")],
                    schema=MagicMock(),
                    chain=["model-a", "model-b"],
                )

    async def test_non_retryable_error_propagates_immediately(self):
        """A non-rate-limit, non-tool_use_failed error (e.g. auth failure)
        should propagate immediately without trying further models."""
        from core.llm_utils import invoke_with_fallback

        auth_err = Exception("Error code: 401 - invalid api key")
        llm_primary = self._make_llm(error=auth_err)
        llm_fallback = self._make_llm(structured_result=MagicMock())

        with patch("core.llm_utils.ChatGroq", side_effect=[llm_primary, llm_fallback]):
            with pytest.raises(Exception, match="401"):
                await invoke_with_fallback(
                    [HumanMessage(content="hi")],
                    schema=MagicMock(),
                    chain=["model-a", "model-b"],
                )

    async def test_slow_model_times_out_and_falls_back(self):
        """Regression test: a model that's overloaded (not erroring, just slow)
        must not be allowed to consume the whole request budget — reproduces a
        live incident where a fallback model hung near the 60s server timeout
        with no error, starving every other model of a chance to be tried."""
        import asyncio
        from core.llm_utils import invoke_with_fallback

        success_result = MagicMock(decision="YES")

        async def _hangs_forever(*args, **kwargs):
            await asyncio.sleep(10)
            return MagicMock()

        llm_primary = MagicMock()
        structured_primary = MagicMock()
        structured_primary.ainvoke = AsyncMock(side_effect=_hangs_forever)
        llm_primary.with_structured_output = MagicMock(return_value=structured_primary)

        llm_fallback = self._make_llm(structured_result=success_result)

        with patch("core.llm_utils.MODEL_ATTEMPT_TIMEOUT_SECONDS", 0.05):
            with patch("core.llm_utils.ChatGroq", side_effect=[llm_primary, llm_fallback]):
                result = await invoke_with_fallback(
                    [HumanMessage(content="hi")],
                    schema=MagicMock(),
                    chain=["model-a", "model-b"],
                )

        assert result is success_result


class TestExtractNumberRegexFallback:
    """Regression test: extract_number's primary path is the LLM's structured
    output (schema=_NumberResult, better at genuine ambiguity) — a
    deterministic regex match is only a safety net for when that path raises
    or comes back empty. Reproduces a live incident where, with no fallback
    at all, a check-in flow got stuck re-asking the same question forever
    once every provider was exhausted — a customer's plain "$52,000" was
    never accepted because extract_number depended entirely on the LLM."""

    async def test_llm_result_used_when_available(self):
        """Normal operation: the LLM's structured output wins, even for input
        the regex could also have parsed — it's the primary path, not regex."""
        from core.llm_utils import extract_number, _NumberResult

        with patch(
            "core.llm_utils.invoke_with_fallback",
            AsyncMock(return_value=_NumberResult(found=True, value=52000.0)),
        ) as mock_llm:
            result = await extract_number("$52,000", "money")
        assert result == 52000.0
        mock_llm.assert_called_once()

    async def test_regex_fallback_when_llm_raises(self):
        """All providers exhausted (invoke_with_fallback raises) — a plain
        numeric answer must still resolve via the regex safety net."""
        from core.llm_utils import extract_number

        with patch("core.llm_utils.invoke_with_fallback", AsyncMock(side_effect=RuntimeError("all models exhausted"))):
            assert await extract_number("$52,000", "money") == 52000.0
            assert await extract_number("18", "int") == 18.0
            assert await extract_number("1.5k", "money") == 1500.0
            assert await extract_number("2m", "money") == 2_000_000.0

    async def test_regex_fallback_when_llm_finds_nothing(self):
        """LLM responded but found no value — regex still gets a shot at it."""
        from core.llm_utils import extract_number, _NumberResult

        with patch(
            "core.llm_utils.invoke_with_fallback",
            AsyncMock(return_value=_NumberResult(found=False, value=None)),
        ):
            assert await extract_number("$52,000", "money") == 52000.0

    async def test_ambiguous_text_with_no_regex_match_returns_none_on_failure(self):
        """Genuinely ambiguous phrasing the regex can't parse, with the LLM
        also unavailable — no crash, just None (caller re-asks)."""
        from core.llm_utils import extract_number

        with patch("core.llm_utils.invoke_with_fallback", AsyncMock(side_effect=RuntimeError("all models exhausted"))):
            assert await extract_number("around forty thousand-ish", "money") is None


class TestThreadNeedsHistorySeed:
    """Regression test for a live incident: re-injecting Supabase-restored
    history into every /chat call's initial_state, rather than only on a
    thread's first turn, duplicated it every single call because the
    add_messages reducer appends (never replaces) and restored messages carry
    no stable .id. A real session hit ~97,445 tokens this way within one
    continuous run. Verified live that a genuinely fresh LangGraph thread's
    aget_state().values is `{}` (no "messages" key at all), not an empty list."""

    def test_fresh_thread_with_no_messages_key_needs_seed(self):
        from main import _thread_needs_history_seed

        assert _thread_needs_history_seed({}) is True

    def test_fresh_thread_with_empty_messages_list_needs_seed(self):
        from main import _thread_needs_history_seed

        assert _thread_needs_history_seed({"messages": []}) is True

    def test_ongoing_thread_with_messages_does_not_need_seed(self):
        from main import _thread_needs_history_seed

        assert _thread_needs_history_seed({"messages": [HumanMessage(content="hi")]}) is False


class TestCancellationNodeEmailResolution:
    """Regression test for the IDOR fix: the cancellation flow must resolve the
    Stripe customer email from the trusted users table via state["user_id"],
    never from business_profile — which is client-suppliable and would let an
    attacker cancel an arbitrary victim's subscription by injecting a fake
    user_email into their own /chat request."""

    async def test_uses_trusted_email_not_injected_profile_email(self):
        from agents.cancellation_agent import cancellation_node

        state = _make_state(
            cancellation_step=3,
            user_id="real-caller-uuid",
            business_profile={"user_email": "victim@example.com"},  # attacker-injected
            messages=[HumanMessage(content="yes")],
        )

        with patch("agents.cancellation_agent.classify_confirmation", new_callable=AsyncMock, return_value=True), \
             patch("core.profile_store.get_user_email", new_callable=AsyncMock, return_value="real-caller@example.com") as mock_get_email, \
             patch("agents.cancellation_agent._stripe_cancel", new_callable=AsyncMock, return_value=(True, "January 1, 2027")) as mock_cancel:
            await cancellation_node(state)

        mock_get_email.assert_awaited_once_with("real-caller-uuid")
        mock_cancel.assert_awaited_once_with("real-caller@example.com")

    async def test_no_cancellation_without_resolvable_user_id(self):
        from agents.cancellation_agent import cancellation_node

        state = _make_state(
            cancellation_step=3,
            user_id=None,
            business_profile={"user_email": "victim@example.com"},
            messages=[HumanMessage(content="yes")],
        )

        with patch("agents.cancellation_agent.classify_confirmation", new_callable=AsyncMock, return_value=True), \
             patch("agents.cancellation_agent._stripe_cancel", new_callable=AsyncMock) as mock_cancel:
            result = await cancellation_node(state)

        mock_cancel.assert_not_awaited()
        assert result["escalate"] is True
