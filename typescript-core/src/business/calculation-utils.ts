/**
 * Helper functions for business metric calculations to reduce code repetition.
 */

import { CalculationStep } from '../types/business-metrics';

/**
 * Creates a standardized calculation step with consistent formatting.
 * Generates the explanation automatically from inputs and output.
 */
export function createCalculationStep(
  description: string,
  formula: string,
  inputs: Record<string, number>,
  output: number,
  customExplanation?: string
): CalculationStep {
  const explanation = customExplanation || generateExplanation(inputs, output);
  
  return {
    description,
    formula,
    inputs,
    output,
    explanation
  };
}

/**
 * Generates a human-readable explanation from calculation inputs and output.
 * Creates explanations like "$100 + $200 = $300" or "15 ÷ 3 = 5".
 */
function generateExplanation(inputs: Record<string, number>, output: number): string {
  const values = Object.values(inputs);
  const keys = Object.keys(inputs);
  
  if (values.length === 1) {
    return `${formatValue(values[0])} = ${formatValue(output)}`;
  } else if (values.length === 2) {
    return `${formatValue(values[0])} and ${formatValue(values[1])} = ${formatValue(output)}`;
  } else {
    const formattedInputs = keys.map((key, index) => `${key}: ${formatValue(values[index])}`).join(', ');
    return `${formattedInputs} = ${formatValue(output)}`;
  }
}

/**
 * Formats numeric values for display in explanations.
 * Adds dollar signs for currency, keeps numbers clean.
 */
function formatValue(value: number): string {
  if (value >= 1000) {
    return `$${value.toLocaleString()}`;
  } else if (value < 1 && value > 0) {
    return value.toFixed(2);
  } else {
    return value.toString();
  }
}

/**
 * Ensures customer counts are always whole numbers.
 * No fractional customers allowed in our calculations.
 */
export function roundCustomerCount(count: number): number {
  return Math.round(count);
}