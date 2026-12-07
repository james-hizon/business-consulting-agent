// Response Generation Types

export interface HardcodeResponse {
  responseId: string;
  stage: string;
  turnNumber: number;
  hardcodeType: 'exact' | 'mixed' | 'think';
  content: string;
  variables?: string[];
  validation: ResponseValidation;
}

export interface ExactHardcode {
  responseId: string;
  stage: string;
  turnNumber: number;
  text: string;
  characterCount: number;
  checksum: string;
}

export interface MixedHardcode {
  responseId: string;
  stage: string;
  turnNumber: number;
  template: string;
  parts: TemplatePart[];
  requiredVariables: string[];
  validationRules: Record<string, ValidationRule>;
}

export interface TemplatePart {
  type: 'hardcode' | 'variable';
  content: string;
  placeholder?: string;
  required: boolean;
  order: number;
}

export interface ThinkOnYourOwn {
  responseId: string;
  stage: string;
  context: ConversationContext;
  strategy: 'acknowledge-associate-redirect' | 'dynamic-analysis' | 'follow-up-progression';
  guidelines: string[];
  requiredElements: string[];
  toneRequirements: string[];
}

export interface ResponseValidation {
  isValid: boolean;
  errors: string[];
  warnings: string[];
  characterMatch?: boolean;
  variablesComplete?: boolean;
  contextRelevant?: boolean;
  toneAppropriate?: boolean;
}

export interface ValidationRule {
  field: string;
  type: 'string' | 'number' | 'email' | 'currency';
  required: boolean;
  minLength?: number;
  maxLength?: number;
  pattern?: RegExp;
  validator?: (value: any) => boolean;
}

export interface DynamicResponseContext {
  concernType?: 'privacy' | 'time' | 'price' | 'skepticism' | 'data-sharing';
  followUpNumber?: number;
  endReason?: 'non-target' | 'opt-out' | 'no-response' | 'cancellation';
  urgencyLevel: 'low' | 'medium' | 'high' | 'critical';
  personalContext: {
    name: string;
    businessName: string;
    goals: string[];
    problems: string[];
    previousAttempts: string[];
  };
}

// PR #5A1: Core AI Infrastructure Layer Types

// 5-Section FullThinkContext (Simplified - Claude handles personalization via prompts)
export interface FullThinkContext {
  sessionId?: string; // ✅ V1060.8: Optional session identifier for database queries (PR #8 v2)
  personalInfo: PersonalInfo;
  businessData: BusinessData;
  problemContext: ProblemContext;
  calculatedData: CalculatedData;
  conversationContext: ConversationContext;
  conversationState?: any; // ✅ v720: Contains turn25_calculation_breakdown with formulas
}

export interface PersonalInfo {
  name?: string;
  contactPreferences?: string[];
  communicationStyle?: 'direct' | 'detailed' | 'emotional' | 'analytical';
  timeZone?: string;
  preferredLanguage?: string;
}

// BusinessData - Clean, validated information (what it means)
export interface BusinessData {
  processedMetrics: ProcessedMetrics;   // Clean, validated numbers for calculations
  businessMetrics?: ProcessedMetrics;   // ✅ V1061 Phase 5.1: Stored metrics from Stage 6 (persisted to database)
  businessProfile: BusinessProfile;    // Derived business characteristics
  profile?: {                           // ✅ V920.2: Runtime profile structure (snake_case)
    business_name?: string | null;
    business_type?: string | null;
    business_location?: string | null;
    founding_date?: string | null;
    menuItems?: MenuItem[];
  };
  operationalData: OperationalData;     // Hours, staff, capacity, constraints
  customerDemographics: CustomerDemographics; // Customer analysis
  businessGoals: BusinessGoals;         // Short-term, long-term, and personal goals
  goals?: {                             // Alternative goals structure (runtime format)
    timeline?: string;
    primary_goal?: string;
    target_amount?: number;
    monetary_short_term_goal?: string;
    ultimate_personal_goal?: string;
    monetary_long_term_goal?: string;
  };
  dynamicEntities?: Record<string, DynamicEntity[]>; // Auto-detected business information
  menuItems?: MenuItem[];               // Menu items for price increase calculations
}

export interface ProcessedMetrics {
  // Basic Revenue Metrics
  revenue?: number;
  currentMonthlyRevenue?: number;
  annualRevenue2024?: number;
  // V1119: Removed profit2024, use annual_net_profit
  grossProfitMargin?: number;
  netProfitMargin?: number;
  
  // Customer Metrics
  customerCount?: number;
  averageOrderValue?: number;
  newCustomersLastMonth?: number;
  returningCustomersPerDay?: number;
  newCustomersPerDay?: number;
  totalCustomersPerDay?: number;
  
  // Operational Metrics
  churnRate?: number;
  monthlyRetentionRate?: number;
  customerLifetimeMonths?: number;
  customerAcquisitionCost?: number;
  lifetimeGrossProfit?: number;
  ltgpCacRatio?: number; // Fixed: was ltgpToCacRatio (now matches business-metrics.d.ts)
  salesVelocity?: number;
  
