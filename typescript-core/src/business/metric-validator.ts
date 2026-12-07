/**
 * This file checks if business numbers are correct. It makes sure all calculations use valid data.
 */

import { BusinessContext, BusinessMetrics } from '@/types/business-metrics';

/**
 * The result of checking if business data is valid.
 * Tells us if the data is okay and lists any problems found.
 */
export interface ValidationResult {
  isValid: boolean;
  errors: string[];
  warnings: string[];
}

/**
 * A rule that defines how to check one type of business number.
 * Sets the smallest and biggest allowed values and how to format it.
 */
export interface ValidationRule {
  min: number;
  max: number;
  type: 'currency' | 'percentage' | 'count' | 'ratio';
  precision: number;
}

/**
 * Rules that define the allowed ranges for each business metric.
 * Each rule says the minimum and maximum values that make sense.
 */
const VALIDATION_RULES: Record<string, ValidationRule> = {
  revenue: { min: 0, max: 10000000, type: 'currency', precision: 2 },
  customerCount: { min: 0, max: 1000000, type: 'count', precision: 0 },
  avgOrderValue: { min: 5, max: 500, type: 'currency', precision: 2 },
  operatingDays: { min: 1, max: 31, type: 'count', precision: 0 },
  churnRate: { min: 0, max: 100, type: 'percentage', precision: 2 },
  grossProfitMargin: { min: 0, max: 100, type: 'percentage', precision: 2 },
  ltgp: { min: -100000, max: 100000, type: 'currency', precision: 2 }, // Allow negative for unprofitable businesses
  cac: { min: 0, max: 10000, type: 'currency', precision: 2 },
  ltgpCacRatio: { min: -1000, max: 1000, type: 'ratio', precision: 1 }, // Allow negative for unprofitable businesses
  salesVelocity: { min: 0, max: 100000, type: 'count', precision: 0 },
  lifetimeValue: { min: 0, max: 1000000, type: 'currency', precision: 2 },
  customerLifetimeMonths: { min: 1, max: 1200, type: 'count', precision: 1 },
};

/**
 * Checks if the numbers a user gives us are real numbers and not text or errors.
 */
export function validateInputs(data: Partial<BusinessContext>): ValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];

  // Required fields validation
  const requiredFields = ['revenue', 'customerCount', 'avgOrderValue'];
  for (const field of requiredFields) {
    if (data[field as keyof BusinessContext] === undefined || data[field as keyof BusinessContext] === null) {
      errors.push(`Missing required field: ${field}`);
    }
  }

  // Value range validation
  if (data.revenue !== undefined && data.revenue !== null && data.revenue < 0) {
    errors.push('Revenue cannot be negative');
  }
  
  if (data.customerCount !== undefined && data.customerCount !== null && data.customerCount < 0) {
    errors.push('Customer count cannot be negative');
  }

  if (data.avgOrderValue !== undefined && data.avgOrderValue !== null) {
    const rule = VALIDATION_RULES.avgOrderValue;
    if (data.avgOrderValue < rule.min) {
      errors.push(`Average order value must be at least $${rule.min}`);
    }
    if (data.avgOrderValue > rule.max) {
      warnings.push(`Average order value of $${data.avgOrderValue} seems unusually high`);
    }
  }

  if (data.operatingDays !== undefined && data.operatingDays !== null) {
    const rule = VALIDATION_RULES.operatingDays;
    if (data.operatingDays < rule.min || data.operatingDays > rule.max) {
      errors.push(`Operating days must be between ${rule.min} and ${rule.max}`);
    }
  }

  return {
    isValid: errors.length === 0,
    errors,
    warnings
  };
}

/**
 * Cleans up number inputs by removing extra spaces and converting text to numbers safely.
 */
export function sanitizeNumericInput(value: unknown): number {
  if (typeof value === 'number') {
    return value;
  }

  if (typeof value === 'string') {
    // Remove currency symbols, commas, and spaces
    const cleaned = value.replace(/[$,\s]/g, '');
    const parsed = parseFloat(cleaned);
    
    if (isNaN(parsed)) {
      throw new Error(`Cannot parse "${value}" as a number`);
    }
    
    return parsed;
  }

  throw new Error(`Cannot convert ${typeof value} to number`);
}

/**
 * Makes sure calculated business metrics are valid numbers within expected ranges.
 */
export function validateMetricOutput(metric: string, value: number): boolean {
  const rule = VALIDATION_RULES[metric];
  if (!rule) {
    // Unknown metric, allow any value
    return true;
  }

  if (value < rule.min || value > rule.max) {
    return false;
  }

  // Additional validation for specific metrics
  if (rule.type === 'percentage' && (value < 0 || value > 100)) {
    return false;
  }

  return true;
}

/**
 * Turns numbers into pretty text with dollar signs or percentages for display.
 */
export function formatMetricValue(value: number, type: 'currency' | 'percentage' | 'count' | 'ratio' | 'months'): string {
  switch (type) {
    case 'currency':
      return `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    case 'percentage':
      return `${value.toFixed(2)}%`;
    case 'ratio':
      return `${value.toFixed(1)}:1`;
    case 'count':
      return value.toFixed(0);
    case 'months':
      return `${value.toFixed(1)} months`;
    default:
      return value.toString();
  }
}

/**
 * Runs all validation checks on a complete set of business metrics at once.
 */
export function validateBusinessMetrics(metrics: Partial<BusinessMetrics>): ValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];

  for (const [key, value] of Object.entries(metrics)) {
    if (value !== undefined && value !== null && typeof value === 'number') {
      if (!validateMetricOutput(key, value)) {
        const rule = VALIDATION_RULES[key];
        if (rule) {
          errors.push(`${key} value ${value} is outside valid range [${rule.min}, ${rule.max}]`);
        }
      }
    }
  }

  return {
    isValid: errors.length === 0,
    errors,
    warnings
  };
}