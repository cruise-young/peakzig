import apiClient from './index';
import { toCamelCase } from './utils';

export type OpportunityRadarComponent = {
  name: string;
  score: number;
  label: string;
  weight: number;
};

export type OpportunityRadarDirection = {
  name: string;
  group: string;
  changePct?: number | null;
  flowSide?: 'inflow' | 'outflow' | 'unknown' | string;
  flowValue100m?: number | null;
  dataQuality?: string;
  score: number;
  stance: string;
  entryHint: string;
  stopLossHint: string;
  takeProfitHint: string;
};

export type OpportunityRadarResponse = {
  market: string;
  generatedAt: string;
  composite: {
    score: number;
    label: string;
    regime: string;
    actionBias: string;
    riskLevel: string;
    summary: string;
  };
  components: OpportunityRadarComponent[];
  directions: OpportunityRadarDirection[];
  marketOverview: {
    date: string;
    upCount: number;
    downCount: number;
    flatCount: number;
    limitUpCount: number;
    limitDownCount: number;
    totalAmount: number;
  };
  notes: string[];
  nextSteps: string[];
  disclaimer: string;
};

export type ThemeRadarLeader = {
  code: string;
  name: string;
  changePct?: number | null;
  amount?: number | null;
  turnoverRate?: number | null;
  volumeRatio?: number | null;
  hotStockScore?: number | null;
  role: string;
};

export type ThemeRadarItem = {
  topic: string;
  name: string;
  score: number;
  label: string;
  stance: string;
  components: Record<string, number>;
  metrics: {
    avgChangePct?: number | null;
    maxChangePct?: number | null;
    positiveRatio?: number | null;
    mainNetInflow100m?: number | null;
    eventCount?: number | null;
    stockCount?: number | null;
    leaderName?: string | null;
  };
  leaders: ThemeRadarLeader[];
  stockCount: number;
  summary: string;
  latestRoute?: {
    title?: string;
    description?: string;
    source?: string;
    date?: string;
  };
  entryHint: string;
  stopLossHint: string;
  takeProfitHint: string;
  dataQuality: string;
  sourceErrors: string[];
};

export type ThemeRadarResponse = {
  generatedAt: string;
  topics: string[];
  themes: ThemeRadarItem[];
  themeCount: number;
  source: {
    type: string;
    providers: string[];
    paidHotListUsed: boolean;
    cacheUsed?: boolean;
    snapshotAt?: string;
  };
  notes: string[];
  sourceErrors: string[];
  disclaimer: string;
};

export const opportunityRadarApi = {
  async get(payload: { market?: string; maxDirections?: number } = {}): Promise<OpportunityRadarResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/opportunity-radar', {
      params: {
        market: payload.market || 'cn',
        max_directions: payload.maxDirections ?? 8,
      },
      timeout: 120000,
    });
    return toCamelCase<OpportunityRadarResponse>(response.data);
  },
  async getThemes(payload: { topics?: string[]; maxTopics?: number; refresh?: boolean } = {}): Promise<ThemeRadarResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/opportunity-radar/themes', {
      params: {
        topics: payload.topics?.join(',') || undefined,
        max_topics: payload.maxTopics ?? 8,
        refresh: payload.refresh ?? false,
      },
      timeout: 90000,
    });
    return toCamelCase<ThemeRadarResponse>(response.data);
  },
};
