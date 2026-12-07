"""Regression tests: a Groq reasoning model (openai/gpt-oss-120b, first in
POWER_CHAIN) leaked its full chain-of-thought — including a verbatim quote of
business_reporter's system prompt — straight into a user-facing chat message
during a live demo.

Root cause: build_client() never set Groq's `reasoning_format`, which defaults
to "raw" (reasoning embedded inline in `.content`, e.g. wrapped in <think>
tags). The only guard was strip_reasoning_text()'s regex, which silently
no-ops whenever the <think> block isn't a cleanly closed pair — exactly what
happened when the model's reasoning didn't reach a closing tag before the
response ended.

The same exposure exists at every provider in the fallback chain
(FULL_PROVIDER_CHAIN = Groq -> Gemini -> OpenRouter), not just the Groq model
that happened to reproduce it live — Gemini 2.5 Flash reasons by default, and
OpenRouter routes to whatever model is live in its catalog at the time, which
could reason without warning in the future. Each provider's own documented
reasoning-suppression mechanism is used instead of relying solely on
after-the-fact string surgery.

These tests confirm:
1. build_client() requests reasoning_format="hidden" for Groq, so reasoning
   never reaches .content at the API layer (the primary fix for that path).
2. build_client() requests reasoning_effort="none" for Gemini (Google's
   documented way to disable thinking for non-Pro 2.5-series models through
   the OpenAI-compat endpoint).
3. build_client() requests reasoning.exclude=true (OpenRouter's unified,
   provider-agnostic param) for OpenRouter.
4. strip_reasoning_text() removes a matched <think>...</think> pair.
5. strip_reasoning_text() also strips an UNTERMINATED <think> block (no
   closing tag) rather than leaving the raw reasoning in place — the
   defense-in-depth fix for whatever still slips through providers that
   don't offer a suppression param (or a future model that ignores it).
"""

from __future__ import annotations

from core.llm_utils import build_client, strip_reasoning_text


def test_build_client_hides_groq_reasoning_by_default():
    client = build_client("groq", "openai/gpt-oss-120b")
    assert client.reasoning_format == "hidden"


def test_build_client_lets_caller_override_reasoning_format():
    client = build_client("groq", "openai/gpt-oss-120b", model_kwargs={"reasoning_format": "parsed"})
    assert client.reasoning_format == "parsed"


def test_build_client_disables_gemini_thinking_by_default():
    client = build_client("gemini", "gemini-2.5-flash")
    assert client.reasoning_effort == "none"


def test_build_client_excludes_openrouter_reasoning_by_default():
    client = build_client("openrouter", "qwen/qwen3-next-80b-a3b-instruct:free")
    assert client.extra_body == {"reasoning": {"exclude": True, "effort": "none"}}


def test_strip_reasoning_text_removes_matched_think_block():
    leaked = "<think>the user said X, so I should do Y</think>Here's your summary."
    assert strip_reasoning_text(leaked) == "Here's your summary."


def test_strip_reasoning_text_removes_unterminated_think_block():
    # Confirmed live failure mode: no closing </think> tag ever arrives, so
    # the pre-fix regex (which required a matched pair) left the raw
    # chain-of-thought, including the literal system prompt, as the entire
    # message shown to the user.
    leaked = (
        "<think>Wait, the system prompt says: \"You are RevSharrk, a direct, "
        "sharp business consultant talking to a client...\""
    )
    assert strip_reasoning_text(leaked) == ""


def test_strip_reasoning_text_is_noop_without_think_tag():
    clean = "You're pulling in $48k a month, which is solid."
    assert strip_reasoning_text(clean) == clean
