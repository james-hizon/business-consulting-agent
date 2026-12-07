/**
 * Business Calculator - Coordinator between metrics calculation and action selection
 * 
 * This file acts as the main interface that combines:
 * - Business metrics calculations (from business-metrics-calculator.ts)
 * - Action selection with DRM (from action-calculator.ts)
 * 
 * Updated for PR #5A2 with DRM (Diminishing Returns Multiplier) system integration
 */

import { 
  BusinessMetrics, 
  BusinessContext, 
  PriorityAction
} from '../types/business-metrics';

// Import metric calculations
import {
  calculateChurnRate,
  calculateGrossProfitMargin,
  calculateLTGP,
  calculateLTGPFromCohort,  // ✅ NEW: Cohort-based LTGP calculation
  calculateLTGPFromRevenue, // ✅ NEW (PR2): Revenue-based LTGP calculation (v4-FINAL formula)
  calculateCAC,
  calculateLTGPtoCACRatio,
  calculateLTV,
  calculateSalesVelocityPerMonth,
  calculateCustomerLifetimeMonths,
  calculateProfitMultiplier,
  calculateHypotheticalMaxRevenue,
  getMonthlyRevenue, // ✅ NEW (PR3): Revenue priority logic helper
  calculateHypotheticalMaxCustomers,
  calculateRetentionRateFromDailyData,
  calculateChurnRateFromRetention,
  calculateCustomerLifetimeFromChurn,
  calculateCustomerMetricsFromOperations,
  calculateAverageOrderValue, // ✅ NEW: Import centralized AOV calculation
  assessGrossProfitMargin, // ✅ NEW: Import centralized GPM assessment
  WEEKS_PER_MONTH
} from './business-metrics-calculator';

// Import action selection functions
import {
  calculateDRM,
  determineUserType,
  getActionUsageCount,
  formatMenuCalculations,
  selectTopPriorityActionWithDRM,
  generateTemplateVariables
} from './action-calculator';

// Re-export business size thresholds for backward compatibility
export const SMALL_BUSINESS_THRESHOLD = 50000; // Revenue under $50K = small
export const MEDIUM_BUSINESS_THRESHOLD = 200000; // Revenue under $200K = medium

// Re-export key functions for backward compatibility
export {
  // From business-metrics-calculator
  calculateChurnRate,
  calculateGrossProfitMargin,
  calculateLTGP,
  calculateLTGPFromCohort,  // ✅ NEW: Cohort-based LTGP calculation
  calculateLTGPFromRevenue, // ✅ NEW (PR2): Revenue-based LTGP calculation (v4-FINAL formula)
  calculateCAC,
  calculateLTV,
  calculateSalesVelocityPerMonth,
  calculateProfitMultiplier,
  calculateAverageOrderValue, // ✅ NEW: Centralized AOV calculation
  assessGrossProfitMargin, // ✅ NEW: Centralized GPM assessment
  WEEKS_PER_MONTH,

  // New customer metrics calculations
  calculateRetentionRateFromDailyData,
  calculateChurnRateFromRetention,
  calculateCustomerLifetimeFromChurn,
  calculateCustomerMetricsFromOperations,

  // From action-calculator
  calculateDRM,
  determineUserType,
  getActionUsageCount,
  formatMenuCalculations,
  selectTopPriorityActionWithDRM,
  generateTemplateVariables
};

// Note: Core DRM and action functions have been moved to separate files:
// - business-metrics-calculator.ts: All metric calculations (churn, GPM, LTGP, etc.)
// - action-calculator.ts: All action selection and DRM logic

/**
 * Validates critical business data required for accurate calculations
 * Returns validation result with missing fields to prevent misleading fallback values
 */
