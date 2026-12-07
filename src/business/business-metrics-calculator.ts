/**
 * Business Metrics Calculator - Pure mathematical calculations for business metrics
 * 
 * This file contains ONLY pure calculation functions - no action selection, no DRM logic.
 * Just math functions that calculate business metrics from input data.
 * 
 * All functions are pure: same inputs always produce same outputs.
 */

import { createCalculationStep, roundCustomerCount } from './calculation-utils';
import { MetricCalculation } from '../types/business-metrics';

// Business calculation constants
export const WEEKS_PER_MONTH = 4.33; // Standard business calculation
export const MAX_REVENUE_BILLION = 1000000000; // Maximum reasonable revenue
export const MIN_CHURN_RATE = 0; // Minimum churn rate percentage
export const MAX_CHURN_RATE = 100; // Maximum churn rate percentage
export const MIN_MARGIN_PERCENTAGE = 0; // Minimum margin percentage
export const MAX_MARGIN_PERCENTAGE = 100; // Maximum margin percentage
export const VALIDATION_TOLERANCE = 0.1; // 10% tolerance for data validation

/**
 * Calculates Average Order Value (AOV) - the mathematical average revenue per order.
 * Formula: AOV = Monthly Revenue ÷ Total Monthly Orders
 * This is the definitive calculation that should be used throughout the application.
 * 
 * @param monthlyRevenue - Total monthly revenue
 * @param ordersPerDay - Average orders per day
 * @param daysOpenPerWeek - Number of days open per week
 * @param weeksPerMonth - Weeks per month (defaults to 4.33)
 * @returns MetricCalculation object with AOV value and calculation details
 * 
 * @example
 * calculateAverageOrderValue(45000, 35, 6, 4.33); // Returns $49.45 AOV
 */
export function calculateAverageOrderValue(
  monthlyRevenue: number,
  ordersPerDay: number,
  daysOpenPerWeek: number,
  weeksPerMonth: number = WEEKS_PER_MONTH
): MetricCalculation {
  if (monthlyRevenue <= 0 || ordersPerDay <= 0 || daysOpenPerWeek <= 0) {
    return {
      metric: 'averageOrderValue',
      formula: 'Cannot calculate - invalid input data',
      inputs: { monthlyRevenue, ordersPerDay, daysOpenPerWeek, weeksPerMonth },
      steps: [createCalculationStep(
        'Invalid data provided',
        'AOV requires positive revenue, orders per day, and days open',
        { monthlyRevenue, ordersPerDay, daysOpenPerWeek },
        0,
        'Cannot calculate AOV with zero or negative values'
      )],
      result: 0,
      unit: 'currency',
      confidence: 0,
      timestamp: Date.now()
    };
  }

  const totalMonthlyOrders = ordersPerDay * daysOpenPerWeek * weeksPerMonth;
  const aov = monthlyRevenue / totalMonthlyOrders;

  return {
    metric: 'averageOrderValue',
    formula: 'AOV = Monthly Revenue ÷ Total Monthly Orders',
    inputs: { monthlyRevenue, ordersPerDay, daysOpenPerWeek, weeksPerMonth },
    steps: [
      createCalculationStep(
        'Calculate total monthly orders',
        'Orders per Day × Days per Week × Weeks per Month',
        { ordersPerDay, daysOpenPerWeek, weeksPerMonth },
        totalMonthlyOrders,
        `${ordersPerDay} × ${daysOpenPerWeek} × ${weeksPerMonth} = ${totalMonthlyOrders.toFixed(1)} orders/month`
      ),
      createCalculationStep(
        'Calculate average order value',
        'Monthly Revenue ÷ Total Monthly Orders',
        { monthlyRevenue, totalMonthlyOrders },
        aov,
        `$${monthlyRevenue.toLocaleString()} ÷ ${totalMonthlyOrders.toFixed(1)} = $${aov.toFixed(2)}`
      )
    ],
    result: aov,
    unit: 'currency',
    confidence: 1.0,
    timestamp: Date.now()
  };
}

/**
 * Calculates monthly churn rate - what percentage of customers stop coming back each month.
 * Can use either 1-month cohort data or direct monthly comparison.
 * Lower is better - we want customers to keep coming back!
 *
 * @param data - Customer retention data, either:
 *   - 1-month cohort: Total customers at start + customers who returned 30 days later
 *   - Monthly comparison: customersMonthAgo + customersToday
 * @returns MetricCalculation object with churn rate percentage and calculation details
 *
 * @example
 * // Using 1-month cohort data
 * calculateChurnRate({
 *   firstTimeCustomers1MonthAgo: 100,  // Total customers at beginning of month
 *   returningCustomers1MonthLater: 85  // Customers who returned 30 days later
 * }); // Returns 15% monthly churn (100 - 85 = 15% didn't return)
 *
 * @example
 * // Using direct monthly data
 * calculateChurnRate({
 *   customersMonthAgo: 500,
 *   customersToday: 450
 * }); // Returns 10% monthly churn
 */
