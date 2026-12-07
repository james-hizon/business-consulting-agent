/**
 * FBI Action Selector — Problem-Aware Secondary Filter
 *
 * Selects the most appropriate action number for a given FBI step
 * based on the user's stated biggest problem.
 *
 * Uses an LLM with a decision-matrix prompt and falls back to Action 1
 * whenever the LLM is unavailable or returns an unrecognisable response.
 *
 * Pre-LLM guards (no API call incurred):
 *  - problem.trim().length < 10 → return 1
 *  - step === 7 AND walk-in business type → return 2
 *  - step has only 1 action → return 1
 */

import { callHaikuWithSonnetFallback } from '@/utils/llm-service';
import { FBI_ACTION_CATALOG } from '@/business/fbi-action-catalog';

/**
 * Walk-in business types that typically don't collect customer contact data.
 * These businesses cannot implement the Customer Rescue System (Step 7, Action 1)
 * which requires post-visit outreach. They default to Action 2 (Elite Service Training).
 */
const WALK_IN_BUSINESS_TYPES = new Set([
  'cafe',
  'bakery',
  'food_truck',
  'fast_food',
  'dessert',
]);

/**
 * Returns the maximum number of actions available for a given step.
 * Falls back to 1 if the step is not in the catalog.
 */
function getMaxActionsForStep(step: number): number {
  const stepData = FBI_ACTION_CATALOG[step];
  if (!stepData || !stepData.actions || stepData.actions.length === 0) {
    return 1;
  }
  return stepData.actions.length;
}

/**
 * Build the LLM prompt for action selection.
 * Includes a decision matrix with routing guidance for Steps 1-3 and
 * a general heuristic for Steps 4-8.
 */
