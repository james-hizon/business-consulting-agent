"""Shared LLM utility functions for intent classification and extraction."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
import time
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Tracks which "provider:model" actually served the most recent successful
# invoke_with_fallback() call on THIS async task — a ContextVar (not a plain
# module global) because multiple requests run concurrently under
# LLM_CONCURRENCY_LIMIT/POST_ONBOARDING_CONCURRENCY_LIMIT; asyncio gives each
# task its own context, so concurrent calls can't clobber each other's value
# the way a shared dict/variable would. Callers that want to surface the real
# model in a response (state["model_used"], etc.) read this immediately after
# awaiting invoke_with_fallback — previously several call sites just hardcoded
# a Groq model name here regardless of which model (now possibly Azure)
# actually answered.
_last_model_used: contextvars.ContextVar[str] = contextvars.ContextVar("last_model_used", default="")


def get_last_model_used() -> str:
    return _last_model_used.get()


_THINK_TAG_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
_UNTERMINATED_THINK_RE = re.compile(r"<think>.*", re.DOTALL)


def strip_reasoning_text(text: str) -> str:
    """Reasoning models (openai/gpt-oss-*, qwen3, deepseek-r1-distill, etc.)
    sometimes emit their chain-of-thought inline as <think>...</think> before
    the real answer instead of in a separate reasoning_content field —
    confirmed live: this leaked straight into a user-facing chat message
    after switching business_reporter.py's POWER model to openai/gpt-oss-120b.
    Strip it so only the intended answer ever reaches a caller.

    build_client() now requests reasoning_format="hidden" for every Groq call,
    which stops reasoning from ever reaching .content in the first place — this
    function is defense-in-depth for any provider/model that still embeds it.
    A matched pair is removed outright; an UNTERMINATED <think> (e.g. cut off
    by a timeout or token limit mid-thought, before the model reached its real
    answer) is stripped from the tag to the end of the string rather than left
    in place — confirmed live: this exact case is what let a full chain-of-
    thought, including a verbatim quote of the system prompt, leak straight
    through this function unstripped, since the closing tag never arrived."""
    if "<think>" not in text:
        return text
    stripped = _THINK_TAG_RE.sub("", text)
    if "<think>" in stripped:
        stripped = _UNTERMINATED_THINK_RE.sub("", stripped)
    return stripped.strip()


# Last-resort catch for a leaked system prompt / chain-of-thought that has no
# <think> tag at all to strip — e.g. a model that reasons via plain, untagged
# prose (the demo leak showed no visible tag delimiters once rendered). Short,
# high-precision list rather than a broad "sounds like reasoning" heuristic:
# each pattern is something a real agent reply has no legitimate reason to
# ever contain, so false positives should be near zero. harness.guardrails
# imports this same function for its own final-output check rather than
# keeping a second, driftable copy of the pattern list.
_REASONING_LEAK_PATTERNS = [
    re.compile(r"system prompt", re.IGNORECASE),
    re.compile(r"\byou are revsharrk\b", re.IGNORECASE),
    re.compile(r"<think>", re.IGNORECASE),
    # A model narrating a transcript ("User: \"...\"" / "Model: \"...\"")
    # instead of speaking as itself in first person.
    re.compile(r'(?m)^\s*(user|model|assistant)\s*:\s*"', re.IGNORECASE),
]

REASONING_LEAK_FALLBACK = "Let me try that again — could you repeat your question?"


def detect_reasoning_leak(text: str) -> bool:
    """True if `text` contains a leaked system prompt or chain-of-thought
    artifact that strip_reasoning_text's tag-based stripping wouldn't catch.
    See _REASONING_LEAK_PATTERNS above for what's covered (and, by omission,
    what isn't — this is a backstop, not a substitute for the provider-level
    suppression in build_client)."""
    return any(p.search(text) for p in _REASONING_LEAK_PATTERNS)


def _strip_reasoning(result):
    """Same as strip_reasoning_text, applied to a raw LLM result object, plus
    a detect_reasoning_leak() check on whatever remains. No-op for
    structured-output results (schema calls return a parsed Pydantic object,
    not a raw message with .content).

    Runs here — inside invoke_with_fallback, before the calling agent node
    ever builds AIMessage(content=...) — rather than only at the HTTP-response
    layer (harness.guardrails.validate_output_guardrails), because LangGraph's
    checkpointer snapshots state as an intrinsic part of graph.ainvoke(),
    before main.py regains control. A check that only runs after ainvoke()
    returns can scrub what's shown to the user for this turn, but can't
    un-persist what the checkpointer already wrote — meaning a leak would
    still sit in that conversation thread's context for future turns within
    the same server process. Catching it here keeps the checkpoint itself
    clean regardless of which layer would otherwise have been the one to
    catch it."""
    content = getattr(result, "content", None)
    if isinstance(content, str):
        stripped = strip_reasoning_text(content)
        result.content = REASONING_LEAK_FALLBACK if detect_reasoning_leak(stripped) else stripped
    return result


# Global concurrency throttle for outbound LLM calls — protects the shared
# Groq rate limit (30 requests/minute at the ORGANIZATION level, not per
# customer) from being exceeded when multiple real customers happen to chat
# concurrently. The per-IP slowapi limiter on /chat (10/minute) doesn't cover
# this: 4 different customers from 4 different IPs, each well under their own
# 10/minute cap, can still collectively blow past Groq's 30 RPM. Without this,
# a burst of concurrent traffic causes cascading 429s that can compound into
# the 60s server-side timeout (504) — reproduced directly during dev testing
# by running two simulate_lifecycle.py instances at once.
#
# 4 is a conservative starting point, not a precisely-derived number — each
# app-level "turn" can cost 1-3 real Groq calls (extraction + agent, etc.), so
# 4 concurrent turns already approaches the 30 RPM ceiling. Tune based on
# observed behavior once there's real production traffic to measure against.
#
# This limit is for the PRE-ONBOARDING pool only. Post-onboarding (stages
# 11-13) routes through Azure OpenAI instead of Groq (see resolve_azure_chain
# below) — Azure's per-deployment quota is far larger than Groq's shared 30
# RPM, so reusing this same small number there would throttle paying
# customers for a constraint that no longer applies to their calls.
LLM_CONCURRENCY_LIMIT = 4

# Post-onboarding pool — bound to Azure's provisioned per-deployment TPM/RPM
# quota instead of Groq's shared ceiling. 12 is a starting point comfortably
# above what the app's own per-call token sizes would need to sustain the
# provisioned quota; tune once real post-onboarding traffic exists.
POST_ONBOARDING_CONCURRENCY_LIMIT = 12

# asyncio.Semaphore binds to whichever event loop is running the first time
# it's used, so a plain module-level instance breaks the moment a second
# event loop touches it (e.g. pytest-asyncio's per-test loop, or any
# multi-loop test run) with "bound to a different event loop". Recreating it
# whenever the running loop changes keeps one real semaphore per pool for the
# process's entire life in production (a single long-running event loop)
# while staying safe across tests. Two independent pools (keyed by name)
# rather than one shared semaphore — see the LLM_CONCURRENCY_LIMIT comment
# above for why pre- and post-onboarding must not share a concurrency budget.
_llm_semaphores: dict[str, asyncio.Semaphore] = {}
_llm_semaphore_loops: dict[str, asyncio.AbstractEventLoop] = {}


def get_llm_semaphore(pool: str = "pre_onboarding") -> asyncio.Semaphore:
    global _llm_semaphores, _llm_semaphore_loops
    loop = asyncio.get_running_loop()
    if pool not in _llm_semaphores or _llm_semaphore_loops.get(pool) is not loop:
        limit = POST_ONBOARDING_CONCURRENCY_LIMIT if pool == "post_onboarding" else LLM_CONCURRENCY_LIMIT
        _llm_semaphores[pool] = asyncio.Semaphore(limit)
        _llm_semaphore_loops[pool] = loop
    return _llm_semaphores[pool]


# Per-model cooldown cache — confirmed necessary via live testing, not
# theoretical: once Groq rate-limits a model, EVERY subsequent call (even a
# different turn, even a different call site: invoke_with_fallback's
# extraction/classification calls and business_profiler's separate agent
# call both hit this) was re-trying that same already-exhausted model first,
# paying a guaranteed-429 round trip every single time. A solo profiling run
# with zero external concurrency still hit the 60s server-side timeout this
# way — several sequential per-turn LLM calls each re-paying that tax add up
# fast. Once a model 429s, skip it process-wide for a cooldown window instead
# of re-discovering the same failure on every call.
#
# 60s is a flat guess matching Groq's per-minute quota window, not derived
# from a Retry-After header — good enough to kill the repeated-429 tax
# without needing to parse provider-specific error formats. Tune later if a
# model's real reset timing turns out to be shorter/longer.
_MODEL_COOLDOWN_SECONDS = 60
_model_cooldowns: dict[str, float] = {}


def is_model_cooling_down(key: str) -> bool:
    until = _model_cooldowns.get(key)
    return until is not None and time.monotonic() < until


def mark_model_rate_limited(key: str) -> None:
    _model_cooldowns[key] = time.monotonic() + _MODEL_COOLDOWN_SECONDS


def _reset_model_cooldowns() -> None:
    """Test-only — cooldown state is process-global, so tests that reuse
    model names (e.g. "model-a") across test functions need a clean slate."""
    _model_cooldowns.clear()


# Per-model-attempt timeout — confirmed necessary via live testing, distinct
# from the cooldown cache above: a model can be slow (overloaded, not yet
# rate-limited) rather than outright 429ing, and without a per-attempt bound
# a single such call can silently consume the entire 60s server-side request
# timeout by itself, starving every other fallback model of a chance to even
# be tried. 15s leaves room for 3+ fallback attempts inside that 60s budget.
MODEL_ATTEMPT_TIMEOUT_SECONDS = 15

# Full Groq model cascade — ordered quality-first.
# All agents share this chain; advances to next model only on rate-limit (429).
# Non-rate-limit errors (auth, bad request, etc.) propagate immediately.
POWER_CHAIN = [
    "openai/gpt-oss-120b",               # primary — Groq's recommended replacement for llama-3.3-70b-versatile (deprecated 2026-06-17)
    # qwen/qwen3-32b and meta-llama/llama-4-scout-17b-16e-instruct removed
    # 2026-07-18: both now 404 "model does not exist" on Groq (confirmed live
    # against /v1/models) — Groq had already removed them from its catalog.
    # Every call landed on the first of these two, since the exception
    # handler below treated a hard 404 as non-retryable and raised
    # immediately, skipping the rest of this chain AND the Gemini/OpenRouter
    # backup providers entirely. That's why every reporter_node/rag_node
    # response was silently falling back to the hardcoded template text.
    "qwen/qwen3.6-27b",
    "openai/gpt-oss-20b",                # last resort — Groq's recommended replacement for llama-3.1-8b-instant (deprecated 2026-06-17)
]

# Alias used by extraction/classification helpers (same chain)
_FAST_FALLBACK = POWER_CHAIN

# ---------------------------------------------------------------------------
# Backup providers — used ONLY after every Groq model above is exhausted.
#
# $0-budget by construction, not just by convention: Gemini models here are
# Flash-tier only (the tier with genuine free access), and OpenRouter models
# are ":free"-suffixed only. Both routes are structurally incapable of
# drawing from a paid balance regardless of whether a payment method exists
# on the account — never add a Gemini Pro-tier model or a non-":free"
# OpenRouter model here without re-deriving that guarantee.
#
# Both use ChatOpenAI against each provider's OpenAI-compatible endpoint —
# one extra dependency (langchain-openai) covers both, rather than adding a
# separate SDK per provider.
# ---------------------------------------------------------------------------

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

GEMINI_CHAIN = [
    # Live-verified (structured output confirmed working) — see conversation notes.
    # gemini-2.0-flash / gemini-1.5-flash were tried first: 2.0-flash returned
    # limit: 0 (zero free-tier quota provisioned for this project, not exhausted),
    # 1.5-flash 404'd (deprecated). 2.5 series is what's actually live and free here.
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

OPENROUTER_CHAIN = [
    # Live-verified working. google/gemma-2-9b-it:free (originally listed here)
    # 404'd — deprecated from OpenRouter's catalog. Confirmed still-live free
    # models pulled from https://openrouter.ai/api/v1/models at the time.
    "meta-llama/llama-3.3-70b-instruct:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
]

_PROVIDER_KEY_ENV = {
    "groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY", "openrouter": "OPENROUTER_API_KEY",
    "azure": "AZURE_FOUNDRY_KEY",
}


def build_client(provider: str, model: str, temperature: float = 0, model_kwargs: dict | None = None):
    """Public — reused by callers that need tool-binding (create_react_agent),
    which invoke_with_fallback's own .ainvoke/.with_structured_output path
    doesn't cover.

    request_timeout defaults to MODEL_ATTEMPT_TIMEOUT_SECONDS so the
    underlying HTTP transport itself enforces the deadline and actually
    closes the socket — confirmed via live testing that wrapping a call in
    asyncio.wait_for() alone is NOT enough: it stops the caller from
    *waiting*, but the real outbound request to Groq/Gemini keeps running in
    the background indefinitely (a genuine leaked connection, not just a
    slow one), silently consuming real rate-limit capacity long after our own
    code moved on to the next model. A live run leaked 15 simultaneous
    connections this way before this fix."""
    if provider not in _PROVIDER_KEY_ENV:
        raise ValueError(f"unknown provider: {provider}")
    kwargs = {"request_timeout": MODEL_ATTEMPT_TIMEOUT_SECONDS, **(model_kwargs or {})}
    api_key = os.environ.get(_PROVIDER_KEY_ENV[provider], "")
    if provider == "groq":
        # reasoning_format defaults to "raw" on Groq (reasoning inline in
        # .content, e.g. wrapped in <think> tags) if left unset — confirmed
        # live: that's what let a reasoning model's full chain-of-thought,
        # including a verbatim quote of the system prompt, leak into a
        # user-facing chat message (strip_reasoning_text's regex is only a
        # fallback for whatever still slips through; it can't be the primary
        # guard since it depends on the model closing the tag cleanly).
        # "hidden" suppresses reasoning at the API layer so it never reaches
        # .content at all. Nothing in this codebase reads reasoning_content,
        # so there's no "parsed" use case to preserve.
        groq_kwargs = {"reasoning_format": "hidden", **kwargs}
        return ChatGroq(model=model, temperature=temperature, api_key=api_key, **groq_kwargs)
    if provider == "gemini":
        # Both GEMINI_CHAIN models are non-Pro 2.5-series, where Google's
        # OpenAI-compat endpoint documents reasoning_effort="none" as the
        # supported way to fully disable thinking (ai.google.dev/gemini-api/
        # docs/openai) — gemini-2.5-flash has thinking ON by default, so this
        # isn't optional the way it might look for -lite. Same leak class as
        # Groq: undisabled thinking content can surface in .content.
        gemini_kwargs = {"reasoning_effort": "none", **kwargs}
        return ChatOpenAI(model=model, temperature=temperature, api_key=api_key, base_url=GEMINI_BASE_URL, **gemini_kwargs)
    if provider == "openrouter":
        # OpenRouter's unified `reasoning` param works across whatever model
        # it routes to, regardless of the underlying provider's own reasoning
        # API — exclude=true guarantees reasoning is stripped from the
        # response even if a future model swapped into OPENROUTER_CHAIN
        # reasons by default; effort="none" additionally asks the model not
        # to reason at all where supported. Belt-and-suspenders like the
        # Gemini/Groq branches above, not because today's two OPENROUTER_CHAIN
        # models (plain "-instruct", not "-thinking") are known to reason.
        openrouter_kwargs = {"extra_body": {"reasoning": {"exclude": True, "effort": "none"}}, **kwargs}
        return ChatOpenAI(model=model, temperature=temperature, api_key=api_key, base_url=OPENROUTER_BASE_URL, **openrouter_kwargs)
    if provider == "azure":
        # gpt-5-mini/gpt-5.4-mini (AZURE_DEFAULT_DEPLOYMENT/AZURE_COMPLEX_DEPLOYMENT)
        # are OpenAI-hosted reasoning models, not open-weight ones like Groq's
        # gpt-oss — OpenAI's own docs state reasoning tokens for these "are
        # not visible via the API" at all on this surface (no <think>-in-
        # content behavior exists to suppress), unlike gpt-oss's deliberate
        # raw-CoT exception. No reasoning_format-equivalent param needed here.
        return ChatOpenAI(model=model, temperature=temperature, api_key=api_key, base_url=os.environ.get("AZURE_OPENAI_ENDPOINT", ""), **kwargs)


# Ordered (provider, model) pairs — Groq's full chain, then the free-tier-only
# backups. Callers that need tool-binding (create_react_agent) iterate this
# directly instead of going through invoke_with_fallback.
FULL_PROVIDER_CHAIN = (
    [("groq", m) for m in POWER_CHAIN]
    + [("gemini", m) for m in GEMINI_CHAIN]
    + [("openrouter", m) for m in OPENROUTER_CHAIN]
)


# ---------------------------------------------------------------------------
# Azure — post-onboarding (stages 11-13) tiered chain.
#
# Exactly one Azure deployment per tier, no rotation between them — both
# Azure OpenAI GA (not Foundry-preview/serverless: DeepSeek/Kimi on Foundry's
# serverless tier carry no SLA and have documented spontaneous 429s/timeouts
# in production, exactly the failure mode post-onboarding can't tolerate).
# gpt-5-mini for schema-constrained/classification/playbook work (DEFAULT),
# gpt-5.4-mini for freeform generation where a shallow answer costs more than
# the small price delta (COMPLEX). If a tier's assigned model fails, the next
# attempt is the existing Groq/Gemini/OpenRouter chain, NOT the other Azure
# deployment — Azure never replaces that chain, only sits ahead of it for
# post-onboarding calls specifically.
# ---------------------------------------------------------------------------

AZURE_DEFAULT_DEPLOYMENT = os.environ.get("AZURE_DEFAULT_DEPLOYMENT", "gpt-5-mini")
AZURE_COMPLEX_DEPLOYMENT = os.environ.get("AZURE_COMPLEX_DEPLOYMENT", "gpt-5.4-mini")

# Stages 11 (Reassess business), 12 (Present solutions), 13 (Check progress) —
# see directives/post-onboarding/README.md. Any call outside this range (e.g.
# business_reporter's stage-8 SUCCESS GATE report) stays on the existing
# Groq/Gemini/OpenRouter chain untouched.
POST_ONBOARDING_STAGES = range(11, 14)


def resolve_azure_chain(stage: int | None, tier: str = "default") -> list[tuple[str, str]]:
    """Return the single Azure (provider, model) attempt to try first for this
    call, or [] if `stage` isn't a post-onboarding stage. `stage=None` (the
    default for any caller that doesn't pass one) always resolves to [] —
    Azure is strictly opt-in per call, never a silent default."""
    if stage is None or stage not in POST_ONBOARDING_STAGES:
        return []
    model = AZURE_COMPLEX_DEPLOYMENT if tier == "complex" else AZURE_DEFAULT_DEPLOYMENT
    return [("azure", model)]


async def _invoke_provider_chain(
    provider: str, models: list, messages: list, schema, model_kwargs: dict | None,
    structured_output_method: str | None = None,
):
    """Try every model for one provider; returns None (not an exception) if the
    provider has no API key configured or every model fails — the caller
    moves on to the next provider rather than treating this as fatal, since
    each provider is an independent service with its own auth."""
    if not os.environ.get(_PROVIDER_KEY_ENV[provider]):
        return None, None
    last_err = None
    for model in models:
        key = f"{provider}:{model}"
        if is_model_cooling_down(key):
            last_err = last_err or RuntimeError(f"{key} skipped — cooling down from a recent 429")
            continue
        try:
            llm = build_client(provider, model, model_kwargs=model_kwargs)
            so_kwargs = {"method": structured_output_method} if structured_output_method else {}
            coro = (
                llm.with_structured_output(schema, **so_kwargs).ainvoke(messages)
                if schema is not None
                else llm.ainvoke(messages)
            )
            result = await asyncio.wait_for(coro, timeout=MODEL_ATTEMPT_TIMEOUT_SECONDS)
            _last_model_used.set(key)
            return result, None
        except asyncio.TimeoutError:
            logger.warning(
                "llm_utils: %s/%s exceeded %ss, trying next", provider, model, MODEL_ATTEMPT_TIMEOUT_SECONDS
            )
            mark_model_rate_limited(key)  # slow/overloaded — treat like rate-limited, skip it for a while too
            last_err = TimeoutError(f"{key} exceeded {MODEL_ATTEMPT_TIMEOUT_SECONDS}s")
            continue
        except Exception as exc:
            msg = str(exc).lower()
            if "429" in msg or "rate" in msg or "limit" in msg:
                logger.warning("llm_utils: rate limited on %s/%s, trying next", provider, model)
                mark_model_rate_limited(key)
            elif "tool_use_failed" in msg or "failed to call a function" in msg:
                logger.warning("llm_utils: tool-calling failed on %s/%s, trying next", provider, model)
            else:
                logger.warning("llm_utils: error on %s/%s, trying next: %s", provider, model, exc)
            last_err = exc
            continue
    return None, last_err


async def _invoke_backup_providers(
    messages: list, schema, model_kwargs: dict | None, structured_output_method: str | None = None,
):
    """Gemini first, then OpenRouter — both free-tier-only (see module docstring
    above). Raises if neither is configured or both are exhausted, so the
    caller's final error message still reflects a real, terminal failure."""
    last_err = None
    for provider, models in (("gemini", GEMINI_CHAIN), ("openrouter", OPENROUTER_CHAIN)):
        result, err = await _invoke_provider_chain(
            provider, models, messages, schema, model_kwargs, structured_output_method
        )
        if err is None and result is not None:
            return _strip_reasoning(result)
        if err is not None:
            last_err = err
    raise RuntimeError(f"llm_utils: backup providers (gemini, openrouter) exhausted or unconfigured. Last error: {last_err}")