function validateCriticalBusinessData(data: BusinessCalculationData): {
  isValid: boolean;
  missingFields: string[];
  warnings: string[];
} {
  const missing: string[] = [];
  const warnings: string[] = [];
  
  // Critical operational data
  if (!data.ordersPerDay) missing.push('ordersPerDay');
  if (!data.daysOpenPerWeek) missing.push('daysOpenPerWeek');
  if (!data.currentMonthlyRevenue) missing.push('currentMonthlyRevenue');
  
  // Cost structure data (for accurate GPM)
  if (!data.ingredientsCostPerOrder) missing.push('ingredientsCostPerOrder');
  if (!data.otherMaterialsCostPerOrder) missing.push('otherMaterialsCostPerOrder');
  
  // Customer acquisition data (for CAC)
  if (!data.newCustomersPerDay) missing.push('newCustomersPerDay');
  if (data.totalMonthlyMarketingSpend === undefined) missing.push('totalMonthlyMarketingSpend');
  
  // Warnings for optional but important data
  if (!data.directLaborCostPerDay) {
    warnings.push('⚠️ CRITICAL: Direct labor costs missing - GPM will be OVERSTATED. For restaurants, direct labor (cooks, servers) MUST be included in COGS per GAAP.');
  }
  if (!data.deliveryCostPerOrder) {
    warnings.push('Delivery costs missing - may underestimate total cost structure');
  }
  
  return {
    isValid: missing.length === 0,
    missingFields: missing,
    warnings
  };
}

/**
 * Check if action is repeatable (can be used multiple times)
 * This function is still needed here for backward compatibility
 */
export function isRepeatableAction(actionId: string): boolean {
  return actionId === 'increase_menu_pricing' || actionId.startsWith('daily_staff_training_');
}


/**
 * Legacy selectTopPriorityAction function for backward compatibility
 * This maintains the existing API while using the new DRM system
 */
export function selectTopPriorityAction(
  metrics: BusinessMetrics,
  context: BusinessContext
): PriorityAction {
  // Call the DRM-enhanced version without context (acts like free user)
  return selectTopPriorityActionWithDRM(metrics, context);
}

/**
 * Main function to calculate all business metrics at once
 * This wraps the calculateAllMetrics from calculator.ts.backup
 */
export interface BusinessCalculationData extends BusinessContext {
  // Revenue and customer data
  currentMonthlyRevenue: number;
  annualRevenue?: number; // ✅ NEW (PR3): Annual revenue for priority calculation
  revenueGoal?: number;
  ordersPerDay?: number;
  daysOpenPerWeek?: number;

  // Customer retention data
  // ⚠️ SEMANTIC NOTE: Despite variable name, this represents TOTAL customers at start of month
  // (not just first-time customers). Name kept for backward compatibility with database schema.
  firstTimeCustomers1MonthAgo?: number;
  // Number of customers who returned to purchase at least once within 30 days
  returningCustomers1MonthLater?: number;
  ordersPerMonthPerCustomer?: number;
  customersMonthAgo?: number;
  customersToday?: number;

  // Cost data
  directLaborCount?: number;
  directLaborCostPerDay?: number;
  ingredientsCostPerOrder?: number;
  otherMaterialsCostPerOrder?: number;
  deliveryCostPerOrder?: number;
  monthlyOverheadCosts?: number;
  ownerSalary?: number;
  otherFixedCosts?: number;
  grossProfitMargin?: number; // User-provided GPM fallback

  // Monthly cost fields (v1.x - used directly without multiplication)
  monthlyDirectLaborCost?: number;
  monthlyIngredientCost?: number;
  monthlyMaterialCost?: number;
  monthlyDeliveryCost?: number;

  // Marketing data
  totalMonthlyMarketingSpend?: number;
  newCustomersPerDay?: number;
  totalCustomersPerDay?: number;
}

/**
 * Calculate all 7 core business metrics
 * Delegates to individual calculation functions from business-metrics-calculator.ts
 */
