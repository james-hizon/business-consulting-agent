/**
 * Unit Tests: selectActionNumberForProblem()
 *
 * Tests verify problem-aware secondary filter routes users to the correct action
 * based on their stated problem, with pre-LLM guards and robust fallback behavior.
 *
 * Coverage:
 * - Step 1 routing (5 cases: Actions 1-5)
 * - Step 2 routing (3 cases: Actions 1-3)
 * - Step 3 routing (5 cases: Actions 1-5)
 * - Step 7 walk-in business guard (2 cases: cafe, bakery)
 * - Fallback cases (5 cases: bad LLM output, error, out-of-range, empty, short)
 */

import { selectActionNumberForProblem } from '../../src/business/fbi-action-selector';
import { callHaikuWithSonnetFallback } from '../../src/utils/llm-service';

// Mock the LLM service so tests don't make real API calls
jest.mock('../../src/utils/llm-service');

const mockCallHaikuWithSonnetFallback = callHaikuWithSonnetFallback as jest.MockedFunction<
  typeof callHaikuWithSonnetFallback
>;

// Helper to build a successful LLM response string
function llmReturns(actionNumber: number) {
  return Promise.resolve({
    content: `ACTION_NUMBER: ${actionNumber}\nREASON: Matches the user's stated problem.`,
    success: true,
    modelUsed: 'sonnet-45' as const,
    fallbackUsed: false,
  });
}

// Helper to build a failed LLM response
function llmFails(message = 'LLM connection error') {
  return Promise.resolve({
    content: '',
    success: false,
    error: message,
    modelUsed: 'haiku' as const,
    fallbackUsed: true,
  });
}

// Helper to build an LLM response with arbitrary content
function llmReturnsText(text: string) {
  return Promise.resolve({
    content: text,
    success: true,
    modelUsed: 'sonnet-45' as const,
    fallbackUsed: false,
  });
}

beforeEach(() => {
  jest.clearAllMocks();
});

// ===========================================================================
// STEP 1 ROUTING — Improve Gross Profit Margin (5 actions)
// ===========================================================================
describe('Step 1 routing (Improve Gross Profit Margin)', () => {
  test('routes to Action 1 (Increase Menu Prices) when prices not raised in years', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 1\nREASON: Prices stale.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      "prices too low, haven't raised in 3 years",
      'cafe'
    );

    expect(result).toBe(1);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 2 (Remove Low-Margin Items) when low-margin items kill profitability', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 2\nREASON: Low-margin items identified.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'too many low-margin items killing profitability',
      'restaurant'
    );

    expect(result).toBe(2);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 3 (Add Processing Fees) when credit card fees are the problem', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 3\nREASON: Fee-specific problem.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'credit card fees eating into profits',
      'pizza_shop'
    );

    expect(result).toBe(3);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 4 (Charge for Modifications) when customers get free modifications', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 4\nREASON: Modification requests identified.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'customers ask for modifications and I give them free',
      'restaurant'
    );

    expect(result).toBe(4);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 5 (Menu Engineering) when prices already raised and customers pushed back', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 5\nREASON: Prices already high, need reframing.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'prices already too high, customers complaining, still losing money',
      'cafe'
    );

    expect(result).toBe(5);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });
});

// ===========================================================================
// STEP 2 ROUTING — Reduce Churn (3 actions)
// ===========================================================================
describe('Step 2 routing (Reduce Churn)', () => {
  test('routes to Action 1 (Loyalty Program) when customers never return', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 1\nREASON: No retention system.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      2,
      'customers never come back after first visit',
      'cafe'
    );

    expect(result).toBe(1);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 2 (Staff Recognition) when staff turnover hurts service quality', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 2\nREASON: Staff turnover identified.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      2,
      'staff turnover affecting service quality and relationships',
      'restaurant'
    );

    expect(result).toBe(2);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 3 (Surprise Rewards) when regulars are getting bored', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 3\nREASON: Regulars disengaged.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      2,
      'regulars getting bored, nothing exciting to bring them back',
      'bar'
    );

    expect(result).toBe(3);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });
});