async def invoke_with_fallback(
    messages: list,
    schema=None,
    chain: list | None = None,
    model_kwargs: dict | None = None,
    stage: int | None = None,
    tier: str = "default",
    structured_output_method: str | None = None,
):
    """Try models in chain order; advances on rate-limit (429) and tool-calling
    failure (400 tool_use_failed) errors — both are per-model, not fatal to the
    whole chain. Other errors (auth, etc.) propagate immediately.

    stage/tier: when `stage` falls in POST_ONBOARDING_STAGES (see
    resolve_azure_chain above) and `chain` is not explicitly overridden, the
    resolved Azure deployment for `tier` ("default" or "complex") is tried
    FIRST, ahead of the Groq chain. Passing no `stage` (the default for every
    existing caller) is identical to today's behavior — Azure is strictly
    additive, never a silent default for calls that don't opt in.

    model_kwargs: extra kwargs forwarded to the underlying client (e.g.
    response_format for json_object mode) — applies to every provider in the
    attempt list, not just Groq.

    structured_output_method: passed to .with_structured_output(schema, method=...).
    Default (None) leaves LangChain's per-provider default (function-calling for
    ChatGroq), which is broken for openai/gpt-oss-20b on large schemas — confirmed
    live: the model reasons correctly (visible in reasoning_content) but emits an
    empty tool-call `arguments: {}`, so the call "succeeds" with an all-null result
    and never advances the fallback chain. "json_schema" fixes it but needs a
    higher max_tokens (~3000 minimum; the schema's own JSON encoding plus
    reasoning tokens exceeds Groq's ~1000-token default and truncates otherwise) —
    pass both together via model_kwargs={"max_tokens": ...} for any large-schema
    extraction call. Callers with small schemas (e.g. classifier.py's 2-field
    _Classification) verified fine on the default method; only override where
    proven necessary.

    When called with the default chain (no explicit `chain` override — i.e. the
    real production path, not a test's synthetic chain), exhausting every Groq
    model falls through to the backup providers (Gemini, then OpenRouter)
    before finally raising. An explicit `chain` always means "just these Groq
    models" and never triggers the backup path (or the Azure prepend) — this
    keeps existing tests (which pass a synthetic chain and expect deterministic
    Groq-only exhaustion) unaffected regardless of whether backup API keys are
    configured or what stage/tier is passed.

    The whole call (including any fallback attempts) runs inside a shared
    concurrency semaphore (get_llm_semaphore()) — pre-onboarding and
    post-onboarding calls draw from separate pools (see LLM_CONCURRENCY_LIMIT
    and POST_ONBOARDING_CONCURRENCY_LIMIT above) so a burst of one can't starve
    the other. Acquired once for the full retry sequence rather than
    per-model-attempt: each attempt within one call is already sequential
    (never two network calls in flight for the same request), so wrapping the
    whole function caps simultaneous *cross-request* calls the same way, more
    simply.
    """
    is_default_chain = chain is None
    is_post_onboarding = stage is not None and stage in POST_ONBOARDING_STAGES
    async with get_llm_semaphore("post_onboarding" if is_post_onboarding else "pre_onboarding"):
        azure_attempts = resolve_azure_chain(stage, tier) if is_default_chain else []
        groq_attempts = [("groq", m) for m in (chain or POWER_CHAIN)]
        attempts = azure_attempts + groq_attempts
        last_err = None
        for provider, model in attempts:
            key = f"{provider}:{model}"
            if is_model_cooling_down(key):
                last_err = last_err or RuntimeError(f"{key} skipped — cooling down from a recent 429")
                continue
            try:
                llm = build_client(provider, model, model_kwargs=model_kwargs)
                so_kwargs = {"method": structured_output_method} if structured_output_method else {}
                coro = (
                    llm.with_structured_output(schema, **so_kwargs).ainvoke(messages)
                    if schema is not None
                    else llm.ainvoke(messages)
                )
                result = await asyncio.wait_for(coro, timeout=MODEL_ATTEMPT_TIMEOUT_SECONDS)
                _last_model_used.set(key)
                return _strip_reasoning(result)
            except asyncio.TimeoutError:
                logger.warning(
                    "llm_utils: %s exceeded %ss, trying next model", key, MODEL_ATTEMPT_TIMEOUT_SECONDS
                )
                mark_model_rate_limited(key)  # slow/overloaded — skip it for a while too
                last_err = TimeoutError(f"{key} exceeded {MODEL_ATTEMPT_TIMEOUT_SECONDS}s")
                continue
            except Exception as exc:
                msg = str(exc).lower()
                if "429" in msg or "rate" in msg or "limit" in msg:
                    logger.warning("llm_utils: rate limited on %s, trying next model", key)
                    mark_model_rate_limited(key)
                    last_err = exc
                    continue
                if "tool_use_failed" in msg or "failed to call a function" in msg:
                    logger.warning(
                        "llm_utils: tool-calling failed on %s (tool_use_failed), trying next model",
                        key,
                    )
                    last_err = exc
                    continue
                if "model_not_found" in msg or "does not exist" in msg:
                    # A specific model ID has been deprecated/removed by the provider
                    # (confirmed live 2026-07-18: qwen/qwen3-32b and
                    # meta-llama/llama-4-scout-17b-16e-instruct both 404'd this way
                    # after Groq dropped them). This is a per-model catalog issue, not
                    # a problem with the request itself — treat it like the
                    # response_format capability check below and skip to the next
                    # model instead of aborting the whole chain (which previously also
                    # skipped the Gemini/OpenRouter backup providers).
                    logger.warning(
                        "llm_utils: %s no longer exists on this provider, trying next model", key
                    )
                    last_err = exc
                    continue
                if "does not support" in msg and "response_format" in msg:
                    # Not every model on the fallback chain supports Groq's json_schema
                    # structured-output mode (structured_output_method="json_schema") —
                    # confirmed live: qwen/qwen3-32b 400s on it. Per-model capability,
                    # not a real failure of the request itself, so skip and try the next
                    # model rather than raising — otherwise any caller that opted into
                    # json_schema mode loses the whole fallback chain the moment it
                    # reaches an unsupported model.
                    logger.warning(
                        "llm_utils: %s doesn't support this response_format, trying next model", key
                    )
                    last_err = exc
                    continue
                logger.error("llm_utils: non-retryable error on %s: %s", key, exc)
                raise

        if is_default_chain:
            try:
                return await _invoke_backup_providers(messages, schema, model_kwargs, structured_output_method)
            except Exception as backup_exc:
                last_err = backup_exc

    raise RuntimeError(
        f"llm_utils: all {len(attempts)} models exhausted ({attempts}). Last error: {last_err}"
    )


