import apiClient from './index';
import { systemConfigApi } from './systemConfig';
import { toCamelCase } from './utils';

const ALPHASIFT_SCREEN_TIMEOUT_MS = 180000;
const ALPHASIFT_INSTALL_TIMEOUT_MS = 300000;
export const ALPHASIFT_CONFIG_CHANGED_EVENT = 'alphasift-config-changed';
export const SYSTEM_CONFIG_CHANGED_EVENT = 'dsa-system-config-changed';

export type AlphaSiftStatus = {
  enabled: boolean;
  available: boolean;
  installSpecIsDefault: boolean;
  contractVersion?: string | null;
  version?: string | null;
  strategyCount?: number | null;
  sourceHealth?: Record<string, Record<string, Record<string, unknown>>>;
  diagnostics?: Record<string, string>;
};

export type AlphaSiftInstallResponse = {
  installed: boolean;
  alreadyInstalled: boolean;
  installSpecIsDefault: boolean;
};

export type DsaUsMarketCloseContext = {
  enabled?: boolean;
  status?: string;
  generatedAt?: string;
  bias?: string;
  label?: string;
  summary?: string;
  growthChangePct?: number | null;
  broadChangePct?: number | null;
  scoreAdjustment?: number | null;
  technologyScoreAdjustment?: number | null;
  riskPenalty?: number | null;
  indices?: Array<{
    symbol?: string;
    name?: string;
    date?: string;
    close?: number | null;
    prevClose?: number | null;
    changePct?: number | null;
    source?: string;
  }>;
  warnings?: string[];
};

export type AlphaSiftCandidate = {
  rank: number;
  code: string;
  name: string;
  score?: number | null;
  screenScore?: number | null;
  reason: string;
  riskLevel?: string;
  riskFlags?: string[];
  llmScore?: number | null;
  llmConfidence?: number | null;
  llmSector?: string;
  llmTheme?: string;
  llmTags?: string[];
  llmThesis?: string;
  llmCatalysts?: string[];
  llmRisks?: string[];
  llmWatchItems?: string[];
  llmInvalidators?: string[];
  llmStyleFit?: string;
  price?: number | null;
  changePct?: number | null;
  amount?: number | null;
  industry?: string;
  sector?: string;
  sectors?: string[];
  concept?: string;
  concepts?: string[];
  stopLoss?: number | string | null;
  stopPrice?: number | string | null;
  takeProfit?: number | string | null;
  targetPrice?: number | string | null;
  recommendedPosition?: number | string | null;
  recommendedPositionPct?: number | string | null;
  positionPct?: number | string | null;
  targetPosition?: number | string | null;
  factorScores?: Record<string, number>;
  postAnalysisSummaries?: Record<string, string>;
  postAnalysisTags?: string[];
  dsaContext?: {
    enriched?: boolean;
    quote?: Record<string, unknown>;
    fundamentals?: Record<string, unknown>;
    belongBoards?: Array<Record<string, unknown>>;
    belong_boards?: Array<Record<string, unknown>>;
    news?: {
      success?: boolean;
      query?: string;
      provider?: string;
      results?: Array<Record<string, unknown>>;
      error?: string | null;
    };
    usMarketClose?: DsaUsMarketCloseContext;
    us_market_close?: DsaUsMarketCloseContext;
    warnings?: string[];
  };
  dsaNews?: Array<{
    title?: string;
    snippet?: string;
    url?: string;
    source?: string;
    publishedDate?: string | null;
  }>;
  dsaAnalysisSummary?: string;
  dsaBuyReason?: string;
  dsaResearchSummary?: string;
  dsaResearchTable?: Array<{
    item?: string;
    project?: string;
    label?: string;
    content?: string;
    value?: string;
    source?: string;
  }>;
  dsaResearchProfile?: {
    technicalScore?: number | null;
    capitalScore?: number | null;
    catalystScore?: number | null;
    supportScore?: number | null;
    riskPenalty?: number | null;
    usMarketAdjustment?: number | null;
    usMarketRiskPenalty?: number | null;
    usMarketSensitive?: boolean;
    scoreAdjustment?: number | null;
    decisionSupport?: string;
    dataGaps?: string[];
    summary?: string;
  };
  dsaStrategyName?: string;
  dsaStrategyIterations?: number | null;
  dsaStrategyRounds?: Array<{
    round?: number | null;
    name?: string;
    decision?: string;
    summary?: string;
    checks?: string[];
    positionPct?: number | null;
  }>;
  dsaStrategyScore?: number | null;
  dsaScreenDecision?: string;
  dsaRawPositionPct?: number | null;
  dsaFinalPositionPct?: number | null;
  dsaPortfolioTargetExposurePct?: number | null;
  dsaAnalyzeStockReview?: {
    status?: string;
    skill?: string;
    label?: string;
    hasRecommendationValue?: boolean;
    recommendationScore?: number | null;
    reportScore?: number | null;
    dsaScore?: number | null;
    action?: string;
    actionLabel?: string;
    positionMultiplier?: number | null;
    stopLoss?: number | null;
    takeProfit?: number | null;
    reason?: string;
    supports?: string[];
    blockers?: string[];
  };
  dsaDecisionReport?: {
    queryId?: string;
    traceId?: string;
    stockCode?: string;
    stockName?: string;
    summary?: {
      analysisSummary?: string;
      operationAdvice?: string;
      action?: string;
      actionLabel?: string;
      trendPrediction?: string;
      sentimentScore?: number | null;
      sentimentLabel?: string;
    };
    strategy?: {
      idealBuy?: string | number | null;
      secondaryBuy?: string | number | null;
      stopLoss?: string | number | null;
      takeProfit?: string | number | null;
    };
    details?: Record<string, string | undefined>;
    decisionSignalSummary?: Record<string, unknown>;
  };
  dsaRecommendationValue?: string;
  dsaRecommendationScore?: number | null;
  dsaHasRecommendationValue?: boolean;
  dsaRecommendationReason?: string;
  dsaPreQuestionPositionPct?: number | null;
  dsaQuestionPositionMultiplier?: number | null;
  alphasiftRank?: number | null;
  alphasiftReason?: string;
  raw: Record<string, unknown>;
};

