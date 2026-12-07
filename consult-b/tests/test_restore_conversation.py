"""Tests for POST /conversation/restore — lets the frontend rehydrate its
visible chat history from the durably-saved conversation when localStorage
has nothing (different browser/device, a closed-then-reopened Incognito
window, or a cleared cache). Complements the main.py chat() restore, which
only feeds the LangGraph thread's context and was never reachable from the
frontend's rendered message list at all.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError
from starlette.requests import Request


def _request() -> Request:
    # slowapi's rate limiter needs a real Request (reads request.client.host),
    # a MagicMock/None fails its isinstance check.
    return Request({
        "type": "http", "method": "POST", "path": "/conversation/restore",
        "client": ("127.0.0.1", 1234), "headers": [], "query_string": b"",
    })


class TestRestoreRequestValidation:
    def test_valid_uuid_is_accepted(self):
        from models import RestoreRequest

        body = RestoreRequest(user_id="11111111-1111-4111-8111-111111111111")
        assert body.user_id == "11111111-1111-4111-8111-111111111111"

    def test_invalid_user_id_is_rejected(self):
        from models import RestoreRequest

        with pytest.raises(ValidationError):
            RestoreRequest(user_id="not-a-uuid")


class TestRestoreConversationEndpoint:
    async def test_returns_found_false_when_nothing_saved(self):
        from main import restore_conversation
        from models import RestoreRequest

        body = RestoreRequest(user_id="11111111-1111-4111-8111-111111111111")

        with patch("main.profile_store.load", new=AsyncMock(return_value=None)):
            result = await restore_conversation(_request(), body)

        assert result == {"found": False}

    async def test_returns_profile_and_converts_message_roles(self):
        """LangChain-style {type: human/ai/system} dicts must convert to the
        frontend's {role: user/assistant} shape, with system messages (prior-
        conversation summaries, not real chat turns) dropped entirely."""
        from main import restore_conversation
        from models import RestoreRequest

        saved = {
            "business_profile": {"business_name": "Meddy"},
            "report": {"gpm": 58},
            "target_metric": "Monthly Churn Rate",
            "stage": 6,
            "user_preferences": [],
            "rejected_actions": [],
            "messages": [
                {"type": "system", "content": "Summary of prior conversation: ..."},
                {"type": "human", "content": "I run a med spa."},
                {"type": "ai", "content": "Got it — what's your monthly revenue?"},
            ],
            "messages_summary": None,
            "custom_metrics": [],
        }
        body = RestoreRequest(user_id="11111111-1111-4111-8111-111111111111")

        with patch("main.profile_store.load", new=AsyncMock(return_value=saved)):
            result = await restore_conversation(_request(), body)

        assert result["found"] is True
        assert result["profile"] == {"business_name": "Meddy"}
        assert result["stage"] == 6
        assert result["target_metric"] == "Monthly Churn Rate"
        assert result["messages"] == [
            {"role": "user", "content": "I run a med spa."},
            {"role": "assistant", "content": "Got it — what's your monthly revenue?"},
        ]

    async def test_empty_saved_messages_list_is_handled(self):
        from main import restore_conversation
        from models import RestoreRequest

        saved = {
            "business_profile": {"business_name": "Meddy"},
            "report": {},
            "target_metric": None,
            "stage": 2,
            "user_preferences": [],
            "rejected_actions": [],
            "messages": [],
            "messages_summary": None,
            "custom_metrics": [],
        }
        body = RestoreRequest(user_id="11111111-1111-4111-8111-111111111111")

        with patch("main.profile_store.load", new=AsyncMock(return_value=saved)):
            result = await restore_conversation(_request(), body)

        assert result["found"] is True
        assert result["messages"] == []