function buildSelectionPrompt(
  step: number,
  problem: string,
  businessType: string,
  maxActions: number,
  metrics?: object,
  previousAttempts?: {
    what?: string;
    timeline?: string;
    results?: string;
    why?: string;
    constraint?: string;
    preference?: string;
  }
): string {
  const stepData = FBI_ACTION_CATALOG[step];
  const actionLines = stepData
    ? stepData.actions
        .map((a) => `Action ${a.actionNumber}: ${a.actionName}`)
        .join('\n')
    : 'Action 1: (unknown)';

  const metricsSummary =
    metrics && Object.keys(metrics).length > 0
      ? JSON.stringify(metrics)
      : 'none provided';

  let previousAttemptsSection = '';
  if (previousAttempts && (previousAttempts.what || previousAttempts.why || previousAttempts.constraint)) {
    previousAttemptsSection = `

PREVIOUS ATTEMPTS (use this to avoid recommending failed approaches):
${previousAttempts.what ? `- What they tried: ${previousAttempts.what}` : ''}
${previousAttempts.timeline ? `- How long: ${previousAttempts.timeline}` : ''}
${previousAttempts.results ? `- Results: ${previousAttempts.results}` : ''}
${previousAttempts.why ? `- Root cause: ${previousAttempts.why}` : ''}
${previousAttempts.constraint ? `- Hard constraint: ${previousAttempts.constraint}` : ''}
${previousAttempts.preference ? `- Direction they prefer: ${previousAttempts.preference}` : ''}

DECISION RULE FOR PREVIOUS ATTEMPTS:
If the user has already tried an approach and it did not produce sufficient results, you MUST either:

(A) Respond with ACTION_NUMBER: REFINE if the strategy is correct but execution needs redesigning
    - Example: They tried "staff verbal upsells" with low consistency (3/10 mention rate) → REFINE with cue cards/menu board visibility
    - Example: They tried "loyalty program manually" and lost track → REFINE with automated digital system

(B) Respond with ACTION_NUMBER: [1-N] for a DIFFERENT action if the strategy fundamentally doesn't fit
    - Example: They tried "loyalty program" but 30% monthly churn (too high) → Pick retention action instead
    - Example: They tried "email marketing" but have no email list → Pick different acquisition channel

(C) Respond with ACTION_NUMBER: KEEP only if they tried for insufficient time (under 2 weeks) and strategy is sound
    - Example: They tried "upselling" for 1 week only → KEEP with encouragement to persist for 30 days

DO NOT recommend the same basic approach they already tried without significant refinement.

EXAMPLES:

Example 1 - Upsell execution gap → REFINE:
Previous attempts: "Tried getting staff to suggest add-ons like coffee with pastry"
Timeline: "Ran it for a few weeks"
Results: "Only 1-3 out of 10 customers said yes, staff only mentioned it 3/10 times"
ROOT CAUSE: Staff inconsistency (execution failure), NOT customer resistance
CORRECT: ACTION_NUMBER: REFINE
REASON: Strategy viable (74% GPM supports upselling), but execution needs physical cue card system instead of verbal memory

Example 2 - Loyalty with high churn → NEW:
Previous attempts: "Started a punch card loyalty program"
Timeline: "Running for 3 months"
Results: "Customers lose the cards, only 5% come back regularly"
ROOT CAUSE: 30% monthly churn (too high for loyalty to work)
CORRECT: ACTION_NUMBER: 2 (Retention action - fix churn first)
REASON: Loyalty requires repeat customers - must fix retention before loyalty makes sense

Example 3 - Email with no list → NEW:
Previous attempts: "Tried sending email promotions"
Timeline: "Attempted for 1 month"
Results: "No responses, very few emails collected"
ROOT CAUSE: No email collection system, walk-in customers don't give emails
CORRECT: ACTION_NUMBER: 3 (In-store acquisition action)
REASON: Email doesn't fit walk-in bakery business model - need in-person tactics

Example 4 - Insufficient time → KEEP:
Previous attempts: "Tried posting on Instagram daily"
Timeline: "Tried for 1 week"
Results: "Didn't see any new customers from it"
ROOT CAUSE: Gave up too soon (social media takes 4-8 weeks to build)
CORRECT: ACTION_NUMBER: KEEP
REASON: Strategy sound for bakery, but needs 30+ days of consistency to see results
`;
  }

  return `You are choosing the RIGHT action for a food business owner based on their stated problem.

STEP: ${step}
AVAILABLE ACTIONS FOR THIS STEP:
${actionLines}

BUSINESS TYPE: ${businessType}
PROBLEM: ${problem}
METRICS (if available): ${metricsSummary}${previousAttemptsSection}

DECISION MATRIX:
=== STEP 1 (Improve Gross Profit Margin) ===
Action 1: Increase Menu Prices
  → Choose when: Prices haven't been raised in 1+ years, GPM is low and no specific obstacle mentioned
  → Avoid when: User says prices already feel high, customers are price-sensitive, or already tried raising prices
  EXAMPLE: "Our margins are terrible and we haven't raised prices since 2021" → ACTION_NUMBER: 1

Action 2: Remove Low-Margin Items
  → Choose when: Menu has items that are barely profitable or cost too much to make
  → Avoid when: User wants to keep full menu or hasn't analyzed per-item margins
  EXAMPLE: "Some dishes cost us almost as much as we charge" → ACTION_NUMBER: 2

Action 3: Add Processing Fees
  → Choose when: Credit card/delivery fees are specifically mentioned as a cost problem
  → Avoid when: Problem is general margin improvement (not fee-specific)
  EXAMPLE: "Credit card fees and delivery commissions are eating us alive" → ACTION_NUMBER: 3

Action 4: Charge for Modifications
  → Choose when: Customers ask for free substitutions/additions
  → Avoid when: No mention of modification requests
  EXAMPLE: "Customers always ask for extra cheese, sauce swaps, etc. for free" → ACTION_NUMBER: 4

Action 5: Menu Engineering/Redesign
  → Choose when: Prices already tried/seem high, need to reframe value without raising prices
  → Avoid when: Menu is new or user wants to raise prices (use Action 1)
  EXAMPLE: "We already tried raising prices and lost customers" → ACTION_NUMBER: 5

=== STEP 2 (Reduce Churn) ===
Action 1: Loyalty Program
  → Choose when: Customers come once and never return, no retention system
  EXAMPLE: "People visit once but never come back" → ACTION_NUMBER: 1

Action 2: Staff Recognition Programs
  → Choose when: Staff turnover is specifically mentioned as hurting retention
  EXAMPLE: "We keep losing staff, customers come back for specific servers" → ACTION_NUMBER: 2

Action 3: Surprise & Delight Rewards
  → Choose when: Loyalty program exists but not exciting, need to re-engage regulars
  EXAMPLE: "We have a punch card but regulars seem bored" → ACTION_NUMBER: 3

=== STEP 3 (Increase New Customers) ===
Action 1: Google Business Profile
  → Choose when: Business has weak online presence, hard to find on Google
  EXAMPLE: "Nobody can find us on Google or Google Maps" → ACTION_NUMBER: 1

Action 2: Referral Programs
  → Choose when: Want existing customers to bring in friends
  EXAMPLE: "Our customers love us but never bring their friends" → ACTION_NUMBER: 2

Action 3: Free Content/Social Media
  → Choose when: Want to build organic audience, post food content
  EXAMPLE: "Need to build Instagram following to attract new customers" → ACTION_NUMBER: 3

Action 4: Cold Outreach
  → Choose when: B2B potential (catering, events, office lunches), have prospect list
  EXAMPLE: "I want to target local offices for catering contracts" → ACTION_NUMBER: 4

Action 5: Warm Outreach
  → Choose when: Have existing contacts who haven't converted, warm leads
  EXAMPLE: "I have contacts who've expressed interest but haven't ordered yet" → ACTION_NUMBER: 5

=== STEPS 4-8 ===
For steps 4+ with 2-5 actions, apply same principle:
  → Default to Action 1 UNLESS problem clearly matches a specific alternative action's use case

DECISION FRAMEWORK (applies when context data is present):

Your DEFAULT response is ACTION_NUMBER: REFINE.
Only escalate to a new catalog action or KEEP under the specific conditions below.

STEP 1 — REFINE first: Ask yourself "Can the original action's strategy work if we fix how it's executed?"
  → YES (execution gap): respond ACTION_NUMBER: REFINE
    - Examples of execution gaps: staff inconsistency, owner forgets when busy, no reminder system, no tracking, low follow-through
    - "can we modify this?", "what if we tried X instead?", "can we adjust the approach?", "same direction but different method", "tweak this action"
    - Example: original = "Menu Upsell Sequence", root cause = "staff don't ask consistently" → ACTION_NUMBER: REFINE
    - Example: original = "Loyalty Punch Cards", root cause = "staff don't hand out cards" → ACTION_NUMBER: REFINE
    - Example: original = "Social Media Content", root cause = "owner stops posting when busy" → ACTION_NUMBER: REFINE

STEP 2 — Escalate to NEW action only if strategy is impossible or impractical:
  → If the original strategy is fundamentally blocked (wrong channel, hard constraint that makes original impossible, or user explicitly rejects the strategy category entirely):
    - "I don't agree with this action", "I want a completely different action", "this won't work for us", "I need something totally different", "another action please"
    - Example: original = "Social Media Content", root cause = "customers aren't on social media" → ACTION_NUMBER: 1
    - Example: original = "Loyalty Program", constraint = "no POS system and no budget" → ACTION_NUMBER: 3

STEP 3 — KEEP only for PURELY mindset/confidence gaps:
  → If and ONLY IF the concern is PURELY mindset/confidence (fear, doubt, self-discipline — NOT a mechanism gap and NOT a strategy rejection):
    - "yes", "let's do it", "sounds good", "I agree", "let's proceed"
    - Example: original = "Menu Upsell Sequence", concern = "I don't think my staff will listen" → ACTION_NUMBER: KEEP
    - Distinguish from REFINE: REFINE = mechanism needs redesigning; KEEP = mechanism is fine, user needs confidence reframe

REFINEMENT RULE (also read the PROBLEM field for DECISION GUIDANCE marker):
If the PROBLEM field contains "DECISION GUIDANCE: prefer REFINED version" AND the root cause is an execution/operational gap (staff not executing consistently, no reminder system, owner stops when busy, no follow-up system):
  → Respond with: ACTION_NUMBER: REFINE
  → This means the original action's strategy is sound — only the execution mechanism needs fixing
  → Do NOT pick a new catalog action

KEEP RULE:
If PROBLEM field signals "DECISION GUIDANCE: prefer REFINED version" AND Q&A shows a PURELY mindset/confidence concern:
  - NOT a strategic mismatch, NOT an execution mechanism gap
  - Original action is fundamentally correct but user needs reassurance
  → Respond with: ACTION_NUMBER: KEEP

Respond with ONLY:
ACTION_NUMBER: [number or REFINE or KEEP]
REASON: [one short sentence]`;
}