export type AlphaSiftStrategy = {
  id: string;
  name: string;
  title?: string;
  description: string;
  version?: string;
  category?: string;
  tag?: string;
  tags?: string[];
  marketScope?: string[];
  market?: string;
};

export type AlphaSiftStrategiesResponse = {
  enabled: boolean;
  strategies: AlphaSiftStrategy[];
  strategyCount: number;
};

export type AlphaSiftHotspot = {
  topic: string;
  name?: string;
  source?: string;
  rank?: number | null;
  changePct?: number | null;
  heatScore?: number | null;
  trendScore?: number | null;
  persistenceScore?: number | null;
  coolingScore?: number | null;
  observations?: number | null;
  state?: string;
  stage?: string;
  sampleStockCount?: number | null;
  leaders?: string[];
  providerUsed?: string;
  fallbackUsed?: boolean;
  cacheUsed?: boolean;
  cachedAt?: string | null;
  sourceErrors?: string[];
  stale?: boolean;
  staleAgeHours?: number | null;
};

export type AlphaSiftHotspotRouteItem = {
  title: string;
  description: string;
  source?: string;
  date?: string;
  time?: string;
  publishedAt?: string;
  url?: string;
};

export type AlphaSiftHotspotStock = {
  code?: string;
  name?: string;
  changePct?: number | null;
  amount?: number | null;
  turnoverRate?: number | null;
  volumeRatio?: number | null;
  role?: string;
  hotStockScore?: number | null;
  source?: string;
  sourceConfidence?: number | null;
  fallbackUsed?: boolean;
};

export type AlphaSiftHotspotDetail = {
  enabled: boolean;
  provider: string;
  topic: string;
  name?: string;
  canonicalTopic?: string;
  aliases?: string[];
  summary?: string;
  summaryDetail?: Record<string, unknown>;
  route: AlphaSiftHotspotRouteItem[];
  timeline?: AlphaSiftHotspotRouteItem[];
  stocks: AlphaSiftHotspotStock[];
  leaderStocks?: AlphaSiftHotspotStock[];
  stockCount: number;
  sourceErrors?: string[];
  qualityStatus?: 'available' | 'partial' | 'stale' | 'failed' | string;
  missingFields?: string[];
  fallbackUsed?: boolean;
  stale?: boolean;
  staleAgeHours?: number | null;
  cacheUsed?: boolean;
  cachedAt?: string | null;
  resolverCandidates?: Record<string, unknown>[];
};

