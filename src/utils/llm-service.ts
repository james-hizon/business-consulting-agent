/**
 * LLM Service - Handles Claude model calls for different complexity levels
 *
 * Architecture:
 * - Claude Haiku 4.5: Simple information extraction, intent detection
 * - Claude Sonnet 4.6: Complex business calculations, priority actions, success evaluation
 *
 * Uses Anthropic API directly (simpler than Bedrock, no AWS infrastructure needed)
 */

import Anthropic from '@anthropic-ai/sdk';
import { PriorityAction } from '../types/business-metrics';

const client = new Anthropic({
  apiKey: process.env.ANTHROPIC_API_KEY,
});

const MODELS = {
  HAIKU: 'claude-haiku-4-5-20251001',
  SONNET_4: 'claude-sonnet-4-6',
  SONNET_45: 'claude-sonnet-4-6',
} as const;

interface LLMResponse {
  content: string;
  success: boolean;
  error?: string;
  modelUsed?: 'sonnet-45' | 'sonnet-4' | 'haiku';
  fallbackUsed?: boolean;
}

interface LLMRequest {
  prompt: string;
  maxTokens?: number;
  temperature?: number;
  top_p?: number;
  systemPrompt?: string;
}

/**
 * Call Claude Haiku 4.5 for simple information extraction and intent detection
 */
