/**
 * FBI Action Selector - REFINE-First Bias Tests
 *
 * Tests that buildSelectionPrompt() encodes a strong REFINE-first default:
 * - REFINE is the explicit default, not one of three symmetric options
 * - Escalation to a different catalog action requires IMPOSSIBLE or IMPRACTICAL
 * - KEEP is only for pure mindset/confidence gaps
 *
 * TDD Cycles:
 * 1. Prompt contains "Your DEFAULT response is ACTION_NUMBER: REFINE"
 * 2. Prompt contains STEP 1 — REFINE first language
 * 3. Prompt contains "PURELY mindset/confidence" for KEEP gate
 */

import { selectActionNumberForProblem } from '@/business/fbi-action-selector';

// Mock the LLM service
jest.mock('@/utils/llm-service');

describe('FBI Action Selector - REFINE-First Bias', () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  // TDD CYCLE 1: Prompt encodes REFINE as explicit default
  describe('Cycle 1: Prompt states REFINE is the default', () => {
    it('buildSelectionPrompt includes "Your DEFAULT response is ACTION_NUMBER: REFINE"', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: REFINE\nREASON: Staff inconsistency is an execution gap.`
      });

      await selectActionNumberForProblem(
        4,
        'Staff only mention add-ons 3/10 times',
        'cafe',
        { gpm: 74 },
        {
          what: 'Tried verbal upsells',
          timeline: '3 weeks',
          results: 'Low consistency'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('Your DEFAULT response is ACTION_NUMBER: REFINE');
    });
  });

  // TDD CYCLE 2: Prompt contains STEP 1 REFINE-first language
  describe('Cycle 2: Prompt contains STEP 1 — REFINE first', () => {
    it('buildSelectionPrompt includes "STEP 1 — REFINE first"', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: REFINE\nREASON: Execution gap only.`
      });

      await selectActionNumberForProblem(
        2,
        'Customers stop coming after first visit',
        'bakery',
        { churn: 20 },
        {
          what: 'Tried punch card loyalty program',
          timeline: '1 month',
          results: 'Low redemption rate'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('STEP 1 — REFINE first');
    });
  });

  // TDD CYCLE 3: Prompt states KEEP requires purely mindset/confidence
  describe('Cycle 3: Prompt gates KEEP on mindset-only concern', () => {
    it('buildSelectionPrompt includes "PURELY mindset/confidence"', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: KEEP\nREASON: Strategy sound, need more time.`
      });

      await selectActionNumberForProblem(
        3,
        'Not sure if social media will work for my restaurant',
        'restaurant',
        {},
        {
          what: 'Tried posting on Instagram',
          timeline: '1 week',
          results: 'No new customers yet'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('PURELY mindset/confidence');
    });
  });

  // TDD CYCLE 4: Prompt contains "impossible or impractical" escalation threshold
  describe('Cycle 4: Escalation requires impossible or impractical', () => {
    it('buildSelectionPrompt contains "impossible or impractical"', async () => {
      const { callHaikuWithSonnetFallback } = require('@/utils/llm-service');
      callHaikuWithSonnetFallback.mockResolvedValue({
        success: true,
        content: `ACTION_NUMBER: 2\nREASON: Structural mismatch.`
      });

      await selectActionNumberForProblem(
        2,
        'No repeat customers possible — one-time service business',
        'restaurant',
        { churn: 35 },
        {
          what: 'Tried loyalty punch cards',
          timeline: '3 months',
          results: 'No one ever redeemed them'
        }
      );

      const callArgs = callHaikuWithSonnetFallback.mock.calls[0][0];
      expect(callArgs.prompt).toContain('impossible or impractical');
    });
  });
});