export type AlphaSiftHotspotsResponse = {
  enabled: boolean;
  provider: string;
  providerUsed?: string;
  fallbackUsed?: boolean;
  cacheUsed?: boolean;
  cachedAt?: string | null;
  sourceErrors?: string[];
  stale?: boolean;
  staleAgeHours?: number | null;
  message?: string | null;
  hotspots: AlphaSiftHotspot[];
  hotspotCount: number;
  details?: Record<string, AlphaSiftHotspotDetail>;
};

export type AlphaSiftScreenResponse = {
  enabled: boolean;
  candidates: AlphaSiftCandidate[];
  candidateCount: number;
  historyId?: number | null;
  runId?: string;
  strategy?: string;
  market?: string;
  snapshotCount?: number;
  afterFilterCount?: number;
  llmRanked?: boolean;
  llmMarketView?: string;
  llmSelectionLogic?: string;
  llmPortfolioRisk?: string;
  llmCoverage?: number | null;
  llmParseErrors?: string[];
  warnings?: string[];
  sourceErrors?: string[];
  dsaUsMarketClose?: DsaUsMarketCloseContext;
  dsaEnrichment?: {
    enabled?: boolean;
    maxCandidates?: number;
    requestedCount?: number;
    enrichedCount?: number;
    warnings?: string[];
  };
  dsaScreenStrategy?: {
    enabled?: boolean;
    name?: string;
    market?: string;
    sourceStrategy?: string;
    rounds?: number;
    iterations?: number;
    targetExposurePct?: number;
    rawExposurePct?: number;
    finalExposurePct?: number;
    keptCount?: number;
    watchCount?: number;
    rejectedCount?: number;
    summary?: string;
  };
  dsaQuestionStockReview?: {
    enabled?: boolean;
    skill?: string;
    market?: string;
    sourceStrategy?: string;
    maxCandidates?: number;
    requestedCount?: number;
    completedCount?: number;
    failedCount?: number;
    recommendedCount?: number;
    finalExposurePct?: number | null;
    warnings?: string[];
    summary?: string;
  };
  deepAnalysisRequested?: boolean | null;
  postAnalyzers?: string[];
  dailyEnriched?: boolean | null;
  dailyEnrichCount?: number | null;
  riskEnabled?: boolean | null;
  portfolioDiversityEnabled?: boolean | null;
  portfolioConcentrationNotes?: string[];
};

export type AlphaSiftScreenAccepted = {
  taskId: string;
  traceId?: string | null;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'interrupted' | string;
  message: string;
  strategy: string;
  market: string;
  maxResults: number;
};

export type AlphaSiftScreenTaskStatus = {
  taskId: string;
  traceId?: string | null;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'interrupted' | string;
  progress?: number | null;
  message?: string | null;
  error?: string | null;
  result?: AlphaSiftScreenResponse | null;
};

export type AlphaSiftScreenHistoryItem = {
  id: number;
  queryId?: string | null;
  createdAt?: string | null;
  strategy: string;
  market: string;
  candidateCount: number;
  score?: number | null;
  summary: string;
  topCandidates: Array<{
    rank?: number | null;
    code?: string;
    name?: string;
    score?: number | null;
    industry?: string;
  }>;
};

export type AlphaSiftScreenHistoryResponse = {
  total: number;
  page: number;
  limit: number;
  items: AlphaSiftScreenHistoryItem[];
};

export type AlphaSiftScreenHistoryDetail = AlphaSiftScreenHistoryItem & {
  candidates: AlphaSiftCandidate[];
  raw?: Record<string, unknown>;
};

