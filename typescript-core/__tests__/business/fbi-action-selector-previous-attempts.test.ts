/**
 * FBI Action Selector - Previous Attempts Integration Tests
 *
 * Tests the injection of `previousAttempts` context into action selection
 * to prevent recommending failed approaches.
 *
 * TDD Cycles:
 * 1. previousAttempts with upsell execution gap → returns -1 (REFINE)
 * 2. previousAttempts with loyalty + high churn → returns action number for retention (NEW)
 * 3. No previousAttempts data → returns 1 (normal selection)
 * 4. buildSelectionPrompt includes PREVIOUS ATTEMPTS section when data provided
 * 5. previousAttempts with insufficient time → returns -2 (KEEP)
 */

import { selectActionNumberForProblem } from '@/business/fbi-action-selector';

// Mock the LLM service
jest.mock('@/utils/llm-service');

describe('FBI Action Selector - Previous Attempts Integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  // TDD CYCLE 1: Upsell execution gap → REFINE
  describe('Cycle 1: Upsell execution gap → REFINE', () => {
    it('should return -1 (REFINE) when previousAttempts shows upsell execution gap', async () => {
      // Mock LLM to return REFINE
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: REFINE
REASON: Staff inconsistency is execution failure, not customer resistance. Strategy viable with physical cue card system.`
      });

      const result = await selectActionNumberForProblem(
        4, // Step 4 (Revenue boost)
        'Staff only mention add-ons 3/10 times, customers say yes 1-3/10 times',
        'cafe',
        { gpm: 74 },
        {
          what: 'Tried getting staff to suggest add-ons like coffee with pastry',
          timeline: 'Ran it for a few weeks',
          results: 'Only 1-3 out of 10 customers said yes, staff only mentioned it 3/10 times'
        }
      );

      expect(result).toBe(-1); // REFINE sentinel value

      // Verify that previousAttempts was included in the prompt
      expect(callHaikuWithSonnetFallback).toHaveBeenCalledWith(
        expect.objectContaining({
          prompt: expect.stringContaining('PREVIOUS ATTEMPTS')
        })
      );
      expect(callHaikuWithSonnetFallback).toHaveBeenCalledWith(
        expect.objectContaining({
          prompt: expect.stringContaining('Tried getting staff to suggest add-ons')
        })
      );
    });
  });

  // TDD CYCLE 2: Loyalty + high churn → NEW action
  describe('Cycle 2: Loyalty + high churn → NEW action', () => {
    it('should return action number for retention when previousAttempts shows loyalty failed due to high churn', async () => {
      // Mock LLM to return action 2 (retention action)
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 2
REASON: 30% monthly churn is too high for loyalty to work - must fix retention before loyalty makes sense.`
      });

      const result = await selectActionNumberForProblem(
        2, // Step 2 (Retention)
        'Customers lose punch cards, only 5% come back regularly',
        'bakery',
        { churn: 30 },
        {
          what: 'Started a punch card loyalty program',
          timeline: 'Running for 3 months',
          results: 'Customers lose the cards, only 5% come back regularly'
        }
      );

      expect(result).toBe(2); // Action 2 (different retention approach)
    });
  });

  // TDD CYCLE 3: No previousAttempts → normal selection
  describe('Cycle 3: No previousAttempts → normal selection', () => {
    it('should return 1 when no previousAttempts data provided', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 1
REASON: Default action matches problem context.`
      });

      const result = await selectActionNumberForProblem(
        1, // Step 1 (GPM)
        'Our margins are terrible and we haven\'t raised prices since 2021',
        'cafe',
        { gpm: 45 }
        // No previousAttempts parameter
      );

      expect(result).toBe(1);

      // Verify prompt doesn't contain PREVIOUS ATTEMPTS section
      expect(callHaikuWithSonnetFallback).toHaveBeenCalledWith(
        expect.objectContaining({
          prompt: expect.not.stringContaining('PREVIOUS ATTEMPTS')
        })
      );
    });
  });

  // TDD CYCLE 4: buildSelectionPrompt includes PREVIOUS ATTEMPTS section
  describe('Cycle 4: buildSelectionPrompt includes section', () => {
    it('should include PREVIOUS ATTEMPTS section when data provided', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 1
REASON: Test.`
      });

      await selectActionNumberForProblem(
        3, // Step 3 (Acquisition)
        'No new customers',
        'restaurant',
        {},
        {
          what: 'Tried sending email promotions',
          timeline: 'Attempted for 1 month',
          results: 'No responses, very few emails collected'
        }
      );

      // Verify all parts of PREVIOUS ATTEMPTS section are present
      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('PREVIOUS ATTEMPTS');
      expect(callArgs.prompt).toContain('What they tried: Tried sending email promotions');
      expect(callArgs.prompt).toContain('How long: Attempted for 1 month');
      expect(callArgs.prompt).toContain('Results: No responses, very few emails collected');
      expect(callArgs.prompt).toContain('DECISION RULE FOR PREVIOUS ATTEMPTS');
      expect(callArgs.prompt).toContain('Example 1 - Upsell execution gap → REFINE');
      expect(callArgs.prompt).toContain('Example 2 - Loyalty with high churn → NEW');
      expect(callArgs.prompt).toContain('Example 3 - Email with no list → NEW');
      expect(callArgs.prompt).toContain('Example 4 - Insufficient time → KEEP');
    });
  });

  // TDD CYCLE 5: Insufficient time → KEEP
  describe('Cycle 5: Insufficient time → KEEP', () => {
    it('should return -2 (KEEP) when previousAttempts show insufficient time tried', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: KEEP
REASON: Strategy sound for bakery, but needs 30+ days of consistency to see results.`
      });

      const result = await selectActionNumberForProblem(
        3, // Step 3 (Acquisition)
        'No new customers from social media',
        'bakery',
        {},
        {
          what: 'Tried posting on Instagram daily',
          timeline: 'Tried for 1 week',
          results: 'Didn\'t see any new customers from it'
        }
      );

      expect(result).toBe(-2); // KEEP sentinel value
    });
  });

  // TDD CYCLE 6: Fix 3 — Extended fields appear in prompt
  describe('Cycle 6: Extended previousAttempts fields (why, constraint, preference)', () => {
    it('previousAttempts.why appears in prompt as "Root cause" line', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: REFINE\nREASON: Execution gap.`
      });

      await selectActionNumberForProblem(
        4,
        'Staff not following through',
        'cafe',
        {},
        {
          what: 'Tried verbal upsells',
          why: 'Staff forget during rush hours'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('Root cause: Staff forget during rush hours');
    });

    it('previousAttempts.constraint appears as "Hard constraint" line', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 2\nREASON: Budget constraint.`
      });

      await selectActionNumberForProblem(
        2,
        'Cannot afford expensive loyalty platform',
        'bakery',
        {},
        {
          what: 'Tried punch cards',
          constraint: 'Monthly budget under $50'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('Hard constraint: Monthly budget under $50');
    });

    it('previousAttempts.preference appears as "Direction they prefer" line (when why also set)', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 3\nREASON: Preference match.`
      });

      await selectActionNumberForProblem(
        3,
        'Want passive approach to getting customers',
        'restaurant',
        {},
        {
          why: 'Social media takes too much time',
          preference: 'Prefer something automated rather than manual'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('Direction they prefer: Prefer something automated rather than manual');
    });

    it('previousAttempts with why set but what empty → PREVIOUS ATTEMPTS section still fires', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: REFINE\nREASON: Execution gap.`
      });

      await selectActionNumberForProblem(
        1,
        'Margins are too low',
        'cafe',
        {},
        {
          // what is MISSING — previously this would skip the PREVIOUS ATTEMPTS section entirely
          why: 'Customers walk out when they see prices',
          constraint: 'Cannot raise prices more than 10%'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      // Guard now: (what || why || constraint) — so this should trigger PREVIOUS ATTEMPTS section
      expect(callArgs.prompt).toContain('PREVIOUS ATTEMPTS');
      expect(callArgs.prompt).toContain('Root cause: Customers walk out when they see prices');
      expect(callArgs.prompt).toContain('Hard constraint: Cannot raise prices more than 10%');
    });
  });
});
