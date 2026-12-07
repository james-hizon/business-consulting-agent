"""Model routing strategy for Consult B.

Routes LLM calls to the appropriate Groq model based on task type and
complexity. Falls back down the chain on RateLimitError.
"""

from __future__ import annotations

import logging
import os

from groq import AsyncGroq, APITimeoutError, RateLimitError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

# Read from env to match GROQ_MODEL / GROQ_FAST_MODEL in .env.local
FAST   = os.getenv("GROQ_FAST_MODEL", "llama-3.1-8b-instant")
POWER  = os.getenv("GROQ_MODEL",      "llama-3.3-70b-versatile")
REASON = "qwen/qwen3-32b"

FALLBACK_CHAIN = [POWER, FAST]

_TASK_MODEL: dict[str, str] = {
    "profile":   FAST,
    "support":   FAST,
    "rag":       POWER,
    "report":    REASON,
    "reasoning": REASON,
}


def route_model(task: str, complexity: int = 3) -> str:
    if complexity <= 2:
        return FAST
    return _TASK_MODEL.get(task, POWER)


@retry(
    retry=retry_if_exception_type((RateLimitError, APITimeoutError)),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    stop=stop_after_attempt(3),
)
async def _call_single(
    client: AsyncGroq,
    model: str,
    messages: list[dict],
    temperature: float,
    **kwargs,
) -> str:
    resp = await client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        **kwargs,
    )
    return resp.choices[0].message.content or ""


async def call_llm(
    prompt: str,
    task: str = "general",
    complexity: int = 3,
    system_prompt: str = "",
    temperature: float = 0.3,
    **kwargs,
) -> tuple[str, str]:
    """Call the routed Groq model. Returns (response_text, model_name_used)."""
    client = AsyncGroq(api_key=os.getenv("GROQ_API_KEY", ""))
    model = route_model(task, complexity)

    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    # Try primary model, then fallback chain on rate-limit
    candidates = [model] + [m for m in FALLBACK_CHAIN if m != model]
    last_err: Exception | None = None
    for candidate in candidates:
        try:
            text = await _call_single(client, candidate, messages, temperature, **kwargs)
            return text, candidate
        except RateLimitError as e:
            logger.warning("Rate limited on %s, trying next model", candidate)
            last_err = e
            continue

    raise RuntimeError(f"All models exhausted. Last error: {last_err}")