export type AlphaSiftScreenBacktestItem = {
  rank?: number | null;
  code: string;
  name?: string;
  score?: number | null;
  llmScore?: number | null;
  industry?: string;
  riskLevel?: string;
  evalStatus: string;
  analysisDate?: string;
  startPrice?: number | null;
  endClose?: number | null;
  maxHigh?: number | null;
  minLow?: number | null;
  simulatedReturnPct?: number | null;
  hitStopLoss?: boolean | null;
  hitTakeProfit?: boolean | null;
  firstHit?: string | null;
  firstHitDate?: string | null;
  firstHitTradingDays?: number | null;
  stopLoss?: number | null;
  takeProfit?: number | null;
  error?: string;
};

export type AlphaSiftScreenBacktestResponse = {
  historyId: number;
  analysisDate: string;
  evalWindowDays: number;
  candidateCount: number;
  completed: number;
  insufficient: number;
  errors: number;
  winRatePct?: number | null;
  avgSimulatedReturnPct?: number | null;
  best?: AlphaSiftScreenBacktestItem | null;
  worst?: AlphaSiftScreenBacktestItem | null;
  items: AlphaSiftScreenBacktestItem[];
  strategyFix: {
    summary: string;
    actions: string[];
    factorAdjustments?: Array<Record<string, unknown>>;
    nextScreeningHint?: Record<string, unknown>;
  };
  assumptions?: Record<string, unknown>;
};

export type AlphaSiftScreenNotificationResponse = {
  historyId: number;
  success: boolean;
  status: string;
  message: string;
};

export function notifyAlphaSiftConfigChanged(): void {
  window.dispatchEvent(new Event(ALPHASIFT_CONFIG_CHANGED_EVENT));
  notifySystemConfigChanged();
}

export function notifySystemConfigChanged(): void {
  window.dispatchEvent(new Event(SYSTEM_CONFIG_CHANGED_EVENT));
}

async function setAlphaSiftEnabled(value: 'true' | 'false'): Promise<void> {
  const config = await systemConfigApi.getConfig(false);
  await systemConfigApi.update({
    configVersion: config.configVersion,
    maskToken: config.maskToken,
    reloadNow: true,
    items: [{ key: 'ALPHASIFT_ENABLED', value }],
  });
  notifyAlphaSiftConfigChanged();
}

