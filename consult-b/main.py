import asyncio
import json
import logging
import re
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import bleach
import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, Request, Security, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from langgraph.checkpoint.memory import MemorySaver

from agents.supervisor import build_graph
from config import settings
from core import profile_store
from core.llm_utils import REASONING_LEAK_FALLBACK, detect_reasoning_leak
from core.semantic_cache import SemanticCache
from core.state import AgentState
from harness.guardrails import validate_input_nemo, validate_output_guardrails
from harness.security import verify_api_key
from models import (
    ChatRequest,
    ChatResponse,
    CheckoutRequest,
    CheckoutResponse,
    DevBypassPaywallRequest,
    FlagRequest,
    HealthResponse,
    ResetRequest,
    RestoreRequest,
)

logger = logging.getLogger(__name__)

_app_state: dict = {}

_MSG_TYPE_MAP: dict = {}  # populated lazily below

_SUMMARIZE_PROMPT = """\
You are compressing a business consulting conversation into a memory record.
Preserve ALL of the following that appear — omit nothing that was stated:

1. Business identity: name, type, location
2. Metrics (exact values): revenue, churn, orders/day, margins, LTGP:CAC, etc.
3. Current focus area / OKR target and whether it was met
4. Actions recommended (exact names) and the user's response (accepted / rejected / deferred)
5. User constraints: budget, team size, time availability, past attempts
6. Key decisions or commitments the user made
7. Any metric updates the user reported during the conversation

Output a dense paragraph (5-8 sentences). No bullet points. No filler phrases.
Every sentence must carry a fact. This record will be injected into future sessions
as the agent's only memory of prior context — completeness matters more than brevity.\
"""


_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def _serialize_messages(messages: list) -> list[dict]:
    """Convert LangChain message objects to plain dicts for Supabase storage."""
    return [
        {"type": getattr(m, "type", "human"), "content": getattr(m, "content", "")}
        for m in messages
        if getattr(m, "type", "") in ("human", "ai", "system")
    ]


def _deserialize_messages(raw: list[dict]) -> list:
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    _map = {"human": HumanMessage, "ai": AIMessage, "system": SystemMessage}
    return [_map.get(d["type"], HumanMessage)(content=d["content"]) for d in raw]


def _thread_needs_history_seed(thread_state_values: dict) -> bool:
    """True only when this thread's LangGraph checkpoint has no prior messages
    (first-ever turn, or state lost to a restart) — the only time it's safe to
    inject the Supabase-restored summary/history into initial_state.

    The `messages` state channel uses the add_messages reducer, which APPENDS
    rather than replaces, and restored messages carry no stable .id, so
    add_messages can't recognize them as already present. Injecting restored
    history on every turn (not just the first) was confirmed live to
    duplicate it every single call, compounding turn over turn until a real
    session hit ~97,445 tokens within one continuous run. An ongoing thread's
    checkpoint already carries every prior turn forward on its own."""
    return not thread_state_values.get("messages")


def _cache_stage_bucket(stage: int) -> str:
    """Bucket boundaries mirror classifier.py's _stage_context: the
    classifier isn't even invoked before stage 9 (see supervisor.py's
    route_from_supervisor), and it treats stage 9-10 vs stage 11+ as
    meaningfully different for identical short text ("yes", "ok" mean
    ACTION_REQUEST at 9-10, but SUPPORT at 11+). Used to isolate the
    semantic cache by conversation stage so a reply cached under one
    stage's meaning is never served back under another (see
    semantic_cache.py's stage_bucket TAG field)."""
    if stage <= 8:
        return "profiling"
    if stage <= 10:
        return "post_report"
    return "tracking"


