/**
 * FBI Action Catalog - Complete Runtime Version
 *
 * AUTO-GENERATED from parallel agent consolidation
 * Date: 2026-02-04
 *
 * Provides structured action data for LLM synthesis.
 * Organized by 8-step maturity ladder with business-type-specific methods.
 *
 * USAGE:
 * import { getFBIAction } from '@/business/fbi-action-catalog';
 * const action = getFBIAction('cafe', 1, 1);
 * // Returns action name + alternative methods for cafe at Step 1, Action 1
 */

export interface FBIActionMethod {
  // New format fields (human-readable)
  stepTitle?: string;        // "Step 1: Clear Action Title"
  context?: string;          // "Why this matters and sets up the work"
  subSteps?: string[];       // ["First specific action...", "Second specific action..."]

  // Legacy field (deprecated but preserved during transition)
  description?: string;      // Will be phased out as actions are converted

  // Existing fields
  cost?: string;             // "~$25 (what it's for)"
  timeline?: string;         // "30 days"
}

export interface FBIAction {
  actionNumber: number;
  actionName: string;
  goal: string;
  methods: Record<string, FBIActionMethod[]>;
}

export interface FBIStep {
  step: number;
  track: 'profitability' | 'retention' | 'acquisition' | 'expansion';
  level: 'crisis' | 'basic' | 'optimization' | 'advanced' | 'elite' | 'excellence';
  metricTarget: string;
  actions: FBIAction[];
}

/**
 * Supported business types (13 total)
 */
export type FoodBusinessType =
  | 'cafe'
  | 'pizza_shop'
  | 'food_truck'
  | 'restaurant'
  | 'italian_restaurant'
  | 'fast_food'
  | 'bakery'
  | 'catering'
  | 'bar'
  | 'bbq'
  | 'dessert'
  | 'sandwich_deli'
  | 'other_food';

/**
 * Complete FBI Action Catalog
 * Public sample: every step and action is listed, but method detail is included
 * only for Step 1 (cafe and other_food). The production catalog covers
 * 8 steps × 33 actions × 13 business types.
 */
