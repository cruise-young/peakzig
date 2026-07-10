import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Database, RefreshCw } from 'lucide-react';
import { dataSourcesApi, type DataSourceStatusResponse, type ProviderCallHistoryResponse, type ProviderCallStatus } from '../../api/dataSources';
import { getParsedApiError, type ParsedApiError } from '../../api/error';
import { useUiLanguage } from '../../contexts/UiLanguageContext';
import { formatDateTime } from '../../utils/format';
import { ApiErrorAlert, Badge, Button, EmptyState, Select } from '../common';
import { SettingsSectionCard } from './SettingsSectionCard';

const PAGE_SIZE = 25;

const copy = {
  zh: {
    title: '数据源运行状态',
    description: '查看当前数据源配置与最近调用结果。错误信息已脱敏。',
    configured: '已启用数据源',
    priority: '实时行情顺序',
    logging: '调用记录',
    enabled: '已开启',
    disabled: '已关闭',
    retention: '保留 {days} 天 / 最多 {count} 条',
    callsTitle: '数据源调用记录',
    callsDescription: '记录行情、K 线和新闻搜索的成功、失败、空结果、耗时与降级。',
    allProviders: '全部数据源',
    allTypes: '全部数据类型',
    allStatuses: '全部结果',
    success: '成功',
    failed: '失败',
    empty: '空结果',
    successRate: '成功率',
    averageLatency: '平均耗时',
    refresh: '刷新调用记录',
    time: '时间',
    type: '数据类型',
    provider: '数据源',
    result: '结果',
    latency: '耗时',
    records: '记录数',
    fallback: '降级',
    detail: '诊断',
    noCalls: '暂无调用记录',
    noCallsDescription: '运行一次选股或问股后，这里会显示实际调用结果。',
    page: '第 {page} / {total} 页，共 {count} 条',
    previous: '上一页',
    next: '下一页',
    cache: '缓存',
  },
  en: {
    title: 'Data source runtime status',
    description: 'Review configured providers and recent sanitized call outcomes.',
    configured: 'Enabled providers',
    priority: 'Realtime priority',
    logging: 'Call history',
    enabled: 'Enabled',
    disabled: 'Disabled',
    retention: 'Keep {days} days / {count} records',
    callsTitle: 'Provider call history',
    callsDescription: 'Market, K-line, and news-search outcomes with latency and fallback details.',
    allProviders: 'All providers',
    allTypes: 'All data types',
    allStatuses: 'All outcomes',
    success: 'Success',
    failed: 'Failed',
    empty: 'Empty',
    successRate: 'Success rate',
    averageLatency: 'Average latency',
    refresh: 'Refresh call history',
    time: 'Time',
    type: 'Data type',
    provider: 'Provider',
    result: 'Outcome',
    latency: 'Latency',
    records: 'Records',
    fallback: 'Fallback',
    detail: 'Diagnostic',
    noCalls: 'No provider calls yet',
    noCallsDescription: 'Run screening or ask-stock to collect provider outcomes.',
    page: 'Page {page} / {total}, {count} records',
    previous: 'Previous page',
    next: 'Next page',
    cache: 'Cache',
  },
} as const;

function interpolate(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(values[key] ?? ''));
}

function statusVariant(status: ProviderCallStatus): 'success' | 'danger' | 'warning' {
  if (status === 'success') return 'success';
  if (status === 'empty') return 'warning';
  return 'danger';
}

