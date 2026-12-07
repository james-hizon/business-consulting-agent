/**
 * Action Calculator PersonalInfo Edge Cases Tests
 *
 * Tests defensive null checks for personalInfo field in generateTemplateVariables.
 * Prevents crashes when personalInfo is undefined (can occur in Stage 7→8 progression).
 *
 * Bug Context:
 * - Stage7Analyzer builds fullContext without personalInfo field (lines 254-263)
 * - generateTemplateVariables tries to access personalInfo.name at line 605
 * - Result: TypeError when personalInfo is undefined
 *
 * Solution: Add defensive null check `personalInfo?.name || 'there'`
 */

import { generateTemplateVariables } from '../../src/business/action-calculator';
import type { FullThinkContext } from '../../src/types/responses';

describe('generateTemplateVariables - personalInfo edge cases', () => {
  test('should handle undefined personalInfo gracefully', async () => {
    const contextWithoutPersonalInfo = {
      businessData: {
        profile: { business_name: 'Test Business' },
        analysis: {
          calculations: {
            priorityAction: {
              title: 'Test Action',
              current_revenue: 10000,
              new_revenue: 15000,
              revenue_increase: 5000,
              percentage_increase: 50
            }
          }
        }
      },
      problemContext: {},
      calculatedData: {},
      conversationContext: {}
    } as any;

    // Should NOT crash
    const result = await generateTemplateVariables(contextWithoutPersonalInfo);

    // Should use fallback name
    expect(result.name).toBe('there');
    expect(result.businessName).toBe('Test Business');
  });

  test('should handle personalInfo with undefined name', async () => {
    const contextWithEmptyName = {
      personalInfo: { name: undefined },
      businessData: {
        profile: { business_name: 'Test Business' },
        analysis: {
          calculations: {
            priorityAction: {
              title: 'Test Action',
              current_revenue: 10000,
              new_revenue: 15000,
              revenue_increase: 5000,
              percentage_increase: 50
            }
          }
        }
      },
      problemContext: {},
      calculatedData: {},
      conversationContext: {}
    } as any;

    const result = await generateTemplateVariables(contextWithEmptyName);
    expect(result.name).toBe('there');
  });

  test('should handle personalInfo with null name', async () => {
    const contextWithNullName = {
      personalInfo: { name: null },
      businessData: {
        profile: { business_name: 'Test Business' },
        analysis: {
          calculations: {
            priorityAction: {
              title: 'Test Action',
              current_revenue: 10000,
              new_revenue: 15000,
              revenue_increase: 5000,
              percentage_increase: 50
            }
          }
        }
      },
      problemContext: {},
      calculatedData: {},
      conversationContext: {}
    } as any;

    const result = await generateTemplateVariables(contextWithNullName);
    expect(result.name).toBe('there');
  });

  test('should use actual name when provided', async () => {
    const contextWithName = {
      personalInfo: { name: 'John' },
      businessData: {
        profile: { business_name: 'Test Business' },
        analysis: {
          calculations: {
            priorityAction: {
              title: 'Test Action',
              current_revenue: 10000,
              new_revenue: 15000,
              revenue_increase: 5000,
              percentage_increase: 50
            }
          }
        }
      },
      problemContext: {},
      calculatedData: {},
      conversationContext: {}
    } as any;

    const result = await generateTemplateVariables(contextWithName);
    expect(result.name).toBe('John');
    expect(result.businessName).toBe('Test Business');
  });
});