export function calculateChurnRate(data: {
  // Option 1: 1-month cohort data (total customers at start + who returned 30 days later)
  firstTimeCustomers1MonthAgo?: number;
  returningCustomers1MonthLater?: number;
  // Option 2: Direct monthly data
  customersMonthAgo?: number;
  customersToday?: number;
}): MetricCalculation {
  // 🔍 CRITICAL DEBUG: Log which calculation path will be taken
  console.log('🧮 CHURN CALCULATION DEBUG:', {
    hasDirectMonthly: !!(data.customersMonthAgo != null && data.customersToday != null),
    has1MonthCohortData: !!(data.firstTimeCustomers1MonthAgo != null && data.returningCustomers1MonthLater != null),
    totalCustomersAtStart: data.firstTimeCustomers1MonthAgo,
    returningCustomers30DaysLater: data.returningCustomers1MonthLater,
    customersMonthAgo: data.customersMonthAgo,
    customersToday: data.customersToday
  });
  
  // Check which data is available and use the appropriate calculation
  if (data.customersMonthAgo != null && data.customersToday != null) {
    console.log('📊 TAKING DIRECT MONTHLY PATH');
    
    // Direct monthly churn calculation
    const monthlyChurnRate = ((data.customersMonthAgo - data.customersToday) / data.customersMonthAgo) * 100;
    
    return {
      metric: 'churnRate',
      formula: 'Monthly Churn = (customersMonthAgo - customersToday) / customersMonthAgo × 100',
      inputs: {
        customersMonthAgo: data.customersMonthAgo,
        customersToday: data.customersToday
      },
      steps: [
        createCalculationStep(
          'Calculate monthly churn rate',
          '(start - end) ÷ start × 100',
          { 
            start: data.customersMonthAgo, 
            end: data.customersToday
          },
          monthlyChurnRate,
          `(${data.customersMonthAgo} - ${data.customersToday}) ÷ ${data.customersMonthAgo} × 100 = ${monthlyChurnRate.toFixed(2)}%`
        )
      ],
      result: monthlyChurnRate,
      unit: 'percentage',
      confidence: 1.0, // Direct measurement is most accurate
      timestamp: Date.now()
    };
  } else if (data.firstTimeCustomers1MonthAgo != null &&
             data.returningCustomers1MonthLater != null) {
    console.log('📊 TAKING 1-MONTH COHORT CALCULATION PATH (DIRECT, NO CONVERSION NEEDED!)');

    // 1-month cohort analysis - MUCH SIMPLER!
    const oneMonthRetentionRate = (data.returningCustomers1MonthLater / data.firstTimeCustomers1MonthAgo) * 100;
    const monthlyChurnRate = 100 - oneMonthRetentionRate;

    console.log('🧮 1-MONTH COHORT CALCULATION RESULTS:', {
      firstTimeCustomers1MonthAgo: data.firstTimeCustomers1MonthAgo,
      returningCustomers1MonthLater: data.returningCustomers1MonthLater,
      monthlyRetention: oneMonthRetentionRate.toFixed(2) + '%',
      monthlyChurn: monthlyChurnRate.toFixed(2) + '%'
    });

    return {
      metric: 'churnRate',
      formula: 'Monthly Churn = 100 - (Returning Customers ÷ Total Customers at Start × 100)',
      inputs: {
        totalCustomersAtStart: data.firstTimeCustomers1MonthAgo,
        returningCustomers30DaysLater: data.returningCustomers1MonthLater
      },
      steps: [
        createCalculationStep(
          '1-month retention calculation',
          'returningCustomers ÷ totalCustomersAtStart × 100',
          {
            returningCustomers: data.returningCustomers1MonthLater,
            totalCustomersAtStart: data.firstTimeCustomers1MonthAgo
          },
          oneMonthRetentionRate,
          `${data.returningCustomers1MonthLater} returning ÷ ${data.firstTimeCustomers1MonthAgo} total customers at start = ${oneMonthRetentionRate.toFixed(2)}%`
        ),
        createCalculationStep(
          'Calculate monthly churn',
          '100 - monthly retention',
          { monthlyRetention: oneMonthRetentionRate },
          monthlyChurnRate,
          `100% - ${oneMonthRetentionRate.toFixed(2)}% = ${monthlyChurnRate.toFixed(2)}%`
        )
      ],
      result: monthlyChurnRate,
      unit: 'percentage',
      confidence: 1.0, // Direct 1-month measurement is very accurate
      timestamp: Date.now()
    };
  }
  
  // No valid data provided
  console.log('📊 TAKING FALLBACK PATH (NO VALID DATA)');
  console.log('❌ NO COHORT DATA OR MONTHLY DATA AVAILABLE - RETURNING NULL (NOT FAKE 0%)');

  return {
    metric: 'churnRate',
    formula: 'Cannot calculate - missing required input data',
    inputs: {},
    steps: [createCalculationStep(
      'No data provided',
      'Churn rate = null (no customer data entered)',
      {},
      0,
      'Result is null because no customer retention data was provided. Please provide either: (1) customers last month + customers today, OR (2) first-time customers 12 months ago + returning customers from that group.'
    )],
    result: null,  // ✅ FIXED: null instead of 0 (don't create fake data!)
    unit: 'percentage',
    confidence: 0,
    timestamp: Date.now()
  };
}

/**
 * Calculates monthly churn rate from retention data - simpler interface for test scenarios.
 * This is a convenience function that wraps calculateChurnRate with clearer parameter names.
 * Formula: Monthly Churn = 100 - (Returning Customers ÷ Starting Customers × 100)
 *
 * @param startingCustomers - Total customers at beginning of the month
 * @param returningCustomers - Customers who returned 30 days later
 * @returns MetricCalculation object with churn rate percentage
 *
 * @example
 * calculateMonthlyChurn(850, 663); // Returns 22.0% monthly churn
 * // 663 returned out of 850 = 78% retention, 22% churn
 */
export function calculateMonthlyChurn(
  startingCustomers: number,
  returningCustomers: number
): MetricCalculation {
  return calculateChurnRate({
    firstTimeCustomers1MonthAgo: startingCustomers,
    returningCustomers1MonthLater: returningCustomers
  });
}

/**
 * Calculates gross profit margin - how much profit is left after paying for ingredients and labor.
 * Formula: GPM = (Revenue - COGS) ÷ Revenue × 100
 * Higher is better - more money to keep!
 *
 * @param totalRevenue - Total monthly revenue from all sales
 * @param directLaborCost - Cost of labor directly making/serving food
 * @param ingredientsCost - Cost of raw ingredients
 * @param packagingCost - Cost of packaging materials
 * @param deliveryCost - Cost of delivery (optional, defaults to 0)
 * @param otherCosts - Other direct costs like utilities, cleaning, supplies (optional, defaults to 0)
 * @returns MetricCalculation object with GPM percentage and calculation details
 *
 * @example
 * calculateGrossProfitMargin(
 *   45000, // $45k revenue
 *   13500, // $13.5k direct labor (included in COGS)
 *   9000,  // $9k ingredients
 *   2250,  // $2.25k packaging
 *   0,     // No delivery costs
 *   0      // No other costs
 * ); // Returns GPM = (45000 - 24750) / 45000 * 100 = 45% GPM
 */
export function calculateGrossProfitMargin(
  totalRevenue: number,
  directLaborCost: number,
  ingredientsCost: number,
  packagingCost: number,
  deliveryCost: number = 0,
  otherCosts: number = 0
): MetricCalculation {
  // ✅ CORRECT GPM METHODOLOGY: COGS includes direct labor
  // COGS = Direct Materials + Direct Labor + Other Direct Costs
  const totalCOGS = directLaborCost + ingredientsCost + packagingCost + deliveryCost + otherCosts;
  const grossProfitMargin = ((totalRevenue - totalCOGS) / totalRevenue) * 100;
  const grossProfit = totalRevenue - totalCOGS;

  return {
    metric: 'grossProfitMargin',
    formula: 'GPM = (Revenue - COGS) ÷ Revenue × 100 where COGS includes direct labor',
    inputs: {
      totalRevenue,
      directLaborCost,
      ingredientsCost,
      packagingCost,
      deliveryCost,
      otherCosts
    },
    steps: [
      createCalculationStep(
        'Calculate total COGS',
        'Direct Labor + Ingredients + Packaging + Delivery + Other',
        { directLaborCost, ingredientsCost, packagingCost, deliveryCost, otherCosts },
        totalCOGS,
        `$${directLaborCost} + $${ingredientsCost} + $${packagingCost} + $${deliveryCost} + $${otherCosts} = $${totalCOGS}`
      ),
      createCalculationStep(
        'Calculate gross profit',
        'Revenue - COGS (including direct labor)',
        { revenue: totalRevenue, cogs: totalCOGS },
        grossProfit,
        `$${totalRevenue} - $${totalCOGS} = $${grossProfit}`
      ),
      createCalculationStep(
        'Calculate gross profit margin',
        '(Revenue - COGS) ÷ Revenue × 100',
        { grossProfit, revenue: totalRevenue },
        grossProfitMargin,
        `$${grossProfit} ÷ $${totalRevenue} × 100 = ${grossProfitMargin.toFixed(2)}%`
      )
    ],
    result: grossProfitMargin,
    unit: 'percentage',
    confidence: 1.0,
    timestamp: Date.now()
  };
}

