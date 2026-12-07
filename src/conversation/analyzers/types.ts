// Shared types for all stage analyzers

import { ConversationSession as BaseConversationSession, ConversationMessage as BaseConversationMessage } from '../../types/conversation';

// Use the schema-accurate ConversationSession from main types
export interface ConversationSession extends BaseConversationSession {
  // Enhanced concern and depth tracking (additional fields for analyzer system)
  conversationDepth?: number;
  maxDepthReached?: number;
  trustLevel?: number; // 0-10 scale
  emotionalState?: 'guarded' | 'curious' | 'engaged' | 'trusting' | 'committed';
  
  // Concern thread tracking
  concernThreads?: ConcernThread[];
  activeConcerns?: Concern[];
  resolvedConcerns?: Concern[];
  
  // Insights discovered during conversation
  insightsDiscovered?: ConversationInsight[];
  
  // Partial progress tracking
  partialProgress?: {
    stageId: string;
    turnId: string;
    extractedFields: Record<string, any>;
    missingFields: string[];
    timestamp: number;
  };
  
  // Current turn context (additional helper fields)
  currentTurnId?: string;
  currentStageNum?: number;

  // Progressive retry tracking (for LLM validation failures)
  current_concern_retries?: number;
  previous_concern_message?: string;
}

export interface ConcernThread {
  id: string;
  startDepth: number;
  concerns: ConcernNode[];
  resolved: boolean;
  insightsUnlocked: string[];
  startTimestamp: number;
  endTimestamp?: number;
}

export interface ConcernNode {
  depth: number;
  concern: string;
  underlyingIssue?: string;
  response: string;
  userReaction?: string;
  ledToNextConcern?: string;
  timestamp: number;
}

export interface ConversationInsight {
  id: string;
  discovery: string;
  businessImpact: string;
  uncoveredAtDepth: number;
  trustPointsEarned: number;
  category: 'pain_point' | 'past_failure' | 'hidden_goal' | 'decision_factor' | 'emotional_driver' | 'business_metric';
  timestamp: number;
}

export interface AnalysisResult {
  extractedData: {
    [key: string]: any;
    originalText: string;
    messageType: 'normal' | 'concern' | 'concern_resolved' | 'mixed' | 'partial' | 'off_topic' | 'other' | 'contextual_question' | 'acknowledgment' | 'payment_redirect';
    analysisMethod: 'llm' | 'concern_detection' | 'regex_fallback' | 'no_match' | 'llm_with_guide' | 'error' | 'database_first' | 'database_stored' | 'awaiting_form' | 'llm_role_detection' | 'no_role_detected' | 'awaiting_remaining_forms' | 'payment_intent_detection' | 'concern_limit' | 'mvp_auto_advance' | 'binary_classifier' | 'binary_classifier_error' | 'error_fallback' | 'llm_failure_fallback' | 'pattern_match' | 'regex_pattern' | 'stage_2_complete_advancement' | 'llm+orchestrator';
    
    // Enhanced analysis fields
    // NOTE: concernType is DEPRECATED for Stage 7/8 (binary classification only: messageType = 'concern' | 'normal')
    // concernType is ONLY used by Stage 6 for metric-specific concern classification
    // Stage 7/8: Use messageType = 'concern' | 'normal' and let LLM understand concern context from user message
    concernType?:
      | 'action_step_breakdown'
      | 'action_selection_normal'
      | 'action_selection_mismatch'
      | 'disagreement'
      | 'general'
      // Phase 2: Celebration-specific concern types (ONLY used when lastInteractionType === 'celebration_question')
      | 'celebration_rejection'
      | 'celebration_skeptical'
      | 'celebration_cost_concern'
      | 'celebration_uncertain';
    concernResolved?: boolean;
    missingRequiredFields?: string[];
    allRequiredDataCollected?: boolean;
    canAdvanceTurn?: boolean;
    
    // Response handling
    concernResponse?: string;
    suggestedResponse?: string;
    
    // Legacy fields (preserved for backward compatibility)
    partialSnapshot?: Record<string, any>;
    missingFields?: string[];
    concerns?: Concern[];
    trustSignals?: TrustSignals;
    emotionalShift?: string;
    dataUsedInResponse?: string[];
    insightUnlocked?: string;
  };
  classification: {
    intent: string;
    confidence: number;
    triggersStageProgression: boolean;
    nextTurn?: number | null;
    nextStage?: string;
    reasoning: string;
  };
  confidence: number;
}

export interface Concern {
  type: string;
  description: string;
  underlyingFear: string;
  severity: 'low' | 'medium' | 'high' | 'blocker';
  personalizedResponse: string;
}

export interface TrustSignals {
  positive: string[];
  negative: string[];
}

export interface OffTopicElement {
  content: string;
  briefAcknowledgment: string;
}

export interface DataCompleteness {
  fieldsFound: string[];
  fieldsMissing: string[];
  hasAllRequiredData: boolean;
}

// Use the schema-accurate ConversationMessage from main types
export interface ConversationMessage extends BaseConversationMessage {
  // Additional fields for backward compatibility if needed
  turn_number?: number;
  classification?: Record<string, any>;
  form_trigger?: string;
  form_completed?: string;
  processing_time_ms?: number;
  created_at?: string;
}