/**
 * Action Calculator - Smart business action selection with DRM
 * 
 * This file handles action selection logic, scoring, and DRM (Diminishing Returns Multiplier).
 * It uses the business metrics from business-metrics-calculator.ts to make smart decisions
 * about which actions will help the business most.
 * 
 * Think of this as the "business advisor" that recommends what to do next.
 */

import {
  BusinessMetrics,
  BusinessContext,
  PriorityAction
} from '../types/business-metrics';
import {
  FullThinkContext,
  TemplateVariables,
  MenuItem
} from '../types/responses';
import { ACTION_DATABASE } from './action-database';
import * as metrics from './business-metrics-calculator';

// Business size classification thresholds
const SMALL_BUSINESS_THRESHOLD = 50000; // Revenue under $50K = small
const MEDIUM_BUSINESS_THRESHOLD = 200000; // Revenue under $200K = medium

/**
 * Calculate DRM (Diminishing Returns Multiplier) using complete elimination formula.
 * This prevents overusing the same action repeatedly.
 * 
 * For repeatable actions: Each use reduces effectiveness by 10%
 * For one-time actions: Can only be used once
 */
export function calculateDRM(usageCount: number, isRepeatable: boolean): number {
  if (isRepeatable) {
    // Each use reduces effectiveness by 10%
    // 0 uses = 1.0, 1 use = 0.9, 2 uses = 0.8, etc.
    // After 10 uses, effectiveness is 0 (completely eliminated)
    return Math.max(0.0, 1.0 - (usageCount * 0.10));
  } else {
    // One-time actions: used once = eliminated forever
    return usageCount > 0 ? 0.0 : 1.0;
  }
}

/**
 * Determine if user is free or paid based on stage number.
 * Stages 1-10 = free user
 * Stages 11+ = paid user
 */
export function determineUserType(currentStage: string): 'free' | 'paid' {
  const stageNumber = parseInt(currentStage);
  return (isNaN(stageNumber) || stageNumber <= 10) ? 'free' : 'paid';
}

/**
 * Get how many times an action has been used.
 * Returns 0 if never used.
 */
export function getActionUsageCount(usageTracker: Record<string, any>, actionId: string): number {
  return usageTracker[actionId]?.usageCount || 0;
}

/**
 * Generate formatted string showing 10% price increases for menu items.
 * Creates "Item ($X → $Y)" format for each item.
 */
export function formatMenuCalculations(menuItems: MenuItem[]): string {
  if (!menuItems || menuItems.length === 0) {
    // Bug 2 fix: use generic item names so the fallback works for any business type,
    // not just restaurants. The previous pizza/burger example was wrong for bakeries,
    // cafes, and other non-restaurant businesses.
    return "Item 1 ($15.00 → $16.50), Item 2 ($12.00 → $13.20), Item 3 ($10.00 → $11.00)";
  }
  
  return menuItems
    .map(item => {
      const newPrice = item.price * 1.10; // 10% increase
      return `${item.name} ($${item.price.toFixed(2)} → $${newPrice.toFixed(2)})`;
    })
    .join(', ');
}

/**
 * Calculate priority score (0-100 points).
 * Lower priority number = higher score (priority 1 is best).
 * Priority 1 = 100, Priority 2 = 95, Priority 3 = 90, etc.
 */
function calculatePriorityScore(priority: number): number {
  return Math.max(0, 100 - ((priority - 1) * 5));
}

/**
 * Calculate revenue success score (0-100 points).
 * Based on expected revenue impact and how well it fits the business.
 * Also gives bonus points for actions that address specific problems.
 */
