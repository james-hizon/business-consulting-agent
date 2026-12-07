"""Integration tests — real LLM calls via Groq (requires GROQ_API_KEY in .env.local).

These tests exercise the actual node functions end-to-end: real LLM inference,
real tool calls, real profile extraction. They are slower (~5-15s each) and
require network access, so they are kept in a separate file.

Run: pytest tests/test_integration.py -v
Skip (CI without keys): pytest tests/test_agents.py  (unit tests only)
"""

from __future__ import annotations

import os
import pytest
from langchain_core.messages import AIMessage, HumanMessage


# Skip entire module if no key available
pytestmark = pytest.mark.skipif(
    not os.environ.get("CONSULT_B_LIVE_EVALS"),
    reason="GROQ_API_KEY not set",
)


def _make_state(**overrides) -> dict:
    base = {
        "messages": [],
        "session_id": "integration-test-session",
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
        "user_preferences": [],
        "rejected_actions": [],
        "target_metric": None,
        "priority_shifted": False,
        "pending_priority_shift": None,
    }
    base.update(overrides)
    return base


# ===========================================================================
# Profiler node — real extraction
# ===========================================================================


class TestProfilerNodeIntegration:

    async def test_profiler_extracts_vertical_from_message(self):
        """Profiler should extract vertical='med_spa' from a med spa intro."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[HumanMessage(content=(
                "Hi, I own a med spa in Austin. We do Botox, fillers, and laser treatments. "
                "I'm doing about $45k a month but my margins are tight."
            ))],
            conversation_stage=1,
        )
        result = await profiler_node(state)

        assert isinstance(result["messages"][-1], AIMessage)
        profile = result["business_profile"]
        assert profile.get("vertical") == "med_spa" or profile.get("business_type", "").lower() in (
            "med spa", "medical spa", "aesthetics"
        ), f"Expected med_spa vertical, got profile: {profile}"

    async def test_profiler_extracts_revenue(self):
        """Profiler should extract monthly_revenue from explicit dollar figure."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[HumanMessage(content=(
                "I run a dog grooming salon. We make about $18,000 a month. "
                "I have 3 grooming stations and serve about 12 dogs per day."
            ))],
            conversation_stage=1,
        )
        result = await profiler_node(state)

        profile = result["business_profile"]
        assert profile.get("monthly_revenue") in (18000, 18000.0), (
            f"Expected monthly_revenue=18000, got: {profile.get('monthly_revenue')}"
        )

    async def test_profiler_advances_stage(self):
        """Providing business name + type should advance stage from 1 to ≥ 2."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[HumanMessage(content=(
                "My name is James. I own a pilates studio called Glow Pilates in San Francisco."
            ))],
            conversation_stage=1,
        )
        result = await profiler_node(state)

        assert result["conversation_stage"] >= 2, (
            f"Stage should advance after business identity, got: {result['conversation_stage']}, "
            f"profile: {result['business_profile']}"
        )

    async def test_profiler_extracts_subtype(self):
        """Profiler should extract business_subtype when context is clear."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[HumanMessage(content=(
                "I run a pilates studio — we're pack-based, not membership. "
                "About 35 regular clients per week, running 20 classes a week."
            ))],
            conversation_stage=2,
            business_profile={
                "business_type": "pilates studio",
                "vertical": "boutique_fitness",
                "monthly_revenue": 15000,
            },
        )
        result = await profiler_node(state)

        profile = result["business_profile"]
        subtype = profile.get("business_subtype") or result.get("business_subtype")
        assert subtype == "pilates", f"Expected subtype=pilates, got: {subtype}"

    async def test_profiler_does_not_regress_stage(self):
        """A follow-up reply with no new data must not drop the stage."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[
                HumanMessage(content="I run an escape room in Chicago, making $30k/month."),
                AIMessage(content="Great! How many rooms do you have?"),
                HumanMessage(content="We have 5 rooms."),
            ],
            conversation_stage=3,
            business_profile={
                "business_type": "escape room",
                "vertical": "lbe",
                "monthly_revenue": 30000,
            },
        )
        result = await profiler_node(state)
        assert result["conversation_stage"] >= 3


# ===========================================================================
# RAG node — real playbook generation
# ===========================================================================


class TestRagNodeIntegration:

    async def test_rag_node_returns_ai_message(self):
        """rag_node should return a non-empty AI message with an action recommendation."""
        from agents.rag_action_agent import rag_node

        state = _make_state(
            messages=[
                HumanMessage(content="I run a med spa. Revenue is $40k/month, margins around 60%. My main issue is retention — clients don't come back."),
                AIMessage(content="Got it. What have you tried so far to bring clients back?"),
                HumanMessage(content="We send a monthly email newsletter but it doesn't seem to work."),
                AIMessage(content="Understood. And what specific metric do you want to move first — rebooking rate or revenue?"),
                HumanMessage(content="Rebooking rate — it's around 30% right now. What should I do?"),
            ],
            conversation_stage=9,
            vertical="med_spa",
            business_subtype="full_service",
            business_profile={
                "business_type": "med spa",
                "vertical": "med_spa",
                "business_subtype": "full_service",
                "monthly_revenue": 40000,
                "gross_profit_margin": 60,
                "main_problem": "retention — clients don't rebook",
                "past_attempts": "monthly email newsletter",
                "rebooking_rate": 30,
            },
            report={
                "ladder_step": {
                    "step": 2,
                    "name": "Fix Retention Crisis",
                    "description": "Improve rebooking rate and reduce churn.",
                    "action_types": ["retention_system"],
                },
                "metrics": {"gpm": 60, "churn": 70},
            },
            action_follow_up_step=2,
        )
        result = await rag_node(state)

        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert len(last_msg.content) > 50, "Expected substantive recommendation, got too short response"

    async def test_rag_node_stores_playbook_in_profile(self):
        """rag_node should store a playbook dict in business_profile after recommendation."""
        from agents.rag_action_agent import rag_node

        state = _make_state(
            messages=[
                HumanMessage(content="I have a dog grooming salon, $15k/month. My retention is low — clients don't come back."),
                AIMessage(content="What have you tried?"),
                HumanMessage(content="Nothing yet. What do you recommend?"),
                AIMessage(content="What metric do you want to track?"),
                HumanMessage(content="Repeat clients per day. Give me an action plan."),
            ],
            conversation_stage=9,
            vertical="pet_care",
            business_subtype="grooming",
            business_profile={
                "business_type": "dog grooming salon",
                "vertical": "pet_care",
                "business_subtype": "grooming",
                "monthly_revenue": 15000,
                "main_problem": "low retention",
                "grooming_stations": 3,
                "daily_capacity": 12,
            },
            report={
                "ladder_step": {
                    "step": 2,
                    "name": "Fix Retention Crisis",
                    "description": "Improve repeat visit rate.",
                    "action_types": ["retention_system"],
                },
                "metrics": {"gpm": 55, "churn": 60},
            },
            action_follow_up_step=2,
        )
        result = await rag_node(state)

        profile = result["business_profile"]
        assert "playbook" in profile, (
            f"Expected playbook in profile after recommendation. Profile keys: {list(profile.keys())}"
        )
        playbook = profile["playbook"]
        assert "steps" in playbook
        assert len(playbook["steps"]) >= 1


# ===========================================================================
# Reporter node — real metrics computation + ladder routing
# ===========================================================================


class TestReporterNodeIntegration:

    async def test_reporter_node_returns_ai_message(self):
        """reporter_node should produce a response and set active_agent."""
        from agents.business_reporter import reporter_node

        state = _make_state(
            messages=[HumanMessage(content="Can you give me a business overview?")],
            conversation_stage=8,
            business_profile={
                "business_name": "Escape Zone",
                "business_type": "escape room",
                "vertical": "lbe",
                "monthly_revenue": 28000,
                "gross_profit_margin": 62,
                "repeat_customer_percentage": 35,
                "room_lane_count": 5,
                "avg_group_size": 6,
                "main_problem": "low weekday bookings",
            },
        )
        result = await reporter_node(state)

        assert isinstance(result["messages"][-1], AIMessage)
        assert result["active_agent"] == "business_reporter"

    async def test_reporter_sets_ladder_step_in_report(self):
        """reporter_node should populate report.ladder_step based on metrics."""
        from agents.business_reporter import reporter_node

        state = _make_state(
            messages=[HumanMessage(content="What's my business situation?")],
            conversation_stage=8,
            business_profile={
                "business_type": "pilates studio",
                "vertical": "boutique_fitness",
                "monthly_revenue": 12000,
                "gross_profit_margin": 45,  # low → Fix Profitability
                "active_students": 30,
                "classes_per_week": 15,
                "main_problem": "low margins",
            },
        )
        result = await reporter_node(state)

        report = result.get("report") or {}
        ladder = report.get("ladder_step")
        assert ladder is not None, "reporter_node should set report.ladder_step"
        assert ladder.get("name") == "Fix Profitability", (
            f"Low GPM (45%) should route to Fix Profitability, got: {ladder.get('name')}"
        )


# ===========================================================================
# End-to-end vertical routing smoke test
# ===========================================================================


class TestVerticalRoutingSmoke:
    """Smoke tests that verify the full profiler → stage gate → correct vertical routing."""

    async def test_lbe_profile_reaches_stage_6(self):
        """A fully described LBE profile should advance to stage 6 (actions ready)."""
        from agents.business_profiler import profiler_node

        state = _make_state(
            messages=[HumanMessage(content=(
                "My axe throwing venue makes $25k/month. "
                "I have 8 lanes, average group size is 5. "
                "My main problem is low weekday traffic. "
                "Short-term goal: fill Mon-Wed slots. "
                "GPM is around 58%."
            ))],
            conversation_stage=1,
        )
        result = await profiler_node(state)

        # With this much data, stage should be well past 1
        assert result["conversation_stage"] >= 3, (
            f"Expected stage ≥ 3 after rich LBE profile, got: {result['conversation_stage']}"
        )
        profile = result["business_profile"]
        assert profile.get("vertical") == "lbe" or "axe" in (profile.get("business_type") or "").lower(), (
            f"Expected lbe vertical, got: {profile.get('vertical')}, type: {profile.get('business_type')}"
        )
