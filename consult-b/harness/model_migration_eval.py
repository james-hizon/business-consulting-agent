"""Model migration eval — openai/gpt-oss-120b vs openai/gpt-oss-20b on consult-b's
actual classifier and profile-extraction prompts.

Groq deprecated llama-3.1-8b-instant and llama-3.3-70b-versatile on 2026-06-17.
POWER_CHAIN and business_profiler's react agent were migrated to the gpt-oss
replacements Groq recommended. This harness checks whether the smaller
replacement (20b) is close enough to the larger one (120b) on the two tasks
that are cheap to score automatically — classification and structured
extraction — using the production prompt/schema constants directly so there's
no drift between what this measures and what actually runs.

Not covered: business_profiler's conversational react-agent turns and
business_reporter's report generation — those need human/LLM-judge scoring
for tone and coherence, out of scope for this pass.

No production Supabase access from this environment, so CLASSIFY_CASES and
EXTRACT_CASES below are hand-written, not pulled from real transcripts.
Swap in real conversation data here once reachable — synthetic cases only
test what we anticipated, not what users actually say.

Run: cd consult-b && .venv311/bin/python -m harness.model_migration_eval
Needs GROQ_API_KEY, loaded the same way prod loads it (Settings, ../.env.local).
"""
from __future__ import annotations

import asyncio

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from agents.business_profiler import _EXTRACT_SYSTEM, _ProfileExtract
from agents.classifier import _Classification, _PROMPT_TEMPLATE, _stage_context
from config import settings

CANDIDATES = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
MAX_ACCEPTABLE_GAP = 0.15  # smaller model must stay within 15pts of the larger one

CLASSIFY_CASES = [
    {"stage": 11, "message": "what's my churn rate?", "expected": "METRICS_QUERY"},
    {"stage": 11, "message": "update my churn rate to 12%", "expected": "DATA_UPDATE"},
    {"stage": 12, "message": "give me another idea, that first one won't work for us", "expected": "ACTION_REQUEST"},
    {"stage": 11, "message": "we moved to Los Angeles, CA", "expected": "DATA_UPDATE"},
    {"stage": 11, "message": "I want to track a custom metric for no-show rate", "expected": "CUSTOM_METRIC"},
    {"stage": 11, "message": "is 65% margin good for a med spa?", "expected": "METRICS_QUERY"},
    {"stage": 11, "message": "how do I cancel my subscription?", "expected": "SUPPORT"},
    {"stage": 13, "message": "ready for the next action", "expected": "ACTION_REQUEST"},
]

EXTRACT_CASES = [
    {
        "convo": "HUMAN: Hi I'm James, I run a boutique fitness studio in Austin called Iron Yard. We're doing about $48k a month, been open since 2021.",
        "expected": {
            "user_first_name": "James",
            "business_name": "Iron Yard",
            "business_location": "Austin",
            "monthly_revenue": 48000.0,
            "vertical": "boutique_fitness",
        },
    },
    {
        "convo": "HUMAN: hey, Maria speaking. We're a med spa, injector suite specifically. Two locations, I own both outright.",
        "expected": {
            "user_first_name": "Maria",
            "vertical": "med_spa",
            "business_subtype": "injector_suite",
            "number_of_stores": 2.0,
            "is_owner_operator": True,
        },
    },
    {
        "convo": "HUMAN: our churn rate is like 15%, we lose that many clients a month who don't come back. margin is 68%.",
        "expected": {
            "churn_rate": 15.0,
            "gross_profit_margin": 68.0,
        },
    },
]


async def _call_classifier(model: str, case: dict) -> str:
    llm = ChatGroq(model=model, api_key=settings.groq_api_key, temperature=0)
    prompt = _PROMPT_TEMPLATE.format(stage=case["stage"], stage_context_block=_stage_context(case["stage"]))
    try:
        result: _Classification = await llm.with_structured_output(_Classification).ainvoke(
            [SystemMessage(content=prompt), HumanMessage(content=case["message"])]
        )
        return result.intent.strip().upper()
    except Exception as exc:  # noqa: BLE001 — surfaced as a scored miss, not a crash
        return f"ERROR: {exc}"


