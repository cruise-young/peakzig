import apiClient from './index';
import { toCamelCase } from './utils';

export type DataSourceProviderStatus = {
  providerId: string;
  name: string;
  kind: 'market' | 'search';
  enabled: boolean;
  configured: boolean;
  requiresCredentials: boolean;
  capabilities: string[];
};

export type DataSourceStatusResponse = {
  generatedAt: string;
  realtimeSourcePriority: string[];
  providers: DataSourceProviderStatus[];
  callLogging: {
    enabled: boolean;
    retentionDays: number;
    maxRecords: number;
  };
};

export type ProviderCallStatus = 'success' | 'failed' | 'empty';

export type ProviderCallItem = {
  id: number;
  traceId: string;
  dataType: string;
  provider: string;
  operation: string;
  status: ProviderCallStatus;
  success: boolean;
  latencyMs?: number | null;
  errorType?: string | null;
  errorMessageSanitized?: string | null;
  fallbackFrom?: string | null;
  fallbackTo?: string | null;
  cacheHit?: boolean | null;
  staleSeconds?: number | null;
  recordCount?: number | null;
  createdAt?: string | null;
};

export type ProviderCallHistoryResponse = {
  items: ProviderCallItem[];
  total: number;
  limit: number;
  offset: number;
  summary: {
    success: number;
    failed: number;
    empty: number;
    successRate: number;
    averageLatencyMs?: number | null;
  };
  providers: string[];
  dataTypes: string[];
};

export const dataSourcesApi = {
  async getStatus(): Promise<DataSourceStatusResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/data-sources/status');
    return toCamelCase<DataSourceStatusResponse>(response.data);
  },

  async getCalls(params: {
    limit?: number;
    offset?: number;
    provider?: string;
    dataType?: string;
    status?: ProviderCallStatus | '';
  } = {}): Promise<ProviderCallHistoryResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/data-sources/calls', {
      params: {
        limit: params.limit ?? 25,
        offset: params.offset ?? 0,
        provider: params.provider || undefined,
        data_type: params.dataType || undefined,
        status: params.status || undefined,
      },
    });
    return toCamelCase<ProviderCallHistoryResponse>(response.data);
  },
};
