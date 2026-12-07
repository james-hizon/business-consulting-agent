/**
 * 10-action database with DRM settings and business logic metadata
 * This defines which actions are repeatable vs one-time and their business impact
 */

export interface ActionMetadata {
  actionId: string;
  name: string;
  category: 'REVENUE_DIRECT' | 'CUSTOMER_RETENTION' | 'MARKETING' | 'OPERATIONS';
  priority: number; // Priority order (1=highest, 10=lowest) - determines action sequence
  isRepeatable: boolean;
  baseRevenueImpact: number;
  skillSpecific?: string; // For daily training actions
}

// The 10-action database (daily training now integrated as steps in main actions)
export const ACTION_DATABASE: Record<string, ActionMetadata> = {
  // PRE-ONBOARDING ACTION (1 ONLY) - Single Action Format for Stage 7 (Free Users)
  // ✅ v836 FIX: Only "increase_menu_pricing" is for pre-onboarding
  // All other actions (2-10) are for POST-ONBOARDING (Stage 12, Paid Users)
  'increase_menu_pricing': {
    actionId: 'increase_menu_pricing',
    name: 'Increase Menu Pricing',
    category: 'REVENUE_DIRECT',
    priority: 1, // Highest priority - immediate revenue impact
    isRepeatable: true, // Can be repeated with DRM diminishing returns
    baseRevenueImpact: 10 // ✅ VALIDATED v845: 10% is business strategy target (NRA 2024: 47% increased prices avg 27.2%, but volume loss reduces net gain to 1.4-2%)
  },

  // POST-ONBOARDING ACTIONS (2-10) - Multiple Action Format for Stage 12 (Paid Users)
  // ✅ v836 FIX: Actions 2-5 previously labeled "pre-onboarding" are actually post-onboarding
  // Only action 1 (increase_menu_pricing) is for pre-onboarding Stage 7
  'pair_menu_items': {
    actionId: 'pair_menu_items',
    name: 'Pair Menu Items',
    category: 'REVENUE_DIRECT',
    priority: 2, // Second priority - leverage menu for revenue
    isRepeatable: false, // One-time menu restructuring
    baseRevenueImpact: 12 // ✅ VALIDATED v845: Aaron Allen study 10-15% profit increase, The Brasserie case study 15% revenue per table
  },

  'create_drink_specials': {
    actionId: 'create_drink_specials',
    name: 'Create Drink Specials',
    category: 'REVENUE_DIRECT',
    priority: 3, // Third priority - high-margin revenue
    isRepeatable: false, // One-time special creation setup
    baseRevenueImpact: 15 // ✅ VALIDATED v845: NRA research - beverages = 80% of gross profit, 75-85% margins, happy hour = 60.5% weekly revenue
  },

  'rotate_menu_items': {
    actionId: 'rotate_menu_items',
    name: 'Rotate Menu Items',
    category: 'CUSTOMER_RETENTION',
    priority: 8, // Eighth priority - adds variety
    isRepeatable: false, // One-time rotation system setup
    baseRevenueImpact: 12 // ✅ UPDATED v845: LTOs boost sales 20-25% (Datassential 2024), conservative 12% for small restaurants
  },

  'improve_food_quality': {
    actionId: 'improve_food_quality',
    name: 'Improve Food Quality',
    category: 'CUSTOMER_RETENTION',
    priority: 7, // Seventh priority - improve what you're selling
    isRepeatable: false, // One-time quality system implementation
    baseRevenueImpact: 18 // ✅ VALIDATED v845: 5% retention increase = 25% profit increase (Bain & Company), 70% first-timers never return, quality critical
  },

  'reorder_menu': {
    actionId: 'reorder_menu',
    name: 'Reorder Your Menu',
    category: 'REVENUE_DIRECT',
    priority: 4, // Fourth priority - optimize menu layout (force multiplier)
    isRepeatable: false, // One-time menu reorganization
    baseRevenueImpact: 10 // ✅ UPDATED v845: Menu engineering increases profits 15%+, strategic placement up to 35%, conservative 10%
  },

  'train_staff_creating_returning_customers': {
    actionId: 'train_staff_creating_returning_customers',
    name: 'Train Staff to Create Returning Customers',
    category: 'CUSTOMER_RETENTION',
    priority: 5, // Fifth priority - initial retention training
    isRepeatable: false, // One-time training system setup
    baseRevenueImpact: 14 // ✅ VALIDATED v845: 60% of revenue from repeat guests (Olo), loyalty members visit 20% more + spend 20% higher per visit
  },

  'train_staff_upselling': {
    actionId: 'train_staff_upselling',
    name: 'Train Staff in Upselling',
    category: 'REVENUE_DIRECT',
    priority: 6, // Sixth priority - initial upselling training
    isRepeatable: false, // One-time upselling system setup
    baseRevenueImpact: 16 // ✅ VALIDATED v845: Toast POS 10-15% per table increase, complete meal orders 47% higher check
  },

// DEPRECATED: Replaced by more specific training actions (creating_returning_customers and upselling)
  // 'daily_staff_training_customer_service_excellence': {
  //   actionId: 'daily_staff_training_customer_service_excellence',
  //   name: 'Daily Staff Training on Customer Service Excellence',
  //   category: 'CUSTOMER_RETENTION',
  //   priority: 99, // Removed from active rotation
  //   isRepeatable: true,
  //   baseRevenueImpact: 3,
  //   skillSpecific: 'customer_service_excellence'
  // },

  'market_social_media': {
    actionId: 'market_social_media',
    name: 'Market on Social Media',
    category: 'MARKETING',
    priority: 9, // Ninth priority - acquisition after foundation is solid
    isRepeatable: false, // One-time social media system setup
    baseRevenueImpact: 10 // ✅ VALIDATED v845: Deloitte Digital 2025 - 9.9% average B2C revenue increase from social media
  },

  'optimize_google_business_profile': {
    actionId: 'optimize_google_business_profile',
    name: 'Optimize Google Business Profile',
    category: 'MARKETING',
    priority: 10, // Tenth priority - lowest-cost acquisition
    isRepeatable: false, // One-time profile optimization
    baseRevenueImpact: 15 // ✅ Free organic visibility reduces CAC to near-zero for local searches (46% of Google searches are local)
  }
};

// Helper functions for DRM logic
export function isRepeatableAction(actionId: string): boolean {
  const metadata = ACTION_DATABASE[actionId];
  return metadata ? metadata.isRepeatable : false;
}

export function getActionMetadata(actionId: string): ActionMetadata | null {
  return ACTION_DATABASE[actionId] || null;
}

export function getActionsByCategory(category: ActionMetadata['category']): ActionMetadata[] {
  return Object.values(ACTION_DATABASE).filter(action => action.category === category);
}

export function getRepeatableActions(): ActionMetadata[] {
  return Object.values(ACTION_DATABASE).filter(action => action.isRepeatable);
}

export function getOneTimeActions(): ActionMetadata[] {
  return Object.values(ACTION_DATABASE).filter(action => !action.isRepeatable);
}