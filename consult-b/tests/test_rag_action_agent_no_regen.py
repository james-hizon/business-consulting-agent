"""Regression tests: rag_node must not regenerate (and overwrite) an
already-delivered playbook when a later message is not a genuine rejection.

Bug context: once action_follow_up_step reaches 3 (playbook delivered), the
"step >= 2: generate recommendation" branch had no guard at all — every call
unconditionally called the LLM, generated a brand-new _Playbook, and
overwrote business_profile["playbook"]. A misclassified/ambiguous message
like "ok so what next" routed here as ACTION_REQUEST would silently produce
a reworded duplicate recommendation. These tests pin down the fix: when a
playbook already exists and the message isn't a rejection/different-option
request, rag_node must short-circuit before touching the LLM or the stored
playbook.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, HumanMessage


def _make_state(**overrides) -> dict:
    """Minimal valid AgentState dict, matching the pattern used in
    tests/test_agents.py and tests/test_integration.py."""
    base = {
        "messages": [],
        "session_id": "test-session-no-regen",
        "user_id": None,
        "business_profile": {},
        "conversation_stage": 11,
        "active_agent": "",
        "report": None,
        "cache_hit": False,
        "model_used": "",
        "trace_id": "",
        "iteration_count": 0,
        "escalate": False,
        "error": None,
        "target_metric": None,
        "user_preferences": [],
        "rejected_actions": [],
        "routing_intent": "ACTION_REQUEST",
        "action_follow_up_step": 0,
        "pending_checkin": None,
        "checkin_step": 0,
        "checkin_data": {},
        "cancellation_step": 0,
        "cancellation_data": {},
        "priority_shifted": False,
        "paywall_triggered": None,
        "custom_metrics": [],
        "ui_context": {},
        "vertical": None,
        "business_subtype": None,
        "is_subscribed": True,
    }
    base.update(overrides)
    return base


_EXISTING_PLAYBOOK = {
    "generated_at": "2026-07-01",
    "action_name": "launch a rebooking protocol",
    "target_metric": "Fix Retention Crisis",
    "main_problem": "low retention",
    "steps": [
        {"step": 1, "action": "Text every client 48 hours post-treatment."},
        {"step": 2, "action": "Train front desk to offer next appointment at checkout."},
        {"step": 3, "action": "Track rebooking rate weekly."},
    ],
    "tracked_metrics": [
        {"key": "rebooking_rate", "label": "Rebooking Rate", "unit": "%", "question": "What is your rebooking rate this month (%)?"},
    ],
    "metric_readings": [],
}


class TestRagNodeNoRegenerationGuard:

    async def test_already_delivered_and_ambiguous_message_skips_llm_and_keeps_playbook(self):
        """follow_up_step=3 + existing playbook + non-rejection message ('ok so
        what next') must short-circuit before the LLM call and must not mutate
        the stored playbook."""
        from agents.rag_action_agent import rag_node

        original_playbook = dict(_EXISTING_PLAYBOOK)
        state = _make_state(
            messages=[HumanMessage(content="ok so what next")],
            action_follow_up_step=3,
            business_profile={
                "playbook": original_playbook,
                "current_action_name": "Reactivate lapsed customers",
                "business_name": "Glow Med Spa",
            },
        )

        with patch(
            "agents.rag_action_agent.invoke_with_fallback",
            new_callable=AsyncMock,
        ) as mock_invoke:
            result = await rag_node(state)

        mock_invoke.assert_not_called()

        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "Reactivate lapsed customers" in last_msg.content
        assert "different recommendation" in last_msg.content.lower()

        # Playbook must be byte-for-byte unchanged, not silently overwritten.
        assert result["business_profile"]["playbook"] == original_playbook

    async def test_request_for_different_option_still_regenerates(self):
        """A genuine 'give me a different option' request must still fall
        through to real LLM regeneration, even though a playbook already
        exists and follow_up_step is 3."""
        from agents.rag_action_agent import _Playbook, rag_node

        new_playbook = _Playbook(
            action_name="launch a membership program",
            why_this_action="Your retention numbers point to recurring revenue as the fix.",
            steps=[
                "Design a simple monthly membership tier with one core perk.",
                "Pitch the membership to every client at checkout this week.",
                "Track membership signups weekly against a 10% target.",
            ],
            expected_result="Membership Program → recurring revenue → Net Profit improves",
            tracked_metrics=[],
        )

        state = _make_state(
            messages=[HumanMessage(content="give me a different option")],
            action_follow_up_step=3,
            business_profile={
                "playbook": dict(_EXISTING_PLAYBOOK),
                "current_action_name": "Reactivate lapsed customers",
                "business_name": "Glow Med Spa",
            },
        )

        with patch(
            "agents.rag_action_agent.invoke_with_fallback",
            new_callable=AsyncMock,
            return_value=new_playbook,
        ) as mock_invoke, patch(
            "agents.rag_action_agent.get_business_actions"
        ) as mock_tool:
            mock_tool.invoke.return_value = "[]"
            result = await rag_node(state)

        mock_invoke.assert_called_once()

        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "launch a membership program" in last_msg.content
        assert result["business_profile"]["playbook"]["action_name"] == "launch a membership program"

    async def test_first_time_generation_after_step_1_to_2_is_unaffected(self):
        """follow_up_step=2 (first-time generation, playbook not yet set)
        must proceed straight to generation — the guard only applies once
        follow_up_step >= 3."""
        from agents.rag_action_agent import _Playbook, rag_node

        generated_playbook = _Playbook(
            action_name="launch a referral program",
            why_this_action="You told us word-of-mouth has worked before, so amplifying it is low-risk.",
            steps=[
                "Identify your top 10 clients by revenue and reach out this week.",
                "Offer one free service for every successful referral.",
                "Track referrals for 30 days.",
            ],
            expected_result="Referral Program → more new customers → Net Profit improves",
            tracked_metrics=[],
        )

        state = _make_state(
            messages=[HumanMessage(content="Give me the action plan.")],
            action_follow_up_step=2,
            business_profile={
                "business_name": "Glow Med Spa",
                "marketing_spend": 500,
                "monthly_overhead_costs": 2000,
            },
        )

        with patch(
            "agents.rag_action_agent.invoke_with_fallback",
            new_callable=AsyncMock,
            return_value=generated_playbook,
        ) as mock_invoke, patch(
            "agents.rag_action_agent.get_business_actions"
        ) as mock_tool:
            mock_tool.invoke.return_value = "[]"
            result = await rag_node(state)

        mock_invoke.assert_called_once()
        assert "playbook" in result["business_profile"]
        assert result["business_profile"]["playbook"]["action_name"] == "launch a referral program"