export const FBI_ACTION_CATALOG: Record<number, FBIStep> = {
  "1": {
    "step": 1,
    "track": "profitability",
    "level": "crisis",
    "metricTarget": "Increase GPM to 50%+",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Increase Menu Prices",
        "goal": "stop bleeding money",
        "methods": {
          "cafe": [
            {
              "stepTitle": "Step 1: Raise Prices on High-Demand Items",
              "context": "Your current prices are below market rate. Customers expect to pay more for quality coffee. This immediate price increase stops cash bleeding without losing customers.",
              "subSteps": [
                "Identify your top 5 best-selling items (lattes, specialty drinks, popular pastries)",
                "Increase prices by 25-30% starting this week (e.g., $4.50 latte → $5.75)",
                "Print new menus with updated prices",
                "Train staff on new pricing (takes 15 minutes before opening)"
              ],
              "cost": "~$50 (menu printing)",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Increase All Coffee Drink Prices",
              "context": "Small incremental price increases add up quickly. Customers won't notice $0.50-1 on a $4-5 latte.",
              "subSteps": [
                "Add $0.50-1 to all coffee drinks starting this week",
                "Update menu boards and POS system (~15 min)",
                "Brief staff on new prices during pre-shift meeting"
              ],
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Gradual Price Rollout",
              "context": "If you're worried about customer pushback, gradual price increases feel less dramatic while still improving margins.",
              "subSteps": [
                "Increase 3 items per week over 2 weeks",
                "Start with least price-sensitive items (specialty drinks, add-ons)",
                "Update menus incrementally",
                "Monitor customer reactions and adjust if needed"
              ],
              "cost": "~$50",
              "timeline": "2 weeks"
            }
          ],
          "other_food": [
            {
              "stepTitle": "Step 1: Raise Prices on High-Margin Items",
              "context": "High-margin items are where you make the most profit. Focus price increases here first to maximize impact while minimizing customer resistance.",
              "subSteps": [
                "Identify highest-margin items (typically drinks, add-ons, specialty items)",
                "Increase prices by 20-30% on these items",
                "Update menus and POS system",
                "Train staff on new pricing before shift"
              ],
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Increase Signature Item Pricing",
              "context": "Signature items are what customers come for. They'll pay more for what they love. Strategic price increases on bestsellers have maximum profit impact.",
              "subSteps": [
                "Add $1-3 to signature items (your bestselling menu items)",
                "Update menu boards and printed menus",
                "Train staff to emphasize quality and popularity of signature items",
                "Monitor customer reactions and adjust if needed"
              ],
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Create Premium Tier Menu",
              "context": "Premium tiers attract customers willing to pay more without alienating budget-conscious diners. This maximizes revenue per customer through choice architecture.",
              "subSteps": [
                "Create premium tier at 25-35% higher pricing (upgraded ingredients, larger portions, or specialty preparation)",
                "Update menus to feature premium options prominently",
                "Train staff to upsell premium items",
                "Update POS with premium tier buttons for easy ordering"
              ],
              "cost": "~$50",
              "timeline": "This week"
            }
          ]
        }
      },
      {
        "actionNumber": 2,
        "actionName": "Remove Low-Margin Items",
        "goal": "cut menu waste",
        "methods": {
          "cafe": [
            {
              "stepTitle": "Step 1: Cut Low-Margin Menu Items",
              "context": "Items with <30% gross profit margin are costing you money. Removing them simplifies operations while improving profitability.",
              "subSteps": [
                "Identify bottom 5 items with <30% GPM (typically complex seasonal drinks with expensive syrups/ingredients)",
                "Remove these items from menu immediately",
                "Print new simplified menus",
                "Train staff to suggest high-margin alternatives when customers ask for removed items"
              ],
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Eliminate Specialty Ingredient Items",
              "context": "Specialty ingredients have high costs, short shelf lives, and require unique suppliers. Cutting them reduces waste and complexity.",
              "subSteps": [
                "Identify food items requiring specialty ingredients (imported cheeses, specialty syrups, rare fruits)",
                "Remove these items from menu",
                "Update menus and staff training",
                "Use freed-up inventory space for high-turnover items"
              ],
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "stepTitle": "Step 1: Simplify Supplier Relationships",
              "context": "Multiple suppliers per item increase administrative overhead and minimum order complexity. Consolidating suppliers improves efficiency.",
              "subSteps": [
                "Review menu items requiring >2 ingredient suppliers",
                "Remove these items from menu",
                "Consolidate to fewer suppliers with better volume discounts",
                "Print updated menus"
              ],
              "cost": "~$50",
              "timeline": "This week"
            }
          ],
          "other_food": [
            {
              "description": "Cut bottom 15% of menu by profitability analysis",
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "description": "Eliminate items with <20 sales per week",
              "cost": "~$50",
              "timeline": "This week"
            },
            {
              "description": "Remove items requiring specialty equipment or ingredients",
              "cost": "~$50",
              "timeline": "This week"
            }
          ]
        }
      },
      {
        "actionNumber": 3,
        "actionName": "Add Processing Fees",
        "goal": "offset credit card costs",
        "methods": {
          "cafe": [
            {
              "stepTitle": "Step 1: Add Processing Fees to Offset Credit Card Costs",
              "context": "Credit card companies take 2-3% of every transaction. These fees eat directly into your profit. By adding processing fees or incentivizing cash, you stop losing money on every sale.",
              "subSteps": [
                "Add 3-4% service fee to all credit card transactions starting this week",
                "Implement $0.50 small order fee for purchases under $5",
                "Create cash discount program: 5% off for cash payments",
                "Update POS system to automatically apply fees (~15 min setup)",
                "Post clear signage at counter explaining fees (required by law)"
              ],
              "cost": "~$0 (no upfront cost)",
              "timeline": "This week"
            }
          ],
          "other_food": [
            {
              "stepTitle": "Step 1: Add Processing Fees to Offset Credit Card Costs",
              "context": "Credit card companies take 2-3% of every transaction. These fees eat directly into your profit margin. By adding processing fees or incentivizing cash, you stop losing money on every sale.",
              "subSteps": [
                "Add 3-4% service fee on all credit card payments starting this week",
                "Implement minimum order fee: $1-2 for purchases under $10",
                "Create cash discount program: 5% off for cash payments",
                "Update POS system to automatically apply fees and discounts (~15 min setup)",
                "Post clear signage at checkout explaining fees and cash discount (required by law)"
              ],
              "cost": "~$0 (no upfront cost)",
              "timeline": "This week"
            }
          ]
        }
      },
      {
        "actionNumber": 4,
        "actionName": "Charge for Modifications",
        "goal": "monetize customization",
        "methods": {
          "cafe": [
            {
              "stepTitle": "Step 1: Charge for Modifications to Monetize Customization",
              "context": "Customizations cost you extra in labor and ingredients, but most cafes give them away for free. Every alternative milk, extra shot, or premium topping should generate revenue, not eat into your margins.",
              "subSteps": [
                "Charge $0.50-1 for alternative milk (oat, almond, soy) starting this week",
                "Add extra shot/flavor charge: $0.75-1 per addition",
                "Charge for premium toppings (whipped cream, caramel drizzle): $0.50 each",
                "Update POS system with new modification charges (~15 min setup)",
                "Print new menu boards showing upcharge pricing clearly"
              ],
              "cost": "~$25 (menu printing)",
              "timeline": "This week"
            }
          ],
          "other_food": [
            {
              "stepTitle": "Step 1: Charge for Modifications to Monetize Customization",
              "context": "Premium ingredients, extra portions, and special requests all cost you more in ingredients, labor, and complexity. These modifications should generate profit, not erode your margins by giving away customization for free.",
              "subSteps": [
                "Charge $2-4 for premium ingredient substitutions starting this week",
                "Add $1-3 for extra portions or add-ons",
                "Charge $3-5 for customization or special requests beyond standard menu",
                "Update menus with clear upcharge pricing",
                "Train staff to suggest modifications as upsells (10-15 minute meeting)"
              ],
              "cost": "~$50 (menu printing)",
              "timeline": "This week"
            }
          ]
        }
      },
      {
        "actionNumber": 5,
        "actionName": "Menu Engineering/Redesign",
        "goal": "maximize high-margin sales",
        "methods": {
          "cafe": [
            {
              "description": "Highlight high-margin items (specialty drinks, pastries) with visual emphasis",
              "cost": "~$100",
              "timeline": "2 weeks"
            },
            {
              "description": "Bundle combos: Coffee + pastry at slight discount drives volume",
              "cost": "~$100",
              "timeline": "2 weeks"
            },
            {
              "description": "Menu placement: Put 70%+ GPM items top-right (prime real estate)",
              "cost": "~$100",
              "timeline": "2 weeks"
            }
          ],
          "other_food": [
            {
              "description": "Menu analysis: Identify and feature items with 60%+ GPM",
              "cost": "~$100",
              "timeline": "2 weeks"
            },
            {
              "description": "Visual hierarchy: Place high-margin items in prime menu positions",
              "cost": "~$100",
              "timeline": "2 weeks"
            },
            {
              "description": "Bundle strategy: Create combos that optimize overall margins",
              "cost": "~$100",
              "timeline": "2 weeks"
            }
          ]
        }
      }
    ]
  },
  "2": {
    "step": 2,
    "track": "retention",
    "level": "basic",
    "metricTarget": "Reduce churn to 20%",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Loyalty Program",
        "goal": "make customers come back more often",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Staff Recognition & Appreciation",
        "goal": "make customers feel special based on status (new vs. regular)",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Surprise Rewards",
        "goal": "create moments that make customers tell their friends",
        "methods": {}
      }
    ]
  },
  "3": {
    "step": 3,
    "track": "acquisition",
    "level": "basic",
    "metricTarget": "Reach 3:1 LTGP:CAC ratio",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Google Business Profile Optimization",
        "goal": "show up when people search for local businesses near them",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Referral Programs",
        "goal": "turn happy customers into your sales team",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Free Content (Core Four Method 3)",
        "goal": "attract customers by giving away valuable content for free",
        "methods": {}
      },
      {
        "actionNumber": 4,
        "actionName": "Cold Outreach (Core Four Method 2)",
        "goal": "get new customers who don't know you yet",
        "methods": {}
      },
      {
        "actionNumber": 5,
        "actionName": "Warm Outreach (Core Four Method 1)",
        "goal": "get customers from people who already know you",
        "methods": {}
      }
    ]
  },
  "4": {
    "step": 4,
    "track": "profitability",
    "level": "optimization",
    "metricTarget": "Reach 80% GPM",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Simple Upsells",
        "goal": "increase transaction value with \"You can't have X without Y\"",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Menu Upsell Sequence",
        "goal": "guide customers to premium options through Unselling → Prescription → A/B choice",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Bundles/Combo Deals",
        "goal": "increase average ticket with perceived value bundles",
        "methods": {}
      },
      {
        "actionNumber": 4,
        "actionName": "Cross-Sells",
        "goal": "increase purchase frequency by selling complementary products",
        "methods": {}
      },
      {
        "actionNumber": 5,
        "actionName": "Supplier Negotiation",
        "goal": "reduce COGS and increase GPM through better supplier terms",
        "methods": {}
      }
    ]
  },
  "5": {
    "step": 5,
    "track": "retention",
    "level": "advanced",
    "metricTarget": "Reduce churn to 10%",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "VIP Experiences",
        "goal": "create emotional loyalty through exclusive treatment",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Achievement System",
        "goal": "gamify loyalty with visible progress tracking using 3-tier punch cards",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Exclusive Access",
        "goal": "create insider status that cannot be bought elsewhere",
        "methods": {}
      }
    ]
  },
  "6": {
    "step": 6,
    "track": "profitability",
    "level": "elite",
    "metricTarget": "Reach 90% GPM",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Subscription/Recurring Revenue Programs",
        "goal": "build predictable revenue through subscriptions and recurring visits (LIMITED - only recurring-visit models)",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Premium Product Lines",
        "goal": "maximize margins on high-value items",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Dynamic Pricing",
        "goal": "optimize revenue across different times and demand levels",
        "methods": {}
      }
    ]
  },
  "7": {
    "step": 7,
    "track": "retention",
    "level": "elite",
    "metricTarget": "Reduce churn to 2%",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Customer Rescue System (Exit Interviews)",
        "goal": "save leaving customers and learn why they're churning",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Elite Service Training",
        "goal": "create legendary customer experiences that prevent churn",
        "methods": {}
      }
    ]
  },
  "8": {
    "step": 8,
    "track": "expansion",
    "level": "excellence",
    "metricTarget": "Maintain excellence while growing",
    "actions": [
      {
        "actionNumber": 1,
        "actionName": "Business Model Scaling (Two-Stage Model)",
        "goal": "maintain excellence while growing",
        "methods": {}
      },
      {
        "actionNumber": 2,
        "actionName": "Partner/Affiliate Program",
        "goal": "scale acquisition risk-free",
        "methods": {}
      },
      {
        "actionNumber": 3,
        "actionName": "Adjacent Business Lines",
        "goal": "add revenue streams without diluting excellence",
        "methods": {}
      },
      {
        "actionNumber": 4,
        "actionName": "Location Expansion",
        "goal": "replicate proven systems profitably",
        "methods": {}
      },
      {
        "actionNumber": 5,
        "actionName": "Paid Advertising (Core Four Method 4)",
        "goal": "scale customer acquisition systematically",
        "methods": {}
      }
    ]
  }
};

