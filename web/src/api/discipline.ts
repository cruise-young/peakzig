import apiClient from './index';
import { toCamelCase } from './utils';

export type DisciplineVerdict = 'pass' | 'warn' | 'block';
export type DisciplineRuleStatus = 'pass' | 'warn' | 'block' | 'skipped';

export type DisciplineProfileSettings = {
  name: string;
  enforcementMode: 'observe' | 'enforce';
  accountEquity?: number | null;
  riskPerTradePct: number;
  maxSinglePositionPct: number;
  maxSectorExposurePct: number;
  maxTotalExposurePct: number;
  minRewardRiskRatio: number;
  maxOpenPositions: number;
  maxDailyNewPositions: number;
  dailyLossLimitR: number;
  weeklyLossLimitR: number;
  drawdownLockR: number;
  allowAveragingDown: boolean;
  stopCanWiden: boolean;
  configCooldownHours: number;
};

export type DisciplineProfileVersion = {
  version: number;
  source: string;
  effectiveAt: string;
  createdAt?: string | null;
  settings: DisciplineProfileSettings;
};

export type DisciplineProfileResponse = {
  policyVersion: string;
  active: DisciplineProfileVersion;
  pending?: DisciplineProfileVersion | null;
};

export type TradeCandidateInput = {
  stockCode: string;
  stockName?: string | null;
  market?: string;
  sector?: string | null;
  action?: string;
  entryPrice?: number | null;
  entryLow?: number | null;
  entryHigh?: number | null;
  stopLoss?: number | null;
  targetPrice?: number | null;
  invalidation?: string | null;
  holdingPeriod?: string | null;
  requestedPositionPct?: number | null;
  requestedQuantity?: number | null;
  lotSize?: number;
  dataQualityLevel?: string;
  confidence?: number | null;
  emotionState?: 'neutral' | 'calm' | 'anxious' | 'fomo' | 'revenge' | 'overconfident' | 'fatigued';
  emotionNote?: string | null;
  isAveragingDown?: boolean;
  sourceType?: string;
  sourceSignalId?: number | null;
  sourceRef?: string | null;
  sourcePayload?: Record<string, unknown> | null;
  clientKey?: string | null;
};

export type DisciplineRule = {
  id: string;
  stage: string;
  owner: string;
  label: string;
  status: DisciplineRuleStatus;
  summary: string;
  blocking: boolean;
  reasonCode?: string | null;
  input?: string | null;
  output?: string | null;
};

export type DisciplineEvaluation = {
  verdict: DisciplineVerdict;
  enforced: boolean;
  profileVersion: number;
  profile: DisciplineProfileSettings;
  rules: DisciplineRule[];
  allowedPositionPct?: number | null;
  riskAmount?: number | null;
  rewardRiskRatio?: number | null;
  plannedQuantity?: number | null;
  unitRisk?: number | null;
  blockedReasons: string[];
  warningReasons: string[];
  clientKey?: string | null;
};

export type TradePlan = {
  id: number;
  planUid: string;
  profileVersion: number;
  sourceSignalId?: number | null;
  sourceType: string;
  stockCode: string;
  stockName?: string | null;
  market: string;
  sector?: string | null;
  action: string;
  status: string;
  verdict: DisciplineVerdict;
  entryPrice?: number | null;
  entryLow?: number | null;
  entryHigh?: number | null;
  stopLoss?: number | null;
  targetPrice?: number | null;
  invalidation?: string | null;
  holdingPeriod?: string | null;
  requestedPositionPct?: number | null;
  allowedPositionPct?: number | null;
  riskAmount?: number | null;
  rewardRiskRatio?: number | null;
  plannedQuantity?: number | null;
  lotSize: number;
  profileSnapshot: DisciplineProfileSettings;
  rules: DisciplineRule[];
  metadata?: Record<string, unknown> | null;
  expiresAt?: string | null;
  confirmedAt?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
};

