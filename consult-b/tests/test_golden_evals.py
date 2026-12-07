"""Golden dataset evaluation tests for the Consult-B multi-agent system.

Two tiers, both requiring a real LLM call (classifier_node has no deterministic
fast path — classification is chain-of-thought structured output end to end):
  Tier 1 – Routing: calls classifier_node() directly, checks routing_intent.
  Tier 2 – Response quality: calls the full classifier+node pipeline,
           checks response_must_contain_any / response_must_not_contain.
Both skipped when GROQ_API_KEY is not set.

Run all:           pytest tests/test_golden_evals.py -v
Run routing only:  pytest tests/test_golden_evals.py -v -m routing
Run LLM only:      pytest tests/test_golden_evals.py -v -m llm
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

DATASET_PATH = Path(__file__).parent / "golden" / "dataset.json"

with DATASET_PATH.open() as f:
    _DATASET: dict[str, Any] = json.load(f)

ALL_CASES: list[dict] = _DATASET["cases"]
POST_ONBOARDING_CASES = [c for c in ALL_CASES if c["phase"] == "post_onboarding" and c["expected"].get("routing_intent")]

HAS_GROQ = bool(os.environ.get("CONSULT_B_LIVE_EVALS"))
_LLM_SKIP = pytest.mark.skipif(not HAS_GROQ, reason="GROQ_API_KEY not set")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_state(**overrides) -> dict:
    base = {
        "messages": [],
        "session_id": "golden-test-session",
        "business_profile": {},
        "conversation_stage": 1,
        "active_agent": "",
        "report": None,
        "cache_hit": False,
        "model_used": "",
        "trace_id": "",
        "iteration_count": 0,
        "escalate": False,
        "error": None,
        "routing_intent": None,
        "pending_checkin": None,
        "action_follow_up_step": 0,
        "vertical": None,
        "business_subtype": None,
        "user_preferences": [],
        "rejected_actions": [],
        "target_metric": None,
        "priority_shifted": False,
        "pending_priority_shift": None,
    }
    base.update(overrides)
    return base


def _state_for_case(case: dict) -> dict:
    profile = case.get("business_profile", {})
    return _make_state(
        messages=[HumanMessage(content=case["input"])],
        business_profile=profile,
        conversation_stage=case["stage"],
        vertical=profile.get("vertical"),
        business_subtype=profile.get("business_subtype"),
    )


def _check_response_keywords(response_text: str, expected: dict) -> None:
    must_contain = expected.get("response_must_contain_any", [])
    must_not = expected.get("response_must_not_contain", [])
    text_lower = response_text.lower()

    if must_contain:
        matched = any(kw.lower() in text_lower for kw in must_contain)
        assert matched, (
            f"Response missing all of {must_contain!r}.\n"
            f"Got: {response_text[:400]}"
        )

    for forbidden in must_not:
        assert forbidden.lower() not in text_lower, (
            f"Response contained forbidden phrase {forbidden!r}.\n"
            f"Got: {response_text[:400]}"
        )


# ---------------------------------------------------------------------------
# Tier 1 — Routing assertions (real LLM call — classifier_node has no
# deterministic path, so there is no way to test routing without one)
# ---------------------------------------------------------------------------

@_LLM_SKIP
@pytest.mark.routing
@pytest.mark.asyncio
@pytest.mark.parametrize("case", POST_ONBOARDING_CASES, ids=[c["id"] for c in POST_ONBOARDING_CASES])
async def test_routing_intent(case: dict) -> None:
    """Verify classifier_node() sets the expected routing_intent."""
    from agents.classifier import classifier_node

    state = _state_for_case(case)
    result = await classifier_node(state)
    result_intent = result.get("routing_intent")
    expected_intent = case["expected"]["routing_intent"]

    assert result_intent == expected_intent, (
        f"[{case['id']}] Expected {expected_intent!r}, got {result_intent!r}.\n"
        f"Input: {case['input']!r}\n"
        f"Note: {case.get('note', 'n/a')}"
    )


# ---------------------------------------------------------------------------
# Tier 2 — Response quality (real LLM calls, requires GROQ_API_KEY)
# ---------------------------------------------------------------------------

_RESPONSE_CASES = [
    c for c in ALL_CASES
    if c["expected"].get("response_must_contain_any") or c["expected"].get("response_must_not_contain")
]


@_LLM_SKIP
@pytest.mark.llm
@pytest.mark.asyncio
@pytest.mark.parametrize("case", _RESPONSE_CASES, ids=[c["id"] for c in _RESPONSE_CASES])
async def test_response_quality(case: dict) -> None:
    """Run the appropriate node and verify keyword quality assertions."""
    state = _state_for_case(case)
    phase = case["phase"]
    expected = case["expected"]

    if phase == "profiling":
        from agents.business_profiler import profiler_node
        result = await profiler_node(state)
    else:
        # Post-onboarding: classifier determines which node runs
        from agents.classifier import classify_intent
        from agents.metrics_agent import metrics_agent_node
        from agents.data_update import data_update_node
        from agents.rag_action_agent import rag_action_agent_node
        from agents.customer_support import customer_support_node
        from agents.custom_metrics_agent import custom_metrics_agent_node

        intent = classify_intent(state)
        state["routing_intent"] = intent

        node_map = {
            "METRICS_QUERY": metrics_agent_node,
            "DATA_UPDATE": data_update_node,
            "ACTION_REQUEST": rag_action_agent_node,
            "SUPPORT": customer_support_node,
            "CUSTOM_METRIC": custom_metrics_agent_node,
        }
        node_fn = node_map.get(intent)
        assert node_fn is not None, f"Unknown intent {intent!r} for case {case['id']}"
        result = await node_fn(state)

    # Extract the last AI message text
    msgs = result.get("messages", state["messages"])
    ai_msgs = [m for m in msgs if hasattr(m, "content") and not isinstance(m, HumanMessage)]
    assert ai_msgs, f"[{case['id']}] No AI response messages in result"
    response_text = ai_msgs[-1].content

    _check_response_keywords(response_text, expected)

    max_words = expected.get("max_words")
    if max_words:
        word_count = len(response_text.split())
        assert word_count <= max_words, (
            f"[{case['id']}] Response too long: {word_count} words (max {max_words}).\n"
            f"Got: {response_text[:300]}"
        )


# ---------------------------------------------------------------------------
# Tier 2b — Profile extraction (profiling cases, real LLM)
# ---------------------------------------------------------------------------

_PROFILING_CASES = [c for c in ALL_CASES if c["phase"] == "profiling" and c["expected"].get("profile_must_extract")]


@_LLM_SKIP
@pytest.mark.llm
@pytest.mark.asyncio
@pytest.mark.parametrize("case", _PROFILING_CASES, ids=[c["id"] for c in _PROFILING_CASES])
async def test_profile_extraction(case: dict) -> None:
    """Verify profiler extracts key fields from both form and chat inputs."""
    from agents.business_profiler import profiler_node

    state = _state_for_case(case)
    result = await profiler_node(state)

    profile = result.get("business_profile", {})
    expected = case["expected"]

    for field in expected.get("profile_must_extract", []):
        assert field in profile and profile[field] not in (None, "", {}), (
            f"[{case['id']}] Profiler failed to extract field {field!r}.\n"
            f"Profile keys found: {list(profile.keys())}"
        )

    if expected.get("vertical_expected"):
        assert profile.get("vertical") == expected["vertical_expected"], (
            f"[{case['id']}] Wrong vertical: expected {expected['vertical_expected']!r}, "
            f"got {profile.get('vertical')!r}"
        )

    if expected.get("subtype_expected"):
        assert profile.get("business_subtype") == expected["subtype_expected"], (
            f"[{case['id']}] Wrong subtype: expected {expected['subtype_expected']!r}, "
            f"got {profile.get('business_subtype')!r}"
        )

    # Value-correctness checks — presence alone doesn't catch scale bugs
    # (e.g. 0.68 vs 68 both pass a truthy/non-empty check but are 100x apart).
    for field, expected_value in expected.get("profile_value_checks", {}).items():
        actual = profile.get(field)
        assert actual is not None, (
            f"[{case['id']}] Expected value check on {field!r} but field was not extracted"
        )
        tolerance = expected.get("profile_value_tolerance", 2.0)
        assert abs(float(actual) - float(expected_value)) <= tolerance, (
            f"[{case['id']}] {field!r} = {actual!r}, expected ~{expected_value!r} "
            f"(tolerance {tolerance}). Likely a fraction/0-100 scale mismatch."
        )
