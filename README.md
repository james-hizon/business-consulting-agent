# Business Consulting Agent (core)

The decision core of a production AI consulting agent for restaurants and other small businesses, live at [provensuccess.ai](https://provensuccess.ai).

The agent walks an owner through a 16-stage conversation: intake, a diagnosis of their numbers, a prioritized growth action, then progress check-ins. This repo is a focused extract of that system: the parts that decide *what happens next* and *what the numbers are*. The web app, auth, storage and UI live in a private repo.

## What the LLM decides vs. what code fixes

| The LLM decides (judgment) | Code fixes (must be right every time) |
|---|---|
| Which growth action fits this owner's stated problem | Which stages exist, their order, gates and allowed transitions (`stage-config.ts`) |
| Whether to **keep**, **refine** or **replace** an action that hasn't worked yet | All metric math: gross margin, CAC, LTGP, LTGP:CAC, churn (`calculator.ts`, `business-metrics-calculator.ts`) |
| How to read free-text answers in context | Input validation and plausibility checks (`metric-validator.ts`) |
| | The catalog of actions the model may choose from (`fbi-action-catalog.ts`) |
| | Guards, output parsing and fallbacks around every model call (`fbi-action-selector.ts`, `llm-service.ts`) |

The model chooses from a closed menu, and its answer is parsed and range-checked. It never invents an action or computes a number.

```mermaid
flowchart LR
    U[Owner's answer] --> SM[Stage machine<br/>code]
    SM --> CALC[Metric math<br/>code]
    CALC --> STEP[Step on the 8-step ladder<br/>code]
    STEP --> G{Guards<br/>code}
    G -- "too little context / one option / walk-in rule" --> D[Deterministic default]
    G -- otherwise --> LLM[LLM picks action<br/>keep / refine / replace]
    LLM --> P{Parse + range check<br/>code}
    P -- invalid / error / timeout --> D
    P -- valid --> A[Action shown to owner]
    D --> A
```

### Example: choosing an action

`selectActionNumberForProblem()` in [`src/business/fbi-action-selector.ts`](src/business/fbi-action-selector.ts):

1. **Guards before any API call.** If the problem statement is too short, or the step has only one action, or a walk-in business hits a step that needs customer contact data, code returns a fixed answer and no model is called.
2. **LLM call.** Haiku first, Sonnet as fallback (`callHaikuWithSonnetFallback` in [`src/utils/llm-service.ts`](src/utils/llm-service.ts)). The prompt includes the owner's business type, metrics and what they already tried, and asks for `ACTION_NUMBER: n | KEEP | REFINE`.
3. **Parse and validate.** Anything unparseable or out of range falls back to a safe default. The function always returns a valid action.

## Run it

```bash
npm install
npm test          # 77 tests, no API key needed (the model is mocked)
npm run typecheck
```

To call a real model, set `ANTHROPIC_API_KEY` in your environment.

## What's in here

```
src/
  conversation/stage-config.ts       16 stages, gates, allowed transitions
  business/
    fbi-action-selector.ts           guarded LLM action selection
    fbi-action-catalog.ts            action catalog (public sample, see below)
    calculator.ts                    metric calculations with data-source priority
    business-metrics-calculator.ts   step-by-step, explainable metric math
    metric-validator.ts              input plausibility checks
    action-calculator.ts             action prioritization
  utils/llm-service.ts               model calls with fallback
__tests__/business/                  unit tests for all of the above
```

**Catalog note:** the production catalog holds detailed playbooks for 8 steps × 33 actions × 13 business types. This public sample keeps every step and action name but includes method detail only for Step 1 (two business types).