function calculateRevenueSuccess(
  baseRevenueImpact: number,
  businessMetrics: BusinessMetrics,
  context: BusinessContext,
  actionKey: string
): number {
  let score = 0;
  
  // Base score from revenue impact percentage
  if (baseRevenueImpact >= 25) score = 95;
  else if (baseRevenueImpact >= 20) score = 85;
  else if (baseRevenueImpact >= 15) score = 75;
  else if (baseRevenueImpact >= 10) score = 65;
  else if (baseRevenueImpact >= 5) score = 50;
  else score = 30;

  // Get action details
  const actionData = ACTION_DATABASE[actionKey as keyof typeof ACTION_DATABASE];

  // ✅ V904.2: TIERED bonuses for metric-driven differentiation
  // Revenue/Margin actions get bigger bonuses when margins are critical
  if (actionData.category === 'REVENUE_DIRECT' && businessMetrics.grossProfitMargin) {
    if (businessMetrics.grossProfitMargin < 40) {
      score += 40; // CRITICAL margins - urgent revenue action needed
    } else if (businessMetrics.grossProfitMargin < 60) {
      score += 20; // CONCERNING margins - revenue action helpful
    }
    // Healthy margins (60%+) = no bonus
  }

  // Retention actions get bigger bonuses when churn is critical (aligned to 8-step ladder)
  if (actionData.category === 'CUSTOMER_RETENTION' && businessMetrics.churnRate) {
    if (businessMetrics.churnRate > 20) {
      score += 40; // CRITICAL - Step 2 failed (>20%)
    } else if (businessMetrics.churnRate > 10) {
      score += 20; // CONCERNING - Step 5 failed (>10%)
    } else if (businessMetrics.churnRate > 2) {
      score += 10; // MINOR - Step 7 failed (>2%)
    }
    // Excellent churn (≤2%) = no bonus
  }

  // Marketing actions get bonuses when growth is slow
  if (actionData.category === 'MARKETING' && businessMetrics.salesVelocity) {
    if (businessMetrics.salesVelocity < 30) {
      score += 40; // CRITICAL - need customer acquisition
    } else if (businessMetrics.salesVelocity < 60) {
      score += 20; // CONCERNING - growth could improve
    }
    // Fast growth (60%+) = no bonus
  }

  // Business size adjustment
  if (context.revenue && context.revenue < SMALL_BUSINESS_THRESHOLD && actionData.category === 'REVENUE_DIRECT') {
    score += 10; // Small businesses benefit more from direct revenue actions
  }
  
  // Keep score within 0-100 range
  return Math.min(100, Math.max(0, score));
}

/**
 * Generate enhanced explanation for price increase action.
 * Shows the math: 10% price increase → revenue increase → profit multiplier
 */
function generatePriceIncreaseExplanation(
  context: BusinessContext,
  businessMetrics: BusinessMetrics
): string {
  const currentRevenue = context.revenue;
  
  // Return generic explanation if revenue data is missing
  if (!currentRevenue) {
    return "Implement a strategic 10% price increase across your menu. This directly impacts profitability by increasing revenue per transaction while maintaining current customer volume.";
  }
  
  const priceIncreasePercent = 10; // Always 10% for simplicity
  const newRevenue = currentRevenue * (1 + priceIncreasePercent / 100);
  
  // Calculate net profit impact using ONLY real data - no fake fallbacks
  // Only calculate if we have REAL profit data from the business
  const realCurrentProfit = typeof businessMetrics.netProfit === 'number' ? businessMetrics.netProfit : null;
  
  let profitMultiplier: string;
  if (realCurrentProfit && typeof realCurrentProfit === 'number' && realCurrentProfit > 0) {
    // Use REAL data: All revenue increase becomes profit (pricing strategy)
    const revenueIncrease = newRevenue - currentRevenue;
    const newNetProfit = realCurrentProfit + revenueIncrease; // All extra revenue = extra profit
    profitMultiplier = metrics.calculateProfitMultiplier(realCurrentProfit, newNetProfit);
  } else {
    // No fake data - use powerful generic language
    profitMultiplier = "MULTIPLIES";
  }
  
  return `${priceIncreasePercent}% price increase = ${priceIncreasePercent}% revenue increase ($${(currentRevenue/1000).toFixed(0)}K → $${(newRevenue/1000).toFixed(0)}K) = profit ${profitMultiplier}`;
}

/**
 * Main function: Select the top priority action using DRM system.
 * This is the smart advisor that recommends what to do next.
 * 
 * Process:
 * 1. Score all available actions (300-point system)
 * 2. Apply DRM reduction for paid users
 * 3. Filter out eliminated actions (score = 0)
 * 4. Return highest scoring action
 */