export async function callHaiku(request: LLMRequest): Promise<LLMResponse> {
  const HAIKU_TIMEOUT_MS = 8000;

  try {
    const callPromise = executeHaikuCall(request);
    const timeoutPromise = new Promise<never>((_, reject) => {
      setTimeout(() => reject(new Error('Haiku LLM call timeout')), HAIKU_TIMEOUT_MS);
    });
    return await Promise.race([callPromise, timeoutPromise]);
  } catch (error) {
    console.error('❌ Haiku LLM call failed:', error);
    return {
      content: '',
      success: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

async function executeHaikuCall(request: LLMRequest): Promise<LLMResponse> {
  const messages: Anthropic.MessageParam[] = [
    { role: 'user', content: request.prompt },
  ];

  const response = await client.messages.create({
    model: MODELS.HAIKU,
    max_tokens: request.maxTokens || 1000,
    temperature: request.temperature ?? 0.1,
    ...(request.systemPrompt ? { system: request.systemPrompt } : {}),
    messages,
  });

  const content = response.content[0]?.type === 'text' ? response.content[0].text : '';

  return { content, success: true, modelUsed: 'haiku', fallbackUsed: false };
}

/**
 * Call Claude Sonnet 4.6 for highest quality complex reasoning and analysis
 */
export async function callSonnet45(request: LLMRequest): Promise<LLMResponse> {
  const SONNET_45_TIMEOUT_MS = 30000;

  try {
    const callPromise = executeSonnet45Call(request);
    const timeoutPromise = new Promise<never>((_, reject) => {
      setTimeout(() => reject(new Error('Sonnet 4.6 LLM call timeout')), SONNET_45_TIMEOUT_MS);
    });
    return await Promise.race([callPromise, timeoutPromise]);
  } catch (error) {
    console.error('❌ Sonnet 4.6 LLM call failed:', error);
    return {
      content: '',
      success: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Call Claude Sonnet 4.6 for complex business calculations and reasoning
 */
export async function callSonnet4(request: LLMRequest): Promise<LLMResponse> {
  const SONNET_4_TIMEOUT_MS = 30000;

  try {
    const callPromise = executeSonnet4Call(request);
    const timeoutPromise = new Promise<never>((_, reject) => {
      setTimeout(() => reject(new Error('Sonnet 4 LLM call timeout')), SONNET_4_TIMEOUT_MS);
    });
    return await Promise.race([callPromise, timeoutPromise]);
  } catch (error) {
    console.error('❌ Sonnet 4 LLM call failed:', error);
    return {
      content: '',
      success: false,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

/**
 * Legacy function - now calls Sonnet 4.6 for backward compatibility
 */
export async function callSonnet(request: LLMRequest): Promise<LLMResponse> {
  return callSonnet45(request);
}

async function executeSonnet45Call(request: LLMRequest): Promise<LLMResponse> {
  const messages: Anthropic.MessageParam[] = [
    { role: 'user', content: request.prompt },
  ];

  const response = await client.messages.create({
    model: MODELS.SONNET_45,
    max_tokens: request.maxTokens || 1200,
    temperature: request.temperature ?? 0.3,
    ...(request.systemPrompt ? { system: request.systemPrompt } : {}),
    messages,
  });

  const content = response.content[0]?.type === 'text' ? response.content[0].text : '';

  return { content, success: true, modelUsed: 'sonnet-45', fallbackUsed: false };
}

async function executeSonnet4Call(request: LLMRequest): Promise<LLMResponse> {
  const messages: Anthropic.MessageParam[] = [
    { role: 'user', content: request.prompt },
  ];

  const response = await client.messages.create({
    model: MODELS.SONNET_4,
    max_tokens: request.maxTokens || 1200,
    temperature: request.temperature ?? 0.3,
    ...(request.systemPrompt ? { system: request.systemPrompt } : {}),
    messages,
  });

  const content = response.content[0]?.type === 'text' ? response.content[0].text : '';

  return { content, success: true, modelUsed: 'sonnet-4', fallbackUsed: false };
}

/**
 * Primary LLM function - 2-tier fallback: Sonnet 4.6 → Haiku 4.5
 */
export async function callSonnetWithHaikuFallback(request: LLMRequest): Promise<LLMResponse> {
  const startTime = Date.now();
  console.log('🧠 LLM Call: Sonnet 4.6 → Haiku 4.5 fallback starting...');

  try {
    const sonnetStartTime = Date.now();
    const sonnetResponse = await callSonnet45(request);
    const sonnetDuration = Date.now() - sonnetStartTime;
    console.log(`⏱️ Sonnet 4.6 call took ${sonnetDuration}ms`);

    if (sonnetResponse.success && sonnetResponse.content.trim()) {
      console.log(`✅ Sonnet 4.6 succeeded in ${Date.now() - startTime}ms total`);
      return { ...sonnetResponse, modelUsed: 'sonnet-45', fallbackUsed: false };
    }

    console.log(`⚠️ Sonnet 4.6 failed (${sonnetDuration}ms), falling back to Haiku 4.5...`);
  } catch (error) {
    console.log(`⚠️ Sonnet 4.6 error, falling back to Haiku 4.5:`, error);
  }

  try {
    const haikuStartTime = Date.now();
    const haikuResponse = await callHaiku(request);
    const haikuDuration = Date.now() - haikuStartTime;
    console.log(`⏱️ Haiku 4.5 fallback call took ${haikuDuration}ms`);

    if (haikuResponse.success && haikuResponse.content.trim()) {
      console.log(`✅ Haiku 4.5 fallback succeeded in ${Date.now() - startTime}ms total`);
      return { ...haikuResponse, modelUsed: 'haiku', fallbackUsed: true };
    }

    console.log(`❌ Both tiers failed after ${Date.now() - startTime}ms total`);
    return { content: '', success: false, error: 'Both Sonnet 4.6 and Haiku 4.5 failed', modelUsed: 'haiku', fallbackUsed: true };
  } catch (error) {
    console.error(`❌ Haiku 4.5 fallback also failed after ${Date.now() - startTime}ms:`, error);
    return { content: '', success: false, error: error instanceof Error ? error.message : String(error), modelUsed: 'haiku', fallbackUsed: true };
  }
}

/**
 * Haiku-first 2-tier fallback: Haiku 4.5 → Sonnet 4.6
 */
export async function callHaikuWithSonnetFallback(request: LLMRequest): Promise<LLMResponse> {
  const startTime = Date.now();
  console.log('⚡ LLM Call: Haiku-first 2-tier fallback starting with Claude Haiku 4.5...');

  try {
    const haikuStartTime = Date.now();
    const haikuResponse = await callHaiku(request);
    const haikuDuration = Date.now() - haikuStartTime;
    console.log(`⏱️ Haiku 4.5 call took ${haikuDuration}ms`);

    if (haikuResponse.success && haikuResponse.content.trim()) {
      console.log(`✅ Claude Haiku 4.5 succeeded in ${Date.now() - startTime}ms total`);
      return { ...haikuResponse, modelUsed: 'haiku', fallbackUsed: false };
    }

    console.log(`⚠️ Haiku 4.5 failed (${haikuDuration}ms), falling back to Sonnet 4.6...`);
  } catch (error) {
    console.log(`⚠️ Haiku 4.5 error, falling back to Sonnet 4.6:`, error);
  }

  try {
    const sonnetStartTime = Date.now();
    const sonnetResponse = await callSonnet4(request);
    const sonnetDuration = Date.now() - sonnetStartTime;
    console.log(`⏱️ Sonnet 4.6 fallback call took ${sonnetDuration}ms`);

    if (sonnetResponse.success && sonnetResponse.content.trim()) {
      console.log(`✅ Claude Sonnet 4.6 fallback succeeded in ${Date.now() - startTime}ms total`);
      return { ...sonnetResponse, modelUsed: 'sonnet-4', fallbackUsed: true };
    }

    console.log(`❌ Both Haiku and Sonnet 4.6 failed after ${Date.now() - startTime}ms total`);
    return { content: '', success: false, error: 'Both Haiku 4.5 and Sonnet 4.6 failed', modelUsed: 'sonnet-4', fallbackUsed: true };
  } catch (error) {
    console.error(`❌ Sonnet 4.6 fallback also failed after ${Date.now() - startTime}ms:`, error);
    return { content: '', success: false, error: error instanceof Error ? error.message : String(error), modelUsed: 'sonnet-4', fallbackUsed: true };
  }
}

/**
 * Extract name from user message using Claude Haiku 4.5
 */
export async function extractNameFromMessage(message: string): Promise<string | null> {
  const response = await callHaiku({
    prompt: message,
    systemPrompt: `Extract the person's name from their message. If they provide their name in any format (like "I'm Sarah", "My name is John", "Call me Mike", or just "Sarah"), return only the name. If no name is provided, return "null". Be flexible with formats and languages.`,
    maxTokens: 50,
    temperature: 0.1,
  });

  if (!response.success) return null;

  const extractedName = response.content.trim();
  if (extractedName === 'null' || extractedName === '' || extractedName.length > 50) return null;
  if (/^[a-zA-Z\s]{2,30}$/.test(extractedName)) return extractedName;
  return null;
}

/**
 * Detect user's intent about their results
 */
export async function detectResultIntent(
  userMessage: string,
  priorityAction: PriorityAction
): Promise<'success' | 'failure' | 'unclear'> {
  const response = await callHaiku({
    prompt: `
User was asked to implement this business action:
"${priorityAction.action}"

User's report about their results: "${userMessage}"

Based on their message, are they saying they had SUCCESS or FAILURE with implementing this action?

Look for intent signals like:
- SUCCESS indicators: "it worked", "saw improvement", "revenue went up", "customers increased", "it was successful", "good results"
- FAILURE indicators: "didn't work", "no change", "failed", "didn't help", "made it worse", "no improvement"

Return only one word: "success", "failure", or "unclear"`,
    systemPrompt: "You are detecting user intent about their business results. Don't judge the quality of results - only detect if the USER thinks they succeeded or failed. The user defines their own success criteria.",
    maxTokens: 10,
    temperature: 0.1,
  });

  if (!response.success) return 'unclear';

  const intent = response.content.trim().toLowerCase();
  if (intent.includes('success')) return 'success';
  if (intent.includes('failure')) return 'failure';
  return 'unclear';
}

/**
 * @deprecated Use detectResultIntent instead
 */
export async function evaluateSuccessReport(
  userMessage: string,
  priorityAction: PriorityAction
): Promise<boolean> {
  const intent = await detectResultIntent(userMessage, priorityAction);
  return intent === 'success';
}

/**
 * Extract business information from user responses using Claude Haiku 4.5
 */
export async function extractBusinessInfo(
  message: string,
  expectedFields: string[]
): Promise<Record<string, unknown>> {
  const response = await callHaiku({
    prompt: message,
    systemPrompt: `Extract business information from the user's message. Look for these fields: ${expectedFields.join(', ')}.
Return as JSON with only the fields you can identify. Use null for missing values. Be flexible with formats (e.g., "$5,000/month", "5k monthly", "five thousand per month" all mean currentMonthlyRevenue: 5000).`,
    maxTokens: 200,
    temperature: 0.1,
  });

  if (!response.success) return {};

  try {
    return JSON.parse(response.content);
  } catch {
    return {};
  }
}
