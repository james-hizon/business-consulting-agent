"""Regression tests: SemanticCache used to filter only by user_id, with no
conversation-stage isolation. The classifier is explicitly stage-dependent
(see classifier.py's _stage_context) — identical short text like "yes"/"ok"
means ACTION_REQUEST at stage 9-10 but SUPPORT at stage 11+. Within the
cache's 1hr TTL, a reply cached at one stage could be served back verbatim
at a different stage, bypassing the classifier and the whole LangGraph.

These tests confirm:
1. get() builds its Redis query filter with BOTH user_id and stage_bucket
   TAG clauses (not just user_id).
2. set() writes stage_bucket into the hset mapping.
3. main._cache_stage_bucket buckets stage 9-10 separately from stage 11+,
   matching classifier.py's _stage_context stage boundaries.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from core.semantic_cache import SemanticCache


def _make_cache(mock_redis) -> SemanticCache:
    """Build a SemanticCache with a fake Redis client and a fake embedding
    model, bypassing __init__ (which would otherwise open a real Redis
    connection and load the real sentence-transformers model)."""
    cache = SemanticCache.__new__(SemanticCache)
    cache.r = mock_redis
    cache.model = MagicMock()  # non-None so get()/set() don't early-return
    cache.threshold = 0.88
    cache.ttl = 3600
    cache._failures = 0
    cache._circuit_open_until = 0.0
    return cache


class TestSemanticCacheStageIsolation:
    async def test_get_filters_by_user_id_and_stage_bucket(self):
        mock_redis = MagicMock()
        mock_ft = MagicMock()
        mock_redis.ft.return_value = mock_ft
        mock_ft.search = AsyncMock(return_value=MagicMock(docs=[]))
        cache = _make_cache(mock_redis)

        with patch("core.semantic_cache.Query") as mock_query_cls:
            mock_query = MagicMock()
            mock_query_cls.return_value = mock_query
            mock_query.sort_by.return_value = mock_query
            mock_query.return_fields.return_value = mock_query
            mock_query.dialect.return_value = mock_query

            await cache.get("user-aaa", "yes", "profiling")

        query_string = mock_query_cls.call_args[0][0]
        assert "@user_id:{useraaa}" in query_string
        assert "@stage_bucket:{profiling}" in query_string

    async def test_get_stage_bucket_differentiates_two_lookups(self):
        """Same user, same query text, different stage buckets — the
        constructed filter must differ so a stage-9 cached reply can never
        satisfy a stage-11 lookup."""
        mock_redis = MagicMock()
        mock_ft = MagicMock()
        mock_redis.ft.return_value = mock_ft
        mock_ft.search = AsyncMock(return_value=MagicMock(docs=[]))
        cache = _make_cache(mock_redis)

        queries: list[str] = []
        with patch("core.semantic_cache.Query") as mock_query_cls:
            mock_query = MagicMock()
            mock_query_cls.return_value = mock_query
            mock_query.sort_by.return_value = mock_query
            mock_query.return_fields.return_value = mock_query
            mock_query.dialect.return_value = mock_query

            def _capture(q):
                queries.append(q)
                return mock_query

            mock_query_cls.side_effect = _capture

            await cache.get("user-aaa", "yes", "post_report")
            await cache.get("user-aaa", "yes", "tracking")

        assert queries[0] != queries[1]
        # _tag_safe strips non-alphanumerics (same as it does for user_id),
        # so "post_report" becomes "postreport" — still exact-match, just
        # without the underscore.
        assert "@stage_bucket:{postreport}" in queries[0]
        assert "@stage_bucket:{tracking}" in queries[1]

    async def test_set_writes_stage_bucket_into_hset_mapping(self):
        mock_redis = MagicMock()
        mock_redis.hset = AsyncMock()
        mock_redis.expire = AsyncMock()
        cache = _make_cache(mock_redis)

        await cache.set("user-aaa", "yes", '{"message": "hi"}', "tracking")

        mock_redis.hset.assert_called_once()
        _, kwargs = mock_redis.hset.call_args
        mapping = kwargs["mapping"]
        assert mapping["stage_bucket"] == "tracking"
        assert mapping["user_id"] == "useraaa"

    async def test_set_default_stage_bucket_is_tag_safe(self):
        """No stage_bucket passed — falls back through _tag_safe's empty
        handling (same as user_id's "anon" fallback), never a raw empty
        string that could be misinterpreted as an unfiltered TAG match."""
        mock_redis = MagicMock()
        mock_redis.hset = AsyncMock()
        mock_redis.expire = AsyncMock()
        cache = _make_cache(mock_redis)

        await cache.set("user-aaa", "yes", '{"message": "hi"}')

        _, kwargs = mock_redis.hset.call_args
        assert kwargs["mapping"]["stage_bucket"] == "anon"


class TestCacheStageBucketHelper:
    """Unit tests for main._cache_stage_bucket — no /chat TestClient harness
    exists in this repo yet, so this exercises the pure helper directly."""

    def test_stage_9_and_10_are_post_report_bucket(self):
        from main import _cache_stage_bucket

        assert _cache_stage_bucket(9) == "post_report"
        assert _cache_stage_bucket(10) == "post_report"

    def test_stage_11_plus_is_tracking_bucket(self):
        from main import _cache_stage_bucket

        assert _cache_stage_bucket(11) == "tracking"
        assert _cache_stage_bucket(16) == "tracking"

    def test_stage_9_and_stage_11_differ(self):
        """The exact regression scenario: 'yes' at stage 9 must not share a
        bucket with 'yes' at stage 11."""
        from main import _cache_stage_bucket

        assert _cache_stage_bucket(9) != _cache_stage_bucket(11)

    def test_stage_1_through_8_is_profiling_bucket(self):
        from main import _cache_stage_bucket

        assert _cache_stage_bucket(1) == "profiling"
        assert _cache_stage_bucket(8) == "profiling"