export function selectTopPriorityActionWithDRM(
  businessMetrics: BusinessMetrics,
  context: BusinessContext,
  fullThinkContext?: FullThinkContext
): PriorityAction {
  const conversationContext = fullThinkContext?.conversationContext;
  // DEPRECATED: usageTracker no longer used - available_actions_list handles duplicate prevention
  const usageTracker: Record<string, any> = {};
  const userType = determineUserType(conversationContext?.currentStage || '1');

  // ✅ V1055 FIX: Single-pass 10-action system
  // ALL users (both FREE Stage 7 and PAID Stage 12): All 10 actions available
  // Total flow: 1 pre-onboarding action + 9 post-onboarding actions = 10 total
  // After 10 actions: User sees "Talk to Ray" completion message (no round 2)
  const actionPool = Object.values(ACTION_DATABASE).filter(actionData => {
    // All 10 actions available for both free and paid users
    // LLM/mechanical selector chooses most appropriate action based on business context
    // Deduplication handled by available_actions_list (not usage tracker)
    return true;
  });

  console.log(`📊 V1055 ACTION POOL: ${userType} users → ${actionPool.length} actions available (all 10 actions)`);
  console.log(`   User type: ${userType}`);

  // Score all actions in the pool
  const scoredActions = actionPool.map((actionData) => {
    // Calculate two scores (each 0-100 points) - simplified priority-based system
    const priorityScore = calculatePriorityScore(actionData.priority);
    const baseRevenueScore = calculateRevenueSuccess(
      actionData.baseRevenueImpact,
      businessMetrics,
      context,
      actionData.actionId
    );

    // Apply DRM for paid users only (free users always get full scores)
    let finalRevenueScore = baseRevenueScore;
    let drmMultiplier = 1.0; // Default for free users
    if (userType === 'paid') {
      const usageCount = getActionUsageCount(usageTracker, actionData.actionId);
      drmMultiplier = calculateDRM(usageCount, actionData.isRepeatable);
      finalRevenueScore = baseRevenueScore * drmMultiplier;
    }

    // ✅ V848 FIX: For eliminated actions (DRM=0), set ALL scores to 0
    // This ensures one-time actions disappear completely after use
    const totalScore = drmMultiplier === 0.0
      ? 0
      : priorityScore + finalRevenueScore;
    
    // Create special explanation for price increase action
    const expectedImprovement = actionData.actionId === 'increase_menu_pricing'
      ? generatePriceIncreaseExplanation(context, businessMetrics)
      : `${actionData.baseRevenueImpact}% revenue increase expected`;
    
    return {
      actionKey: actionData.actionId,
      actionData,
      priorityScore,
      revenueScore: finalRevenueScore,
      totalScore,
      usageCount: getActionUsageCount(usageTracker, actionData.actionId),
      drmMultiplier, // ✅ V848: Store DRM multiplier for debugging
      drmApplied: userType === 'paid',
      action: {
        action: actionData.name,
        expectedImprovement,
        steps: [], // Steps come from templates
        reasoning: `${actionData.category} action for ${context.businessType || 'your'} business`,
        successMetrics: ['Revenue improvement', 'Customer satisfaction', 'Profitability'],
        riskMitigation: ['Monitor results', 'Adjust based on feedback'],
        industry: context.businessType || 'business',
        businessSize: context.revenue ? (
          context.revenue < SMALL_BUSINESS_THRESHOLD ? 'small' :
          context.revenue < MEDIUM_BUSINESS_THRESHOLD ? 'medium' : 'large'
        ) : 'unknown',
        totalScore,
        priorityScore,
        revenueSuccess: finalRevenueScore
      }
    };
  });
  
  // ✅ V867 ROUND-ROBIN + DRM ELIMINATION: Two-layer system for variety and quality
  //
  // LAYER 1: Round-robin ensures variety (don't repeat until all used)
  //   Round 1: 1→2→3→...→12 (all used once)
  //   Round 2: 1→2→3→...→12 (all used twice)
  //   ... continues until actions wear out
  //
  // LAYER 2: DRM = 0 permanently retires worn-out actions
  //   - One-time actions: Retired after 1 use (DRM = 0)
  //   - Repeatable actions: Retired after 10 uses (DRM = 0)
  //   - Once DRM = 0, action NEVER comes back (totalScore = 0)
  //
  // ❌ REMOVED: 70% DRM threshold (redundant with round-robin)

  // ✅ V868 FIX: Filter out eliminated actions (DRM = 0) before calculating minUsageCount
  // This prevents eliminated one-time actions from affecting the round-robin logic
  const nonEliminatedActions = scoredActions.filter(action => action.totalScore > 0);

  // Handle edge case: all actions eliminated (after ~120 uses for repeatable actions)
  if (nonEliminatedActions.length === 0) {
    console.log(`🏁 V867: All actions eliminated (DRM = 0%). Optimization cycle complete.`);
    return {
      action: "Congratulations! You've completed all optimization cycles. Time to focus on execution and monitoring results.",
      expectedImprovement: "Continue executing proven strategies",
      steps: [],
      reasoning: "All available actions have been fully optimized",
      successMetrics: ['Sustained revenue growth', 'Customer satisfaction', 'Operational excellence'],
      riskMitigation: ['Monitor key metrics', 'Adapt to market changes'],
      industry: context.businessType || 'business',
      businessSize: 'unknown',
      totalScore: 0,
      priorityScore: 0,
      revenueSuccess: 0
    };
  }

  // Calculate minimum usage count from non-eliminated actions only (determines current "round")
  const minUsageCount = Math.min(
    ...nonEliminatedActions.map(action => getActionUsageCount(usageTracker, action.actionKey))
  );

  console.log(`📊 V867 ROUND-ROBIN: Round ${minUsageCount + 1} (minUsageCount=${minUsageCount})`);

  const availableActions = nonEliminatedActions.filter(action => {
    const actionUsageCount = getActionUsageCount(usageTracker, action.actionKey);

    // ✅ LAYER 1: Round-robin rule (ensures variety)
    // Don't repeat action until ALL non-eliminated actions reach same usage count
    if (actionUsageCount > minUsageCount) {
      console.log(`   ⏭️  Skipping ${action.actionKey} (used ${actionUsageCount}x, min is ${minUsageCount}x - complete round first)`);
      return false;
    }

    return true; // ✅ Action available (at minUsageCount and DRM > 0)
  });

  // Final safety check (should never hit this due to earlier check, but kept for safety)
  if (availableActions.length === 0) {
    console.log(`🏁 V867: All actions eliminated (DRM = 0%). Optimization cycle complete.`);
    return {
      action: "Congratulations! You've completed all optimization cycles. Time to focus on execution and monitoring results.",
      expectedImprovement: "Continue executing proven strategies",
      steps: [],
      reasoning: "All available actions have been fully optimized",
      successMetrics: ['Sustained revenue growth', 'Customer satisfaction', 'Operational excellence'],
      riskMitigation: ['Monitor key metrics', 'Adapt to market changes'],
      industry: context.businessType || 'business',
      businessSize: 'unknown',
      totalScore: 0,
      priorityScore: 0,
      revenueSuccess: 0
    };
  }

  // ✅ V904.2: Different sorting for free vs paid users
  // FREE users: Sort by TOTAL SCORE (metric-driven) to avoid always defaulting to Action #1
  // PAID users: Sort by PRIORITY (sequential progression through actions)
  availableActions.sort((a, b) => {
    if (userType === 'free') {
      // Free users: Use metric-based scoring (total score) NOT priority
      // This ensures variety: low margins → pricing/drinks, healthy margins → pairing/menu
      if (a.totalScore !== b.totalScore) {
        return b.totalScore - a.totalScore; // Higher total score wins
      }

      // Tiebreaker 1: Higher revenue impact wins (15% drinks beats 10% pricing)
      if (a.actionData.baseRevenueImpact !== b.actionData.baseRevenueImpact) {
        return b.actionData.baseRevenueImpact - a.actionData.baseRevenueImpact;
      }

      // Tiebreaker 2: Lower priority number wins (fallback to priority if all else equal)
      return a.actionData.priority - b.actionData.priority;
    } else {
      // Paid users: Use priority-based progression (existing V848 logic)
      const priorityA = a.actionData.priority;
      const priorityB = b.actionData.priority;

      if (priorityA !== priorityB) {
        return priorityA - priorityB; // Lower priority number = higher priority
      }

      return b.totalScore - a.totalScore; // Tiebreaker: higher score wins
    }
  });

  console.log('📊 V848 PRIORITY-BASED RANKING: Actions sorted by priority (with DRM threshold)');
  console.log(`   Available actions: ${availableActions.length}`);
  availableActions.slice(0, 5).forEach((action, idx) => {
    console.log(`   ${idx + 1}. ${action.actionKey} (Priority: ${action.actionData.priority}, Score: ${action.totalScore}, DRM: ${action.drmMultiplier?.toFixed(2) || 'N/A'})`);
  });

  // ✅ RETURN FIRST ACTION BY PRIORITY (DRM threshold creates natural progression)
  const topAction = availableActions[0];
  console.log(`✅ SELECTED: ${topAction.actionKey} (priority ${topAction.actionData.priority} wins)`);
  console.log(`   Total Score: ${topAction.totalScore}`);
  console.log(`   DRM Multiplier: ${topAction.drmMultiplier?.toFixed(2) || 'N/A'}`);

  return {
    ...topAction.action,
    actionId: topAction.actionKey, // Primary field for action tracking
    actionKey: topAction.actionKey, // ✅ V852: Alias for backward compatibility and test consistency
    drmMultiplier: topAction.drmMultiplier, // ✅ V848: Include DRM for testing/debugging
    usageCount: topAction.usageCount, // ✅ V848: Include usage count for tracking
    totalScore: topAction.totalScore // ✅ V848: Include total score for debugging
  };
}