export function DataSourceCallHistory() {
  const { language } = useUiLanguage();
  const text = copy[language];
  const [status, setStatus] = useState<DataSourceStatusResponse | null>(null);
  const [history, setHistory] = useState<ProviderCallHistoryResponse | null>(null);
  const [provider, setProvider] = useState('');
  const [dataType, setDataType] = useState('');
  const [callStatus, setCallStatus] = useState<ProviderCallStatus | ''>('');
  const [page, setPage] = useState(1);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ParsedApiError | null>(null);

  const load = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [nextStatus, nextHistory] = await Promise.all([
        dataSourcesApi.getStatus(),
        dataSourcesApi.getCalls({
          limit: PAGE_SIZE,
          offset: (page - 1) * PAGE_SIZE,
          provider,
          dataType,
          status: callStatus,
        }),
      ]);
      setStatus(nextStatus);
      setHistory(nextHistory);
    } catch (loadError: unknown) {
      setError(getParsedApiError(loadError));
    } finally {
      setIsLoading(false);
    }
  }, [callStatus, dataType, page, provider]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil((history?.total ?? 0) / PAGE_SIZE));
  const enabledProviders = useMemo(
    () => status?.providers.filter((item) => item.enabled && item.configured) ?? [],
    [status],
  );

  const resetPage = (change: () => void) => {
    setPage(1);
    change();
  };

  return (
    <div className="space-y-4" data-testid="data-source-call-history">
      <SettingsSectionCard title={text.title} description={text.description}>
        <div className="grid gap-px overflow-hidden rounded-lg border settings-border bg-[var(--settings-border-soft)] md:grid-cols-3">
          <div className="settings-surface px-4 py-3">
            <p className="text-xs text-muted-text">{text.configured}</p>
            <p className="mt-1 text-lg font-semibold text-foreground">{enabledProviders.length}</p>
            <p className="mt-1 truncate text-xs text-secondary-text" title={enabledProviders.map((item) => item.name).join('、')}>
              {enabledProviders.map((item) => item.name).join('、') || '-'}
            </p>
          </div>
          <div className="settings-surface px-4 py-3">
            <p className="text-xs text-muted-text">{text.priority}</p>
            <p className="mt-2 break-words font-mono text-xs leading-5 text-foreground">
              {status?.realtimeSourcePriority.join(' → ') || '-'}
            </p>
          </div>
          <div className="settings-surface px-4 py-3">
            <p className="text-xs text-muted-text">{text.logging}</p>
            <p className="mt-1 text-sm font-semibold text-foreground">
              {status?.callLogging.enabled ? text.enabled : text.disabled}
            </p>
            <p className="mt-1 text-xs text-secondary-text">
              {status ? interpolate(text.retention, {
                days: status.callLogging.retentionDays,
                count: status.callLogging.maxRecords,
              }) : '-'}
            </p>
          </div>
        </div>
      </SettingsSectionCard>

      <SettingsSectionCard title={text.callsTitle} description={text.callsDescription}>
        <div className="flex flex-col gap-3 border-b settings-border-soft pb-4 xl:flex-row xl:items-end xl:justify-between">
          <div className="grid flex-1 gap-3 sm:grid-cols-3">
            <Select
              label={text.provider}
              value={provider}
              onChange={(value) => resetPage(() => setProvider(value))}
              options={[
                { value: '', label: text.allProviders },
                ...(history?.providers ?? []).map((item) => ({ value: item, label: item })),
              ]}
            />
            <Select
              label={text.type}
              value={dataType}
              onChange={(value) => resetPage(() => setDataType(value))}
              options={[
                { value: '', label: text.allTypes },
                ...(history?.dataTypes ?? []).map((item) => ({ value: item, label: item })),
              ]}
            />
            <Select
              label={text.result}
              value={callStatus}
              onChange={(value) => resetPage(() => setCallStatus(value as ProviderCallStatus | ''))}
              options={[
                { value: '', label: text.allStatuses },
                { value: 'success', label: text.success },
                { value: 'failed', label: text.failed },
                { value: 'empty', label: text.empty },
              ]}
            />
          </div>
          <Button
            type="button"
            variant="settings-secondary"
            size="md"
            className="h-11 w-11 shrink-0 px-0"
            onClick={() => void load()}
            disabled={isLoading}
            title={text.refresh}
            aria-label={text.refresh}
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} aria-hidden="true" />
          </Button>
        </div>

        {error ? <ApiErrorAlert className="mt-4" error={error} onAction={() => void load()} /> : null}

        <div className="mt-4 grid gap-px overflow-hidden rounded-lg border settings-border bg-[var(--settings-border-soft)] sm:grid-cols-5">
          {[
            [text.success, history?.summary.success ?? 0],
            [text.failed, history?.summary.failed ?? 0],
            [text.empty, history?.summary.empty ?? 0],
            [text.successRate, `${history?.summary.successRate ?? 0}%`],
            [text.averageLatency, history?.summary.averageLatencyMs == null ? '-' : `${history.summary.averageLatencyMs} ms`],
          ].map(([label, value]) => (
            <div key={label} className="settings-surface px-3 py-3">
              <p className="text-xs text-muted-text">{label}</p>
              <p className="mt-1 text-sm font-semibold text-foreground">{value}</p>
            </div>
          ))}
        </div>

        {history?.items.length ? (
          <div className="mt-4 overflow-x-auto rounded-lg border settings-border">
            <table className="w-full min-w-[1060px] table-fixed text-left text-xs">
              <thead className="settings-surface-panel text-muted-text">
                <tr>
                  <th className="w-[132px] px-3 py-3 font-medium">{text.time}</th>
                  <th className="w-[110px] px-3 py-3 font-medium">{text.type}</th>
                  <th className="w-[145px] px-3 py-3 font-medium">{text.provider}</th>
                  <th className="w-[82px] px-3 py-3 font-medium">{text.result}</th>
                  <th className="w-[80px] px-3 py-3 font-medium">{text.latency}</th>
                  <th className="w-[72px] px-3 py-3 font-medium">{text.records}</th>
                  <th className="w-[145px] px-3 py-3 font-medium">{text.fallback}</th>
                  <th className="px-3 py-3 font-medium">{text.detail}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--settings-border-soft)] settings-surface">
                {history.items.map((item) => (
                  <tr key={item.id} className="align-top transition-colors hover:bg-[var(--settings-surface-hover)]">
                    <td className="px-3 py-3 text-secondary-text">{formatDateTime(item.createdAt)}</td>
                    <td className="break-words px-3 py-3 font-mono text-foreground">{item.dataType}</td>
                    <td className="break-words px-3 py-3 text-foreground">
                      <span title={`${item.operation} · ${item.traceId}`}>{item.provider}</span>
                      {item.cacheHit ? <Badge className="ml-1" variant="info">{text.cache}</Badge> : null}
                    </td>
                    <td className="px-3 py-3">
                      <Badge variant={statusVariant(item.status)}>
                        {item.status === 'success' ? text.success : item.status === 'empty' ? text.empty : text.failed}
                      </Badge>
                    </td>
                    <td className="px-3 py-3 tabular-nums text-secondary-text">
                      {item.latencyMs == null ? '-' : `${item.latencyMs} ms`}
                    </td>
                    <td className="px-3 py-3 tabular-nums text-secondary-text">{item.recordCount ?? '-'}</td>
                    <td className="break-words px-3 py-3 text-secondary-text">
                      {item.fallbackFrom || item.fallbackTo
                        ? `${item.fallbackFrom || item.provider} → ${item.fallbackTo || '-'}`
                        : '-'}
                    </td>
                    <td className="break-words px-3 py-3 text-secondary-text">
                      {item.errorMessageSanitized || item.errorType || '-'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : !isLoading && !error ? (
          <EmptyState
            icon={<Database className="h-5 w-5" aria-hidden="true" />}
            title={text.noCalls}
            description={text.noCallsDescription}
            className="mt-4 border settings-border bg-transparent shadow-none"
          />
        ) : null}

        {history && history.total > 0 ? (
          <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs text-muted-text">
              {interpolate(text.page, { page, total: totalPages, count: history.total })}
            </p>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="settings-secondary"
                size="sm"
                className="w-9 px-0"
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                disabled={page <= 1 || isLoading}
                title={text.previous}
                aria-label={text.previous}
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              </Button>
              <Button
                type="button"
                variant="settings-secondary"
                size="sm"
                className="w-9 px-0"
                onClick={() => setPage((value) => Math.min(totalPages, value + 1))}
                disabled={page >= totalPages || isLoading}
                title={text.next}
                aria-label={text.next}
              >
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
          </div>
        ) : null}
      </SettingsSectionCard>
    </div>
  );
}