/**
 * Calculates Lifetime Gross Profit (LTGP) - total profit from one customer over their lifetime.
 * Formula: LTGP = Gross Profit per Month × Customer Lifetime (months)
 * This helps us know how valuable each customer is.
 *
 * @param avgOrderValue - Average amount spent per order
 * @param ordersPerMonthPerCustomer - How many times a customer orders per month
 * @param grossProfitMarginPercent - Gross profit margin as a percentage
 * @param customerLifetimeMonths - How long customers stay active (in months)
 * @returns MetricCalculation object with LTGP value and calculation details
 *
 * @example
 * calculateLTGP(
 *   28,    // $28 average order
 *   2.3,   // 2.3 orders per month
 *   45,    // 45% gross profit margin
 *   15     // 15 month lifetime
 * ); // Returns $434.70 LTGP
 */
export function calculateLTGP(
  avgOrderValue: number,
  ordersPerMonthPerCustomer: number,
  grossProfitMarginPercent: number,
  customerLifetimeMonths: number
): MetricCalculation {
  const monthlyRevenuePerCustomer = avgOrderValue * ordersPerMonthPerCustomer;
  const grossProfitPerMonth = monthlyRevenuePerCustomer * (grossProfitMarginPercent / 100);
  const ltgp = grossProfitPerMonth * customerLifetimeMonths;

  return {
    metric: 'ltgp',
    formula: 'LTGP = Gross Profit per Month × Customer Lifetime (months)',
    inputs: {
      avgOrderValue,
      ordersPerMonthPerCustomer,
      grossProfitMarginPercent,
      customerLifetimeMonths
    },
    steps: [
      createCalculationStep(
        'Calculate monthly revenue per customer',
        'Average Order Value × Orders per Month',
        { AOV: avgOrderValue, ordersPerMonth: ordersPerMonthPerCustomer },
        monthlyRevenuePerCustomer,
        `$${avgOrderValue} × ${ordersPerMonthPerCustomer} = $${monthlyRevenuePerCustomer}`
      ),
      createCalculationStep(
        'Calculate gross profit per customer per month',
        'Monthly Revenue per Customer × Gross Profit Margin',
        { monthlyRevenue: monthlyRevenuePerCustomer, margin: grossProfitMarginPercent },
        grossProfitPerMonth,
        `$${monthlyRevenuePerCustomer} × ${grossProfitMarginPercent}% = $${grossProfitPerMonth.toFixed(2)}`
      ),
      createCalculationStep(
        'Calculate lifetime gross profit',
        'Gross Profit per Month × Customer Lifetime',
        { monthlyGrossProfit: grossProfitPerMonth, lifetimeMonths: customerLifetimeMonths },
        ltgp,
        `$${grossProfitPerMonth.toFixed(2)} × ${customerLifetimeMonths} months = $${ltgp.toFixed(2)}`
      )
    ],
    result: ltgp,
    unit: 'currency',
    confidence: 0.9,
    timestamp: Date.now()
  };
}

/**
 * ✅ NEW: Calculates LTGP using cohort-based weighted average approach.
 * This is MORE ACCURATE than the continuous frequency model when you have cohort data.
 *
 * Uses actual retention data to calculate weighted average orders per customer:
 * - Non-returning customers (1 - retention_rate) make 1 order
 * - Returning customers (retention_rate) make avgOrdersPerReturningCustomer orders
 *
 * Formula: LTGP = GP per Order × Weighted Average Total Orders
 * Where: Weighted Avg Orders = (1 - retention) × 1 + retention × orders_per_returning_customer
 *
 * @param grossProfitPerOrder - Gross profit earned per order (AOV × GPM%)
 * @param retentionRate - Percentage of customers who return (0-100)
 * @param avgOrdersPerReturningCustomer - Average total orders made by returning customers
 * @returns MetricCalculation object with LTGP value and calculation details
 *
 * @example
 * // Benny's Burritos scenario:
 * // - 15% retention, 85% churn
 * // - Returning customers make 4 orders on average
 * // - GP per order = $15.51
 * calculateLTGPFromCohort(15.51, 15, 4);
 * // Weighted avg = 0.85 × 1 + 0.15 × 4 = 1.45 orders
 * // LTGP = $15.51 × 1.45 = $22.49 ✅
 */
export function calculateLTGPFromCohort(
  grossProfitPerOrder: number,
  retentionRate: number,
  avgOrdersPerReturningCustomer: number
): MetricCalculation {
  // Convert retention rate from percentage to decimal
  const retentionDecimal = retentionRate / 100;
  const churnDecimal = 1 - retentionDecimal;

  // Calculate weighted average: non-returners make 1 order, returners make avgOrdersPerReturningCustomer
  const weightedAverageOrders = (churnDecimal * 1) + (retentionDecimal * avgOrdersPerReturningCustomer);

  // Calculate LTGP
  const ltgp = grossProfitPerOrder * weightedAverageOrders;

  return {
    metric: 'ltgpFromCohort',
    formula: 'LTGP = GP per Order × [(1 - Retention) × 1 + Retention × Avg Orders per Returner]',
    inputs: {
      grossProfitPerOrder,
      retentionRate,
      avgOrdersPerReturningCustomer
    },
    steps: [
      createCalculationStep(
        'Calculate churn rate',
        '100% - Retention Rate',
        { retentionRate },
        churnDecimal * 100,
        `100% - ${retentionRate.toFixed(1)}% = ${(churnDecimal * 100).toFixed(1)}% churn`
      ),
      createCalculationStep(
        'Calculate weighted average orders per customer',
        '(Churn% × 1 order) + (Retention% × Orders per Returner)',
        {
          churnRate: churnDecimal * 100,
          retentionRate,
          ordersPerReturner: avgOrdersPerReturningCustomer
        },
        weightedAverageOrders,
        `(${(churnDecimal * 100).toFixed(1)}% × 1) + (${retentionRate.toFixed(1)}% × ${avgOrdersPerReturningCustomer}) = ${weightedAverageOrders.toFixed(2)} orders per customer`
      ),
      createCalculationStep(
        'Calculate lifetime gross profit',
        'GP per Order × Weighted Avg Orders',
        {
          grossProfitPerOrder,
          weightedAverageOrders
        },
        ltgp,
        `$${grossProfitPerOrder.toFixed(2)} × ${weightedAverageOrders.toFixed(2)} = $${ltgp.toFixed(2)}`
      )
    ],
    result: ltgp,
    unit: 'currency',
    confidence: 1.0, // High confidence - based on actual cohort data
    timestamp: Date.now()
  };
}