async def _maybe_summarize(
    messages: list,
    existing_summary: str | None,
) -> tuple[list, str | None]:
    """If messages exceed KEEP_LAST, LLM-summarize the excess and trim."""
    from core.profile_store import KEEP_LAST
    if len(messages) <= KEEP_LAST:
        return messages, existing_summary

    to_summarize = messages[:-KEEP_LAST]
    keep = messages[-KEEP_LAST:]

    lines = []
    if existing_summary:
        lines.append(f"Previous summary:\n{existing_summary}\n")
    for m in to_summarize:
        role = "User" if getattr(m, "type", "") == "human" else "RevSharrk"
        # Scrub before feeding into the summarization prompt below, not just
        # after — a message persisted before today's reasoning-leak fixes (or
        # any future gap) could otherwise get paraphrased into `new_summary`,
        # spreading the leak into ongoing conversation context even after the
        # original raw message is trimmed away by `keep` below.
        content = getattr(m, "content", "")
        if detect_reasoning_leak(content):
            content = REASONING_LEAK_FALLBACK
        lines.append(f"{role}: {content}")

    try:
        from langchain_core.messages import HumanMessage as HM, SystemMessage as SM
        from core.llm_utils import invoke_with_fallback
        # Routed through the full fallback chain, not a single fixed model —
        # a hardcoded llama-3.1-8b-instant (6000 TPM, the lowest in the chain)
        # started failing with 413 "request too large" as soon as a real
        # conversation grew past a few rounds, since summarization input only
        # grows over a session's lifetime. Falling back to a higher-TPM model
        # keeps this working instead of silently losing summary coverage.
        result = await invoke_with_fallback([SM(content=_SUMMARIZE_PROMPT), HM(content="\n".join(lines))])
        new_summary = result.content
    except Exception as exc:
        logger.warning("message summarization failed: %s", exc)
        new_summary = existing_summary  # keep old summary rather than losing it

    return keep, new_summary

limiter = Limiter(key_func=get_remote_address, default_limits=["20/minute"])


class _NullPipeline:
    def sadd(self, *a): return self
    def scard(self, *a): return self
    def expire(self, *a): return self
    async def execute(self): return [True, 0, True]  # was_new=True, count=0, won't exceed limit

class _NullRedis:
    """Drop-in stub when Redis is unavailable. Session-limit and flag storage silently no-op."""
    async def ping(self): raise ConnectionError("Redis unavailable")
    def pipeline(self): return _NullPipeline()
    async def sadd(self, *a): return 1
    async def scard(self, *a): return 0
    async def srem(self, *a): return 1
    async def expire(self, *a): return 1
    async def lpush(self, *a): return 1
    async def aclose(self): pass

class _NullCache:
    """No-op semantic cache when Redis is unavailable."""
    async def get(self, user_id, query, stage_bucket=""): return None
    async def set(self, user_id, query, response, stage_bucket=""): pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Try Redis; degrade gracefully if not available
    redis_ok = False
    redis_client: aioredis.Redis | _NullRedis = _NullRedis()
    try:
        _rc = aioredis.from_url(settings.redis_url, decode_responses=True)
        await _rc.ping()
        redis_client = _rc
        redis_ok = True
        logger.info("Redis connected: %s", settings.redis_url)
    except Exception as e:
        logger.warning("Redis unavailable (%s) — using in-memory fallbacks (session limits & cache disabled)", e)

    if redis_ok:
        cache = SemanticCache(
            redis_url=settings.redis_url,
            threshold=settings.semantic_cache_threshold,
            ttl=settings.semantic_cache_ttl,
        )
    else:
        cache = _NullCache()

    langfuse_client = None
    if settings.langfuse_public_key and settings.langfuse_secret_key:
        try:
            from langfuse import Langfuse
            kwargs = {
                "public_key": settings.langfuse_public_key,
                "secret_key": settings.langfuse_secret_key,
            }
            if settings.langfuse_base_url:
                kwargs["host"] = settings.langfuse_base_url
            langfuse_client = Langfuse(**kwargs)
        except Exception as e:
            logger.warning("Langfuse init failed (disabled): %s", e)

    # ponytail: MemorySaver — loses state on restart; upgrade to Redis Stack (redis-stack)
    # when cross-worker persistence is needed
    checkpointer = MemorySaver()
    graph = build_graph(checkpointer=checkpointer)
    _app_state["redis"] = redis_client
    _app_state["cache"] = cache
    _app_state["graph"] = graph
    _app_state["langfuse"] = langfuse_client
    mode = "Redis + in-memory checkpointer" if redis_ok else "in-memory (no Redis)"
    logger.info("Consult B started on port %s (%s)", settings.port, mode)

    # Fire-and-forget: build the BM25 knowledge-base indexes in the background
    # instead of blocking startup on them. Overlaps index loading with the
    # cold-start window (triggered by the frontend's /health wake-up ping)
    # so it's usually done before any real conversation reaches a RAG turn.
    def _preload_knowledge_bases() -> None:
        from tools import framework_retriever
        framework_retriever.preload()

    threading.Thread(target=_preload_knowledge_bases, daemon=True).start()

    yield

    await redis_client.aclose()
    if langfuse_client:
        langfuse_client.flush()
    logger.info("Consult B shut down")


