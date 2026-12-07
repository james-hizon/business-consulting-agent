/**
 * Stage Configuration System
 * 
 * Master configuration for all 16 conversation stages with security validation.
 * Defines stage properties, transitions, requirements, and business rules.
 */

// Import types
import type { StageConfiguration, MandatoryQuestion } from '../types/conversation.d';

// Local enum definition - needed at runtime (can't import from .d.ts file)
enum StageCategory {
  FIXED_PRE_ONBOARDING = 'fixed-pre-onboarding',
  VARIABLE_PRE_ONBOARDING = 'variable-pre-onboarding',
  FIXED_ONBOARDING = 'fixed-onboarding',
  VARIABLE_POST_ONBOARDING = 'variable-post-onboarding',
  FLEXIBLE = 'flexible'
}

// Export for external use
export { StageCategory };

// Configuration constants
const TOTAL_STAGES = 16;
const SUCCESS_GATE_STAGE = '8';
const PAYMENT_GATE_STAGE = '10';
const MAX_INTERRUPTION_DEPTH = 3;

/**
 * Security validation - prevents injection attacks
 */
export function validateStageId(stage: string): void {
  if (!/^(1[0-6]|[1-9])$/.test(stage)) {
    throw new Error(`Invalid stage ID: must be 1-16, received: ${stage}`);
  }
}

/**
 * Complete stage definitions - all 16 stages with transitions and requirements
 */