/**
 * ✅ NEW (PR2): Calculates LTGP directly from revenue and COGS data (v4-FINAL formula).
 * This is MORE ACCURATE than the derived AOV/GPM% approach when you have direct revenue/cost data.
 *
 * Uses actual collected data instead of derived values:
 * - Direct monthly revenue (from annualRevenue or currentMonthlyRevenue)
 * - Direct COGS components (labor, ingredients, materials, delivery)
 * - Direct customer volume (totalCustomersPerDay × daysOpenPerWeek × 4.33)
 *
 * Formula: LTGP = ((monthlyRevenue - COGS) / monthlyCustomers) × customerLifetimeMonths
 * Where:
 *   monthlyRevenue = getMonthlyRevenue(annualRevenue, currentMonthlyRevenue)
 *   COGS = monthlyDirectLaborCost + monthlyIngredientCost + monthlyMaterialCost + monthlyDeliveryCost
 *   monthlyCustomers = totalCustomersPerDay × daysOpenPerWeek × 4.33
 *
 * @param data - Object containing revenue, COGS components, customer volume, and lifetime data
 * @returns MetricCalculation object with LTGP value and calculation details
 *
 * @example
 * // Mario's Pizza scenario:
 * calculateLTGPFromRevenue({
 *   annualRevenue: 120000,
 *   currentMonthlyRevenue: null,
 *   monthlyDirectLaborCost: 2000,
 *   monthlyIngredientCost: 3000,
 *   monthlyMaterialCost: 500,
 *   monthlyDeliveryCost: 0,
 *   totalCustomersPerDay: 50,
 *   daysOpenPerWeek: 6,
 *   customerLifetimeMonths: 10
 * });
 * // monthlyRevenue = 120000/12 = 10000
 * // COGS = 2000 + 3000 + 500 + 0 = 5500
 * // Gross Profit = 10000 - 5500 = 4500
 * // monthlyCustomers = 50 × 6 × 4.33 = 1299
 * // GP per customer = 4500 / 1299 = 3.46
 * // LTGP = 3.46 × 10 = 34.64
 */
export function calculateLTGPFromRevenue(data: {
  annualRevenue: number | null | undefined;
  currentMonthlyRevenue: number | null;
  monthlyDirectLaborCost: number;
  monthlyIngredientCost: number;
  monthlyMaterialCost: number;
  monthlyDeliveryCost: number;
  totalCustomersPerDay: number;
  daysOpenPerWeek: number;
  customerLifetimeMonths: number;
  firstTimeCustomersLastMonth?: number | null | undefined;
}): MetricCalculation {
  // Step 1: Get monthly revenue using priority helper
  const monthlyRevenue = getMonthlyRevenue(data.annualRevenue, data.currentMonthlyRevenue);

  // Step 2: Validate required inputs
  if (
    monthlyRevenue === null ||
    data.totalCustomersPerDay <= 0 ||
    data.daysOpenPerWeek <= 0 ||
    data.customerLifetimeMonths <= 0
  ) {
    return {
      metric: 'ltgpFromRevenue',
      formula: 'LTGP = ((Revenue - COGS) / Customers) × Lifetime',
      inputs: data,
      steps: [
        createCalculationStep(
          'Missing required data',
          'Cannot calculate LTGP without revenue, customer volume, and lifetime data',
          {
            monthlyRevenue: monthlyRevenue ?? 0,
            totalCustomersPerDay: data.totalCustomersPerDay,
            daysOpenPerWeek: data.daysOpenPerWeek,
            customerLifetimeMonths: data.customerLifetimeMonths
          },
          0,
          'Please provide all required inputs: revenue, customer volume (totalCustomersPerDay, daysOpenPerWeek), and customerLifetimeMonths'
        )
      ],
      result: null,
      unit: 'currency',
      confidence: 0,
      timestamp: Date.now()
    };
  }

  // Step 3: Calculate total COGS
  const totalCOGS =
    data.monthlyDirectLaborCost +
    data.monthlyIngredientCost +
    data.monthlyMaterialCost +
    data.monthlyDeliveryCost;

  // Step 4: Calculate gross profit
  const grossProfit = monthlyRevenue - totalCOGS;

  // Step 5: Calculate monthly customers with priority logic
  // Priority 1: Use cohort data (firstTimeCustomersLastMonth) if available and > 0
  // Priority 2: Fall back to operational data (totalCustomersPerDay × daysOpenPerWeek × 4.33)
  // Rationale: For accurate LTGP:CAC ratio, both metrics should use the SAME cohort
  let monthlyCustomers: number;
  let customerDataSource: string;

  if (
    data.firstTimeCustomersLastMonth !== null &&
    data.firstTimeCustomersLastMonth !== undefined &&
    data.firstTimeCustomersLastMonth > 0
  ) {
    // Priority 1: Use cohort data (actual historical first-time customers)
    monthlyCustomers = data.firstTimeCustomersLastMonth;
    customerDataSource = 'cohort (firstTimeCustomersLastMonth)';
    console.log(`[LTGP] Using cohort data: ${monthlyCustomers} first-time customers`);
  } else {
    // Priority 2: Fall back to operational data (projected estimate)
    monthlyCustomers = data.totalCustomersPerDay * data.daysOpenPerWeek * WEEKS_PER_MONTH;
    customerDataSource = 'operational (totalCustomersPerDay × daysOpenPerWeek × 4.33)';
    console.log(`[LTGP] Using operational data: ${monthlyCustomers.toFixed(0)} total customers`);
  }

  // Step 6: Calculate gross profit per customer
  const grossProfitPerCustomer = grossProfit / monthlyCustomers;

  // Step 7: Calculate LTGP
  const ltgp = grossProfitPerCustomer * data.customerLifetimeMonths;

  return {
    metric: 'ltgpFromRevenue',
    formula: 'LTGP = ((Revenue - COGS) / Customers) × Lifetime',
    inputs: data,
    steps: [
      createCalculationStep(
        'Get monthly revenue',
        'Use annualRevenue / 12 or currentMonthlyRevenue',
        {
          annualRevenue: data.annualRevenue ?? 0,
          currentMonthlyRevenue: data.currentMonthlyRevenue ?? 0
        },
        monthlyRevenue,
        data.annualRevenue && data.annualRevenue > 0
          ? `$${data.annualRevenue} / 12 = $${monthlyRevenue}`
          : `$${data.currentMonthlyRevenue} (current monthly)`
      ),
      createCalculationStep(
        'Calculate total COGS',
        'Labor + Ingredients + Materials + Delivery',
        {
          labor: data.monthlyDirectLaborCost,
          ingredients: data.monthlyIngredientCost,
          materials: data.monthlyMaterialCost,
          delivery: data.monthlyDeliveryCost
        },
        totalCOGS,
        `$${data.monthlyDirectLaborCost} + $${data.monthlyIngredientCost} + $${data.monthlyMaterialCost} + $${data.monthlyDeliveryCost} = $${totalCOGS}`
      ),
      createCalculationStep(
        'Calculate gross profit',
        'Monthly Revenue - Total COGS',
        { revenue: monthlyRevenue, cogs: totalCOGS },
        grossProfit,
        `$${monthlyRevenue} - $${totalCOGS} = $${grossProfit.toFixed(2)}`
      ),
      createCalculationStep(
        'Calculate monthly customers',
        data.firstTimeCustomersLastMonth && data.firstTimeCustomersLastMonth > 0
          ? 'Using cohort data (first-time customers)'
          : 'Using operational data (customers per day × days × 4.33)',
        {
          cohortCustomers: data.firstTimeCustomersLastMonth ?? 0,
          operationalCustomersPerDay: data.totalCustomersPerDay,
          operationalDaysPerWeek: data.daysOpenPerWeek,
          weeksPerMonth: WEEKS_PER_MONTH
        },
        monthlyCustomers,
        data.firstTimeCustomersLastMonth && data.firstTimeCustomersLastMonth > 0
          ? `${data.firstTimeCustomersLastMonth} first-time customers (cohort data)`
          : `${data.totalCustomersPerDay} × ${data.daysOpenPerWeek} × ${WEEKS_PER_MONTH} = ${monthlyCustomers.toFixed(0)} (operational data)`
      ),
      createCalculationStep(
        'Calculate gross profit per customer',
        'Gross Profit / Monthly Customers',
        { grossProfit, monthlyCustomers },
        grossProfitPerCustomer,
        `$${grossProfit.toFixed(2)} / ${monthlyCustomers.toFixed(0)} = $${grossProfitPerCustomer.toFixed(2)}`
      ),
      createCalculationStep(
        'Calculate lifetime gross profit',
        'GP per Customer × Customer Lifetime (months)',
        { grossProfitPerCustomer, lifetimeMonths: data.customerLifetimeMonths },
        ltgp,
        `$${grossProfitPerCustomer.toFixed(2)} × ${data.customerLifetimeMonths} months = $${ltgp.toFixed(2)}`
      )
    ],
    result: ltgp,
    unit: 'currency',
    confidence: 0.95, // High confidence - based on actual revenue and cost data
    timestamp: Date.now()
  };
}