export type DisciplineContext = {
  policyVersion: string;
  profile: DisciplineProfileVersion;
  pendingProfile?: DisciplineProfileVersion | null;
  activePlan?: TradePlan | null;
  riskState: {
    totalExposurePct?: number;
    openPositions?: number;
    dailyNewPositions?: number;
    dailyRealizedR?: number;
    weeklyRealizedR?: number;
    drawdownR?: number;
  };
  lock: { locked: boolean; reasons: string[] };
  summary: Record<string, number>;
};

export type TradingRiskVerdict = 'buy' | 'wait' | 'avoid' | 'reduce';

export type TradingRiskReportSection = {
  key: 'market_news' | 'technical' | 'entry_timing' | 'position_risk' | 'discipline' | 'emotion';
  title: string;
  enabled: boolean;
  instruction: string;
  weight: number;
};

export type TradingRiskResearchDimensionKey =
  | 'technical'
  | 'fundamental'
  | 'valuation'
  | 'money_flow'
  | 'sentiment'
  | 'moat'
  | 'business_model'
  | 'industry'
  | 'supply_chain';

export type TradingRiskResearchDimension = {
  key: TradingRiskResearchDimensionKey;
  title: string;
  enabled: boolean;
  instruction: string;
  bullWeight: number;
  neutralWeight: number;
  bearWeight: number;
};

export type TradingRiskNotificationFieldKey =
  | 'decision'
  | 'score'
  | 'conclusion'
  | 'position'
  | 'entry'
  | 'stop_loss'
  | 'take_profit'
  | 'timing'
  | 'risk_flags'
  | 'catalysts'
  | 'coverage'
  | 'data_sources';

export type TradingRiskNotificationField = {
  key: TradingRiskNotificationFieldKey;
  title: string;
  enabled: boolean;
};

export type TradingRiskReportTemplate = {
  name: string;
  decisionInstruction: string;
  buyScoreThreshold: number;
  watchScoreThreshold: number;
  minimumResearchCoverage: number;
  sections: TradingRiskReportSection[];
  researchDimensions: TradingRiskResearchDimension[];
  notificationFields?: TradingRiskNotificationField[];
  version: number;
  source: string;
  createdAt: string;
};

export type TradingRiskDecisionSources = {
  queryId?: string | null;
  traceId?: string | null;
  querySource?: string | null;
  modelUsed?: string | null;
  sourceStatus?: string | null;
  dataQuality?: string | null;
  researchCoverage?: number | null;
  modelDimensionCount?: number | null;
  enabledDimensionCount?: number | null;
  questionCoverage?: number | null;
  unknownQuestionCount?: number | null;
  mandatoryQuestionCoverage?: number | null;
  mandatoryEnrichment?: {
    attempted?: boolean;
    resultReceived?: boolean;
    missingBefore?: number;
    resolvedCount?: number;
    remainingCount?: number;
    queryId?: string | null;
    modelUsed?: string | null;
    error?: string | null;
  } | null;
  diagnosticStatus?: string | null;
  diagnosticReason?: string | null;
  diagnosticComponents?: Record<string, {
    status?: string;
    label?: string;
    message?: string;
    provider?: string;
  }>;
  performance?: {
    totalMs: number;
    primaryLlmMs?: number | null;
    stages: Array<{
      key: string;
      label: string;
      durationMs: number;
      status: 'completed' | 'degraded' | 'skipped' | string;
    }>;
  };
  dataSources?: Array<{ dataPoint: string; value: string; source: string; date: string; url?: string }>;
  dimensions?: Array<{
    key: TradingRiskResearchDimensionKey;
    title: string;
    source: string;
    dataStatus: string;
    sources: string[];
    evidence: string[];
  }>;
};