const STAGE_DEFINITIONS: Record<string, StageConfiguration> = {
  "1": {
    name: "Introduction",
    category: StageCategory.FIXED_PRE_ONBOARDING,
    allowedTransitions: ["2", "14", "15"],
    requiredEntities: ["name", "consentToProceed"],
    description: "Get user's name and establish rapport"
  },
  
  "2": {
    name: "Clarify purpose",
    category: StageCategory.FIXED_PRE_ONBOARDING,
    allowedTransitions: ["3", "14", "15"],
    requiredEntities: [
      // Question 2.1: Purpose 
      "purposeForChatting", "helpNeeded",
      // Question 2.2: Business basics 
      "businessName", "businessType", "businessLocation", "numberOfStores",
      // Question 2.3: Role confirmation 
      "isOwnerOperator", "roleInBusiness",
      // Question 2.4: Financial overview (critical for calculations)
      // V1119: Use annualRevenue/annualNetProfit instead of revenue2024/profit2024
      "foundingDate", "annualRevenue", "annualNetProfit", "grossProfitMargin", "netProfitMargin", "currentMonthlyRevenue",
      // Question 2.5: Goals
      "monetaryShortTermGoal", "monetaryLongTermGoal", "ultimatePersonalGoal",
      // Question 2.6: Customer demographics
      "customerAgeRange", "customerIncomeLevel", "customerTypes",
      // Question 2.7: Revenue model
      "averageFoodItemPrice", "mostExpensiveItem", "averageOrderValue",
      "dineInPercentage", "takeoutPercentage", "deliveryPercentage", "popularItemPrices", "revenueContribution",
      // Question 2.8: Customer acquisition
      "organicReviewsPercentage", "organicReviewsCount", "organicRating",
      "wordOfMouthPercentage", "paidAdsPercentage", "affiliatesPercentage", "communityEventsPercentage", "otherAcquisitionChannels",
      // Question 2.9: Customer volume
      "maxCapacity", "daysOpenPerWeek", "ordersPerDay", "newCustomersPerDay", "returningCustomersPerDay",
      "weekdayCustomers", "weekendCustomers", "newCustomersLastMonth"
    ],
    mandatoryQuestions: [
      { id: "purposeForChatting", text: "What's your purpose for chatting with me today?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "businessName", text: "What's the name of your business?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "businessType", text: "What does your business do?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "businessLocation", text: "Where is your business located?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "numberOfStores", text: "How many stores do you have?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "isOwnerOperator", text: "Are you the owner of the business?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "businessOverview", text: "Give me an overview of your business (founding date, 2024 revenue, profit, margins)", required: true, answered: false, answerQuality: "insufficient" },
      { id: "businessGoals", text: "What are your monetary short-term, long-term, and ultimate personal goals?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "customerDemographics", text: "Who do you serve (age range, income, customer types)?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "revenueModel", text: "How do you make money (pricing, order values, dine-in vs takeout vs delivery)?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "customerAcquisition", text: "How do you get new customers (organic, word of mouth, ads, etc.)?", required: true, answered: false, answerQuality: "insufficient" },
      { id: "customerVolume", text: "How many customers do you get per day (capacity, new vs returning, weekdays vs weekends)?", required: true, answered: false, answerQuality: "insufficient" }
    ],
    description: "Collect complete business profile through 9 comprehensive questions"
  },

  "3": {
    name: "Label problem",
    category: StageCategory.FIXED_PRE_ONBOARDING,
    allowedTransitions: ["4", "14", "15"],
    requiredEntities: ["biggestProblem"],
    description: "Identify and label the core business problem"
  },

  "4": {
    name: "Overview past pain",
    category: StageCategory.FIXED_PRE_ONBOARDING,
    allowedTransitions: ["5", "14", "15"],
    requiredEntities: ["pastAttempts", "attemptDuration", "attemptResults", "summaryConfirmation"],
    description: "Understand previous efforts and pain points"
  },

  "5": {
    name: "Sell vision",
    category: StageCategory.FIXED_PRE_ONBOARDING,
    allowedTransitions: ["6", "14", "15"],
    requiredEntities: ["commitmentToGoals", "willingnessToChange", "partnershipConfirmation", "businessSupportConfirmation"],
    description: "Establish partnership and commitment to process"
  },

  "6": {
    name: "Analyze business",
    category: StageCategory.VARIABLE_PRE_ONBOARDING,
    allowedTransitions: ["7", "14", "15"],
    requiredEntities: [
      // Customer retention data (Question 6.3)
      "firstTimeCustomers12MonthsAgo", "returningCustomersFromCohort", "ordersPerMonthPerCustomer",
      // Cost data (Question 6.4)
      "directLaborCount", "monthlyDirectLaborCost", "monthlyIngredientCost", "monthlyMaterialCost",
      "monthlyDeliveryCost", "monthlyOverheadCosts", "ownerSalary", "otherFixedCosts",
      // Marketing data (Question 6.5)
      "socialMediaAdsCost", "printedMaterialsCost", "communityEventFees", "websiteAppFees",
      "photographyCost", "otherMarketingCosts", "totalMonthlyMarketingSpend"
    ],
    description: "Collect data needed to calculate all 7 business metrics"
  },

  "7": {
    name: "Present solution",
    category: StageCategory.VARIABLE_PRE_ONBOARDING,
    allowedTransitions: ["8", "14", "15"],
    requiredEntities: ["topPriorityAction", "implementationPlan", "expectedResults"],
    description: "Present top priority action based on metrics"
  },

  "8": {
    name: "Wait for reply",
    category: StageCategory.VARIABLE_PRE_ONBOARDING,
    allowedTransitions: ["6", "9", "14", "15"],
    requiredEntities: ["implementationResults", "successMetrics"],
    isGate: true,
    description: "Success gate - verify measurable improvement before onboarding"
  },

  "9": {
    name: "Payment processing",
    category: StageCategory.FIXED_ONBOARDING,
    allowedTransitions: ["10", "14", "15"],
    requiredEntities: ["paymentIntent", "subscriptionDetails"],
    description: "Process payment for continued service"
  },

  "10": {
    name: "Reinforce decision",
    category: StageCategory.FIXED_ONBOARDING,
    allowedTransitions: ["11", "14", "15"],
    requiredEntities: ["paymentConfirmation", "subscriptionId"],
    isGate: true,
    description: "Payment gate - confirm subscription before post-onboarding"
  },

  "11": {
    name: "Reassess business",
    category: StageCategory.VARIABLE_POST_ONBOARDING,
    allowedTransitions: ["12", "15"],
    requiredEntities: ["updatedMetrics", "progressAssessment"],
    description: "Re-analyze business metrics for paying customers"
  },

  "12": {
    name: "Present solutions",
    category: StageCategory.VARIABLE_POST_ONBOARDING,
    allowedTransitions: ["13", "15"],
    requiredEntities: ["scaledActions", "implementationTimeline"],
    description: "Present 1-10 actions based on trust level"
  },

  "13": {
    name: "Check progress",
    category: StageCategory.VARIABLE_POST_ONBOARDING,
    allowedTransitions: ["11", "15"],
    requiredEntities: ["progressReport", "nextSteps"],
    description: "Continuous improvement loop for paying customers"
  },

  "14": {
    name: "Explain concerns",
    category: StageCategory.FLEXIBLE,
    allowedTransitions: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "15"],
    requiredEntities: ["concernType", "concernResponse", "returnStage"],
    canBeInterruptedBy: [],
    description: "Handle objections - can interrupt any stage 1-13"
  },

  "15": {
    name: "Follow-up",
    category: StageCategory.FLEXIBLE,
    allowedTransitions: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "16"],
    requiredEntities: ["followUpLevel", "followUpMessage", "returnStage"],
    canBeInterruptedBy: [],
    description: "Progressive follow-up - can interrupt any stage"
  },

  "16": {
    name: "End conversation",
    category: StageCategory.FLEXIBLE,
    allowedTransitions: [],
    requiredEntities: ["endReason", "finalMessage"],
    canBeInterruptedBy: [],
    description: "Final stage - conversation ended"
  }
};