app = FastAPI(
    title="Consult B",
    version="0.1.0",
    description="FastAPI + LangGraph multi-agent consulting service",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.allowed_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=True)


async def _require_api_key(api_key: str = Security(api_key_header)) -> str:
    await verify_api_key(api_key)
    return api_key


@app.get("/health", response_model=HealthResponse, tags=["ops"])
async def health() -> HealthResponse:
    redis_ok = False

    try:
        await _app_state["redis"].ping()
        redis_ok = True
    except Exception:
        logger.warning("Redis health check failed")

    overall = "ok" if redis_ok else "degraded"
    return HealthResponse(status=overall, redis=redis_ok)


@app.post(
    "/chat",
    response_model=ChatResponse,
    tags=["chat"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("10/minute")
async def chat(request: Request, body: ChatRequest) -> ChatResponse:
    cache: SemanticCache = _app_state["cache"]
    graph = _app_state["graph"]
    redis_client: aioredis.Redis = _app_state["redis"]

    # 1. Sanitize
    clean_message = bleach.clean(body.message)

    # 2. NeMo input guardrail (raises ValueError if blocked)
    try:
        await validate_input_nemo(clean_message)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # 2a. Subscription check — gates stage >= 9 content (see supervisor.route_from_supervisor)
    # and the free-tier daily new-chat cap below. Paying users are exempt from both.
    is_subscribed = await profile_store.is_subscribed(body.user_id) if body.user_id else False
    # ponytail: temporary diagnostic for a live bug (paywall upsell shown to a
    # confirmed-active-Max user) — remove once root-caused. Logs the exact
    # user_id this request resolved to and what is_subscribed came back as.
    logger.warning("chat: user_id=%s is_subscribed=%s stage=%s", body.user_id, is_subscribed, body.stage)

    # 2b. Daily new-chat limit — anti-abuse guardrail, not a real usage constraint.
    # Free/pre-payment users: 3/day (guards against users stuck thrashing onboarding).
    # Subscribers: 20/day (generous for real multi-thread use; still a backstop against
    # runaway scripts or one paid seat being shared across many "customers").
    if body.user_id:
        _daily_cap = 20 if is_subscribed else 3
        _today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        _sess_key = f"sessions:{body.user_id}:{_today}"
        _pipe = redis_client.pipeline()
        _pipe.sadd(_sess_key, body.session_id)
        _pipe.scard(_sess_key)
        _pipe.expire(_sess_key, 90000)  # 25h TTL — auto-cleanup
        _was_new, _count, _ = await _pipe.execute()
        if _was_new and _count > _daily_cap:
            await redis_client.srem(_sess_key, body.session_id)  # undo
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily limit reached ({_daily_cap} new conversations per day). Continue an existing chat or try again tomorrow.",
            )

    # 3. Semantic cache lookup — user_id and stage_bucket are both real Redis
    # TAG filters (see semantic_cache.py), not just a text prefix, so
    # isolation is exact. stage_bucket uses the client-supplied body.stage
    # since this lookup happens before the Supabase-restored stage (if any)
    # is available below — see _cache_stage_bucket for the bucket boundaries,
    # which mirror classifier.py's _stage_context stage-dependent behavior.
    cache_user_id = body.user_id or "anon"
    cache_stage_bucket = _cache_stage_bucket(body.stage)
    cached_raw = await cache.get(cache_user_id, clean_message, cache_stage_bucket)
    if cached_raw is not None:
        try:
            cached = json.loads(cached_raw)
            # A reply cached before core.llm_utils/harness.guardrails' reasoning-
            # leak fixes (or any future gap that still slips one through) would
            # otherwise keep being served verbatim, unvalidated, for this cache
            # entry's entire TTL — none of the checks that now run on a fresh
            # generation apply to a cache hit. Treat a leak-positive hit as a
            # miss: same fallthrough already used for a corrupted entry below,
            # falling through to graph regenerates a clean reply AND re-caches
            # it via the normal cache.set() further down, self-healing the
            # entry instead of needing an out-of-band cache flush.
            if detect_reasoning_leak(cached["message"]):
                logger.warning(
                    "semantic cache hit contained a reasoning leak, regenerating: user=%s stage_bucket=%s",
                    cache_user_id, cache_stage_bucket,
                )
            else:
                return ChatResponse(
                    message=cached["message"],
                    cache_hit=True,
                    model_used=cached.get("model_used", ""),
                    escalate=cached.get("escalate", False),
                    trace_id=cached.get("trace_id", ""),
                )
        except Exception:
            pass  # corrupted cache entry — fall through to graph

    # 4. Build initial LangGraph state
    # Load persisted state for this user (one fast SQLite read; used for restore + summary tracking)
    restored_profile: dict     = body.business_profile or {}
    restored_stage: int        = body.stage
    restored_target: str | None = body.target_metric
    restored_report: dict      = {}
    restored_preferences: list = []
    restored_rejections: list  = []
    restored_custom_metrics: list = []
    restored_messages: list    = []   # deserialized BaseMessage objects
    restored_summary: str | None = None

    if body.user_id:
        _saved = await profile_store.load(body.user_id)
        if _saved:
            restored_summary = _saved.get("messages_summary")
            # Restore regardless of stage — previously gated on stage >= 9, which
            # meant anything before the free playbook was delivered only ever
            # lived in the browser's localStorage and the in-memory LangGraph
            # thread. Losing either (a different browser/device, an Incognito
            # window closed and reopened, a Cloud Run cold start wiping the
            # MemorySaver checkpointer) meant logging back in restarted the
            # conversation from scratch with no way to recover. Now every turn
            # with a real user_id saves durably (see the mirrored gate removed
            # below), so restoring here works from message 1 onward too.
            _supabase_profile = _saved["business_profile"] or {}
            # ponytail: Supabase wins — frontend profile may be stale after DATA_UPDATE
            restored_profile        = {**(restored_profile or {}), **_supabase_profile}
            restored_stage          = _saved["stage"]
            restored_target         = _saved["target_metric"]
            restored_report         = _saved["report"] or {}
            restored_preferences    = _saved["user_preferences"]
            restored_rejections     = _saved["rejected_actions"]
            restored_custom_metrics = _saved.get("custom_metrics") or []
            restored_messages       = _deserialize_messages(_saved.get("messages") or [])
            logger.info("profile_store: restored profile for user %s (stage %s)", body.user_id, restored_stage)

    # Build message list: summary context + recent history + current message.
    # See _thread_needs_history_seed's docstring for why this is conditional.
    from langchain_core.messages import HumanMessage, SystemMessage
    _thread_state = await graph.aget_state({"configurable": {"thread_id": body.session_id}})

    history: list = []
    if _thread_needs_history_seed(_thread_state.values):
        if restored_summary:
            history.append(SystemMessage(content=f"Summary of prior conversation:\n{restored_summary}"))
        history.extend(restored_messages)
    history.append(HumanMessage(content=clean_message))

    initial_state: AgentState = {
        "messages": history,
        "session_id": body.session_id,
        "user_id": body.user_id,
        "business_profile": restored_profile,
        "conversation_stage": restored_stage,
        "active_agent": "",
        # ponytail: omit "report" key only when not restored — checkpoint preserves existing value
        **({"report": restored_report} if restored_report else {}),
        "cache_hit": False,
        "model_used": "",
        "trace_id": "",
        "iteration_count": 0,
        "escalate": False,
        "error": None,
        "target_metric": restored_target,
        "action_follow_up_step": body.action_follow_up_step,
        "user_preferences": restored_preferences,
        "rejected_actions": restored_rejections,
        "custom_metrics": restored_custom_metrics,
        "routing_intent": "",
        "ui_context": body.ui_context or {},
        "vertical": None,
        "business_subtype": None,
        "is_subscribed": is_subscribed,
    }

    # 5. Run LangGraph with timeout + retry on transient Groq failures
    final_state: AgentState | None = None
    _last_exc: Exception | None = None
    for _attempt in range(3):
        try:
            final_state = await asyncio.wait_for(
                graph.ainvoke(
                    initial_state,
                    config={"configurable": {"thread_id": body.session_id}},
                ),
                timeout=60.0,
            )
            break
        except Exception as exc:
            # A bare timeout used to raise 504 immediately here, skipping the
            # retry loop entirely — confirmed live: under heavy simultaneous
            # rate-limiting the fallback chain (Groq -> Gemini -> OpenRouter)
            # can exceed the 60s budget on one attempt but succeed on a retry
            # once the next model in the chain is warm. Timeouts are the most
            # likely failure mode under load, so they now get the same
            # retry+backoff treatment as any other transient error instead of
            # the least forgiving one.
            _last_exc = exc
            _kind = "timeout" if isinstance(exc, asyncio.TimeoutError) else "error"
            logger.warning("LangGraph attempt %d/3 %s: %s", _attempt + 1, _kind, exc)
            if _attempt < 2:
                await asyncio.sleep(2 ** _attempt)  # 1s, then 2s

    if final_state is None:
        logger.error("LangGraph failed after 3 attempts: %s", _last_exc)
        return ChatResponse(
            message="I'm having trouble right now. Please reach out to support@provensuccess.ai and we'll get you sorted.",
            error=True,
            escalate=True,
        )

    # 6. Extract reply and run the output guardrail BEFORE persisting below —
    # a guardrail-caught reasoning/system-prompt leak (see
    # harness.guardrails.detect_reasoning_leak) must never reach
    # profile_store, since that history is replayed as context on future
    # turns and may surface via other tooling that reads it. Validating only
    # the value returned to the HTTP caller, after already persisting the raw
    # last_msg, would leave the leak sitting in storage regardless of what
    # the user was actually shown live. Mutating last_msg.content in place
    # (the same pattern core.llm_utils._strip_reasoning already relies on)
    # ensures the persisted message and the cached/returned reply always
    # match — there's no path where the "clean" version and the "stored"
    # version can diverge.
    last_msg = final_state["messages"][-1] if final_state["messages"] else None
    reply_text = getattr(last_msg, "content", "") if last_msg else ""
    validated_reply = await validate_output_guardrails(reply_text, body.session_id)
    if last_msg is not None and validated_reply != reply_text:
        last_msg.content = validated_reply

    # 7. Persist state for returning-user recall — every turn, not just once
    # profiling is complete (see the matching restore change above for why:
    # pre-stage-9 state previously only existed in localStorage/in-memory and
    # was lost on logout + re-login from a different browser/device or after
    # a cold start). Saving is a cheap Supabase upsert regardless of stage,
    # so there's no cost reason to gate it the way stage-9 gates real LLM
    # calls (e.g. /conversation/reset above).
    if body.user_id:
        _stage = final_state.get("conversation_stage", 1)
        _profile = final_state.get("business_profile") or {}
        if _profile:
            try:
                _all_msgs = list(final_state.get("messages") or [])
                _trimmed, _summary = await _maybe_summarize(_all_msgs, restored_summary)
                await profile_store.save(
                    body.user_id,
                    _profile,
                    final_state.get("report") or {},
                    final_state.get("target_metric"),
                    _stage,
                    final_state.get("user_preferences") or [],
                    final_state.get("rejected_actions") or [],
                    _serialize_messages(_trimmed),
                    _summary,
                    final_state.get("custom_metrics") or [],
                )
            except Exception as _exc:
                logger.warning("profile_store.save failed: %s", _exc)

    # 8. Cache as JSON string — same stage_bucket used for the lookup above,
    # so a reply cached at one stage can never be served back at another.
    await cache.set(cache_user_id, clean_message, json.dumps({
        "message": validated_reply,
        "model_used": final_state.get("model_used", ""),
        "escalate": final_state.get("escalate", False),
        "trace_id": final_state.get("trace_id", ""),
    }), cache_stage_bucket)

    profile = final_state.get("business_profile") or {}
    if final_state.get("vertical") and not profile.get("vertical"):
        profile["vertical"] = final_state.get("vertical")
    if final_state.get("business_subtype") and not profile.get("business_subtype"):
        profile["business_subtype"] = final_state.get("business_subtype")

    return ChatResponse(
        message=validated_reply,
        cache_hit=False,
        model_used=final_state.get("model_used", ""),
        escalate=final_state.get("escalate", False),
        error=bool(final_state.get("error")),
        trace_id=final_state.get("trace_id", ""),
        conversation_stage=final_state.get("conversation_stage", 1),
        business_profile=profile,
        target_metric=final_state.get("target_metric"),
        report=final_state.get("report") or {},
        action_follow_up_step=final_state.get("action_follow_up_step", 0),
        priority_shifted=bool(final_state.get("priority_shifted", False)),
        paywall_triggered=bool(final_state.get("paywall_triggered", False)),
        custom_metrics=final_state.get("custom_metrics") or [],
        vertical=final_state.get("vertical"),
        business_subtype=final_state.get("business_subtype"),
        active_agent=final_state.get("active_agent", ""),
    )


@app.post(
    "/flag",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["moderation"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("20/minute")
async def flag(request: Request, body: FlagRequest) -> None:
    redis_client: aioredis.Redis = _app_state["redis"]
    payload = json.dumps({
        "session_id": body.session_id,
        "reason": body.reason,
        "message": body.message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    await redis_client.lpush("flags", payload)


TIER_1_CAP = 10   # first N subscribers per plan get tier 1 (lowest price)
TIER_2_CAP = 100  # next subscribers up to this total get tier 2; beyond it, regular price

_PRICE_TIERS = {
    "pro": (
        "stripe_pro_monthly_price_id_297",
        "stripe_pro_monthly_price_id_397",
        "stripe_pro_monthly_price_id_497",
    ),
    "growth": (
        "stripe_growth_monthly_price_id_497",
        "stripe_growth_monthly_price_id_797",
        "stripe_growth_monthly_price_id_997",
    ),
    "max": (
        "stripe_max_monthly_price_id_10000",
        "stripe_max_monthly_price_id_20000",
        "stripe_max_monthly_price_id_30000",
    ),
}


async def _resolve_price_id(sb, plan: str) -> str:
    """3-tier launch price per plan: first TIER_1_CAP subscribers get tier 1, the
    next (up to TIER_2_CAP total) get tier 2, everyone after gets the regular
    price. Existing subscriptions keep whatever price they were created with —
    Stripe never changes an active subscription's price retroactively — so this
    only affects new checkouts, not grandfathered users."""
    tier1_field, tier2_field, regular_field = _PRICE_TIERS[plan]
    tier1_price = getattr(settings, tier1_field)
    tier2_price = getattr(settings, tier2_field)
    regular_price = getattr(settings, regular_field)

    if not tier1_price:
        return regular_price or tier2_price

    try:
        count_resp = (
            await sb.table("users")
            .select("id", count="exact")
            .eq("subscription_plan", plan)
            .execute()
        )
        subscribers_so_far = count_resp.count or 0
    except Exception as exc:
        # Fail toward tier 1 rather than 500ing checkout — worst case is an
        # extra discounted signup, not a broken purchase flow.
        logger.error("_resolve_price_id: count query failed for %s, defaulting to tier 1 price: %s", plan, exc)
        return tier1_price

    if subscribers_so_far < TIER_1_CAP:
        return tier1_price
    if subscribers_so_far < TIER_2_CAP and tier2_price:
        return tier2_price
    return regular_price or tier2_price or tier1_price


@app.post(
    "/payment/create-checkout-session",
    tags=["payment"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("10/minute")
async def create_checkout_session(request: Request, body: CheckoutRequest) -> CheckoutResponse:
    import stripe
    stripe.api_key = settings.stripe_restricted_api_key
    if not stripe.api_key:
        raise HTTPException(status_code=503, detail="Stripe not configured")

    sb = await profile_store._get_client()
    price_id = await _resolve_price_id(sb, body.plan)
    if not price_id:
        raise HTTPException(status_code=503, detail=f"Stripe price not configured for plan: {body.plan}")

    user_resp = (
        await sb.table("users")
        .select("id,email,first_name,last_name,subscription_status")
        .eq("id", body.user_id)
        .maybe_single()
        .execute()
    )
    # supabase-py's .maybe_single() returns None outright (not a response object
    # with data=None) when zero rows match — without this guard, an unrecognized
    # user_id 500s instead of returning the intended 404.
    if not user_resp or not user_resp.data:
        raise HTTPException(status_code=404, detail="User not found")

    ud = user_resp.data
    if ud.get("subscription_status") == "active":
        raise HTTPException(status_code=400, detail="Already subscribed")

    try:
        # Find or create Stripe customer (sync calls wrapped in thread)
        existing = await asyncio.to_thread(stripe.Customer.list, email=ud["email"], limit=1)
        if existing.data:
            customer_id = existing.data[0].id
        else:
            name = f"{ud.get('first_name', '')} {ud.get('last_name', '')}".strip() or None
            cust = await asyncio.to_thread(
                stripe.Customer.create,
                email=ud["email"],
                name=name,
                metadata={"user_id": body.user_id},
            )
            customer_id = cust.id

        session = await asyncio.to_thread(
            stripe.checkout.Session.create,
            customer=customer_id,
            mode="subscription",
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=settings.stripe_success_url,
            cancel_url=settings.stripe_cancel_url,
            # userId (camelCase) is what src/app/api/payment/webhook/route.ts actually
            # reads — that's the only webhook endpoint registered in Stripe for this
            # project. user_id (snake_case) is kept for this file's own dead-but-harmless
            # checkout.session.completed branch below, in case that endpoint is ever
            # registered directly.
            metadata={"user_id": body.user_id, "userId": body.user_id, "session_id": body.session_id or "", "plan": body.plan},
            subscription_data={"metadata": {"user_id": body.user_id, "userId": body.user_id, "plan": body.plan}},
            allow_promotion_codes=True,
        )
    except Exception as exc:
        logger.error("Stripe checkout session creation failed: %s", exc)
        raise HTTPException(status_code=400, detail="Payment system error. Please try again.")

    return CheckoutResponse(url=session.url, checkout_session_id=session.id)


def _can_dev_bypass_paywall(email: str | None) -> bool:
    """Gate for /dev/bypass-paywall: settings.enable_dev_bypass (see its
    docstring in config.py) OR the account's email containing "supertest",
    mirroring the main app's simulate-payment convention (see
    src/app/api/payment/simulate/route.ts)."""
    return settings.enable_dev_bypass or "supertest" in (email or "").lower()


@app.post(
    "/dev/bypass-paywall",
    tags=["payment"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("10/minute")
async def dev_bypass_paywall(request: Request, body: DevBypassPaywallRequest) -> dict:
    """Dev-only paywall bypass for local testing — activates a subscription
    without a real Stripe charge. The Next.js proxy's localhost bypass only
    skips the verified_companies gate, it doesn't stop a real authenticated
    user from reaching this route in production, so this endpoint must
    refuse to do anything unless _can_dev_bypass_paywall allows it."""
    sb = await profile_store._get_client()
    user_resp = (
        await sb.table("users")
        .select("id, email")
        .eq("id", body.user_id)
        .maybe_single()
        .execute()
    )
    # .maybe_single() returns None outright (not a response with data=None) on
    # zero rows — same guard already used by create_checkout_session above.
    if not user_resp or not user_resp.data:
        raise HTTPException(status_code=404, detail="User not found")

    if not _can_dev_bypass_paywall(user_resp.data.get("email")):
        raise HTTPException(status_code=403, detail="DEV_ONLY")

    await sb.table("users").update(
        {"subscription_status": "active", "subscription_plan": body.plan}
    ).eq("id", body.user_id).execute()
    return {"success": True}


@app.post(
    "/conversation/reset",
    tags=["chat"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("5/minute")
async def reset_conversation(request: Request, body: ResetRequest) -> dict:
    """Wipe all persisted conversation state for a user — the 'Complete Reset' UI action.

    Locked below stage 9 (pre-paywall): every profiling conversation costs real
    LLM tokens whether or not it converts to a paid signup, so letting someone
    reset and restart it freely is an uncapped cost lever. Mirrors the frontend
    lock in ConsultBChat.tsx — this is the server-side backstop for it.
    """
    if body.stage < 9:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reset is only available after you've completed your business profile.",
        )
    try:
        await profile_store.delete(body.user_id)
    except Exception:
        raise HTTPException(status_code=500, detail="Reset failed. Please try again.")
    return {"success": True}


@app.post(
    "/conversation/restore",
    tags=["chat"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("20/minute")
async def restore_conversation(request: Request, body: RestoreRequest) -> dict:
    """Fetch the durably-saved conversation (profile + visible chat history) for
    a returning user, so the frontend can rehydrate its message list on mount
    when localStorage has nothing to restore from (a different browser/device,
    an Incognito window closed and reopened, or just a cleared cache) — /chat's
    own restore (see main.py's chat()) only feeds the LangGraph thread's
    context, it never reaches the frontend's rendered chat bubbles, which
    previously had no path back to server-persisted history at all.

    Returns found=False (not a 404) when there's nothing saved yet — that's
    the normal case for a brand-new user, not an error.
    """
    saved = await profile_store.load(body.user_id)
    if not saved:
        return {"found": False}

    # A leaked reasoning/system-prompt message persisted before today's fixes
    # (or any future gap those don't catch) would otherwise render verbatim in
    # the frontend's chat bubbles every time this user reloads/rehydrates —
    # this is a raw storage read, so none of core.llm_utils/harness.guardrails'
    # write-path checks apply here. Scrub defensively rather than trust that
    # everything already in profile_store was written after those checks
    # existed.
    messages = [
        {
            "role": "assistant" if d["type"] == "ai" else "user",
            "content": REASONING_LEAK_FALLBACK if detect_reasoning_leak(d["content"]) else d["content"],
        }
        for d in (saved.get("messages") or [])
        if d.get("type") in ("human", "ai") and d.get("content")
    ]

    return {
        "found": True,
        "profile": saved["business_profile"],
        "stage": saved["stage"],
        "target_metric": saved["target_metric"],
        "report": saved["report"],
        "custom_metrics": saved["custom_metrics"],
        "messages": messages,
    }


@app.post("/payment/webhook", tags=["payment"])
async def stripe_webhook(request: Request) -> dict:
    import stripe
    stripe.api_key = settings.stripe_restricted_api_key
    if not stripe.api_key or not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Stripe not configured")

    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")

    try:
        event = await asyncio.to_thread(
            stripe.Webhook.construct_event, payload, sig, settings.stripe_webhook_secret
        )
    except Exception as exc:
        logger.warning("stripe_webhook: invalid signature — %s", exc)
        raise HTTPException(status_code=400, detail="Invalid signature")

    if event["type"] == "checkout.session.completed":
        metadata = event["data"]["object"].get("metadata") or {}
        user_id = metadata.get("user_id")
        plan = metadata.get("plan")
        if user_id:
            sb = await profile_store._get_client()
            try:
                await sb.table("users").update(
                    {"subscription_status": "active", "subscription_plan": plan}
                ).eq("id", user_id).execute()
                logger.info("stripe: subscription activated for user %s (plan=%s)", user_id, plan)
            except Exception as exc:
                # subscription_plan may not exist yet (pending migration) — activation
                # itself must never fail because of it, so retry without that field.
                logger.warning("stripe_webhook: update with subscription_plan failed, retrying without it: %s", exc)
                try:
                    await sb.table("users").update({"subscription_status": "active"}).eq("id", user_id).execute()
                    logger.info("stripe: subscription activated for user %s (plan tracking skipped)", user_id)
                except Exception as exc2:
                    logger.error("stripe_webhook: failed to update subscription status: %s", exc2)

    return {"received": True}


@app.delete(
    "/user/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["privacy"],
    dependencies=[Depends(_require_api_key)],
)
@limiter.limit("5/minute")
async def delete_user(request: Request, user_id: str) -> None:
    """GDPR right-to-erasure: permanently delete all data for a user."""
    if not _UUID_RE.match(user_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid user_id format")
    try:
        client = await profile_store._get_client()
        await client.table("consult_b_profiles").delete().eq("user_id", user_id).execute()
    except Exception as exc:
        logger.error("delete_user failed for %s: %s", user_id, exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to delete user data")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=settings.port, reload=False)