export type TradingRiskAnalysis = {
  reportTitle: string;
  queryId?: string | null;
  traceId?: string | null;
  generatedAt: string;
  stockCode: string;
  stockName: string;
  instrumentType: 'stock' | 'etf';
  decision: {
    verdict: TradingRiskVerdict;
    canBuy: boolean;
    modelAction: string;
    operationAdvice: string;
    conclusion: string;
    confidence: string;
    score: number;
    scoreLabel: string;
    reasons: string[];
    riskFlags: string[];
  };
  marketNews: {
    summary: string;
    sentiment: string;
    catalysts: string[];
    risks: string[];
    earningsOutlook?: string | null;
  };
  technical: {
    currentPrice?: number | null;
    changePct?: number | null;
    trend: string;
    summary: string;
    maAnalysis?: string | null;
    volumeAnalysis?: string | null;
    patternAnalysis?: string | null;
    pricePosition: Record<string, unknown>;
    signalAttribution: Record<string, unknown>;
    entrySignal: { status: 'confirmed' | 'pending' | 'absent'; label: string; reasons: string[] };
    timing: {
      phase: string;
      bucket: string;
      label: string;
      changePct?: number | null;
      action: string;
      rationale: string;
      nextCheck: string;
      allowsNewPosition: boolean;
      score: number;
    };
    dataQuality: string;
  };
  tradePlan: {
    entryPrice?: number | null;
    entryLow?: number | null;
    entryHigh?: number | null;
    stopLoss?: number | null;
    takeProfit?: number | null;
    aiPositionPct: number;
    aiPositionText: string;
    finalPositionPct: number;
    addConditions: string[];
    reduceConditions: string[];
    invalidation: string;
    holdingPeriod: string;
  };
  emotion: { state: string; label: string; impact: string; requiresCooldown: boolean };
  scoring: {
    totalScore: number;
    gateScore: number;
    researchScore: number;
    researchConfidence: number;
    researchCoverage: number;
    label: string;
    buyScoreThreshold: number;
    watchScoreThreshold: number;
    sections: Array<{
      key: TradingRiskReportSection['key'];
      title: string;
      score: number;
      weight: number;
      weightedScore: number;
      reason: string;
    }>;
  };
  researchFusion: {
    marketRegime: 'bull' | 'neutral' | 'bear';
    score: number;
    confidence: number;
    coverage: number;
    minimumCoverage: number;
    sourceStatus: 'model' | 'mixed' | 'legacy_fallback';
    modelDimensionCount: number;
    enabledDimensionCount: number;
    questionCount?: number;
    answeredQuestionCount?: number;
    supportedQuestionCount?: number;
    unknownQuestionCount?: number;
    answerCoverage?: number;
    questionCoverage?: number;
    criticalQuestionCoverage?: number;
    mandatoryQuestionCount?: number;
    mandatorySupportedCount?: number;
    mandatoryUnknownCount?: number;
    mandatoryQuestionCoverage?: number;
    mandatoryEnrichment?: {
      attempted?: boolean;
      resultReceived?: boolean;
      missingBefore?: number;
      resolvedCount?: number;
      remainingCount?: number;
      queryId?: string | null;
      modelUsed?: string | null;
      error?: string | null;
    };
    consistency: string;
    gatePassed: boolean;
    gateReasons: string[];
    dimensions: Array<{
      key: TradingRiskResearchDimensionKey;
      title: string;
      score: number;
      confidence: number;
      effectiveScore: number;
      direction: 'bullish' | 'bearish' | 'neutral' | 'unknown';
      dataStatus: 'available' | 'partial' | 'missing';
      summary: string;
      checks?: Array<{
        key: string;
        question: string;
        critical: boolean;
        status: 'supported' | 'partial' | 'unknown' | 'risk';
        answer: string;
        value: string;
        benchmark: string;
        logic: string;
        evidence: string[];
        sources: string[];
        unavailableReason?: string;
      }>;
      questionCount?: number;
      answeredQuestionCount?: number;
      supportedQuestionCount?: number;
      criticalQuestionCount?: number;
      supportedCriticalCount?: number;
      questionCoverage?: number;
      evidence: string[];
      risks: string[];
      sources: string[];
      configuredWeight: number;
      weight: number;
      weightedContribution: number;
      vetoTrigger: boolean;
      vetoReason: string;
      source: string;
    }>;
    bullArguments: string[];
    bearArguments: string[];
    conflicts: Array<{
      left?: TradingRiskResearchDimensionKey | null;
      right?: TradingRiskResearchDimensionKey | null;
      spread?: number | null;
      severity: string;
      summary: string;
    }>;
    conflictResolution: string;
    riskCrossValidation: Array<{
      risk: string;
      identifiedBy: TradingRiskResearchDimensionKey[];
      agentCount: number;
      status: 'confirmed' | 'high_probability' | 'unverified';
      impact: string;
      mitigation: string;
    }>;
    scenarios: Array<{
      key: 'conservative' | 'base' | 'optimistic';
      label: string;
      probability?: number | null;
      thesis: string;
      trigger: string;
      targetPrice?: number | null;
      upsidePct?: number | null;
      invalidation: string;
    }>;
    dataSources: Array<{ dataPoint: string; value: string; source: string; date: string; url?: string }>;
    advisoryVetoes: Array<{ dimension: TradingRiskResearchDimensionKey; title: string; reason: string }>;
    dataQuality: string;
  };
  decisionSources: TradingRiskDecisionSources;
  template: TradingRiskReportTemplate;
  candidate: TradeCandidateInput;
  discipline: DisciplineEvaluation;
  phaseDecision: Record<string, unknown>;
  checklist: string[];
  performance?: TradingRiskDecisionSources['performance'];
};