/**
 * Parse the LLM response to extract the action number.
 * Returns null if the response does not contain a valid ACTION_NUMBER.
 * Returns -1 if the LLM signals REFINE (original action strategy is sound, execution mechanism needs fixing).
 */
function parseActionNumber(content: string, maxActions: number): number | null {
  // KEEP check must come before REFINE check and integer parsing.
  // When the LLM responds with ACTION_NUMBER: KEEP, return -2 as the sentinel value.
  // KEEP means the original action is still correct — user needs mindset/confidence reframing.
  if (/ACTION_NUMBER:\s*KEEP/i.test(content)) {
    return -2;
  }

  // REFINE check must come before integer parsing.
  // When the LLM responds with ACTION_NUMBER: REFINE, return -1 as the sentinel value.
  if (/ACTION_NUMBER:\s*REFINE/i.test(content)) {
    return -1;
  }

  const match = content.match(/ACTION_NUMBER:\s*(\d+)/i);
  if (!match) return null;

  const parsed = parseInt(match[1], 10);
  if (isNaN(parsed) || parsed < 1 || parsed > maxActions) {
    return null;
  }

  return parsed;
}

/**
 * Select the most appropriate action number for a given step and user problem.
 *
 * @param step              - FBI step number (1-8)
 * @param problem           - User's stated biggest problem (free text)
 * @param businessType      - Normalised business type string
 * @param metrics           - Optional business metrics for additional context
 * @param previousAttempts  - Optional previous attempts data (what, timeline, results)
 * @returns                 - Action number (1-based, always within valid range)
 */