/**
 * Extract action key from priority action text.
 * Now uses the ACTION_DATABASE for robust matching.
 */
export function extractActionKeyFromPriorityAction(priorityActionText: string): string | null {
  // PRIORITY 1: Check if actionId is already included (new approach)
  // Look for actionId pattern in the text (like when action includes actionId field)
  for (const [actionId] of Object.entries(ACTION_DATABASE)) {
    if (priorityActionText.includes(actionId)) {
      return actionId;
    }
  }

  // PRIORITY 2: Try exact name matching from ACTION_DATABASE
  for (const [actionId, actionData] of Object.entries(ACTION_DATABASE)) {
    if (priorityActionText.includes(actionData.name)) {
      return actionId;
    }
  }

  // PRIORITY 3: Keyword-based fallback using current actions
  const text = priorityActionText.toLowerCase();
  
  // Map keywords to actionIds based on actual database
  const keywordMap: Record<string, string> = {
    'price': 'increase_menu_pricing',
    'pricing': 'increase_menu_pricing',
    'pair': 'pair_menu_items',
    'combo': 'pair_menu_items',
    'drink': 'create_drink_specials',
    'beverage': 'create_drink_specials',
    'special': 'create_drink_specials',
    'rotate': 'rotate_menu_items',
    'rotation': 'rotate_menu_items',
    'quality': 'improve_food_quality',
    'reorder': 'reorder_menu',
    'menu order': 'reorder_menu',
    'returning customer': 'train_staff_creating_returning_customers',
    'upselling': 'train_staff_upselling',
    'upsell': 'train_staff_upselling',
    'daily': 'daily_staff_training_creating_returning_customers', // Default to first daily training
    'social media': 'market_social_media',
    'marketing': 'market_social_media',
    'service': 'daily_staff_training_customer_service_excellence'
  };

  for (const [keyword, actionId] of Object.entries(keywordMap)) {
    if (text.includes(keyword)) {
      return actionId;
    }
  }

  console.warn('⚠️ Could not extract actionId from priority action text:', priorityActionText);
  return null;
}