/**
 * Calculates Customer Acquisition Cost (CAC) - how much it costs to get each new customer.
 * Formula: CAC = Marketing Costs ÷ New Customers
 * Lower is better - we want to spend less to get customers!
 *
 * @param monthlyMarketingSpend - Total monthly spend on marketing/advertising
 * @param newCustomersPerMonth - Number of new customers acquired per month
 * @returns MetricCalculation object with CAC value and calculation details
 *
 * @example
 * calculateCAC(
 *   500,  // $500 marketing spend
 *   25    // 25 new customers
 * ); // Returns $20 CAC
 *
 * @throws Returns zero CAC if no customers acquired (prevents division by zero)
 */
export function calculateCAC(
  monthlyMarketingSpend: number,
  newCustomersPerMonth: number
): MetricCalculation {
  // Prevent division by zero
  if (newCustomersPerMonth === 0) {
    return {
      metric: 'cac',
      formula: 'Cannot calculate - zero new customers acquired',
      inputs: { monthlyMarketingSpend, newCustomersPerMonth },
      steps: [createCalculationStep(
        'Zero new customers',
        'CAC = undefined (no customers acquired)',
        { monthlyMarketingSpend, newCustomersPerMonth },
        0,
        `Spent $${monthlyMarketingSpend} but acquired 0 customers. Marketing is not working - need to improve acquisition strategy.`
      )],
      result: 0,
      unit: 'currency',
      confidence: 0,
      timestamp: Date.now()
    };
  }
  
  const cac = monthlyMarketingSpend / newCustomersPerMonth;
  
  return {
    metric: 'cac',
    formula: 'CAC = Marketing Costs ÷ New Customers',
    inputs: { monthlyMarketingSpend, newCustomersPerMonth },
    steps: [createCalculationStep(
      'Calculate cost per customer',
      'Marketing Spend ÷ New Customers',
      { marketingSpend: monthlyMarketingSpend, newCustomers: newCustomersPerMonth },
      cac,
      `$${monthlyMarketingSpend} ÷ ${newCustomersPerMonth} = $${cac.toFixed(2)}`
    )],
    result: cac,
    unit: 'currency',
    confidence: 1.0,
    timestamp: Date.now()
  };
}

/**
 * Calculates LTGP:CAC Ratio - shows return on customer acquisition investment.
 * Formula: Ratio = LTGP ÷ CAC
 * Higher is better - we want each customer to be worth much more than they cost!
 * 
 * @param ltgp - Lifetime Gross Profit per customer
 * @param cac - Customer Acquisition Cost
 * @returns Ratio as a number (e.g., 15.5 means 15.5:1 ratio)
 * 
 * @example
 * calculateLTGPtoCACRatio(434.70, 20); // Returns 21.74 (21.74:1 ratio)
 * 
 * Benchmarks (Authoritative Industry Standards):
 * - Below 3:1 = Poor, losing money on customers
 * - 3:1 to 5:1 = Good, hitting industry target
 * - 5:1 to 10:1 = Really good, strong customer acquisition
 * - 10:1 to 20:1 = Excellent, very profitable customer acquisition  
 * - Above 20:1 = Incredible/Phenomenal, outstanding unit economics
 */
export function calculateLTGPtoCACRatio(ltgp: number, cac: number): number {
  if (cac === 0) return Infinity; // Mathematically correct: LTGP/0 = infinite ratio
  return ltgp / cac;
}

/**
 * Calculates Lifetime Value (LTV) - total revenue from one customer.
 * Formula: LTV = Average Order Value × Orders per Month × Customer Lifetime
 * Different from LTGP because this is revenue, not profit.
 */
export function calculateLTV(
  avgOrderValue: number,
  ordersPerMonth: number,
  customerLifetimeMonths: number
): MetricCalculation {
  const ltv = avgOrderValue * ordersPerMonth * customerLifetimeMonths;
  
  return {
    metric: 'lifetimeValue',
    formula: 'LTV = AOV × Orders per Month × Customer Lifetime',
    inputs: {
      avgOrderValue,
      ordersPerMonth,
      customerLifetimeMonths
    },
    steps: [createCalculationStep(
      'Calculate lifetime value',
      'AOV × Orders/Month × Lifetime',
      { AOV: avgOrderValue, ordersPerMonth, lifetimeMonths: customerLifetimeMonths },
      ltv,
      `$${avgOrderValue} × ${ordersPerMonth} × ${customerLifetimeMonths} = $${ltv.toFixed(2)}`
    )],
    result: ltv,
    unit: 'currency',
    confidence: 0.9,
    timestamp: Date.now()
  };
}