  // Cost Structure (Question 6.4) - Monthly values (v1.x update)
  directLaborCount?: number;
  monthlyDirectLaborCost?: number;    // Renamed from dailyDirectLaborCost (now monthly)
  monthlyIngredientCost?: number;     // Renamed from ingredientCostPerOrder (now monthly)
  monthlyMaterialCost?: number;       // Renamed from materialCostPerOrder (now monthly)
  monthlyDeliveryCost?: number;       // Renamed from deliveryCostPerOrder (now monthly)
  monthlyOverheadCosts?: number;
  ownerSalaryPerMonth?: number;
  otherFixedCosts?: number;

  // ✅ Legacy field aliases (backward compatibility during migration)
  productCostPerOrder?: number;       // Legacy - use monthly costs instead
  dailyDirectLaborCost?: number;      // Legacy alias for monthlyDirectLaborCost
  ingredientCostPerOrder?: number;    // Legacy alias for monthlyIngredientCost
  materialCostPerOrder?: number;      // Legacy alias for monthlyMaterialCost
  deliveryCostPerOrder?: number;      // Legacy alias for monthlyDeliveryCost
  directLaborCostPerDay?: number;     // Legacy alias for monthlyDirectLaborCost
  monthlyOperationalExpenses?: number;
  
  // Marketing Costs (Question 6.5)
  socialMediaAds?: number;
  printedMaterials?: number;
  communityEventFees?: number;
  websiteAppFees?: number;
  photographyForSocialMedia?: number;
  otherMarketingCosts?: number;
  totalMonthlyMarketingCosts?: number;
  
  // Customer Volume (Question 2.9)
  maximumCapacity?: number;
  averageOrdersPerDay?: number;
  weekdayCustomersPerDay?: number;
  weekendCustomersPerDay?: number;
  
  // Retention Metrics (Question 6.3)
  firstTimeCustomers12MonthsAgo?: number;
  returningCustomersFromCohort?: number;
  ordersPerMonthPerCustomer?: number;
  
  lastCalculated?: number;
}

export interface BusinessProfile {
  // Basic Business Info (Question 2.2)
  businessName?: string;
  businessType?: string;
  businessLocation?: string;
  numberOfLocations?: number;
  
  // Ownership & Operations (Question 2.3)
  ownerRole?: string;
  foundingDate?: string;
  employeeCount?: number;
  
  // Market Context
  marketType?: 'urban' | 'suburban' | 'rural';
  competitionLevel?: 'low' | 'medium' | 'high';
  
  // Revenue Model (Question 2.7)
  averageFoodItemPrice?: number;
  mostExpensiveItemPrice?: number;
  dineInPercentage?: number;
  takeoutPercentage?: number;
  deliveryPercentage?: number;
  popularItemPrices?: number[];
  popularItemRevenueContribution?: number[];
  underperformingItems?: string[];
  
  // Customer Acquisition (Question 2.8)
  organicReviewsPercentage?: number;
  googleReviewCount?: number;
  yelpReviewCount?: number;
  instagramReviewCount?: number;
  facebookReviewCount?: number;
  googleRating?: number;
  yelpRating?: number;
  instagramRating?: number;
  facebookRating?: number;
  wordOfMouthPercentage?: number;
  paidAdsPercentage?: number;
  affiliatesPercentage?: number;
  communityEventsPercentage?: number;
  otherAcquisitionChannels?: string[];
  otherAcquisitionPercentages?: number[];
  
  // PR #5A2: Dynamic Menu Items (for price increase calculations)
  menuItems?: MenuItem[];
}

export interface OperationalData {
  // Operating Schedule
  operatingHours?: string;
  operatingDaysPerWeek?: number;
  averageDailyCapacity?: number;
  maximumCapacity?: number;

  // Staffing
  staffingModel?: string;
  directLaborCount?: number;
  totalEmployeeCount?: number;

  // Service Model
  handlesDeliveryFees?: boolean;
  monthlyDeliveryCost?: number;        // Renamed from deliveryCostPerOrder (now monthly)
  deliveryCostPerOrder?: number;       // Legacy alias

  // Cost Centers
  primaryCostCenters?: string[];
  monthlyRent?: number;
  monthlyUtilities?: number;
  monthlyInsurance?: number;
  monthlyLicenses?: number;
  monthlySoftwareSubscriptions?: number;
}

export interface ProblemContext {
  primaryChallenges?: string[];
  painPoints?: string[];
  urgencyLevel?: 'low' | 'medium' | 'high' | 'critical';
  previousAttempts?: string[];
  desiredOutcomes?: string[];
}

export interface CalculatedData {
  businessMetrics?: any; // From existing BusinessMetrics type
  priorityAction?: any;   // From existing PriorityAction type
  calculationHistory?: CalculationSnapshot[];
  metricTrends?: MetricTrendData[];
}

export interface CalculationSnapshot {
  timestamp: number;
  metrics: any; // BusinessMetrics
  stage: string;
  calculationId: string;
}

export interface MetricTrendData {
  metric: string;
  values: number[];
  timestamps: number[];
  trend: 'improving' | 'stable' | 'declining';
}