export type TradingRiskRequestStatus =
  | 'pending'
  | 'processing'
  | 'cancel_requested'
  | 'completed'
  | 'executed'
  | 'failed'
  | 'cancelled'
  | 'interrupted';

export type TradingRiskRequestRecord = {
  id: number;
  recordId: string;
  taskId: string;
  queryId?: string | null;
  traceId?: string | null;
  stockCode: string;
  stockName?: string | null;
  sector?: string | null;
  holdingPeriod: string;
  emotionState: string;
  status: TradingRiskRequestStatus;
  progress: number;
  progressMessage?: string | null;
  decisionVerdict?: TradingRiskVerdict | null;
  decisionScore?: number | null;
  canBuy?: boolean | null;
  sourceStatus?: string | null;
  researchCoverage?: number | null;
  modelDimensionCount?: number | null;
  enabledDimensionCount?: number | null;
  modelUsed?: string | null;
  request: Record<string, unknown>;
  result?: TradingRiskAnalysis | null;
  decisionSources?: TradingRiskDecisionSources | null;
  errorMessage?: string | null;
  createdAt: string;
  startedAt?: string | null;
  completedAt?: string | null;
  updatedAt: string;
};

export type TradingRiskRequestList = {
  items: TradingRiskRequestRecord[];
  total: number;
  page: number;
  pageSize: number;
  pages: number;
};

const toProfilePayload = (profile: DisciplineProfileSettings) => ({
  name: profile.name,
  enforcement_mode: profile.enforcementMode,
  account_equity: profile.accountEquity ?? null,
  risk_per_trade_pct: profile.riskPerTradePct,
  max_single_position_pct: profile.maxSinglePositionPct,
  max_sector_exposure_pct: profile.maxSectorExposurePct,
  max_total_exposure_pct: profile.maxTotalExposurePct,
  min_reward_risk_ratio: profile.minRewardRiskRatio,
  max_open_positions: profile.maxOpenPositions,
  max_daily_new_positions: profile.maxDailyNewPositions,
  daily_loss_limit_r: profile.dailyLossLimitR,
  weekly_loss_limit_r: profile.weeklyLossLimitR,
  drawdown_lock_r: profile.drawdownLockR,
  allow_averaging_down: profile.allowAveragingDown,
  stop_can_widen: profile.stopCanWiden,
  config_cooldown_hours: profile.configCooldownHours,
});