export const alphasiftApi = {
  async getStatus(): Promise<AlphaSiftStatus> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/alphasift/status');
    return toCamelCase<AlphaSiftStatus>(response.data);
  },

  async screen(payload: { market: string; strategy: string; maxResults: number }): Promise<AlphaSiftScreenResponse> {
    const response = await apiClient.post<Record<string, unknown>>('/api/v1/alphasift/screen', {
      market: payload.market,
      strategy: payload.strategy,
      max_results: payload.maxResults,
    }, { timeout: ALPHASIFT_SCREEN_TIMEOUT_MS });
    return toCamelCase<AlphaSiftScreenResponse>(response.data);
  },

  async startScreen(payload: { market: string; strategy: string; maxResults: number }): Promise<AlphaSiftScreenAccepted> {
    const response = await apiClient.post<Record<string, unknown>>('/api/v1/alphasift/screen/tasks', {
      market: payload.market,
      strategy: payload.strategy,
      max_results: payload.maxResults,
    });
    return toCamelCase<AlphaSiftScreenAccepted>(response.data);
  },

  async getScreenTask(taskId: string): Promise<AlphaSiftScreenTaskStatus> {
    const response = await apiClient.get<Record<string, unknown>>(`/api/v1/alphasift/screen/tasks/${encodeURIComponent(taskId)}`);
    return toCamelCase<AlphaSiftScreenTaskStatus>(response.data);
  },

  async getScreenHistory(payload: { page?: number; limit?: number } = {}): Promise<AlphaSiftScreenHistoryResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/alphasift/screen/history', {
      params: {
        page: payload.page ?? 1,
        limit: payload.limit ?? 10,
      },
    });
    return toCamelCase<AlphaSiftScreenHistoryResponse>(response.data);
  },

  async getScreenHistoryDetail(historyId: number): Promise<AlphaSiftScreenHistoryDetail> {
    const response = await apiClient.get<Record<string, unknown>>(
      `/api/v1/alphasift/screen/history/${historyId}`,
    );
    return toCamelCase<AlphaSiftScreenHistoryDetail>(response.data);
  },

  async backtestScreenHistory(
    historyId: number,
    payload: { evalWindowDays?: number; maxCandidates?: number; stopLossPct?: number; takeProfitPct?: number } = {},
  ): Promise<AlphaSiftScreenBacktestResponse> {
    const response = await apiClient.post<Record<string, unknown>>(
      `/api/v1/alphasift/screen/history/${historyId}/backtest`,
      {
        eval_window_days: payload.evalWindowDays ?? 10,
        max_candidates: payload.maxCandidates ?? 20,
        stop_loss_pct: payload.stopLossPct ?? 7,
        take_profit_pct: payload.takeProfitPct ?? 15,
      },
      { timeout: ALPHASIFT_SCREEN_TIMEOUT_MS },
    );
    return toCamelCase<AlphaSiftScreenBacktestResponse>(response.data);
  },

  async notifyScreenHistory(historyId: number): Promise<AlphaSiftScreenNotificationResponse> {
    const response = await apiClient.post<Record<string, unknown>>(
      `/api/v1/alphasift/screen/history/${historyId}/notify`,
      {},
      { timeout: ALPHASIFT_SCREEN_TIMEOUT_MS },
    );
    return toCamelCase<AlphaSiftScreenNotificationResponse>(response.data);
  },

  async getStrategies(): Promise<AlphaSiftStrategiesResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/alphasift/strategies', { timeout: ALPHASIFT_INSTALL_TIMEOUT_MS });
    return toCamelCase<AlphaSiftStrategiesResponse>(response.data);
  },

  async getHotspots(payload: { provider?: string; top?: number; refresh?: boolean; includeDetails?: boolean } = {}): Promise<AlphaSiftHotspotsResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/alphasift/hotspots', {
      params: {
        provider: payload.provider || 'akshare',
        top: payload.top ?? 12,
        refresh: payload.refresh ?? false,
        include_details: payload.includeDetails ?? true,
      },
      timeout: ALPHASIFT_INSTALL_TIMEOUT_MS,
    });
    const normalized = toCamelCase<AlphaSiftHotspotsResponse>(response.data);
    if (normalized.details) {
      const detailsByTopic: Record<string, AlphaSiftHotspotDetail> = {};
      Object.values(normalized.details).forEach((detail) => {
        if (detail?.topic) {
          detailsByTopic[detail.topic] = detail;
        }
      });
      normalized.details = { ...normalized.details, ...detailsByTopic };
    }
    return normalized;
  },

  async getHotspotDetail(payload: { topic: string; provider?: string; refresh?: boolean }): Promise<AlphaSiftHotspotDetail> {
    const response = await apiClient.get<Record<string, unknown>>(
      `/api/v1/alphasift/hotspots/${encodeURIComponent(payload.topic)}`,
      {
        params: { provider: payload.provider || 'akshare', refresh: payload.refresh ?? false },
        timeout: ALPHASIFT_INSTALL_TIMEOUT_MS,
      },
    );
    return toCamelCase<AlphaSiftHotspotDetail>(response.data);
  },

  async install(): Promise<AlphaSiftInstallResponse> {
    const response = await apiClient.post<Record<string, unknown>>('/api/v1/alphasift/install', {}, { timeout: ALPHASIFT_INSTALL_TIMEOUT_MS });
    return toCamelCase<AlphaSiftInstallResponse>(response.data);
  },

  async enable(): Promise<void> {
    await setAlphaSiftEnabled('true');
    try {
      const status = await alphasiftApi.getStatus();
      if (!status.available) {
        const reason = status.diagnostics?.reason ? `（${status.diagnostics.reason}）` : '';
        throw new Error(`AlphaSift 适配层不可用${reason}。请确认后端已安装项目依赖，必要时执行 pip install -r requirements.txt 或重建 Docker/桌面后端。`);
      }
    } catch (error) {
      try {
        await setAlphaSiftEnabled('false');
      } catch {
        // Preserve the original install/status failure for the caller.
      }
      throw error;
    }
  },
};
