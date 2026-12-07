"""create_checkout_session must stamp Stripe checkout/subscription metadata
with a camelCase "userId" key — src/app/api/payment/webhook/route.ts is the
only webhook endpoint registered in Stripe for this project, and its handlers
key off metadata.userId (not user_id). Without it, checkout completion and
subscription cancellation/renewal events silently fail to resolve the user.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from starlette.requests import Request


def _mock_sb(user_data):
    sb = MagicMock()
    user_resp = MagicMock(data=user_data)
    sb.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute = AsyncMock(
        return_value=user_resp
    )
    return sb


class TestCreateCheckoutSessionMetadata:
    async def test_checkout_and_subscription_metadata_include_camelcase_user_id(self):
        from main import create_checkout_session
        from models import CheckoutRequest

        user_id = "11111111-1111-4111-8111-111111111111"
        sb = _mock_sb({"id": user_id, "email": "a@b.com", "first_name": "A", "last_name": "B",
                        "subscription_status": None})
        body = CheckoutRequest(user_id=user_id, plan="pro", session_id="sess-1")
        # slowapi's rate limiter needs a real Request (reads request.client.host),
        # a MagicMock fails its isinstance check.
        request = Request({
            "type": "http", "method": "POST", "path": "/payment/create-checkout-session",
            "client": ("127.0.0.1", 1234), "headers": [], "query_string": b"",
        })

        with patch("main.profile_store._get_client", new=AsyncMock(return_value=sb)), \
             patch("main._resolve_price_id", new=AsyncMock(return_value="price_123")), \
             patch("main.settings") as mock_settings, \
             patch("stripe.Customer.list") as mock_list, \
             patch("stripe.checkout.Session.create") as mock_create:
            mock_settings.stripe_restricted_api_key = "sk_test_x"
            mock_settings.stripe_success_url = "https://x/success"
            mock_settings.stripe_cancel_url = "https://x/cancel"
            mock_list.return_value = MagicMock(data=[MagicMock(id="cus_123")])
            mock_create.return_value = MagicMock(url="https://checkout", id="cs_123")

            await create_checkout_session(request, body)

        _, kwargs = mock_create.call_args
        assert kwargs["metadata"]["userId"] == user_id
        assert kwargs["metadata"]["user_id"] == user_id
        assert kwargs["subscription_data"]["metadata"]["userId"] == user_id
        assert kwargs["subscription_data"]["metadata"]["user_id"] == user_id
