"""Regression tests for 4 supervisor routing bugs — all share one root cause:
deterministic regexes doing `.search()` over the ENTIRE last user message with
no guard against the message also containing a genuine, different request
(a real question, or a different intent like cancellation).

All 4 fixes are pure regex/deterministic logic in agents/supervisor.py — no
LLM calls, no live API/DB calls (same style as test_agents.py).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage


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
        "checkin_step": 0,
        "checkin_data": {},
        "cancellation_step": 0,
        "action_follow_up_step": 0,
        "vertical": None,
        "business_subtype": None,
        "is_subscribed": False,
    }
    base.update(overrides)
    return base


# ===========================================================================
# Bug 1 — goodbye/opt-out regex swallows compound messages
# ===========================================================================


class TestGoodbyeOptOutQuestionGuard:
    async def test_goodbye_does_not_fire_when_message_also_contains_a_question(self):
        """'Thanks for your help! What should I do next?' must NOT be treated
        as a goodbye — the trailing question needs to reach the classifier."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            conversation_stage=11,
            messages=[HumanMessage(content="Thanks for your help! What should I do next?")],
        )
        result = await supervisor_node(state)

        assert result.get("routing_intent") != "_GOODBYE"
        assert result.get("conversation_stage") != 16

    async def test_goodbye_still_fires_without_a_question(self):
        """A plain goodbye with no '?' must still terminate the conversation."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            conversation_stage=11,
            messages=[HumanMessage(content="Thanks so much, bye!")],
        )
        result = await supervisor_node(state)

        assert result["routing_intent"] == "_GOODBYE"
        assert result["conversation_stage"] == 16

    async def test_opt_out_does_not_fire_when_message_also_contains_a_question(self):
        from agents.supervisor import supervisor_node

        profile = {"follow_up": {"state": "ACTIVE"}}
        state = _make_state(
            conversation_stage=11,
            business_profile=profile,
            messages=[HumanMessage(content="Please stop messaging me, but what about my refund?")],
        )
        result = await supervisor_node(state)

        assert result.get("routing_intent") != "_OPT_OUT"

    async def test_opt_out_still_fires_without_a_question(self):
        from agents.supervisor import supervisor_node

        profile = {"follow_up": {"state": "ACTIVE"}}
        state = _make_state(
            conversation_stage=11,
            business_profile=profile,
            messages=[HumanMessage(content="Please stop messaging me")],
        )
        result = await supervisor_node(state)

        assert result["routing_intent"] == "_OPT_OUT"


# ===========================================================================
# Bug 2 — priority-shift yes/no has no "genuine question" escape hatch
# ===========================================================================


class TestPriorityShiftQuestionGuard:
    def _pending_shift_profile(self) -> dict:
        return {
            "pending_priority_shift": {
                "to_target": "churn_rate",
                "from_target": "gross_margin",
                "reason": "churn spiked",
            },
            "current_action_name": "Raise prices",
            "backlog_actions": [],
        }

    async def test_ambiguous_when_message_contains_a_question(self):
        """'ok, but what happens to my other action?' contains 'ok' (matches
        _SHIFT_YES_RE) but also a genuine question — must fall through as
        ambiguous, not force the yes-branch."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            business_profile=self._pending_shift_profile(),
            messages=[HumanMessage(content="ok, but what happens to my other action?")],
        )
        result = await supervisor_node(state)

        assert result.get("routing_intent") != "_PRIORITY_SWITCHED"
        assert result.get("routing_intent") != "_PRIORITY_KEPT"
        # shift must remain pending since it fell through as ambiguous
        assert result["business_profile"]["pending_priority_shift"] is not None

    async def test_yes_branch_still_fires_without_a_question(self):
        from agents.supervisor import supervisor_node

        state = _make_state(
            business_profile=self._pending_shift_profile(),
            messages=[HumanMessage(content="ok, switch")],
        )
        result = await supervisor_node(state)

        assert result["routing_intent"] == "_PRIORITY_SWITCHED"
        assert result["business_profile"]["pending_priority_shift"] is None


# ===========================================================================
# Bug 3 — check-in escape hatch swallows a real cancellation
# ===========================================================================


class TestCheckinEscapeCancelHandoff:
    async def test_cancel_intent_clears_pending_checkin_and_falls_through(self):
        """'cancel my subscription' while a check-in is pending must abandon
        the pending check-in and fall through toward cancellation routing —
        NOT return the generic check-in-escape reply."""
        from agents.supervisor import route_from_supervisor, supervisor_node

        state = _make_state(
            pending_checkin="monthly",
            checkin_step=1,
            checkin_data={"_p_revenue": 52000.0},
            messages=[HumanMessage(content="cancel my subscription")],
        )
        result = await supervisor_node(state)

        assert result.get("routing_intent") != "_CHECKIN_ESCAPE"
        assert not result.get("pending_checkin")
        assert result.get("checkin_step") == 0
        assert result.get("checkin_data") == {}
        # Execution must have fallen through (not returned early with the
        # generic escape reply) so route_from_supervisor now naturally
        # routes to cancellation_agent.
        assert route_from_supervisor(result) == "cancellation_agent"

    async def test_non_cancel_escape_still_returns_generic_reply_unchanged(self):
        """'talk to a human' with pending_checkin set must still hit the
        original generic escape-hatch behavior."""
        from agents.supervisor import supervisor_node

        state = _make_state(
            pending_checkin="monthly",
            checkin_step=1,
            checkin_data={"_p_revenue": 52000.0},
            messages=[HumanMessage(content="talk to a human")],
        )
        result = await supervisor_node(state)

        assert result["routing_intent"] == "_CHECKIN_ESCAPE"
        assert result["escalate"] is True
        assert result["pending_checkin"] == "monthly"
        assert result["checkin_step"] == 1
        assert result["checkin_data"] == {"_p_revenue": 52000.0}
        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "support@provensuccess.ai" in last_msg.content


# ===========================================================================
# Bug 4 — cancellation regex misses "cancel ... refund" phrasing
# ===========================================================================


class TestCancelIntentRefundPhrasing:
    def test_cancel_and_refund_matches(self):
        from agents.supervisor import _CANCEL_INTENT_RE

        assert _CANCEL_INTENT_RE.search("I want to cancel and get a refund")

    def test_refund_before_cancel_matches(self):
        from agents.supervisor import _CANCEL_INTENT_RE

        assert _CANCEL_INTENT_RE.search("Can I get a refund if I cancel?")

    def test_bare_cancel_without_subscription_or_refund_does_not_match(self):
        from agents.supervisor import _CANCEL_INTENT_RE

        assert not _CANCEL_INTENT_RE.search("cancel this recommendation")

    def test_existing_subscription_phrasing_still_matches(self):
        from agents.supervisor import _CANCEL_INTENT_RE

        assert _CANCEL_INTENT_RE.search("cancel my subscription")
