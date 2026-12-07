"""Metrics Agent — answers questions about the user's current business metrics."""

from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, SystemMessage

from core.llm_utils import invoke_with_fallback
from core.state import AgentState

logger = logging.getLogger(__name__)

_SYSTEM = """\
You are RevSharrk, your Personal AI Sharkbot for Business Consulting & Analytics.

The user is asking about their business metrics. Answer clearly and concisely.

Current business profile:
{profile_text}

Computed metrics:
{metrics_text}

Rules:
- Explain the metric value and whether it's healthy or needs attention
- Include a one-line practical target drawn from proven business consulting expertise (e.g. "Healthy GPM for restaurants is above 60%.")
- If the data for a metric is missing, say so and ask for the specific number needed
- Stay under 100 words, plain text only, no markdown, no asterisks\
"""


def _fmt_profile(profile: dict) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in profile.items() if v) or "No profile data yet."


def _fmt_metrics(profile: dict) -> str:
    try:
        from agents.business_reporter import _compute_metrics
        m = _compute_metrics(profile)
        if not m:
            return "Not enough data yet."
        lines = []
        if m.get("gpm") is not None:
            lines.append(f"Gross Profit Margin: {m['gpm']:.1f}%")
        if m.get("churn") is not None:
            lines.append(f"Monthly Churn Rate: {m['churn']:.1f}%")
        if m.get("ltgp_cac") is not None:
            lines.append(f"LTGP:CAC Ratio: {m['ltgp_cac']:.2f}")
        if m.get("monthly_revenue") is not None:
            lines.append(f"Monthly Revenue: ${m['monthly_revenue']:,.0f}")
        return "\n".join(lines) if lines else "Not enough data yet."
    except Exception:
        return "Could not compute metrics."


async def metrics_node(state: AgentState) -> AgentState:
    messages = list(state.get("messages", []))
    profile: dict = state.get("business_profile", {})

    if not messages:
        return state

    msgs = [
        SystemMessage(content=_SYSTEM.format(
            profile_text=_fmt_profile(profile),
            metrics_text=_fmt_metrics(profile),
        )),
        *messages,
    ]
    try:
        result = await invoke_with_fallback(msgs)
        output = result.content
    except Exception as exc:
        logger.error("metrics_node exhausted all models: %s", exc)
        output = "I don't have enough data to answer that yet. Could you share the relevant number?"

    state["active_agent"] = "metrics_agent"
    state["model_used"] = "llama-3.3-70b-versatile"
    state["messages"] = list(messages) + [AIMessage(content=output)]
    return state