/**
 * Use LLM to intelligently clean goal text for template compatibility
 * Removes action verbs that conflict with template verbs like "reach"
 */
async function preprocessGoalWithLLM(goalText: string | null): Promise<string | null> {
  if (!goalText || typeof goalText !== 'string') return goalText;
  
  try {
    const { callSonnetWithHaikuFallback } = require('../utils/llm-service');
    
    const prompt = `Clean this business goal to remove action verbs that would conflict with template verbs like "reach":

Goal: "${goalText}"

Return ONLY the cleaned goal text that flows naturally after "reach":
- "Hit $5M+ ARR within a year" → "$5M+ ARR target within a year"  
- "Scale to $10M revenue" → "$10M revenue goal"
- "Build a $2M business" → "$2M business milestone"
- "Make $100K monthly" → "$100K monthly target"
- "Get to 50 customers" → "50 customers goal"

Important: Keep the core meaning and numbers, just remove conflicting action verbs.

Cleaned goal:`;

    // ✅ V920.3 FIX: Use correct LLMRequest API signature
    const response = await callSonnetWithHaikuFallback({
      prompt: prompt,
      maxTokens: 100,
      temperature: 0.1
    });

    const cleanedGoal = response.content.trim();
    
    console.log('🎯 LLM GOAL PREPROCESSING (action-calculator):', {
      original: goalText,
      cleaned: cleanedGoal,
      wasChanged: goalText !== cleanedGoal
    });
    
    return cleanedGoal || goalText; // Fallback to original if LLM returns empty
    
  } catch (error) {
    console.error('❌ LLM goal preprocessing failed:', error);
    // Fallback: Simple regex preprocessing
    const fallback = goalText.replace(/^(Hit|Reach|Achieve|Build|Scale to|Get to|Make|Earn|Generate)\s+/i, '').trim();
    return fallback || goalText;
  }
}