export interface ConversationContext {
  currentStage: string;
  stageHistory: string[];
  conversationStartTime: number;
  totalMessages: number;
  lastInteraction: number;
  conversationPhase: 'introduction' | 'discovery' | 'analysis' | 'implementation' | 'results';
  // DELETED: actionUsageTracker - replaced by paired_action_count for daily training actions only
  storedData?: Record<string, any>; // For dynamic data storage during conversation
  sessionId?: string; // ✅ NEW: Session ID for priority action storage and Stage 8 tracking
}


// Customer Demographics (Question 2.6)
export interface CustomerDemographics {
  customerTypes?: string[];
  ageRanges?: string[];
  incomeLevel?: 'low' | 'mid' | 'high' | 'low-to-mid' | 'mid-to-high' | 'low-to-high';
  customerBehaviors?: string[];
  otherDemographicNotes?: string[];
}

// Business Goals (Question 2.5)
export interface BusinessGoals {
  monetaryShortTerm?: string;
  monetaryLongTerm?: string;
  personalUltimate?: string;
  targetAnnualRevenue?: number;
  targetTimeframe?: string;
}

// Dynamic Entity Interface (for auto-detected business information)
export interface DynamicEntity {
  id: string;
  category: string;
  data: Record<string, any>;
  confidence: number;
  extractedFrom: string; // original user message
  timestamp: number;
}

// Popup Data Interface (for functionality - not stored in FullThinkContext)
export interface PopupData {
  responses: Record<string, string | number | boolean | null>;
  formType: string;
  submissionTime: number;
  stage: string;
}

// Think Types for PR #5A1
export enum ThinkOnYourOwnType {
  EXPLAIN_CONCERNS = 'explain-concerns',
  FOLLOW_UP = 'follow-up',
  BUSINESS_CALCULATIONS = 'business-calculations',
  TOP_PRIORITY_ACTION = 'top-priority-action'
}

export interface QualityAssessment {
  accuracy: number;           // Business data usage correctness (0-10)
  relevance: number;          // Contextual appropriateness to situation (0-10)
  completeness: number;       // Required elements included in response (0-10)
  personalization: number;    // User-specific customization level (0-10)
  businessLogic: number;      // Sound methodology and advice quality (0-10)
  safety: number;            // Appropriate and safe recommendations (0-10)
  overallScore: number;      // Calculated composite quality score
  shouldRetry: boolean;      // Meets quality threshold for Think Type
  requiredThreshold: number; // Minimum score required for this Think Type
  dimensionsChecked: string[]; // Which dimensions were evaluated
}

export interface ThinkClassification {
  type: ThinkOnYourOwnType;
  confidence: number;
  reasoning: string;
  alternativeTypes?: ThinkOnYourOwnType[];
}

export interface ThinkResponse {
  content: string;
  type: ThinkOnYourOwnType;
  qualityScore: number;
  fallbackLevel: 'sonnet-45' | 'sonnet-4' | 'haiku' | 'template';
  processingTime: number;
  contextUsed: Partial<FullThinkContext>;
}

export interface ConversationResponse {
  response: string;
  hadThinkEnhancement: boolean;
  qualityScore: number;
  thinkType?: ThinkOnYourOwnType;
  fallbackLevel: 'sonnet-45' | 'sonnet-4' | 'haiku' | 'template';
  processingTime: number;
}

// PR #5A2: DRM System Types - ActionUsageTracker removed in PR #8 (replaced with paired_action_count)

export interface MenuItem {
  name: string;
  price: number;
}

export interface TemplateVariables {
  // Direct mapping from FullThinkContext
  name?: string;                        // PersonalInfo.name
  businessName?: string;                // BusinessData.businessProfile.businessName
  monetaryShortTerm?: string;           // BusinessData.businessGoals.monetaryShortTerm
  currentMonthlyRevenue?: number;       // BusinessData.processedMetrics.currentMonthlyRevenue
  netProfitMargin?: number;             // BusinessData.processedMetrics.netProfitMargin
  averageOrderValue?: number;           // BusinessData.processedMetrics.averageOrderValue
  
  // Calculated/formatted values (derived from FullThinkContext)
  menuCalculations: string;             // Formatted string of menu items with 10% increases
  revenuePercentage: number;            // Always 10% for price increases
  newRevenue?: number;                  // currentMonthlyRevenue * 1.10 (null if no revenue data)
  profitMultiplier: string;             // "DOUBLES", "TRIPLES", etc. (formatted)
  oldProfit?: number;                   // currentMonthlyRevenue * netProfitMargin (null if no data)
  newProfit?: number;                   // calculated based on price increase impact (null if no data)
  spendingThreshold?: number;           // averageOrderValue + 10-20 (for upselling)
}

export interface ActionTemplate {
  actionId: string;
  customizableOpening: string;
  hardcodedSteps: string;
}

export interface DRMCalculationResult {
  multiplier: number;
  usageCount: number;
  actionType: 'repeatable' | 'one-time';
  skillSpecific?: string;
}