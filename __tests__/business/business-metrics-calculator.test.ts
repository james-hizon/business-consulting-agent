/**
 * Tests for business-metrics-calculator.ts
 *
 * REGRESSION TESTS: Verify existing behavior stays intact
 * NEW TESTS: Verify null/"I don't know" handling
 */

import { calculateCustomerLifetimeMonths } from '../../src/business/business-metrics-calculator';

describe('calculateCustomerLifetimeMonths', () => {
  describe('Regression Tests - Existing Behavior', () => {
    test('valid churn rate 10% returns 10 months', () => {
      expect(calculateCustomerLifetimeMonths(10)).toBe(10);
    });

    test('valid churn rate 5% returns 20 months', () => {
      expect(calculateCustomerLifetimeMonths(5)).toBe(20);
    });

    test('valid churn rate 2% returns 50 months', () => {
      expect(calculateCustomerLifetimeMonths(2)).toBe(50);
    });

    test('valid churn rate 1% returns 100 months', () => {
      expect(calculateCustomerLifetimeMonths(1)).toBe(100);
    });

    test('edge case: very small churn 0.5% returns 200 months', () => {
      expect(calculateCustomerLifetimeMonths(0.5)).toBe(200);
    });

    test('edge case: 0% churn returns 120 months (capped at 10 years)', () => {
      // This is intentional - businesses with genuinely 0% churn are capped
      expect(calculateCustomerLifetimeMonths(0)).toBe(120);
    });

    test('edge case: negative churn returns 120 months (error protection)', () => {
      // Invalid data protection - cap at 10 years
      expect(calculateCustomerLifetimeMonths(-5)).toBe(120);
    });

    test('edge case: very high churn 50% returns 2 months', () => {
      expect(calculateCustomerLifetimeMonths(50)).toBe(2);
    });
  });

  describe('New Tests - Null Handling', () => {
    test('null input returns null (not 120)', () => {
      // User clicked "I don't know" - should return null
      expect(calculateCustomerLifetimeMonths(null as any)).toBeNull();
    });

    test('undefined input returns null', () => {
      expect(calculateCustomerLifetimeMonths(undefined as any)).toBeNull();
    });
  });
});
