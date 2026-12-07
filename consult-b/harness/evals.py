"""
Lightweight evals for Consult B.
- Stage advancement accuracy: did the agent correctly advance the stage?
- RAG relevance: did retrieved actions match the business problem?
- Response quality: is the response on-topic and actionable?
"""
import json
from langchain_groq import ChatGroq

EVAL_MODEL = "llama-3.1-8b-instant"


async def eval_stage_accuracy(state_before: dict, state_after: dict) -> dict:
    """Check if stage advanced correctly based on profile completeness."""
    profile = state_after.get("business_profile", {})
    stage = state_after.get("conversation_stage", 1)

    expected_min_stage = 1
    if profile.get("business_type"):
        expected_min_stage = max(expected_min_stage, 2)
    if profile.get("monthly_revenue"):
        expected_min_stage = max(expected_min_stage, 3)
    if profile.get("customers_per_day"):
        expected_min_stage = max(expected_min_stage, 4)
    if profile.get("main_problem") and profile.get("business_goal"):
        expected_min_stage = max(expected_min_stage, 5)

    correct = stage >= expected_min_stage
    return {"correct": correct, "expected_min": expected_min_stage, "actual": stage}


async def eval_response_quality(response: str, business_profile: dict) -> dict:
    """LLM-as-judge: is the response relevant and actionable?"""
    llm = ChatGroq(model=EVAL_MODEL, temperature=0)
    prompt = f"""Rate this AI consultant response on a scale 1-5 for:
1. Relevance to a {business_profile.get('business_type', 'food business')}
2. Actionability (concrete steps vs vague advice)
3. Conciseness

Response to evaluate:
{response[:500]}

Return JSON only: {{"relevance": int, "actionability": int, "conciseness": int, "overall": float}}"""

    try:
        result = await llm.ainvoke(prompt)
        return json.loads(result.content)
    except Exception:
        return {"relevance": 0, "actionability": 0, "conciseness": 0, "overall": 0.0, "error": "eval_failed"}


async def eval_rag_relevance(query: str, retrieved_actions: list[dict]) -> dict:
    """Check if retrieved actions are relevant to the query."""
    if not retrieved_actions:
        return {"relevant": False, "count": 0}

    avg_score = sum(a.get("score", 0) for a in retrieved_actions) / len(retrieved_actions)
    return {
        "relevant": avg_score >= 0.5,
        "avg_score": round(avg_score, 3),
        "count": len(retrieved_actions),
    }