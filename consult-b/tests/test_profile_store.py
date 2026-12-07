"""Unit tests for core.profile_store — subscription gate + Complete Reset wipe.

Supabase client is faked with a minimal chainable stub; no network calls.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest


class _FakeResponse:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, response):
        self._response = response

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def maybe_single(self):
        return self

    def delete(self):
        return self

    async def execute(self):
        return self._response


class _FakeClient:
    def __init__(self, response):
        self._response = response

    def table(self, name):
        return _FakeQuery(self._response)


@pytest.mark.asyncio
async def test_is_subscribed_true_when_active():
    from core import profile_store

    fake = _FakeClient(_FakeResponse({"subscription_status": "active"}))
    with patch.object(profile_store, "_get_client", AsyncMock(return_value=fake)):
        assert await profile_store.is_subscribed("user-1") is True


@pytest.mark.asyncio
async def test_is_subscribed_false_when_inactive():
    from core import profile_store

    fake = _FakeClient(_FakeResponse({"subscription_status": "cancelled"}))
    with patch.object(profile_store, "_get_client", AsyncMock(return_value=fake)):
        assert await profile_store.is_subscribed("user-1") is False


@pytest.mark.asyncio
async def test_is_subscribed_false_when_user_missing():
    from core import profile_store

    fake = _FakeClient(_FakeResponse(None))
    with patch.object(profile_store, "_get_client", AsyncMock(return_value=fake)):
        assert await profile_store.is_subscribed("user-1") is False


@pytest.mark.asyncio
async def test_is_subscribed_defaults_to_deny_on_error():
    from core import profile_store

    with patch.object(profile_store, "_get_client", AsyncMock(side_effect=RuntimeError("down"))):
        assert await profile_store.is_subscribed("user-1") is False


@pytest.mark.asyncio
async def test_delete_calls_supabase_delete():
    from core import profile_store

    fake = _FakeClient(_FakeResponse(None))
    with patch.object(profile_store, "_get_client", AsyncMock(return_value=fake)):
        await profile_store.delete("user-1")  # no exception = success


@pytest.mark.asyncio
async def test_delete_raises_on_error():
    from core import profile_store

    with patch.object(profile_store, "_get_client", AsyncMock(side_effect=RuntimeError("down"))):
        with pytest.raises(RuntimeError):
            await profile_store.delete("user-1")
