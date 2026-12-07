# Business Consulting Agent

A production multi-agent system that acts as a business consultant for small businesses. Owners chat with it at [provensuccess.ai](https://provensuccess.ai). It collects their numbers, finds their weakest metric, recommends one action at a time, keeps their analytics dashboard up to date from the conversation, and checks in on results.

This repo is a public extract of the production code. The web app, auth and billing UI live in a private repo.

| Folder | What it is |
|---|---|
| [`consult-b/`](consult-b) | **The production agent service.** Python, FastAPI and LangGraph on Google Cloud Run. Multi-agent graph, RAG, golden-dataset evals, guardrails, model fallback chain, semantic cache. |
| [`typescript-core/`](typescript-core) | The earlier TypeScript decision core: a deterministic stage machine, metric math and guarded LLM action selection. |

## Architecture

```mermaid
flowchart TD
    U[Owner message] --> IN[Input harness<br/>API key, sanitize, length cap,<br/>NeMo jailbreak and injection rails]
    IN --> SUP{Supervisor<br/>deterministic routing}
    SUP -- "stages 1-7" --> PROF[Business Profiler<br/>extracts profile from chat or form]
    SUP -- "stage 8" --> REP[Business Reporter<br/>computes metrics, picks weakest one]
    SUP -- "check-in due" --> CHK[Check-in Agent<br/>monthly, quarterly, annual]
    SUP -- "cancel intent" --> CAN[Cancellation Agent]
    SUP -- "stage 9+" --> CLS[Intent Classifier<br/>LLM, structured output]
    CLS -- METRICS_QUERY --> MA[Metrics Analysis]
    CLS -- DATA_UPDATE --> DU[Data Update<br/>updates KPIs from chat]
    CLS -- CUSTOM_METRIC --> CM[Custom Metrics<br/>new tracked KPI]
    CLS -- ACTION_REQUEST --> RAG[RAG Action Agent<br/>one action, self-healing on rejection]
    CLS -- SUPPORT --> SUPT[Customer Support]
    RAG --> KB[(Curated action library<br/>+ BM25 frameworks index)]
    PROF & REP & DU & CM --> STORE[(Supabase profile<br/>feeds the analytics dashboard)]
    MA & DU & CM & RAG & REP & PROF & CHK & SUPT & CAN --> OUT[Output guardrails] --> R[Reply]
```

### What the LLM decides vs. what code decides

| LLM (judgment) | Code (must be right every time) |
|---|---|
| Classifying intent after onboarding (chain-of-thought, structured output) | Routing by stage, check-in and cancellation state (`agents/supervisor.py`) |
| Extracting profile fields from free text | Stage advancement rules and required fields |
| Choosing and wording one action from retrieved options | All metric math, and which metric is weakest (`agents/business_reporter.py`) |
| Explaining metrics in plain language | Retrieval: curated library first, then BM25, minus already-rejected actions (`tools/business_tools.py`) |
| | Paywall, opt-out, goodbye and refund guards, max-iteration cutoff |
| | Model fallback chain, cooldowns, retries (`core/llm_utils.py`) |

## The analytics loop

Chat is also the dashboard's input. When an owner says "we did $42k last month" or "track revenue per booking":

1. The **Intent Classifier** routes the message to **Data Update** or **Custom Metrics**.
2. The agent extracts the change with structured output and **recomputes every metric**, even when no earlier report exists.
3. The updated profile, KPIs and the current action playbook are saved to Supabase, and the web dashboard reads them from there.
4. **Metrics Analysis** answers "how are we trending?" from a bounded (~500-token) computed summary, not a raw data dump.

## Reliability harness

- **Golden dataset evals:** [`consult-b/tests/golden/dataset.json`](consult-b/tests/golden/dataset.json) has 49 cases across 4 verticals, both form and chat inputs, and every routing intent, plus edge cases such as "a fact with no question" and "a fact plus 'what do I do?'". The tests check routing accuracy, profile extraction and required or forbidden phrases in responses. [`review.py`](consult-b/tests/golden/review.py) is a CLI for human review of cases.
- **Model migration eval:** [`harness/model_migration_eval.py`](consult-b/harness/model_migration_eval.py). When Groq deprecated the Llama models, this scored the replacement candidates against each other on the production classifier and extraction prompts before switching.
- **Fallback chain:** Groq models first, then free-tier Gemini, then OpenRouter, with per-model cooldowns after rate limits. Stages 11-13 use a separate Azure OpenAI chain ([`core/llm_utils.py`](consult-b/core/llm_utils.py)).
- **Guardrails:** NeMo Guardrails rails for jailbreak and prompt-injection attempts on input ([`nemo_rails/`](consult-b/nemo_rails)), output validation, input sanitization and length caps ([`harness/`](consult-b/harness)).
- **Semantic cache:** fastembed embeddings with a Redis HNSW index, separated by conversation stage so an onboarding answer is never served after onboarding. It has a circuit breaker that skips the cache after repeated Redis failures ([`core/semantic_cache.py`](consult-b/core/semantic_cache.py)).
- **Memory:** Redis for short-term session history and Supabase pgvector for long-term profiles. Both fail soft, so an agent can always continue.
- **Observability:** Langfuse tracing per agent ([`harness/observability.py`](consult-b/harness/observability.py)).
- **Regression tests from production bugs:** many tests are named after real failures, for example `test_rag_action_agent_no_regen.py`, `test_semantic_cache_stage_isolation.py` and `test_llm_utils_reasoning_leak.py`. Comments in the code record what broke live and why.

## Run it

```bash
# Python agent service
cd consult-b
uv sync --extra dev
uv run pytest                 # 238 offline tests; live-model evals skip without a key
GROQ_API_KEY=... uv run pytest tests/test_golden_evals.py -v   # golden-dataset evals

# TypeScript core
cd typescript-core
npm install && npm test       # 77 tests, model mocked
```

No secrets are in this repo. Keys come from environment variables (see `consult-b/config.py`).

## What's in the sample data

- `consult-b/data/frameworks.md` is a sample knowledge base of widely taught business frameworks, written for this repo. Production indexed a larger private knowledge base.
- `consult-b/data/curated_actions.json` is the curated action library the RAG agent searches first.
- `typescript-core` includes a trimmed action catalog: every step and action is listed, but full playbook detail only for Step 1.