def recent_messages(messages: list, keep_last: int = 8) -> list:
    """Trim to the last N raw messages for LLM calls where facts are already
    captured structurally elsewhere (e.g. a profile/constraints summary) —
    cuts the growing raw transcript (fluff, once summarized) while keeping
    enough recent turns for conversational tone/flow. Do NOT use this for
    fact-extraction calls, which need the full transcript since it's the one
    source of truth for facts — only for calls where structured state already
    substitutes for the raw history."""
    return messages[-keep_last:] if len(messages) > keep_last else messages


class _NumberResult(BaseModel):
    found: bool = Field(description="True if the user stated a numeric value, False if no number was found")
    value: float | None = Field(description="The extracted numeric value as a float, or null if not found")


class _Confirmation(BaseModel):
    decision: Literal["YES", "NO", "AMBIGUOUS"] = Field(
        description="YES if confirming/agreeing, NO if declining/correcting, AMBIGUOUS if unclear"
    )


class _CancellationReason(BaseModel):
    reason: Literal["not_seeing_value", "too_expensive", "not_using", "found_alternative", "other"] = Field(
        description="Primary reason the user wants to cancel"
    )


async def classify_confirmation(user_text: str, stage: int | None = None) -> bool | None:
    """Return True=confirmed, False=declined, None=ambiguous using LLM."""
    try:
        result: _Confirmation = await invoke_with_fallback([
            SystemMessage(content=(
                "Classify the user's response.\n"
                "YES = confirming, agreeing, saying that's correct.\n"
                "NO = declining, correcting, disagreeing.\n"
                "AMBIGUOUS = unclear."
            )),
            HumanMessage(content=user_text),
        ], schema=_Confirmation, stage=stage)
        if result.decision == "YES":
            return True
        if result.decision == "NO":
            return False
        return None
    except Exception as exc:
        logger.warning("classify_confirmation failed: %s", exc)
        return None


