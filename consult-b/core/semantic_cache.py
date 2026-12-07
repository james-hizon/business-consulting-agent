"""Semantic cache using fastembed + Redis HNSW (cosine similarity).

Architecture mirrors the Semantic-Caching-Layer reference repo:
- Embeddings: BAAI/bge-small-en-v1.5 via fastembed (384-dim, CPU-only)
- Index: Redis Stack HNSW with COSINE distance metric
- Similarity threshold: 0.88 (configurable)
- Circuit breaker: skip cache after 5 consecutive Redis failures for 60s
"""

from __future__ import annotations

import logging
import re
import time
import uuid

import numpy as np
import redis.asyncio as aioredis
from redis.commands.search.field import TagField, VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query

try:
    from sentence_transformers import SentenceTransformer
    _EMBED_AVAILABLE = True
except Exception:
    _EMBED_AVAILABLE = False

logger = logging.getLogger(__name__)

VECTOR_DIM = 384
# v3: added the stage_bucket TAG field for real per-conversation-stage
# isolation (previously get()/set() filtered only by user_id — see
# _tag_safe below). The classifier is explicitly stage-dependent: identical
# short text ("yes", "ok") means ACTION_REQUEST at stage 9-10 but SUPPORT
# at stage 11+ (see classifier.py's _stage_context). Two turns from the
# same user within the 1hr TTL could embed near-identically while meaning
# something completely different at a different stage, so a cache hit
# could serve a stale, wrong-stage reply verbatim without ever reaching the
# classifier or the graph. Renamed rather than migrating the old index in
# place: this is a purely rebuildable cache (1hr TTL), so a fresh index is
# simpler and more reliable than schema-introspection migration logic, and
# the old index's entries — cached under the pre-stage-isolation scheme —
# are exactly what we want to stop matching against, not carry forward.
#
# v2: added the user_id TAG field for real per-user isolation (previously
# user_id was only prepended to the embedded text, not enforced by Redis —
# see get()/set()). Renamed rather than migrating the old index in place:
# this is a purely rebuildable cache (1hr TTL), so a fresh index is simpler
# and more reliable than schema-introspection migration logic, and the old
# index's entries — cached under the pre-isolation scheme — are exactly
# what we want to stop matching against, not carry forward.
INDEX_NAME = "cache_idx_v3"
KEY_PREFIX = "cache:v3:"


def _tag_safe(value: str) -> str:
    """RediSearch TAG values treat characters like '-' as syntax (UUIDs are
    full of them) and need escaping to match literally. This value is only
    ever used as an internal exact-match filter key, never displayed or
    parsed back — stripping non-alphanumerics is simpler and equally unique
    than escaping, and can't be misinterpreted as query syntax. Used for both
    user_id and stage_bucket TAG values (see get()/set())."""
    return re.sub(r"[^a-zA-Z0-9]", "", value or "anon") or "anon"


class SemanticCache:
    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        threshold: float = 0.88,
        ttl: int = 3600,
    ):
        self.r = aioredis.from_url(redis_url, protocol=2)
        self.model = SentenceTransformer("BAAI/bge-small-en-v1.5") if _EMBED_AVAILABLE else None
        self.threshold = threshold
        self.ttl = ttl
        self._failures = 0
        self._circuit_open_until = 0.0

    def _circuit_open(self) -> bool:
        if self._failures >= 5 and time.time() < self._circuit_open_until:
            return True
        if time.time() >= self._circuit_open_until:
            self._failures = 0  # reset after cooldown
        return False

    def _record_failure(self) -> None:
        self._failures += 1
        if self._failures >= 5:
            self._circuit_open_until = time.time() + 60.0
            logger.warning("SemanticCache circuit opened for 60s")

    def _embed(self, text: str) -> bytes | None:
        if self.model is None:
            return None
        vec = self.model.encode(text, normalize_embeddings=True).astype(np.float32)
        return vec.tobytes()

    async def ensure_index(self) -> None:
        """Create the HNSW index if it doesn't exist. Safe to call repeatedly."""
        try:
            await self.r.ft(INDEX_NAME).info()
        except Exception:
            schema = (
                TagField("user_id"),
                TagField("stage_bucket"),
                VectorField(
                    "embedding",
                    "HNSW",
                    {
                        "TYPE": "FLOAT32",
                        "DIM": VECTOR_DIM,
                        "DISTANCE_METRIC": "COSINE",
                    },
                ),
            )
            definition = IndexDefinition(prefix=[KEY_PREFIX], index_type=IndexType.HASH)
            await self.r.ft(INDEX_NAME).create_index(schema, definition=definition)
            logger.info("Created Redis HNSW index '%s'", INDEX_NAME)

    async def get(self, user_id: str, query: str, stage_bucket: str = "") -> str | None:
        if self.model is None or self._circuit_open():
            return None
        try:
            vec_bytes = self._embed(query)
            # TAG-filter by user AND conversation-stage bucket before the KNN
            # vector search — confirmed live: previously user_id was only
            # prepended to the embedded TEXT ("user123:what's my gpm?"), not
            # used as a real isolation filter. Embedding models capture
            # meaning, not arbitrary ID tokens, so two different users asking
            # near-identical questions could exceed the similarity threshold
            # and one would get served the other's cached, business-specific
            # answer. A TAG filter makes isolation exact instead of
            # probabilistic. stage_bucket exists for the same reason: the
            # classifier treats identical short text ("yes", "ok") differently
            # depending on conversation stage (see classifier.py's
            # _stage_context), so without this filter a cached reply from one
            # stage could be served verbatim to a different stage within the
            # 1hr TTL.
            uid = _tag_safe(user_id)
            bucket = _tag_safe(stage_bucket)
            q = (
                Query(f"(@user_id:{{{uid}}} @stage_bucket:{{{bucket}}})=>[KNN 1 @embedding $vec AS dist]")
                .sort_by("dist")
                .return_fields("response", "dist")
                .dialect(2)
            )
            res = await self.r.ft(INDEX_NAME).search(q, query_params={"vec": vec_bytes})
            if res.docs:
                distance = float(res.docs[0].dist)
                similarity = 1.0 - distance
                if similarity >= self.threshold:
                    logger.debug("Cache HIT (similarity=%.3f)", similarity)
                    # Increment hit counter
                    await self.r.hincrby(res.docs[0].id, "hit_count", 1)
                    return res.docs[0].response
            return None
        except Exception as e:
            self._record_failure()
            logger.warning("SemanticCache.get failed: %s", e)
            return None

    async def set(self, user_id: str, query: str, response: str, stage_bucket: str = "") -> None:
        if self.model is None or self._circuit_open():
            return
        try:
            # Embed the clean query alone (no user_id prefix) now that
            # isolation is enforced by the user_id (and stage_bucket) TAG
            # fields, not the text — also improves hit rate for the same
            # user's rephrased questions, since the arbitrary ID token no
            # longer dilutes the embedding.
            vec_bytes = self._embed(query)
            key = f"{KEY_PREFIX}{uuid.uuid4()}"
            await self.r.hset(
                key,
                mapping={
                    "user_id": _tag_safe(user_id),
                    "stage_bucket": _tag_safe(stage_bucket),
                    "query": query,
                    "response": response,
                    "embedding": vec_bytes,
                    "hit_count": 0,
                },
            )
            await self.r.expire(key, self.ttl)
        except Exception as e:
            self._record_failure()
            logger.warning("SemanticCache.set failed: %s", e)

    async def close(self) -> None:
        await self.r.aclose()