async def _call_extractor(model: str, case: dict) -> dict:
    llm = ChatGroq(model=model, api_key=settings.groq_api_key, temperature=0)
    try:
        result: _ProfileExtract = await llm.with_structured_output(_ProfileExtract).ainvoke(
            [SystemMessage(content=_EXTRACT_SYSTEM), HumanMessage(content=f"Conversation:\n{case['convo']}")]
        )
        return result.model_dump()
    except Exception as exc:  # noqa: BLE001
        return {"ERROR": str(exc)}


async def run_classifier_eval() -> dict:
    results = {m: {"correct": 0, "total": len(CLASSIFY_CASES), "misses": []} for m in CANDIDATES}
    for case in CLASSIFY_CASES:
        for model in CANDIDATES:
            intent = await _call_classifier(model, case)
            if intent == case["expected"]:
                results[model]["correct"] += 1
            else:
                results[model]["misses"].append({"message": case["message"], "expected": case["expected"], "got": intent})
    return results


async def run_extraction_eval() -> dict:
    results = {m: {"hits": 0, "total": 0, "misses": []} for m in CANDIDATES}
    for case in EXTRACT_CASES:
        for model in CANDIDATES:
            actual = await _call_extractor(model, case)
            hits = sum(1 for k, v in case["expected"].items() if actual.get(k) == v)
            total = len(case["expected"])
            results[model]["hits"] += hits
            results[model]["total"] += total
            if hits < total:
                bad = {k: (v, actual.get(k)) for k, v in case["expected"].items() if actual.get(k) != v}
                results[model]["misses"].append({"convo": case["convo"][:60] + "...", "fields": bad})
    return results


def _print_classifier_report(results: dict) -> None:
    print("\n=== Classifier: gpt-oss-120b vs gpt-oss-20b ===")
    for model, r in results.items():
        pct = 100 * r["correct"] / r["total"] if r["total"] else 0
        print(f"{model}: {r['correct']}/{r['total']} correct ({pct:.0f}%)")
        for m in r["misses"]:
            print(f"  MISS: \"{m['message']}\" expected={m['expected']} got={m['got']}")


def _print_extraction_report(results: dict) -> None:
    print("\n=== Profile extraction: gpt-oss-120b vs gpt-oss-20b ===")
    for model, r in results.items():
        pct = 100 * r["hits"] / r["total"] if r["total"] else 0
        print(f"{model}: {r['hits']}/{r['total']} fields correct ({pct:.0f}%)")
        for m in r["misses"]:
            print(f"  MISS in \"{m['convo']}\": {m['fields']}")


async def main() -> None:
    if not settings.groq_api_key:
        print("GROQ_API_KEY not set (checked ../.env.local via Settings) — cannot run live comparison.")
        return

    classify_results = await run_classifier_eval()
    extract_results = await run_extraction_eval()
    _print_classifier_report(classify_results)
    _print_extraction_report(extract_results)

    small, big = CANDIDATES[1], CANDIDATES[0]
    c_gap = classify_results[big]["correct"] / classify_results[big]["total"] - classify_results[small]["correct"] / classify_results[small]["total"]
    e_gap = extract_results[big]["hits"] / extract_results[big]["total"] - extract_results[small]["hits"] / extract_results[small]["total"]
    print(f"\nclassifier gap (120b - 20b): {100 * c_gap:.0f}pts | extraction gap: {100 * e_gap:.0f}pts")

    if c_gap > MAX_ACCEPTABLE_GAP or e_gap > MAX_ACCEPTABLE_GAP:
        print(f"FAIL: gpt-oss-20b trails gpt-oss-120b by more than {int(MAX_ACCEPTABLE_GAP * 100)}pts on at least one task — keep 120b as primary for that call site.")
    else:
        print(f"PASS: gpt-oss-20b within {int(MAX_ACCEPTABLE_GAP * 100)}pts of gpt-oss-120b on both tasks — safe to consider it for classifier/extraction call sites.")


if __name__ == "__main__":
    asyncio.run(main())