const toCandidatePayload = (input: TradeCandidateInput) => ({
  stock_code: input.stockCode,
  stock_name: input.stockName || undefined,
  market: input.market || 'cn',
  sector: input.sector || undefined,
  action: input.action || 'buy',
  entry_price: input.entryPrice ?? undefined,
  entry_low: input.entryLow ?? undefined,
  entry_high: input.entryHigh ?? undefined,
  stop_loss: input.stopLoss ?? undefined,
  target_price: input.targetPrice ?? undefined,
  invalidation: input.invalidation || undefined,
  holding_period: input.holdingPeriod || undefined,
  requested_position_pct: input.requestedPositionPct ?? undefined,
  requested_quantity: input.requestedQuantity ?? undefined,
  lot_size: input.lotSize || 100,
  data_quality_level: input.dataQualityLevel || 'medium',
  confidence: input.confidence ?? undefined,
  emotion_state: input.emotionState || 'neutral',
  emotion_note: input.emotionNote || undefined,
  is_averaging_down: Boolean(input.isAveragingDown),
  source_type: input.sourceType || 'manual',
  source_signal_id: input.sourceSignalId ?? undefined,
  source_ref: input.sourceRef || undefined,
  source_payload: input.sourcePayload || undefined,
  client_key: input.clientKey || undefined,
});

const toRiskTemplatePayload = (template: TradingRiskReportTemplate) => ({
  name: template.name,
  decision_instruction: template.decisionInstruction,
  buy_score_threshold: template.buyScoreThreshold,
  watch_score_threshold: template.watchScoreThreshold,
  minimum_research_coverage: template.minimumResearchCoverage,
  ...(template.notificationFields ? {
    notification_fields: template.notificationFields.map((field) => ({
      key: field.key,
      title: field.title,
      enabled: field.enabled,
    })),
  } : {}),
  sections: template.sections.map((section) => ({
    key: section.key,
    title: section.title,
    enabled: section.enabled,
    instruction: section.instruction,
    weight: section.weight,
  })),
  research_dimensions: template.researchDimensions.map((dimension) => ({
    key: dimension.key,
    title: dimension.title,
    enabled: dimension.enabled,
    instruction: dimension.instruction,
    bull_weight: dimension.bullWeight,
    neutral_weight: dimension.neutralWeight,
    bear_weight: dimension.bearWeight,
  })),
});

