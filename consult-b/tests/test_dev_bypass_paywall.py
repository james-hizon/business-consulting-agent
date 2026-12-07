"""dev_bypass_paywall must stamp both subscription_status and subscription_plan
in the same update — human-consultant access is now Max-plan-only (gated on
users.subscription_plan == 'max' in the consultant browse/select routes), so
a tester simulating "bought Max" vs "bought Pro" needs both fields set
correctly, mirroring the real Stripe webhook's update shape (main.py, the
checkout.session.completed handler).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request


def _mock_sb(user_data):
    sb = MagicMock()
    user_resp = MagicMock(data=user_data)
    sb.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute = AsyncMock(
        return_value=user_resp
    )
    update_mock = MagicMock()
    update_mock.eq.return_value.execute = AsyncMock(return_value=MagicMock())
    sb.table.return_value.update = MagicMock(return_value=update_mock)
    return sb, update_mock


def _request() -> Request:
    # slowapi's rate limiter needs a real Request (reads request.client.host),
    # a MagicMock fails its isinstance check.
    return Request({
        "type": "http", "method": "POST", "path": "/dev/bypass-paywall",
        "client": ("127.0.0.1", 1234), "headers": [], "query_string": b"",
    })


class TestDevBypassPaywallRequestValidation:
    def test_valid_plan_values_are_accepted(self):
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        for plan in ("pro", "growth", "max"):
            body = DevBypassPaywallRequest(user_id=user_id, plan=plan)
            assert body.plan == plan

    def test_invalid_plan_value_is_rejected(self):
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        with pytest.raises(ValidationError):
            DevBypassPaywallRequest(user_id=user_id, plan="enterprise")

    def test_plan_is_required_with_no_default(self):
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        with pytest.raises(ValidationError):
            DevBypassPaywallRequest(user_id=user_id)


class TestDevBypassPaywallEndpoint:
    async def test_bypass_with_max_plan_sets_both_fields(self):
        from main import dev_bypass_paywall
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        sb, update_mock = _mock_sb({"id": user_id, "email": "supertest@example.com"})
        body = DevBypassPaywallRequest(user_id=user_id, plan="max")

        with patch("main.profile_store._get_client", new=AsyncMock(return_value=sb)):
            result = await dev_bypass_paywall(_request(), body)

        assert result == {"success": True}
        sb.table.return_value.update.assert_called_once_with(
            {"subscription_status": "active", "subscription_plan": "max"}
        )
        update_mock.eq.assert_called_once_with("id", user_id)

    async def test_bypass_with_pro_plan_sets_both_fields(self):
        from main import dev_bypass_paywall
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        sb, update_mock = _mock_sb({"id": user_id, "email": "supertest@example.com"})
        body = DevBypassPaywallRequest(user_id=user_id, plan="pro")

        with patch("main.profile_store._get_client", new=AsyncMock(return_value=sb)):
            result = await dev_bypass_paywall(_request(), body)

        assert result == {"success": True}
        sb.table.return_value.update.assert_called_once_with(
            {"subscription_status": "active", "subscription_plan": "pro"}
        )

    async def test_gating_still_rejects_non_test_accounts_when_bypass_disabled(self):
        """_can_dev_bypass_paywall gating is unchanged by the plan addition —
        a non-"supertest" email with settings.enable_dev_bypass off must
        still 403, regardless of which plan was requested."""
        from main import dev_bypass_paywall
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        sb, update_mock = _mock_sb({"id": user_id, "email": "real-user@example.com"})
        body = DevBypassPaywallRequest(user_id=user_id, plan="max")

        with patch("main.profile_store._get_client", new=AsyncMock(return_value=sb)), \
             patch("main.settings") as mock_settings:
            mock_settings.enable_dev_bypass = False
            with pytest.raises(HTTPException) as exc_info:
                await dev_bypass_paywall(_request(), body)

        assert exc_info.value.status_code == 403
        update_mock.eq.assert_not_called()

    async def test_missing_user_still_404s(self):
        from main import dev_bypass_paywall
        from models import DevBypassPaywallRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        sb, _ = _mock_sb(None)
        body = DevBypassPaywallRequest(user_id=user_id, plan="max")

        with patch("main.profile_store._get_client", new=AsyncMock(return_value=sb)):
            with pytest.raises(HTTPException) as exc_info:
                await dev_bypass_paywall(_request(), body)

        assert exc_info.value.status_code == 404
