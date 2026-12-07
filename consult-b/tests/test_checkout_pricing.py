"""Tests for 3-tier launch price selection in create_checkout_session.

_resolve_price_id must never be tested against a live Supabase/Stripe
connection — mock the query chain so this stays a fast, offline unit test.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch


def _mock_supabase_client(count: int):
    """Build a mock chain matching sb.table(...).select(...).eq(...).execute()."""
    execute_result = MagicMock(count=count)
    chain = MagicMock()
    chain.table.return_value.select.return_value.eq.return_value.execute = AsyncMock(
        return_value=execute_result
    )
    return chain


def _patch_pro_prices(mock_settings):
    mock_settings.stripe_pro_monthly_price_id_297 = "price_tier1"
    mock_settings.stripe_pro_monthly_price_id_397 = "price_tier2"
    mock_settings.stripe_pro_monthly_price_id_497 = "price_regular"


class TestResolvePriceId:
    async def test_below_tier1_cap_returns_tier1_price(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=9)
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_tier1"

    async def test_at_tier1_cap_returns_tier2_price(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=10)
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_tier2"

    async def test_between_tier1_and_tier2_cap_returns_tier2_price(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=57)
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_tier2"

    async def test_at_tier2_cap_returns_regular_price(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=100)
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_regular"

    async def test_above_tier2_cap_returns_regular_price(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=250)
        with patch("main.settings") as mock_settings:
            mock_settings.stripe_growth_monthly_price_id_497 = "price_tier1"
            mock_settings.stripe_growth_monthly_price_id_797 = "price_tier2"
            mock_settings.stripe_growth_monthly_price_id_997 = "price_regular"
            price_id = await _resolve_price_id(sb, "growth")

        assert price_id == "price_regular"

    async def test_max_plan_uses_same_tiering_as_pro_and_growth(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=5)
        with patch("main.settings") as mock_settings:
            mock_settings.stripe_max_monthly_price_id_10000 = "price_max_tier1"
            mock_settings.stripe_max_monthly_price_id_20000 = "price_max_tier2"
            mock_settings.stripe_max_monthly_price_id_30000 = "price_max_regular"
            price_id = await _resolve_price_id(sb, "max")

        assert price_id == "price_max_tier1"
        sb.table.return_value.select.return_value.eq.assert_called_once_with(
            "subscription_plan", "max"
        )

    async def test_missing_tier1_price_falls_back_to_regular_immediately(self):
        """If tier 1 isn't configured, don't error — just use regular, no DB call needed."""
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=0)
        with patch("main.settings") as mock_settings:
            mock_settings.stripe_pro_monthly_price_id_297 = ""
            mock_settings.stripe_pro_monthly_price_id_397 = "price_tier2"
            mock_settings.stripe_pro_monthly_price_id_497 = "price_regular"
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_regular"
        sb.table.assert_not_called()

    async def test_missing_tier2_price_skips_straight_to_regular_at_tier1_cap(self):
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=42)
        with patch("main.settings") as mock_settings:
            mock_settings.stripe_pro_monthly_price_id_297 = "price_tier1"
            mock_settings.stripe_pro_monthly_price_id_397 = ""
            mock_settings.stripe_pro_monthly_price_id_497 = "price_regular"
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_regular"

    async def test_count_query_failure_falls_back_to_tier1_price_not_500(self):
        """If subscription_plan doesn't exist yet (pending migration) or any other
        DB error occurs, checkout must not 500 — worst case is an extra
        discounted signup, not a broken purchase flow."""
        from main import _resolve_price_id

        sb = MagicMock()
        sb.table.return_value.select.return_value.eq.return_value.execute = AsyncMock(
            side_effect=Exception("column users.subscription_plan does not exist")
        )
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            price_id = await _resolve_price_id(sb, "pro")

        assert price_id == "price_tier1"

    async def test_counts_filter_by_plan_column(self):
        """The count query must filter on subscription_plan=<plan>, not count all users."""
        from main import _resolve_price_id

        sb = _mock_supabase_client(count=3)
        with patch("main.settings") as mock_settings:
            _patch_pro_prices(mock_settings)
            await _resolve_price_id(sb, "pro")

        sb.table.return_value.select.return_value.eq.assert_called_once_with(
            "subscription_plan", "pro"
        )