async def classify_cancellation_reason(user_text: str) -> str:
    """Return one of: not_seeing_value, too_expensive, not_using, found_alternative, other."""
    stripped = user_text.strip()
    _option_map = {
        "1": "not_seeing_value",
        "2": "too_expensive",
        "3": "not_using",
        "4": "found_alternative",
    }
    if stripped in _option_map:
        return _option_map[stripped]

    try:
        result: _CancellationReason = await invoke_with_fallback([
            SystemMessage(content=(
                "Classify why this user wants to cancel their subscription.\n"
                "not_seeing_value: not seeing results, metrics not improving, no ROI\n"
                "too_expensive: cost, price, budget concerns\n"
                "not_using: not logging in, too busy, forgot about it\n"
                "found_alternative: switching to another tool or service\n"
                "other: anything else"
            )),
            HumanMessage(content=user_text),
        ], schema=_CancellationReason)
        return result.reason
    except Exception as exc:
        logger.warning("classify_cancellation_reason failed: %s", exc)
        return "not_seeing_value"


class _SupportIntent(BaseModel):
    is_escalation: bool = Field(description="User wants to speak to a human or escalate")
    is_filler: bool = Field(description="Message is a short filler/affirmation with no real question (ok, sure, got it, cool, makes sense, etc.)")
    has_constraint: bool = Field(description="User mentioned a business constraint, budget limit, team size, or preference that limits their options")


