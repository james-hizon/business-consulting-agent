// Business Metrics and Calculation Types

/**
 * PR #8 CLEANUP: Paired action tracking removed
 *
 * Actions #6 (daily_staff_training_creating_returning_customers) and
 * #8 (daily_staff_training_upselling) were deleted in PR #8.
 *
 * This interface is kept for backward compatibility with old database sessions.
 * New sessions will have an empty object: {}
 * Old sessions may still have the deleted action IDs, which are safely ignored.
 */
export interface PairedActionCount {
  [key: string]: number; // Generic counter for backward compatibility
}

export interface BusinessMetrics {
  // ✅ ROOT CAUSE FIX: Allow null values when calculations can't be performed
  churnRate?: number | null;
  grossProfitMargin?: number | null;
  ltgp?: number | null;
  cac?: number | null;
  ltgpCacRatio?: number | null;
  salesVelocity?: number | null;
  lifetimeValue?: number | null;
  customerLifetimeMonths?: number | null;
  hypotheticalMaxRevenue?: number | null;
  hypotheticalMaxCustomers?: number | null;
  // Additional template-required fields
  retentionRate?: number | null;
  monthlyOrders?: number | null;
  averageOrderValue?: number | null;
  revenueGap?: number | null;
  percentageIncrease?: number | null;
  monthlyGrossProfit?: number | null;
  [key: string]: unknown;
}

export interface MetricCalculation {
  metric: string;
  formula: string;
  inputs: Record<string, unknown>;
  steps: CalculationStep[];
  result: number | null; // ✅ ROOT CAUSE FIX: Allow null when calculation can't be performed
  unit: 'currency' | 'percentage' | 'ratio' | 'count' | 'months';
  confidence: number;
  timestamp: number;
}

export interface CalculationStep {
  description: string;
  formula: string;
  inputs: Record<string, unknown>;
  output: number | null; // ✅ ROOT CAUSE FIX: Allow null outputs for incomplete calculations
  explanation: string;
}

export interface PriorityAction {
  action: string;
  actionId?: string;         // Optional action identifier (primary)
  actionKey?: string;        // ✅ V852: Optional action key (alias for consistency)
  expectedImprovement: string;
  steps: string[];
  reasoning: string;
  successMetrics: string[];
  riskMitigation: string[];
  industry: string;
  businessSize: string;
  // Simplified priority-based scoring system fields
  totalScore: number;        // Total score (Priority + Revenue, max 200)
  priorityScore: number;     // Priority score based on action database order (max 100)
  revenueSuccess: number;    // Revenue success score (max 100)
  // V848: DRM tracking fields
  drmMultiplier?: number;    // DRM multiplier applied (0.0-1.0, optional for testing/debugging)
  usageCount?: number;       // Number of times action has been used (optional for tracking)
}

export interface BusinessContext {
  businessName: string | null;
  businessType: string | null;
  revenue: number | null;
  customerCount: number | null;
  avgOrderValue: number | null;
  operatingDays: number | null;
  marketType: string | null;
  competitionLevel: string | null;
}