/**
 * Runtime CAC/LTGP Calculation Tests - Bug 4 Fix
 *
 * Bug 4: Runtime calculations in calculateAllMetrics() still use operational data
 * instead of checking for cohort data first.
 *
 * Tests verify that RUNTIME calculations (Priority 2 fallback in calculateAllMetrics)
 * follow the same cohort priority logic as PRE-CALCULATED values.
 */

import { calculateAllMetrics as calculateAll } from '../../src/business/calculator';

// Test fixtures supply only the fields each scenario needs.
const calculateAllMetrics = (data: object) => calculateAll(data as Parameters<typeof calculateAll>[0]);
import { WEEKS_PER_MONTH } from '../../src/business/business-metrics-calculator';

describe('Runtime CAC Calculation - Cohort Priority (Bug 4)', () => {
  describe('when both cohort and operational data exist (no pre-calculated CAC)', () => {
    it('should prioritize cohort data (Priority 2A) over operational data', () => {
      // Scenario: User has both cohort and operational data
      // Pre-calculated CAC is missing (expired or not calculated yet)
      // Runtime should use cohort (Priority 2A), NOT operational (Priority 2B)

      const data = {
        // NO pre-calculated CAC (force runtime calculation)
        // customer_acquisition_cost: undefined,

        // Marketing data
        totalMonthlyMarketingSpend: 100000,

        // Cohort data (Priority 2A - should be used)
        firstTimeCustomers1MonthAgo: 1000,

        // Operational data (Priority 2B - should NOT be used when cohort exists)
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
        // Operational monthly: 50 × 7 × 4.33 = 1,515.5
      };

      const result = calculateAllMetrics(data);

      // Expected: CAC = $100,000 / 1,000 = $100 (using cohort)
      // NOT: CAC = $100,000 / 1,515.5 = $65.98 (using operational)
      expect(result.cac).toBe(100.00);
    });

    it('should NOT use operational data when cohort exists (runtime)', () => {
      // This test verifies the bug is fixed
      // Bug was: Runtime always uses operational, never checks cohort

      const dataWithCohort = {
        totalMonthlyMarketingSpend: 100000,
        firstTimeCustomers1MonthAgo: 1000, // Should use this
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const dataWithOperationalOnly = {
        totalMonthlyMarketingSpend: 100000,
        // No cohort - will use operational
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const resultCohort = calculateAllMetrics(dataWithCohort);
      const resultOperational = calculateAllMetrics(dataWithOperationalOnly);

      // Cohort result: $100,000 / 1,000 = $100
      expect(resultCohort.cac).toBe(100.00);

      // Operational result: $100,000 / 1,515.5 = $65.98
      expect(resultOperational.cac).toBeCloseTo(65.98, 2);

      // They should be different
      expect(resultCohort.cac).not.toEqual(resultOperational.cac);
    });
  });

  describe('when only operational data exists (no pre-calculated CAC)', () => {
    it('should use operational data (Priority 2B) when cohort missing', () => {
      const data = {
        totalMonthlyMarketingSpend: 100000,
        // No cohort data
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const result = calculateAllMetrics(data);

      // Expected: CAC = $100,000 / (50 × 7 × 4.33) = $65.98
      const operationalCustomers = 50 * 7 * WEEKS_PER_MONTH; // 1,515.5
      const expectedCAC = 100000 / operationalCustomers;

      expect(result.cac).toBeCloseTo(expectedCAC, 2);
      expect(result.cac).toBeCloseTo(65.98, 2);
    });
  });

  describe('edge cases (no pre-calculated CAC)', () => {
    it('should handle zero cohort data by falling back to operational', () => {
      const data = {
        totalMonthlyMarketingSpend: 100000,
        firstTimeCustomers1MonthAgo: 0, // Zero - fall back to operational
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const result = calculateAllMetrics(data);

      // Should fall back to operational (avoid divide-by-zero)
      expect(result.cac).toBeCloseTo(65.98, 2);
    });

    it('should handle undefined cohort data by falling back to operational', () => {
      const data = {
        totalMonthlyMarketingSpend: 100000,
        firstTimeCustomers1MonthAgo: undefined,
        newCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const result = calculateAllMetrics(data);

      // Should fall back to operational
      expect(result.cac).toBeCloseTo(65.98, 2);
    });
  });
});

describe('Runtime LTGP Calculation - Formula and Cohort Priority (Bug 4)', () => {
  describe('when revenue-based data available (no pre-calculated LTGP)', () => {
    it('should use revenue-based formula (calculateLTGPFromRevenue)', () => {
      // Runtime LTGP should use the NEW revenue-based formula
      // NOT the old calculateLTGP() formula

      const data = {
        // NO pre-calculated LTGP (force runtime calculation)

        // Revenue data
        annualRevenue: 900000, // → $75,000/month
        currentMonthlyRevenue: 75000,

        // COGS data
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        // Total COGS: $21,000

        // Cohort data (Priority 1 in calculateLTGPFromRevenue)
        firstTimeCustomers1MonthAgo: 1000,
        returningCustomers1MonthLater: 850, // 85% retention

        // Operational data (fallback)
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7

        // Lifetime months will be calculated from churn:
        // churn = 1 - (850/1000) = 15%
        // lifetime = 1 / 0.15 = 6.67 months
      };

      const result = calculateAllMetrics(data);

      // Expected calculation using revenue-based formula with cohort:
      // Monthly Revenue: $900,000 / 12 = $75,000
      // Gross Profit: $75,000 - $21,000 = $54,000
      // GP per Customer: $54,000 / 1,000 = $54
      // LTGP: $54 × 6.67 = $360.18

      expect(result.ltgp).toBeCloseTo(360, 0);
    });

    it('should prioritize cohort data for customer count (runtime)', () => {
      // Runtime LTGP should pass cohort data to calculateLTGPFromRevenue
      // This ensures LTGP uses same cohort as CAC

      const dataWithCohort = {
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        firstTimeCustomers1MonthAgo: 1000, // Should use this
        returningCustomers1MonthLater: 850, // 15% churn → 6.67 months lifetime
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const dataWithOperationalOnly = {
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        // No cohort - will use operational (monthly churn calculation)
        customersMonthAgo: 1516, // Total customers last month
        customersToday: 1289, // Total customers today (15% churn)
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const resultCohort = calculateAllMetrics(dataWithCohort);
      const resultOperational = calculateAllMetrics(dataWithOperationalOnly);

      // Cohort LTGP: $54,000 / 1,000 × 6.67 = $360.18
      expect(resultCohort.ltgp).toBeCloseTo(360, 0);

      // Operational LTGP: $54,000 / 1,515.5 × 6.67 = $237.69
      expect(resultOperational.ltgp).toBeCloseTo(238, 0);

      // They should be different
      expect(resultCohort.ltgp).not.toEqual(resultOperational.ltgp);
    });

    it('should fall back to operational data when cohort missing (runtime)', () => {
      const data = {
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        // No cohort data - use monthly churn
        customersMonthAgo: 1516, // Total customers last month
        customersToday: 1289, // Total customers today (15% churn)
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7
      };

      const result = calculateAllMetrics(data);

      // Expected: Uses operational (1,515.5 customers)
      // GP per Customer: $54,000 / 1,515.5 = $35.63
      // LTGP: $35.63 × 6.67 = $237.69

      expect(result.ltgp).toBeCloseTo(238, 0);
    });
  });

  describe('runtime LTGP:CAC ratio consistency', () => {
    it('should produce consistent ratio when both use cohort (runtime mode)', () => {
      // Both CAC and LTGP calculated at runtime using cohort data
      // Ensures "apples-to-apples" comparison

      const data = {
        // Marketing
        totalMonthlyMarketingSpend: 100000,

        // Cohort (used by both CAC and LTGP)
        firstTimeCustomers1MonthAgo: 1000,
        returningCustomers1MonthLater: 850, // 15% churn → 6.67 months lifetime

        // Revenue
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,

        // COGS
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,

        // Operational (fallback only)
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7,
        newCustomersPerDay: 50
      };

      const result = calculateAllMetrics(data);

      // Expected:
      // CAC: $100,000 / 1,000 = $100
      // LTGP: $54,000 / 1,000 × 6.67 = $360.18
      // Ratio: $360.18 / $100 = 3.6:1

      expect(result.cac).toBe(100.00);
      expect(result.ltgp).toBeCloseTo(360, 0);
      expect(result.ltgpCacRatio).toBeCloseTo(3.6, 1);
    });

    it('should match pre-calculated and runtime when using same data source', () => {
      // Compare pre-calculated (Priority 0) with runtime (Priority 2)
      // Both should use cohort and produce identical results

      const dataRuntime = {
        // Force runtime calculation (no pre-calculated)
        totalMonthlyMarketingSpend: 100000,
        firstTimeCustomers1MonthAgo: 1000,
        returningCustomers1MonthLater: 850, // 15% churn → 6.67 months lifetime
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7,
        newCustomersPerDay: 50
      };

      const dataPreCalculated = {
        // Pre-calculated values (Priority 0)
        customer_acquisition_cost: 100.00,
        lifetime_gross_profit: 360.00,
        ltgp_cac_ratio: 3.6,

        // Include raw data too (shouldn't be used)
        totalMonthlyMarketingSpend: 100000,
        firstTimeCustomers1MonthAgo: 1000,
        returningCustomers1MonthLater: 850,
        annualRevenue: 900000,
        currentMonthlyRevenue: 75000,
        monthlyDirectLaborCost: 6000,
        monthlyIngredientCost: 3000,
        monthlyMaterialCost: 0,
        monthlyDeliveryCost: 12000,
        totalCustomersPerDay: 50,
        daysOpenPerWeek: 7,
        newCustomersPerDay: 50
      };

      const resultRuntime = calculateAllMetrics(dataRuntime);
      const resultPreCalculated = calculateAllMetrics(dataPreCalculated);

      // Both should match (both use cohort)
      expect(resultRuntime.cac).toBeCloseTo(resultPreCalculated.cac!, 1);
      expect(resultRuntime.ltgp).toBeCloseTo(resultPreCalculated.ltgp!, 0);
      expect(resultRuntime.ltgpCacRatio).toBeCloseTo(resultPreCalculated.ltgpCacRatio!, 1);
    });
  });
});