/**
 * Generate template variables for action responses.
 * Maps business data to variables used in response templates.
 * ✅ ENHANCED: LLM-based goal preprocessing for template compatibility
 */
export async function generateTemplateVariables(context: FullThinkContext): Promise<TemplateVariables> {
  const { personalInfo, businessData } = context;
  // ✅ V1062: Read businessMetrics from business_data (dual-write by DAO)
  // This ensures post-payment flows have access to calculated metrics
  // Fallback to processedMetrics for backward compatibility with old sessions
  // TODO(v1063): Make this function async and call BusinessMetricsDAO.get() directly
  // For now, reading from businessData.businessMetrics works because DAO dual-writes to JSONB
  const businessMetrics = businessData.businessMetrics || businessData.processedMetrics;
  // ✅ V920.2 FIX: Correct field name is 'profile' not 'businessProfile'
  const profile = businessData.profile;
  const goals = businessData.goals;
  const businessGoals = businessData.businessGoals;
  
  // ✅ PRIORITY 1: Use actual user financial data from forms
  // ✅ PRIORITY 2: Fall back to processed metrics ONLY if user didn't explicitly say "N/A"
  // ✅ PRIORITY 3: Respect explicit N/A responses - no fallbacks when user explicitly doesn't know
  const userRevenue = (businessData as any).financials?.current_monthly_revenue;
  const isExplicitNA = userRevenue === "IDONTKNOW_USER_SELECTED" || userRevenue === "N/A";
  
  // ✅ V1061 Phase 5.1: Add null check for businessMetrics (undefined in post-payment flow)
  const currentRevenue = isExplicitNA ? undefined :
                        (userRevenue || businessMetrics?.currentMonthlyRevenue || undefined);

  const netMarginFromFinancials = (businessData as any).financials?.net_profit_margin;
  // ✅ V920 FIX: Defensive null check for netProfitMargin field
  // Field may not exist in businessMetrics, so use optional chaining
  const netMarginFromProcessed = businessMetrics?.netProfitMargin ?? null;

  // Respect explicit N/A responses for net profit margin
  const isNetMarginExplicitNA = netMarginFromFinancials === "IDONTKNOW_USER_SELECTED" || netMarginFromFinancials === "N/A";

  // Handle different formats - both sources typically store as percentage (15 for 15%)
  let netMargin: number | undefined;
  if (isNetMarginExplicitNA) {
    netMargin = undefined; // User explicitly doesn't know - no fallbacks
  } else if (netMarginFromFinancials !== undefined) {
    netMargin = netMarginFromFinancials / 100; // Convert percentage to decimal
  } else if (netMarginFromProcessed !== undefined && netMarginFromProcessed !== null) {
    // processedMetrics also stores as percentage, need to convert to decimal
    netMargin = netMarginFromProcessed / 100; // Convert percentage to decimal
  } else {
    netMargin = undefined;
  }

  // ✅ V1061 Phase 5.1: Add null check for businessMetrics (undefined in post-payment flow)
  const avgOrderValue = businessMetrics?.averageOrderValue || undefined;

  // ✅ CRITICAL: Only calculate NET profit if we have ACTUAL net profit margin
  // Do NOT use gross profit margin as fallback - they are fundamentally different:
  // - Gross Profit = Revenue - COGS (before operating expenses)
  // - Net Profit = Revenue - COGS - Operating Expenses (after all costs)
  // Using gross margin for "Net Profit" calculations would be semantically incorrect
  const newRevenue = currentRevenue ? currentRevenue * 1.10 : undefined; // 10% increase
  const oldProfit = (currentRevenue && netMargin) ? currentRevenue * netMargin : undefined;
  
  // PRICING STRATEGY: All extra revenue becomes profit (no additional costs)
  const newProfit = (oldProfit && newRevenue && currentRevenue) ? 
    oldProfit + (newRevenue - currentRevenue) : undefined;
  
  // Calculate profit multiplier using ONLY real data - no fake fallbacks
  let profitMultiplier = 'MULTIPLIES'; // powerful generic fallback - no fake percentages
  if (oldProfit && newProfit && oldProfit > 0) {
    // Use REAL data: Calculate actual profit multiplier
    profitMultiplier = metrics.calculateProfitMultiplier(oldProfit, newProfit);
  } else if (currentRevenue && oldProfit && oldProfit > 0) {
    // Use leverage multiplier with REAL profit data: (Revenue Increase Amount) ÷ (Current Profit) * 100
    const revenueIncreaseAmount = currentRevenue * 0.10; // 10% of current revenue
    const profitIncreasePercent = (revenueIncreaseAmount / oldProfit) * 100;
    profitMultiplier = `INCREASES BY ${Math.round(profitIncreasePercent)}%`;
  }
  
  // ✅ LLM GOAL PREPROCESSING: Extract raw goal and clean it for template compatibility
  const rawGoal = businessGoals?.monetaryShortTerm || 
                  goals?.monetary_short_term_goal || 
                  (goals?.target_amount ? `$${(goals.target_amount / 1000000).toFixed(0)}M+ annual revenue goal` : "increase revenue");
  
  const cleanedGoal = await preprocessGoalWithLLM(rawGoal);
  
  return {
    // User info
    // ✅ V920.3 FIX: Add defensive null check for personalInfo (can be undefined in Stage 7→8 progression)
    name: personalInfo?.name || 'there',
    // ✅ V920.2 FIX: profile uses snake_case 'business_name', and add defensive null check
    businessName: profile?.business_name || 'your business',
    
    // Goals - ✅ FIXED: LLM-preprocessed to fix "reach Hit $5M+" → "reach $5M+ target"
    monetaryShortTerm: cleanedGoal || undefined,
    
    // Current metrics
    currentMonthlyRevenue: currentRevenue,
    netProfitMargin: netMargin,
    averageOrderValue: avgOrderValue,
    
    // Calculations
    // ✅ V920.2 FIX: Correct field name is 'profile' not 'businessProfile'
    menuCalculations: formatMenuCalculations(businessData.profile?.menuItems || businessData.menuItems || []),
    revenuePercentage: 10, // Always 10% for simplicity
    newRevenue: newRevenue,
    profitMultiplier: profitMultiplier,
    oldProfit: oldProfit,
    newProfit: newProfit,
    spendingThreshold: avgOrderValue ? Math.round(avgOrderValue + 15) : undefined // For upselling
  };
}