async def classify_support_intent(user_text: str, stage: int | None = None) -> _SupportIntent:
    """Single LLM call to classify all support routing dimensions."""
    try:
        return await invoke_with_fallback([
            SystemMessage(content=(
                "Classify this business owner's message across three dimensions. "
                "is_escalation: they explicitly want a human agent or to escalate. "
                "is_filler: short acknowledgment with no question or new information (ok, sure, got it, great, makes sense, cool, sounds good, i see, no questions, all good). "
                "has_constraint: they mention a budget limit, small/no team, can't afford something, already tried something, have a preference or restriction that limits their options."
            )),
            HumanMessage(content=user_text),
        ], schema=_SupportIntent, stage=stage)
    except Exception as exc:
        logger.warning("classify_support_intent failed: %s", exc)
        return _SupportIntent(is_escalation=False, is_filler=False, has_constraint=False)


_PLAIN_NUMBER_RE = re.compile(r"\$?\s*([\d,]+(?:\.\d+)?)\s*([kKmM]?)")


def _regex_extract_number(text: str) -> float | None:
    """Deterministic safety net for the common case — a bare number, optionally
    with a leading $, thousands commas, or a k/m suffix ("$52,000", "18",
    "1.5k"). The LLM's structured-output path above is the primary path (better
    at genuinely ambiguous phrasing); this only engages when that path fails
    or comes back empty. Confirmed necessary via live testing: with no
    fallback at all, a check-in accountability flow got stuck re-asking the
    same question forever once every provider was exhausted — a real
    customer's plain "$52,000" answer was never accepted."""
    m = _PLAIN_NUMBER_RE.fullmatch(text.strip())
    if not m:
        return None
    digits, suffix = m.groups()
    value = float(digits.replace(",", ""))
    if suffix.lower() == "k":
        value *= 1_000
    elif suffix.lower() == "m":
        value *= 1_000_000
    return value