export function calculateAllMetrics(data: BusinessCalculationData): BusinessMetrics {
  // ✅ VALIDATION: Check for critical data before calculations
  const dataValidation = validateCriticalBusinessData(data);
  if (!dataValidation.isValid) {
    console.warn('⚠️ Missing critical business data:', dataValidation.missingFields);
  }
  
  // 1. Calculate churn rate
  const churnCalc = calculateChurnRate({
    customersMonthAgo: data.customersMonthAgo,
    customersToday: data.customersToday,
    firstTimeCustomers1MonthAgo: data.firstTimeCustomers1MonthAgo,
    returningCustomers1MonthLater: data.returningCustomers1MonthLater
  });
  const churnRate = churnCalc.result;
  
  // 2. Customer lifetime
  const customerLifetimeMonths = churnRate !== null ? calculateCustomerLifetimeMonths(churnRate) : null;
  
  // 3. Gross profit margin - NO FALLBACKS, use actual data only
  // ✅ PR3: Use revenue priority logic (annualRevenue/12 > currentMonthlyRevenue)
  const monthlyRevenue = getMonthlyRevenue(data.annualRevenue ?? null, data.currentMonthlyRevenue ?? null);

  // ✅ v689 FIX: CALCULATE AOV FROM OPERATIONAL DATA FIRST (calculated > user estimate)
  // Priority 1: Calculate orders from operational data, then derive AOV
  // Priority 2: Use user-provided AOV only if operational data missing
  let ordersPerMonth = null;
  let calculatedAOV = null;

  // PRIORITY 1: Operational data - Orders per day × Schedule (MOST ACCURATE)
  if (data.ordersPerDay && data.daysOpenPerWeek && data.ordersPerDay > 0) {
    ordersPerMonth = data.ordersPerDay * data.daysOpenPerWeek * WEEKS_PER_MONTH;

    // Derive AOV from revenue and calculated orders
    if (monthlyRevenue && monthlyRevenue > 0) {
      calculatedAOV = monthlyRevenue / ordersPerMonth;
      console.log(`🎯 AOV CALCULATED FROM OPERATIONAL DATA: $${monthlyRevenue} ÷ ${ordersPerMonth.toFixed(0)} orders = $${calculatedAOV.toFixed(2)}`);

      // ✅ CONFLICT DETECTION: Warn if user-provided AOV differs significantly
      if (data.avgOrderValue && data.avgOrderValue > 0) {
        const discrepancy = Math.abs(calculatedAOV - data.avgOrderValue) / data.avgOrderValue;
        if (discrepancy > 0.20) { // 20% threshold
          console.warn(`⚠️ AOV CONFLICT DETECTED:`);
          console.warn(`   User provided: $${data.avgOrderValue.toFixed(2)}`);
          console.warn(`   Calculated: $${calculatedAOV.toFixed(2)}`);
          console.warn(`   Discrepancy: ${(discrepancy * 100).toFixed(0)}%`);
          console.warn(`   Resolution: Using calculated (more accurate)`);
        }
      }
    }

    console.log(`📊 ORDERS (Operational): ${data.ordersPerDay} × ${data.daysOpenPerWeek} × ${WEEKS_PER_MONTH} = ${ordersPerMonth.toFixed(2)} orders/month`);
  }
  // PRIORITY 2: Fallback - Use user-provided AOV only if operational data unavailable
  else if (monthlyRevenue && data.avgOrderValue && data.avgOrderValue > 0) {
    ordersPerMonth = monthlyRevenue / data.avgOrderValue;
    calculatedAOV = data.avgOrderValue;
    console.log(`📊 ORDERS (Fallback from user AOV): $${monthlyRevenue} ÷ $${data.avgOrderValue} = ${ordersPerMonth.toFixed(2)} orders/month`);
    console.warn(`⚠️ Using user-provided AOV as fallback (operational data unavailable)`);
  }
    
  // Monthly cost fields (v1.x - legacy fallback removed)
  // BREAKING CHANGE: Only monthly fields supported - no per-order/daily fallbacks
  const directLaborCost = data.monthlyDirectLaborCost ?? null;
  const ingredientsCost = data.monthlyIngredientCost ?? null;
  const packagingCost = data.monthlyMaterialCost ?? null;
  const deliveryCost = data.monthlyDeliveryCost ?? null;

  // ✅ v711 PRECEDENCE: Pre-calculated > Calculated from costs > User-provided
  // Priority 1: Pre-calculated at form submission (most efficient & consistent)
  // Priority 2: Calculate from actual costs (most accurate)
  // Priority 3: Use user-provided value if can't calculate
  let grossProfitMargin = null;

  // ✅ v711 PRIORITY 1: Check for pre-calculated GPM from form submission
  const preCalculatedGPM = (data as any).gross_profit_margin_calculated;
  if (preCalculatedGPM !== null && preCalculatedGPM !== undefined) {
    grossProfitMargin = preCalculatedGPM;
    console.log(`🎯 v711: GROSS PROFIT MARGIN (PRE-CALCULATED at submission): ${grossProfitMargin}%`);
    console.log(`   Calculated at: ${(data as any).gpm_calculated_at || 'unknown'}`);
  } else if (monthlyRevenue && ingredientsCost !== null && packagingCost !== null) {
    // PRIORITY 2: Calculate from costs (most accurate)
    // ⚠️ CRITICAL VALIDATION: Warn if GPM calculated without labor costs
    if (!directLaborCost || directLaborCost === 0) {
      console.error('🚨 CALCULATION ERROR: GPM calculated WITHOUT direct labor costs!');
      console.error('   This will cause MAJOR underestimation of costs for restaurants.');
      console.error('   User data:', {
        directLaborCostPerDay: data.directLaborCostPerDay,
        daysOpenPerWeek: data.daysOpenPerWeek,
        calculatedDirectLaborCost: directLaborCost
      });
    }

    const gpmCalc = calculateGrossProfitMargin(
      monthlyRevenue,
      directLaborCost || 0, // ✅ Direct labor INCLUDED in COGS (required for restaurant GAAP)
      ingredientsCost,
      packagingCost,
      deliveryCost || 0
    );
    grossProfitMargin = gpmCalc.result;
    console.log(`🎯 GROSS PROFIT MARGIN (RUNTIME calculated from costs): ${grossProfitMargin}%`);
    console.log(`   COGS Breakdown: Labor=$${directLaborCost || 0}, Ingredients=$${ingredientsCost}, Packaging=$${packagingCost}, Delivery=$${deliveryCost || 0}`);
  } else if (data.grossProfitMargin !== undefined && data.grossProfitMargin !== null) {
    // PRIORITY 3: User-provided GPM (fallback when costs unavailable)
    grossProfitMargin = data.grossProfitMargin;
    console.log(`📊 GROSS PROFIT MARGIN (User-provided fallback): ${grossProfitMargin}%`);
  } else {
    console.log(`⚠️ GROSS PROFIT MARGIN: N/A (no pre-calculated, calculated, or user-provided data)`);
  }
  
  // 4. Orders per customer - PRIORITY: Use user data, don't recalculate!
  // ✅ CRITICAL FIX: User-provided ordersPerMonthPerCustomer takes priority
  // If user provided this data in Stage 6 forms, use it. DON'T recalculate!
  const ordersPerMonthPerCustomer = data.ordersPerMonthPerCustomer || null;

  // 5. LTGP - ✅ v711 PRECEDENCE: Pre-calculated > Runtime calculation
  let ltgp = null;

  // ✅ v711 PRIORITY 1: Check for pre-calculated LTGP from form submission
  const preCalculatedLTGP = (data as any).lifetime_gross_profit;
  if (preCalculatedLTGP !== null && preCalculatedLTGP !== undefined) {
    ltgp = preCalculatedLTGP;
    console.log(`🎯 v711: LTGP (PRE-CALCULATED at submission): $${ltgp.toFixed(2)}`);
    console.log(`   Calculated at: ${(data as any).ltgp_calculated_at || 'unknown'}`);
  } else if (monthlyRevenue && customerLifetimeMonths !== null) {
    // PRIORITY 2: Calculate using revenue-based formula (matches pre-calculated logic)
    // This formula supports cohort priority for customer count
    const ltgpCalc = calculateLTGPFromRevenue({
      annualRevenue: data.annualRevenue ?? null,
      currentMonthlyRevenue: data.currentMonthlyRevenue ?? null,
      monthlyDirectLaborCost: data.monthlyDirectLaborCost ?? 0,
      monthlyIngredientCost: data.monthlyIngredientCost ?? 0,
      monthlyMaterialCost: data.monthlyMaterialCost ?? 0,
      monthlyDeliveryCost: data.monthlyDeliveryCost ?? 0,
      totalCustomersPerDay: data.totalCustomersPerDay ?? 0,
      daysOpenPerWeek: data.daysOpenPerWeek ?? 0,
      customerLifetimeMonths: customerLifetimeMonths,
      firstTimeCustomersLastMonth: data.firstTimeCustomers1MonthAgo // NEW: Pass cohort data
    });
    ltgp = ltgpCalc.result;
    console.log(`🎯 LTGP (RUNTIME calculated via revenue-based formula): $${ltgp !== null ? ltgp.toFixed(2) : 'N/A'}`);
  } else {
    console.log(`⚠️ LTGP: N/A - insufficient data for calculation`);
  }
  
  // 6. CAC - ✅ v711 PRECEDENCE: Pre-calculated > Runtime calculation
  let cac = null;

  // ✅ v711 PRIORITY 1: Check for pre-calculated CAC from form submission
  const preCalculatedCAC = (data as any).customer_acquisition_cost;
  if (preCalculatedCAC !== null && preCalculatedCAC !== undefined && preCalculatedCAC > 0) {
    cac = preCalculatedCAC;
    console.log(`🎯 v711: CAC (PRE-CALCULATED at submission): $${cac.toFixed(2)}`);
    console.log(`   Calculated at: ${(data as any).cac_calculated_at || 'unknown'}`);
  } else {
    // PRIORITY 2: Calculate from raw data if pre-calculated not available
    // Priority 2A: Use cohort data (firstTimeCustomers1MonthAgo) if available
    // Priority 2B: Fall back to operational data if cohort missing
    let newCustomersPerMonth = null;
    let cacDataSource = '';

    if (data.firstTimeCustomers1MonthAgo !== null &&
        data.firstTimeCustomers1MonthAgo !== undefined &&
        data.firstTimeCustomers1MonthAgo > 0) {
      // Priority 2A: Cohort data (actual historical - matches pre-calculated logic)
      newCustomersPerMonth = data.firstTimeCustomers1MonthAgo;
      cacDataSource = 'cohort (Priority 2A - actual historical)';
      console.log(`📊 CAC (RUNTIME): Using cohort data - ${data.firstTimeCustomers1MonthAgo} customers`);
    } else if (data.newCustomersPerDay && data.daysOpenPerWeek) {
      // Priority 2B: Operational data (fallback)
      newCustomersPerMonth = data.newCustomersPerDay * data.daysOpenPerWeek * WEEKS_PER_MONTH;
      cacDataSource = 'operational (Priority 2B - fallback)';
      console.log(`📊 CAC (RUNTIME): Using operational data - ${newCustomersPerMonth.toFixed(0)} customers (${data.newCustomersPerDay}/day × ${data.daysOpenPerWeek} days × 4.33)`);
    }

    if (data.totalMonthlyMarketingSpend !== undefined && newCustomersPerMonth) {
      const cacCalc = calculateCAC(data.totalMonthlyMarketingSpend, newCustomersPerMonth);
      cac = cacCalc.result;
      console.log(`🎯 CAC (RUNTIME calculated): $${cac !== null ? cac.toFixed(2) : 'N/A'} - Source: ${cacDataSource}`);
    } else {
      console.log(`⚠️ CAC: N/A - missing marketing spend or customer acquisition data`);
    }
  }

  // 7. LTGP:CAC ratio - ✅ v711: Use pre-calculated if available
  let ltgpCacRatio = null;
  const preCalculatedRatio = (data as any).ltgp_cac_ratio;
  if (preCalculatedRatio !== null && preCalculatedRatio !== undefined) {
    ltgpCacRatio = preCalculatedRatio;
    console.log(`🎯 v711: LTGP:CAC Ratio (PRE-CALCULATED): ${ltgpCacRatio.toFixed(1)}:1`);
  } else if (ltgp !== null && cac !== null) {
    ltgpCacRatio = calculateLTGPtoCACRatio(ltgp, cac);
    console.log(`🎯 LTGP:CAC Ratio (RUNTIME calculated): ${ltgpCacRatio.toFixed(1)}:1`);
  }
  
  // 8. Sales velocity - NO FALLBACKS
  const salesVelocityCalc = (data.newCustomersPerDay && data.daysOpenPerWeek)
    ? calculateSalesVelocityPerMonth(data.newCustomersPerDay, data.daysOpenPerWeek)
    : { result: null, calculation: 'N/A - missing customer acquisition data', formulaUsed: 'Sales Velocity = New Customers/Day × Days/Week × Weeks/Month' };
  const salesVelocity = salesVelocityCalc.result;
  
  // 9. LTV - Only calculate with complete data
  // ✅ v689 FIX: Use calculated AOV, fallback to user-provided
  const finalAOV = calculatedAOV || data.avgOrderValue;
  const ltvCalc = (finalAOV && ordersPerMonthPerCustomer && customerLifetimeMonths !== null) ? calculateLTV(
    finalAOV,
    ordersPerMonthPerCustomer,
    customerLifetimeMonths
  ) : { result: null, calculation: 'N/A - insufficient data', formulaUsed: 'LTV requires AOV and orders per customer data' };
  const lifetimeValue = ltvCalc.result;

  // 10. Hypothetical maximums - Only with valid data
  const hypotheticalMaxRevenue = (salesVelocity && lifetimeValue) ? calculateHypotheticalMaxRevenue(salesVelocity, lifetimeValue) : null;
  const hypotheticalMaxCustomers = (salesVelocity && churnRate !== null && churnRate > 0) ? calculateHypotheticalMaxCustomers(salesVelocity, churnRate) : null;

  // 11. Additional template-required calculations - NO FALLBACKS
  const retentionRate = churnRate !== null ? 100 - churnRate : null;
  const monthlyOrders = ordersPerMonth; // ✅ FIXED: Use calculated value, no fallbacks

  // ✅ v689 FIX: Use calculated AOV (calculated > user estimate)
  const averageOrderValue = calculatedAOV || data.avgOrderValue || null;
  const revenueGap = (data.revenueGoal || 0) - (monthlyRevenue ?? 0);
  const percentageIncrease = monthlyRevenue && monthlyRevenue > 0 ? (revenueGap / monthlyRevenue) * 100 : 0;
  const monthlyGrossProfit = monthlyRevenue && grossProfitMargin !== null ? monthlyRevenue * (grossProfitMargin / 100) : null;
  
  return {
    churnRate,
    grossProfitMargin,
    ltgp,
    cac,
    ltgpCacRatio,
    salesVelocity,
    lifetimeValue,
    customerLifetimeMonths,
    hypotheticalMaxRevenue,
    hypotheticalMaxCustomers,
    // Additional template-required fields
    retentionRate,
    monthlyOrders,
    averageOrderValue,
    revenueGap,
    percentageIncrease,
    monthlyGrossProfit,
    // ✅ FIX: Add missing fields that generateTemplateVariables expects
    currentMonthlyRevenue: monthlyRevenue,
    netProfitMargin: (data as any).netProfitMargin || (data as any).profitMargin || undefined
  };
}