/**
 * Check if an action can be used again based on DRM.
 * Returns true if action has any effectiveness left (DRM > 0).
 */
export function canUseAction(
  actionId: string,
  usageTracker: Record<string, any>,
  userType: 'free' | 'paid'
): boolean {
  // Free users can always use actions
  if (userType === 'free') return true;
  
  const actionData = ACTION_DATABASE[actionId as keyof typeof ACTION_DATABASE];
  if (!actionData) return false;
  
  const usageCount = getActionUsageCount(usageTracker, actionId);
  const drm = calculateDRM(usageCount, actionData.isRepeatable);
  
  return drm > 0;
}

/**
 * Get all available actions for a user.
 * Filters out actions with DRM = 0.
 */
export function getAvailableActions(
  usageTracker: Record<string, any>,
  userType: 'free' | 'paid'
): string[] {
  return Object.keys(ACTION_DATABASE).filter(actionId => 
    canUseAction(actionId, usageTracker, userType)
  );
}

/**
 * Calculate total DRM impact across all actions.
 * Shows how much variety the system is enforcing.
 */
export function calculateTotalDRMImpact(
  usageTracker: Record<string, any>
): { totalReduction: number; affectedActions: number } {
  let totalReduction = 0;
  let affectedActions = 0;
  
  Object.entries(ACTION_DATABASE).forEach(([actionId, actionData]) => {
    const usageCount = getActionUsageCount(usageTracker, actionId);
    if (usageCount > 0) {
      const drm = calculateDRM(usageCount, actionData.isRepeatable);
      const reduction = 1 - drm;
      totalReduction += reduction;
      if (reduction > 0) affectedActions++;
    }
  });
  
  return { totalReduction, affectedActions };
}