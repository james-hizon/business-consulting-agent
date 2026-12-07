"""Two-tier memory for Consult B.

Short-term : Redis — per-session conversation history, TTL 2 hours.
Long-term  : Supabase pgvector (consult_b_profile_embeddings) — business
             profiles, persistent across sessions. Same Supabase project
             used everywhere (local dev and production share one instance),
             so there's no separate service to provision per environment.

Both layers degrade gracefully: any exception returns an empty result
so agents can always continue (the profiler will rebuild from context).
"""

from __future__ import annotations

import json
import logging

import redis.asyncio as aioredis

from core.profile_store import _get_client

try:
    from fastembed.embedding import FlagEmbedding
    _EMBED_AVAILABLE = True
except Exception:
    _EMBED_AVAILABLE = False

logger = logging.getLogger(__name__)

TABLE = "consult_b_profile_embeddings"
VECTOR_DIM = 384
SESSION_TTL = 7200  # 2 hours


class Memory:
    def __init__(self, redis_url: str = "redis://localhost:6379"):
        self.redis = aioredis.from_url(redis_url)
        self._embed_model = FlagEmbedding(model_name="BAAI/bge-small-en-v1.5") if _EMBED_AVAILABLE else None

    def _embed(self, text: str) -> list[float]:
        if self._embed_model is None:
            return [0.0] * VECTOR_DIM  # no-op when embeddings unavailable
        return next(iter(self._embed_model.embed([text]))).tolist()

    # ── Short-term (Redis) ───────────────────────────────────────────────────

    async def get_session_history(self, session_id: str) -> list[dict]:
        try:
            key = f"session:{session_id}"
            items = await self.redis.lrange(key, 0, -1)
            return [json.loads(i) for i in items]
        except Exception as e:
            logger.warning("get_session_history failed: %s", e)
            return []

    async def append_session_message(
        self, session_id: str, role: str, content: str
    ) -> None:
        try:
            key = f"session:{session_id}"
            msg = json.dumps({"role": role, "content": content})
            await self.redis.rpush(key, msg)
            await self.redis.expire(key, SESSION_TTL)
        except Exception as e:
            logger.warning("append_session_message failed: %s", e)

    # ── Long-term (Supabase pgvector) ────────────────────────────────────────

    async def upsert_profile(self, session_id: str, profile: dict) -> None:
        try:
            profile_text = json.dumps(profile)
            vector = self._embed(profile_text)

            client = await _get_client()
            await client.table(TABLE).upsert(
                {"session_id": session_id, "embedding": vector, "payload": profile},
                on_conflict="session_id",
            ).execute()

            # Also cache in Redis for fast reads
            await self.redis.setex(
                f"profile:{session_id}", SESSION_TTL, json.dumps(profile)
            )
        except Exception as e:
            logger.warning("upsert_profile failed: %s", e)

    async def get_profile(self, session_id: str) -> dict:
        # 1. Fast path: Redis
        try:
            raw = await self.redis.get(f"profile:{session_id}")
            if raw:
                return json.loads(raw)
        except Exception:
            pass

        # 2. Slow path: Supabase
        try:
            client = await _get_client()
            res = (
                await client.table(TABLE)
                .select("payload")
                .eq("session_id", session_id)
                .maybe_single()
                .execute()
            )
            if res.data:
                return res.data.get("payload") or {}
        except Exception as e:
            logger.warning("get_profile Supabase failed: %s", e)

        return {}

    async def close(self) -> None:
        await self.redis.aclose()