async def extract_number(user_text: str, kind: str, stage: int | None = None) -> float | int | None:
    """Extract a numeric value from natural language — handles words, misspellings, approximations.

    Primary path is the LLM's structured output (schema=_NumberResult) —
    better at real ambiguity ("around forty thousand-ish", "fourty k").
    Falls back to a deterministic regex match only if the LLM path raises or
    returns found=false, so a plain "$52,000" still resolves even when every
    provider is unavailable."""
    if kind == "money":
        system = (
            "Extract the dollar amount the user is stating. "
            "Handle words ('forty thousand'), abbreviations ('40k', '1.5k'), "
            "misspellings ('fourty k'), approximations ('around $40k'), and symbols ('$40,000'). "
            "Always return the value in full dollars as a float (e.g. '40k' → 40000.0). "
            "If no dollar amount is present, set found=false and value=null."
        )
    else:
        system = (
            "Extract the count or quantity the user is stating. "
            "Handle words ('forty five'), misspellings ('fourty'), approximations ('about 45', 'around 12'), "
            "and suffixes ('45 customers', '12 orders'). "
            "Return the value as a whole number float (e.g. 'forty five' → 45.0). "
            "If no number is present, set found=false and value=null."
        )

    try:
        result: _NumberResult = await invoke_with_fallback([
            SystemMessage(content=system),
            HumanMessage(content=user_text),
        ], schema=_NumberResult, stage=stage)
        if result.found and result.value is not None:
            return result.value
    except Exception as exc:
        logger.warning("extract_number failed (kind=%s): %s", kind, exc)

    return _regex_extract_number(user_text)