/**
 * Get FBI Action for specific business type, step, and action number
 */
export function getFBIAction(
  businessType: FoodBusinessType,
  step: number,
  actionNumber: number
): FBIAction | null {
  const stepData = FBI_ACTION_CATALOG[step];
  if (!stepData) return null;

  const action = stepData.actions.find(a => a.actionNumber === actionNumber);
  if (!action) return null;

  return action;
}

/**
 * Get alternative methods for specific business type
 * Excludes the first method (default) to avoid duplication in presentation
 */
export function getAlternativeMethods(
  action: FBIAction,
  businessType: FoodBusinessType
): FBIActionMethod[] {
  const allMethods = action.methods[businessType] || [];
  return allMethods.slice(1);
}

/**
 * Get default method for specific business type
 * This is shown in Steps 1-4 of the presentation
 */
export function getDefaultMethod(
  action: FBIAction,
  businessType: FoodBusinessType
): FBIActionMethod | null {
  const allMethods = action.methods[businessType] || [];
  return allMethods[0] || null;
}

/**
 * Format action for LLM prompt injection
 */
export function formatActionForPrompt(
  businessType: FoodBusinessType,
  step: number,
  actionNumber: number
): string | null {
  const action = getFBIAction(businessType, step, actionNumber);
  if (!action) return null;

  const defaultMethod = getDefaultMethod(action, businessType);
  const alternativeMethods = getAlternativeMethods(action, businessType);

  if (!defaultMethod) return null;

  const alternativesList = alternativeMethods
    .map(m => `- ${m.description}`)
    .join('\n');

  return `
<fbi_action>
<action_name>${action.actionName}</action_name>
<goal>The easiest way to ${action.goal} is to ${action.actionName.toLowerCase()}.</goal>

<default_method>
Description: ${defaultMethod.description}
Cost: ${defaultMethod.cost || 'Minimal'}
Timeline: ${defaultMethod.timeline || 'Start this week'}
</default_method>

<alternative_methods>
${alternativesList || 'No additional alternatives'}
</alternative_methods>

<step_target>
${FBI_ACTION_CATALOG[step].metricTarget}
</step_target>
</fbi_action>
`;
}