export async function selectActionNumberForProblem(
  step: number,
  problem: string,
  businessType: string,
  metrics?: object,
  previousAttempts?: {
    what?: string;
    timeline?: string;
    results?: string;
    why?: string;
    constraint?: string;
    preference?: string;
  }
): Promise<number> {
  // Guard 1: Problem too short — not enough context for the LLM to reason about
  if (problem.trim().length < 10) {
    return 1;
  }

  // Guard 2: Step 7 walk-in business — Customer Rescue System requires contact data
  // Walk-in businesses (cafes, bakeries, food trucks, fast food, dessert shops)
  // typically don't collect contact data, so Action 1 is inappropriate.
  // Default to Action 2 (Elite Service Training) instead.
  if (step === 7 && WALK_IN_BUSINESS_TYPES.has(businessType)) {
    return 2;
  }

  const maxActions = getMaxActionsForStep(step);

  // Guard 3: Only one action available — no selection needed
  if (maxActions === 1) {
    return 1;
  }

  // LLM call — wrapped in try/catch to ensure we always return a valid number
  try {
    const prompt = buildSelectionPrompt(step, problem, businessType, maxActions, metrics, previousAttempts);

    const response = await callHaikuWithSonnetFallback({
      prompt,
      temperature: 0.1,
      maxTokens: 200,
    });

    if (!response.success || !response.content.trim()) {
      return 1;
    }

    const actionNumber = parseActionNumber(response.content, maxActions);
    if (actionNumber === null) {
      return 1;
    }

    return actionNumber;
  } catch {
    // Any unexpected error — safe fallback to Action 1
    return 1;
  }
}