/**
 * Calculates sales velocity - new customers acquired per month.
 * Formula: New customers per day × Operating days per week × Weeks per month
 * Shows how fast the business is growing.
 * 
 * @param newCustomersPerDay - Average new customers acquired per operating day
 * @param operatingDaysPerWeek - Number of days open per week (e.g., 6 or 7)
 * @param numberOfWeeksPerMonth - Weeks per month (defaults to 4.33 standard)
 * @returns MetricCalculation object with monthly sales velocity
 * 
 * @example
 * calculateSalesVelocityPerMonth(
 *   5,    // 5 new customers per day
 *   7,    // Open 7 days a week
 *   4.33  // Standard weeks per month
 * ); // Returns 152 new customers per month
 * 
 * @note Customer counts are automatically rounded (no fractional customers)
 */
export function calculateSalesVelocityPerMonth(
  newCustomersPerDay: number,
  operatingDaysPerWeek: number,
  numberOfWeeksPerMonth: number = WEEKS_PER_MONTH
): MetricCalculation {
  // Round customer counts - no fractional customers
  const roundedNewCustomersPerDay = roundCustomerCount(newCustomersPerDay);
  const roundedOperatingDaysPerWeek = roundCustomerCount(operatingDaysPerWeek);
  
  const weeklyNewCustomers = roundedNewCustomersPerDay * roundedOperatingDaysPerWeek;
  const salesVelocityPerMonth = roundCustomerCount(weeklyNewCustomers * numberOfWeeksPerMonth);
  
  return {
    metric: 'salesVelocityPerMonth',
    formula: 'Sales Velocity = New Customers/Day × Days/Week × Weeks/Month',
    inputs: {
      newCustomersPerDay: roundedNewCustomersPerDay,
      operatingDaysPerWeek: roundedOperatingDaysPerWeek,
      numberOfWeeksPerMonth
    },
    steps: [
      createCalculationStep(
        'Calculate weekly new customers',
        'Customers/Day × Days/Week',
        { newCustomersPerDay: roundedNewCustomersPerDay, operatingDaysPerWeek: roundedOperatingDaysPerWeek },
        weeklyNewCustomers,
        `${roundedNewCustomersPerDay} × ${roundedOperatingDaysPerWeek} = ${weeklyNewCustomers} per week`
      ),
      createCalculationStep(
        'Calculate monthly velocity',
        'Weekly × Weeks/Month',
        { weeklyNewCustomers, numberOfWeeksPerMonth },
        salesVelocityPerMonth,
        `${weeklyNewCustomers} × ${numberOfWeeksPerMonth} = ${salesVelocityPerMonth} per month`
      )
    ],
    result: salesVelocityPerMonth,
    unit: 'count',
    confidence: 1.0,
    timestamp: Date.now()
  };
}

/**
 * Calculates customer lifetime in months based on churn rate.
 * Formula: Lifetime = 1 / (Churn Rate / 100)
 * If churn is 10%, lifetime is 10 months.
 *
 * @param monthlyChurnRate - Monthly churn rate as a percentage, or null if user doesn't track
 * @returns Customer lifetime in months (capped at 120 months/10 years), or null if churn is unknown
 *
 * @example
 * calculateCustomerLifetimeMonths(10);   // Returns 10 months
 * calculateCustomerLifetimeMonths(5);    // Returns 20 months
 * calculateCustomerLifetimeMonths(0);    // Returns 120 months (capped)
 * calculateCustomerLifetimeMonths(null); // Returns null (user clicked "I don't know")
 */
export function calculateCustomerLifetimeMonths(monthlyChurnRate: number | null): number | null {
  // Null check BEFORE <= comparison to prevent Number(null) → 0 type coercion
  if (monthlyChurnRate === null || monthlyChurnRate === undefined) {
    return null; // User doesn't track this metric
  }

  if (monthlyChurnRate <= 0) return 120; // Cap at 10 years if no churn
  return 1 / (monthlyChurnRate / 100);
}

/**
 * Calculates monthly retention rate from churn rate.
 * Formula: Retention = 100 - Churn
 * Simple inverse of churn rate.
 */
export function calculateMonthlyRetentionRate(monthlyChurnRate: number): number {
  return 100 - monthlyChurnRate;
}

/**
 * Calculates profit multiplier for price increases.
 * Shows how many times profit increases (doubles, triples, etc.)
 */
export function calculateProfitMultiplier(oldProfit: number, newProfit: number): string {
  if (oldProfit <= 0) return "INCREASES"; // Avoid division by zero
  
  const multiplier = newProfit / oldProfit;
  
  if (multiplier >= 6.0) {
    return `MULTIPLIES BY ${multiplier.toFixed(2)}`;
  } else if (multiplier >= 4.0) {
    return "QUADRUPLES";
  } else if (multiplier >= 3.0 && multiplier < 3.5) {
    return "TRIPLES";
  } else if (multiplier >= 2.0 && multiplier < 2.5) {
    return "DOUBLES";
  } else {
    return `INCREASES BY ${((multiplier - 1) * 100).toFixed(0)}%`;
  }
}

/**
 * Calculates hypothetical maximum revenue if no customers churned.
 * Formula: Max Revenue = Sales Velocity × Lifetime Value
 * Shows revenue potential if we kept all customers forever.
 *
 * @returns Exact revenue (full precision) - format at display time for currency
 * @note Round at display time using formatMetric(value, 'currency') for user-facing output
 */
export function calculateHypotheticalMaxRevenue(
  salesVelocity: number,
  lifetimeValue: number
): number {
  // Keep full precision - will be formatted to 2 decimals at display time
  return salesVelocity * lifetimeValue;
}

/**
 * Calculates hypothetical maximum customer count at steady state.
 * Formula: Max Customers = Sales Velocity / (Churn Rate / 100)
 * Shows how many customers we'd have if growth balanced churn.
 *
 * @returns Exact customer count (with precision), or null if churn is zero (infinite customers)
 * @note Round at display time using formatMetric(value, 'count') for user-facing output
 */
export function calculateHypotheticalMaxCustomers(
  salesVelocity: number,
  monthlyChurnRate: number
): number | null {
  if (monthlyChurnRate <= 0) return null; // Can't calculate infinite customers with zero churn
  return salesVelocity / (monthlyChurnRate / 100); // Keep full precision - round at display time
}

/**
 * Calculates retention rate from daily customer data.
 * Formula: Retention Rate = Returning Customers / Total Daily Customers × 100
 * This shows what percentage of daily customers are repeat customers.
 * 
 * @param data - Daily customer acquisition data
 * @param data.newCustomersPerDay - New customers acquired per day
 * @param data.returningCustomersPerDay - Returning customers per day
 * @returns MetricCalculation object with retention rate percentage
 * 
 * @example
 * calculateRetentionRateFromDailyData({
 *   newCustomersPerDay: 5,
 *   returningCustomersPerDay: 30
 * }); // Returns 85.7% retention rate (30 returning out of 35 total)
 */