// ===========================================================================
// STEP 3 ROUTING — Increase New Customers (5 actions)
// ===========================================================================
describe('Step 3 routing (Increase New Customers)', () => {
  test('routes to Action 1 (Google Business Profile) when not findable on Google', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 1\nREASON: Weak online presence.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      3,
      'nobody can find us on Google',
      'pizza_shop'
    );

    expect(result).toBe(1);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 2 (Referral Programs) when existing customers not referring friends', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 2\nREASON: No referral system.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      3,
      'existing customers not referring friends',
      'bakery'
    );

    expect(result).toBe(2);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 3 (Free Content) when building organic Instagram audience', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 3\nREASON: Organic audience needed.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      3,
      'need to build organic audience on Instagram',
      'dessert'
    );

    expect(result).toBe(3);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 4 (Cold Outreach) when targeting corporate clients with contact list', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 4\nREASON: B2B potential with cold list.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      3,
      'have a list of potential clients to reach out to cold',
      'catering'
    );

    expect(result).toBe(4);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });

  test('routes to Action 5 (Warm Outreach) when warm contacts have not converted yet', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 5\nREASON: Warm leads identified.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      3,
      'have warm contacts who know us but haven\'t converted',
      'restaurant'
    );

    expect(result).toBe(5);
    expect(mockCallHaikuWithSonnetFallback).toHaveBeenCalledTimes(1);
  });
});

// ===========================================================================
// STEP 7 PRE-LLM WALK-IN BUSINESS GUARD
// Customer Rescue System (Action 1) requires contact data — walk-in businesses
// typically don't collect it, so they default to Action 2 (Elite Service Training)
// ===========================================================================
describe('Step 7 walk-in business guard (pre-LLM)', () => {
  test('cafe at Step 7 always returns Action 2 without making an LLM call', async () => {
    const result = await selectActionNumberForProblem(
      7,
      'customers leave and never come back',
      'cafe'
    );

    expect(result).toBe(2);
    // No LLM call should have been made — guard fires before LLM
    expect(mockCallHaikuWithSonnetFallback).not.toHaveBeenCalled();
  });

  test('bakery at Step 7 always returns Action 2 without making an LLM call', async () => {
    const result = await selectActionNumberForProblem(
      7,
      'no way to contact customers after they leave',
      'bakery'
    );

    expect(result).toBe(2);
    expect(mockCallHaikuWithSonnetFallback).not.toHaveBeenCalled();
  });
});

// ===========================================================================
// FALLBACK CASES — Robust error handling
// ===========================================================================
describe('Fallback behavior', () => {
  test('falls back to Action 1 when LLM returns unrecognized text (BANANA)', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'BANANA',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'credit card fees killing my margins badly',
      'cafe'
    );

    expect(result).toBe(1);
  });

  test('falls back to Action 1 when LLM throws an error', async () => {
    mockCallHaikuWithSonnetFallback.mockRejectedValueOnce(
      new Error('Network timeout')
    );

    const result = await selectActionNumberForProblem(
      1,
      'margins are terrible and need to improve them',
      'restaurant'
    );

    expect(result).toBe(1);
  });

  test('falls back to Action 1 when LLM returns out-of-range number (99)', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce({
      content: 'ACTION_NUMBER: 99\nREASON: Hallucinated.',
      success: true,
      modelUsed: 'sonnet-45',
      fallbackUsed: false,
    });

    const result = await selectActionNumberForProblem(
      1,
      'our profitability is really suffering right now',
      'cafe'
    );

    // Step 1 has max 5 actions; 99 is out of range → fallback to 1
    expect(result).toBe(1);
  });

  test('falls back to Action 1 for empty problem string WITHOUT making an LLM call', async () => {
    const result = await selectActionNumberForProblem(1, '', 'cafe');

    expect(result).toBe(1);
    expect(mockCallHaikuWithSonnetFallback).not.toHaveBeenCalled();
  });

  test('falls back to Action 1 for problem shorter than 10 characters WITHOUT making an LLM call', async () => {
    const result = await selectActionNumberForProblem(1, 'margins', 'cafe');

    // 'margins' is 7 chars — below the 10-char threshold
    expect(result).toBe(1);
    expect(mockCallHaikuWithSonnetFallback).not.toHaveBeenCalled();
  });
});

// ===========================================================================
// LLM RETURNS success:false
// ===========================================================================
describe('LLM success:false handling', () => {
  test('falls back to Action 1 when LLM response has success:false', async () => {
    mockCallHaikuWithSonnetFallback.mockResolvedValueOnce(llmFails());

    const result = await selectActionNumberForProblem(
      2,
      'customers never return after the first visit',
      'cafe'
    );

    expect(result).toBe(1);
  });
});