export const disciplineApi = {
  async submitRiskRequest(input: {
    stockCode: string;
    sector?: string | null;
    holdingPeriod: '3d' | '5d' | '10d' | 'swing';
    emotionState: NonNullable<TradeCandidateInput['emotionState']>;
  }): Promise<TradingRiskRequestRecord> {
    const response = await apiClient.post('/api/v1/discipline/risk-requests', {
      stock_code: input.stockCode,
      sector: input.sector || undefined,
      holding_period: input.holdingPeriod,
      emotion_state: input.emotionState,
    });
    return toCamelCase<TradingRiskRequestRecord>(response.data);
  },
  async getRiskRequest(requestId: number): Promise<TradingRiskRequestRecord> {
    const response = await apiClient.get(`/api/v1/discipline/risk-requests/${requestId}`);
    return toCamelCase<TradingRiskRequestRecord>(response.data);
  },
  async listRiskRequests(page = 1, pageSize = 10): Promise<TradingRiskRequestList> {
    const response = await apiClient.get('/api/v1/discipline/risk-requests', {
      params: { page, page_size: pageSize },
    });
    return toCamelCase<TradingRiskRequestList>(response.data);
  },
  async cancelRiskRequest(requestId: number): Promise<TradingRiskRequestRecord> {
    const response = await apiClient.post(`/api/v1/discipline/risk-requests/${requestId}/cancel`);
    return toCamelCase<TradingRiskRequestRecord>(response.data);
  },
  async downloadRiskMarkdown(requestId: number): Promise<Blob> {
    const response = await apiClient.get(`/api/v1/discipline/risk-requests/${requestId}/export/markdown`, {
      responseType: 'blob',
    });
    return response.data as Blob;
  },
  async notifyRiskToFeishu(requestId: number): Promise<{
    success: boolean;
    message: string;
    requestId: number;
    channel: 'feishu';
    templateVersion: number;
  }> {
    const response = await apiClient.post(`/api/v1/discipline/risk-requests/${requestId}/notify/feishu`);
    return toCamelCase(response.data);
  },
  async analyzeRisk(input: {
    stockCode: string;
    sector?: string | null;
    holdingPeriod: '3d' | '5d' | '10d' | 'swing';
    emotionState: NonNullable<TradeCandidateInput['emotionState']>;
  }): Promise<TradingRiskAnalysis> {
    const response = await apiClient.post('/api/v1/discipline/analyze', {
      stock_code: input.stockCode,
      sector: input.sector || undefined,
      holding_period: input.holdingPeriod,
      emotion_state: input.emotionState,
    }, { timeout: 300000 });
    return toCamelCase<TradingRiskAnalysis>(response.data);
  },
  async getRiskTemplate(): Promise<TradingRiskReportTemplate> {
    const response = await apiClient.get('/api/v1/discipline/risk-template');
    return toCamelCase<TradingRiskReportTemplate>(response.data);
  },
  async updateRiskTemplate(template: TradingRiskReportTemplate): Promise<TradingRiskReportTemplate> {
    const response = await apiClient.put('/api/v1/discipline/risk-template', toRiskTemplatePayload(template));
    return toCamelCase<TradingRiskReportTemplate>(response.data);
  },
  async getProfile(): Promise<DisciplineProfileResponse> {
    const response = await apiClient.get('/api/v1/discipline/profile');
    return toCamelCase<DisciplineProfileResponse>(response.data);
  },
  async updateProfile(profile: DisciplineProfileSettings): Promise<DisciplineProfileResponse> {
    const response = await apiClient.put('/api/v1/discipline/profile', toProfilePayload(profile));
    return toCamelCase<DisciplineProfileResponse>(response.data);
  },
  async evaluate(input: TradeCandidateInput): Promise<DisciplineEvaluation> {
    const response = await apiClient.post('/api/v1/discipline/evaluate', toCandidatePayload(input));
    return toCamelCase<DisciplineEvaluation>(response.data);
  },
  async evaluateBatch(inputs: TradeCandidateInput[]): Promise<DisciplineEvaluation[]> {
    const response = await apiClient.post('/api/v1/discipline/evaluate/batch', {
      items: inputs.map(toCandidatePayload),
    });
    return toCamelCase<{ items: DisciplineEvaluation[] }>(response.data).items;
  },
  async createPlan(input: TradeCandidateInput): Promise<{ plan: TradePlan; evaluation: DisciplineEvaluation }> {
    const response = await apiClient.post('/api/v1/discipline/plans', toCandidatePayload(input));
    return toCamelCase<{ plan: TradePlan; evaluation: DisciplineEvaluation }>(response.data);
  },
  async getPlans(params?: { status?: string; stockCode?: string; limit?: number }): Promise<{ items: TradePlan[]; total: number }> {
    const response = await apiClient.get('/api/v1/discipline/plans', {
      params: params ? {
        status: params.status || undefined,
        stock_code: params.stockCode || undefined,
        limit: params.limit,
      } : undefined,
    });
    return toCamelCase<{ items: TradePlan[]; total: number }>(response.data);
  },
  async updatePlan(planId: number, input: {
    status?: string;
    newStopLoss?: number;
    note?: string;
    fillPrice?: number;
    realizedR?: number;
  }): Promise<TradePlan> {
    const response = await apiClient.patch(`/api/v1/discipline/plans/${planId}`, {
      status: input.status,
      new_stop_loss: input.newStopLoss,
      note: input.note,
      fill_price: input.fillPrice,
      realized_r: input.realizedR,
    });
    return toCamelCase<TradePlan>(response.data);
  },
  async getContext(stockCode?: string | null): Promise<DisciplineContext> {
    const response = await apiClient.get('/api/v1/discipline/context', {
      params: stockCode ? { stock_code: stockCode } : undefined,
    });
    return toCamelCase<DisciplineContext>(response.data);
  },
};