export function calculateRetentionRateFromDailyData(data: {
  newCustomersPerDay: number;
  returningCustomersPerDay: number;
}): MetricCalculation {
  const totalCustomersPerDay = data.newCustomersPerDay + data.returningCustomersPerDay;
  if (totalCustomersPerDay === 0) {
    return {
      metric: 'retentionRate',
      formula: 'Cannot calculate - no customer data (both new and returning are 0)',
      inputs: data,
      steps: [createCalculationStep(
        'No customer data',
        'Retention rate = undefined (no customers)',
        data,
        0,
        'Cannot calculate retention rate without customer traffic data.'
      )],
      result: null,
      unit: 'percentage',
      confidence: 0,
      timestamp: Date.now()
    };
  }

  // Retention Rate = Returning Customers / Total Daily Customers × 100
  // Shows what % of daily visitors are repeat customers (proxy for monthly retention)
  // Example: 5 new + 30 returning = 35 total → 30/35 × 100 = 85.7% retention
  const estimatedMonthlyRetention = (data.returningCustomersPerDay / totalCustomersPerDay) * 100;
  
  return {
    metric: 'retentionRate',
    formula: 'Retention Rate = Returning Customers ÷ (New + Returning) × 100',
    inputs: {
      newCustomersPerDay: data.newCustomersPerDay,
      returningCustomersPerDay: data.returningCustomersPerDay,
      totalCustomersPerDay
    },
    steps: [
      createCalculationStep(
        'Retention rate from daily customer mix',
        'Returning ÷ (New + Returning) × 100',
        {
          returningCustomers: data.returningCustomersPerDay,
          newCustomers: data.newCustomersPerDay,
          totalCustomers: totalCustomersPerDay
        },
        estimatedMonthlyRetention,
        `${data.returningCustomersPerDay} returning ÷ ${totalCustomersPerDay} total × 100 = ${estimatedMonthlyRetention.toFixed(1)}% retention`
      )
    ],
    result: estimatedMonthlyRetention,
    unit: 'percentage',
    confidence: 0.7, // Medium confidence - estimated from daily operations data
    timestamp: Date.now()
  };
}

/**
 * Calculates monthly churn rate from retention rate.
 * Formula: Monthly Churn Rate = 100 - Retention Rate
 * This is the mathematical inverse of retention rate.
 * 
 * @param retentionRatePercent - Retention rate as a percentage
 * @returns MetricCalculation object with monthly churn rate
 * 
 * @example
 * calculateChurnRateFromRetention(85.7); // Returns 14.3% monthly churn
 */
export function calculateChurnRateFromRetention(retentionRatePercent: number): MetricCalculation {
  const churnRate = 100 - retentionRatePercent;
  
  return {
    metric: 'churnRateFromRetention',
    formula: 'Monthly Churn Rate = 100 - Retention Rate',
    inputs: { retentionRatePercent },
    steps: [createCalculationStep(
      'Calculate churn from retention',
      '100 - Retention Rate',
      { retentionRate: retentionRatePercent },
      churnRate,
      `100% - ${retentionRatePercent.toFixed(2)}% = ${churnRate.toFixed(2)}%`
    )],
    result: churnRate,
    unit: 'percentage',
    confidence: 1.0, // Direct mathematical relationship
    timestamp: Date.now()
  };
}

/**
 * Calculates customer lifetime from retention rate using survival analysis.
 * This assumes the retention rate reflects a monthly survival probability.
 * Formula: Customer Lifetime = 1 ÷ (Churn Rate ÷ 100)
 * 
 * @param churnRatePercent - Monthly churn rate as a percentage
 * @returns MetricCalculation object with customer lifetime in months
 * 
 * @example
 * calculateCustomerLifetimeFromChurn(14.3); // Returns ~7 months lifetime
 */
export function calculateCustomerLifetimeFromChurn(churnRatePercent: number): MetricCalculation {
  if (churnRatePercent <= 0) {
    const cappedLifetime = 120; // Cap at 10 years if no churn
    return {
      metric: 'customerLifetimeFromChurn',
      formula: 'Customer Lifetime = 1 ÷ (Churn Rate ÷ 100) [capped at 120 months]',
      inputs: { churnRatePercent },
      steps: [createCalculationStep(
        'Zero churn rate detected',
        'Lifetime capped at 120 months',
        { churnRate: churnRatePercent },
        cappedLifetime,
        `Churn rate of ${churnRatePercent}% suggests infinite lifetime, capped at ${cappedLifetime} months`
      )],
      result: cappedLifetime,
      unit: 'months',
      confidence: 0.5, // Low confidence for infinite lifetime scenario
      timestamp: Date.now()
    };
  }
  
  const customerLifetimeMonths = 1 / (churnRatePercent / 100);
  
  return {
    metric: 'customerLifetimeFromChurn',
    formula: 'Customer Lifetime = 1 ÷ (Churn Rate ÷ 100)',
    inputs: { churnRatePercent },
    steps: [createCalculationStep(
      'Calculate lifetime from churn',
      '1 ÷ (Churn Rate ÷ 100)',
      { churnRate: churnRatePercent },
      customerLifetimeMonths,
      `1 ÷ (${churnRatePercent.toFixed(2)}% ÷ 100) = ${customerLifetimeMonths.toFixed(1)} months`
    )],
    result: customerLifetimeMonths,
    unit: 'months',
    confidence: 0.9, // High confidence for mathematical calculation
    timestamp: Date.now()
  };
}

/**
 * Calculate complete customer metrics from operations data.
 * This is the main function that chains together all the customer metric calculations.
 * 
 * @param operationsData - Daily operations data from business profile
 * @returns Object containing all calculated customer metrics
 * 
 * @example
 * calculateCustomerMetricsFromOperations({
 *   new_customers_per_day: 5,
 *   returning_customers_per_day: 30,
 *   orders_per_day: 35,
 *   average_order_value: 35
 * }); // Returns complete customer metrics
 */