/**
 * Get complete stage configuration with security validation
 */
export function getStageConfiguration(stage: string): StageConfiguration {
  validateStageId(stage);
  
  const config = STAGE_DEFINITIONS[stage];
  if (!config) {
    throw new Error(`Stage configuration not found: ${stage}`);
  }
  
  return config;
}

/**
 * Get stage category for routing logic
 */
export function getStageCategory(stage: string): StageCategory {
  validateStageId(stage);
  
  const config = getStageConfiguration(stage);
  return config.category as StageCategory;
}

/**
 * Get required entities that must be collected before leaving stage
 */
export function getRequiredEntities(stage: string): string[] {
  validateStageId(stage);
  
  const config = getStageConfiguration(stage);
  return config.requiredEntities || [];
}

/**
 * Get mandatory questions for stage (exactly 9 for stage 2, empty for others)
 */
export function getMandatoryQuestions(stage: string): MandatoryQuestion[] {
  validateStageId(stage);
  
  const config = getStageConfiguration(stage);
  return config.mandatoryQuestions || [];
}

/**
 * Check if stage is a gate requiring special validation
 */
export function isGateStage(stage: string): boolean {
  validateStageId(stage);
  
  const config = getStageConfiguration(stage);
  return config.isGate === true;
}

/**
 * Check if current stage can be interrupted by interrupting stage
 */
export function canStageBeInterrupted(currentStage: string, interruptingStage: string): boolean {
  validateStageId(currentStage);
  validateStageId(interruptingStage);
  
  if (interruptingStage === '14') {
    // Stage 14 (concerns) can interrupt stages 1-13 (not 14-16)
    const stageNum = parseInt(currentStage);
    return stageNum >= 1 && stageNum <= 13;
  }
  
  if (interruptingStage === '15') {
    // Stage 15 (follow-up) can interrupt any stage except 16
    return currentStage !== '16';
  }
  
  if (interruptingStage === '16') {
    // Stage 16 (end) cannot interrupt anything - it's a final state
    return false;
  }
  
  return false;
}

/**
 * Get allowed transitions from current stage
 */
export function getAllowedTransitions(stage: string): string[] {
  validateStageId(stage);
  
  const config = getStageConfiguration(stage);
  return config.allowedTransitions || [];
}

/**
 * Validate all stage configurations for system integrity
 */
export function validateAllStageConfigurations(): { isValid: boolean; errors: string[] } {
  const errors: string[] = [];
  
  try {
    // Check all stages 1-16 exist
    for (let i = 1; i <= TOTAL_STAGES; i++) {
      const stage = i.toString();
      const config = STAGE_DEFINITIONS[stage];
      
      if (!config) {
        errors.push(`Stage ${stage} configuration missing`);
        continue;
      }
      
      // Validate required fields
      if (!config.name || !config.category || !config.description) {
        errors.push(`Stage ${stage} missing required fields`);
      }
      
      // Validate transitions reference valid stages
      if (config.allowedTransitions) {
        for (const transition of config.allowedTransitions) {
          if (!/^(1[0-6]|[1-9])$/.test(transition)) {
            errors.push(`Stage ${stage} has invalid transition: ${transition}`);
          }
        }
      }
    }
    
    // Validate stage 2 has exactly 9 mandatory questions
    const stage2Config = STAGE_DEFINITIONS['2'];
    if (!stage2Config.mandatoryQuestions || stage2Config.mandatoryQuestions.length !== 9) {
      errors.push('Stage 2 must have exactly 9 mandatory questions');
    }
    
    // Validate gate stages
    if (!STAGE_DEFINITIONS[SUCCESS_GATE_STAGE]?.isGate) {
      errors.push(`Stage ${SUCCESS_GATE_STAGE} must be marked as gate`);
    }
    if (!STAGE_DEFINITIONS[PAYMENT_GATE_STAGE]?.isGate) {
      errors.push(`Stage ${PAYMENT_GATE_STAGE} must be marked as gate`);
    }
    
    return { isValid: errors.length === 0, errors };
    
  } catch (error) {
    return { 
      isValid: false, 
      errors: [`Configuration validation failed: ${error instanceof Error ? error.message : 'Unknown error'}`] 
    };
  }
}

/**
 * Export constants for external use
 */
export const STAGE_CONFIG_CONSTANTS = {
  TOTAL_STAGES,
  SUCCESS_GATE_STAGE,
  PAYMENT_GATE_STAGE,
  MAX_INTERRUPTION_DEPTH
} as const;