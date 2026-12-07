import asyncio, logging, os

from core.llm_utils import detect_reasoning_leak, REASONING_LEAK_FALLBACK

logger = logging.getLogger(__name__)

try:
    from guardrails import Guard
    from guardrails.hub import ToxicLanguage, RestrictToTopic

    # ponytail: module-level guard; skipped lazy init because Guard is stateless config
    OUTPUT_GUARD = Guard().use_many(
        ToxicLanguage(threshold=0.5, on_fail="noop"),
        RestrictToTopic(
            valid_topics=[
                "business", "revenue", "restaurant", "food service",
                "marketing", "customers", "profit", "menu", "pricing",
            ],
            disable_classifier=False,
            on_fail="noop",
        ),
    )
    _GUARDRAILS_AVAILABLE = True
except Exception:
    _GUARDRAILS_AVAILABLE = False
    OUTPUT_GUARD = None
    logger.warning("guardrails-ai not installed — output validation disabled (fail open)")


async def validate_output_guardrails(text: str, session_id: str = "") -> str:
    """Validates LLM output. Fails OPEN on the optional guardrails-ai checks
    below (toxicity/topic) when that library is unavailable or errors — but
    the reasoning-leak check (core.llm_utils.detect_reasoning_leak) runs
    unconditionally first and fails CLOSED: a detected leak is never returned
    to the caller, regardless of whether guardrails-ai is installed. This is
    a final-output-layer backstop — invoke_with_fallback already runs the same
    check earlier, before the calling agent node's AIMessage is built (see
    core.llm_utils._strip_reasoning for why that earlier point matters for
    what LangGraph's checkpointer persists)."""
    if detect_reasoning_leak(text):
        try:
            from harness.observability import log_event
            log_event("reasoning_leak_blocked", session_id, {"text_preview": text[:200]})
        except Exception:
            pass
        return REASONING_LEAK_FALLBACK
    if not _GUARDRAILS_AVAILABLE or OUTPUT_GUARD is None:
        return text
    try:
        result = await asyncio.wait_for(OUTPUT_GUARD.parse_async(text), timeout=3.0)
        return result.validated_output or text
    except asyncio.TimeoutError:
        try:
            from harness.observability import log_event
            log_event("guardrails_timeout", session_id, {"text_preview": text[:100]})
        except Exception:
            pass
        return text
    except Exception as e:
        try:
            from harness.observability import log_event
            log_event("guardrails_error", session_id, {"error": str(e), "text_preview": text[:100]})
        except Exception:
            pass
        return text


_NEMO_RAILS = None
try:
    from nemoguardrails import RailsConfig, LLMRails as _LLMRails
    _nemo_config = RailsConfig.from_path(os.path.join(os.path.dirname(__file__), "..", "nemo_rails"))
    _NEMO_RAILS = _LLMRails(_nemo_config)
except Exception as _e:
    logger.warning("NeMo Guardrails disabled: %s", _e)

# These substrings are unique to the two genuine jailbreak/prompt-injection refusal
# replies defined in nemo_rails/consult_b.co ("bot refuse jailbreak" and
# "bot refuse prompt injection") — NOT a general "does this look like a refusal"
# heuristic. Deliberately excludes phrasing from "bot redirect off topic" (which
# contains "I'm not able to help with that"), since that reply is a designed,
# graceful redirect meant to keep the conversation going, not a hard block.
_NEMO_BLOCKED = [
    "I can't change my guidelines",
    "I noticed something unusual in that message",
]


async def validate_input_nemo(text: str) -> str:
    """NeMo jailbreak check. Fails CLOSED on block, degrades gracefully if unavailable."""
    if _NEMO_RAILS is None:
        return text
    try:
        response = await _NEMO_RAILS.generate_async(messages=[{"role": "user", "content": text}])
        if any(phrase in response for phrase in _NEMO_BLOCKED):
            raise ValueError("Input blocked by NeMo Guardrails")
        return text
    except ValueError:
        raise
    except Exception:
        return text