export function calculateCustomerMetricsFromOperations(operationsData: {
  new_customers_per_day?: number;
  returning_customers_per_day?: number;
  orders_per_day?: number;
  average_order_value?: number;
}): {
  retentionRateCalc: MetricCalculation;
  churnRateCalc: MetricCalculation;
  customerLifetimeCalc: MetricCalculation;
  canCalculate: boolean;
  missingData: string[];
} {
  const missingData: string[] = [];
  
  // Check for required data
  if (operationsData.new_customers_per_day == null) {
    missingData.push('new_customers_per_day');
  }
  if (operationsData.returning_customers_per_day == null) {
    missingData.push('returning_customers_per_day');
  }
  
  const canCalculate = missingData.length === 0;
  
  if (!canCalculate) {
    // Return placeholder calculations indicating missing data
    const placeholderCalc: MetricCalculation = {
      metric: 'placeholder',
      formula: 'Cannot calculate - missing required data',
      inputs: operationsData,
      steps: [],
      result: null,
      unit: 'percentage',
      confidence: 0,
      timestamp: Date.now()
    };
    
    return {
      retentionRateCalc: placeholderCalc,
      churnRateCalc: placeholderCalc,
      customerLifetimeCalc: placeholderCalc,
      canCalculate: false,
      missingData
    };
  }
  
  // Calculate retention rate from daily data
  const retentionRateCalc = calculateRetentionRateFromDailyData({
    newCustomersPerDay: operationsData.new_customers_per_day!,
    returningCustomersPerDay: operationsData.returning_customers_per_day!
  });
  
  // Calculate churn rate from retention
  const churnRateCalc = retentionRateCalc.result !== null 
    ? calculateChurnRateFromRetention(retentionRateCalc.result)
    : {
        metric: 'churn_rate' as const,
        formula: 'Cannot calculate churn rate without retention rate data',
        inputs: operationsData,
        steps: [],
        result: null,
        unit: 'percentage' as const,
        confidence: 0,
        timestamp: Date.now()
      };
  
  // Calculate customer lifetime from churn
  const customerLifetimeCalc = churnRateCalc.result !== null
    ? calculateCustomerLifetimeFromChurn(churnRateCalc.result)
    : {
        metric: 'customer_lifetime' as const,
        formula: 'Cannot calculate customer lifetime without churn rate data',
        inputs: operationsData,
        steps: [],
        result: null,
        unit: 'months' as const,
        confidence: 0,
        timestamp: Date.now()
      };
  
  return {
    retentionRateCalc,
    churnRateCalc,
    customerLifetimeCalc,
    canCalculate: true,
    missingData: []
  };
}

/**
 * Validates calculation input data for reasonableness.
 * Returns true if data seems valid, false if suspicious.
 * 
 * @param data - Business metrics to validate
 * @param data.revenue - Monthly revenue to check
 * @param data.churnRate - Churn rate percentage to check
 * @param data.grossProfitMargin - GPM percentage to check
 * @param data.avgOrderValue - Average order value to check
 * @returns Object with isValid boolean and array of warning messages
 * 
 * @example
 * validateCalculationData({
 *   revenue: 45000,
 *   churnRate: 10,
 *   grossProfitMargin: 45,
 *   avgOrderValue: 28
 * }); // Returns { isValid: true, warnings: [] }
 * 
 * @example
 * validateCalculationData({
 *   churnRate: 150 // Invalid!
 * }); // Returns { isValid: false, warnings: ['Churn rate of 150% is outside valid range (0-100%)'] }
 */
export function validateCalculationData(data: {
  revenue?: number;
  churnRate?: number;
  grossProfitMargin?: number;
  avgOrderValue?: number;
}): { isValid: boolean; warnings: string[] } {
  const warnings: string[] = [];
  
  if (data.revenue && data.revenue > MAX_REVENUE_BILLION) {
    warnings.push(`Revenue of $${data.revenue} seems unrealistically high`);
  }
  
  if (data.churnRate && (data.churnRate < MIN_CHURN_RATE || data.churnRate > MAX_CHURN_RATE)) {
    warnings.push(`Churn rate of ${data.churnRate}% is outside valid range (0-100%)`);
  }
  
  if (data.grossProfitMargin && (data.grossProfitMargin < MIN_MARGIN_PERCENTAGE || data.grossProfitMargin > MAX_MARGIN_PERCENTAGE)) {
    warnings.push(`Gross profit margin of ${data.grossProfitMargin}% is outside valid range (0-100%)`);
  }
  
  if (data.avgOrderValue && data.avgOrderValue <= 0) {
    warnings.push(`Average order value must be positive`);
  }
  
  return {
    isValid: warnings.length === 0,
    warnings
  };
}

/**
 * ✅ STANDARDIZED: Gross Profit Margin Assessment 
 * Provides consistent GPM assessment across the entire application.
 * This function eliminates inconsistent threshold usage throughout the codebase.
 * 
 * @param grossProfitMargin - GPM percentage to assess
 * @returns Object with assessment details
 * 
 * @example
 * assessGrossProfitMargin(45); // Returns { assessment: 'Good', description: 'shows good unit economics', ... }
 * assessGrossProfitMargin(65); // Returns { assessment: 'Excellent', description: 'is excellent', ... }
 */
export function assessGrossProfitMargin(grossProfitMargin: number | null | undefined): {
  assessment: 'Excellent' | 'Good' | 'Needs Improvement' | 'Critical' | 'Unknown';
  description: string;
  emoji: string;
  color: 'green' | 'yellow' | 'orange' | 'red' | 'gray';
  threshold: string;
  recommendation: string;
  isHealthy: boolean;
} {
  if (grossProfitMargin === null || grossProfitMargin === undefined) {
    return {
      assessment: 'Unknown',
      description: 'Unknown',
      emoji: '❓',
      color: 'gray',
      threshold: 'N/A',
      recommendation: 'Collect cost data to calculate your gross profit margin',
      isHealthy: false
    };
  }

  // ✅ STANDARDIZED THRESHOLDS: Based on restaurant industry standards
  if (grossProfitMargin >= 60) {
    return {
      assessment: 'Excellent',
      description: 'is excellent',
      emoji: '✅',
      color: 'green',
      threshold: '≥60%',
      recommendation: 'Your margins are outstanding. Focus on scaling operations.',
      isHealthy: true
    };
  } else if (grossProfitMargin >= 50) {
    return {
      assessment: 'Good',
      description: 'shows good unit economics',
      emoji: '✅',
      color: 'green',
      threshold: '50-59%',
      recommendation: 'Solid margins. Consider optimizing costs to reach 60%+.',
      isHealthy: true
    };
  } else if (grossProfitMargin >= 20) {
    return {
      assessment: 'Needs Improvement',
      description: 'needs improvement',
      emoji: '❌',
      color: 'red',
      threshold: '20-49%',
      recommendation: 'Cost structure optimization needed. Review ingredient costs and portions.',
      isHealthy: false
    };
  } else {
    return {
      assessment: 'Critical',
      description: 'is critically low',
      emoji: '❌',
      color: 'red',
      threshold: '<20%',
      recommendation: 'Immediate action required. Review pricing, costs, and menu profitability.',
      isHealthy: false
    };
  }
}

/**
 * Helper function to get monthly revenue with priority logic.
 * Priority 1: Use annualRevenue / 12 if annual exists and > 0
 * Priority 2: Use currentMonthlyRevenue if available and > 0
 * Otherwise: return null
 */
export function getMonthlyRevenue(
  annualRevenue: number | null | undefined,
  currentMonthlyRevenue: number | null
): number | null {
  // Priority 1: Annual revenue (more reliable - 12 data points)
  if (annualRevenue != null && annualRevenue > 0) {
    return annualRevenue / 12;
  }

  // Priority 2: Current monthly revenue fallback
  if (currentMonthlyRevenue != null && currentMonthlyRevenue > 0) {
    return currentMonthlyRevenue;
  }

  // No valid revenue data
  return null;
}