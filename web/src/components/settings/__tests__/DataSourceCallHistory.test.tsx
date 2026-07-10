import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DataSourceCallHistory } from '../DataSourceCallHistory';

const { getStatus, getCalls } = vi.hoisted(() => ({
  getStatus: vi.fn(),
  getCalls: vi.fn(),
}));

vi.mock('../../../api/dataSources', async () => {
  const actual = await vi.importActual<typeof import('../../../api/dataSources')>('../../../api/dataSources');
  return {
    ...actual,
    dataSourcesApi: { getStatus, getCalls },
  };
});

describe('DataSourceCallHistory', () => {
  beforeEach(() => {
    getStatus.mockReset();
    getCalls.mockReset();
    getStatus.mockResolvedValue({
      generatedAt: '2026-07-10T08:00:00Z',
      realtimeSourcePriority: ['a_stock_data', 'tencent'],
      providers: [
        {
          providerId: 'a_stock_data',
          name: 'AStockData',
          kind: 'market',
          enabled: true,
          configured: true,
          requiresCredentials: false,
          capabilities: ['A股实时行情'],
        },
      ],
      callLogging: { enabled: true, retentionDays: 30, maxRecords: 5000 },
    });
    getCalls.mockImplementation(async ({ status = '', offset = 0 }) => ({
      items: [
        {
          id: offset + 1,
          traceId: 'trace-1',
          dataType: 'realtime_quote',
          provider: 'TencentFetcher',
          operation: 'get_realtime_quote',
          status: status || 'success',
          success: status !== 'failed',
          latencyMs: 28,
          recordCount: 1,
          errorType: status === 'failed' ? 'timeout' : null,
          errorMessageSanitized: status === 'failed' ? 'request timeout' : null,
          fallbackTo: status === 'failed' ? 'AkshareFetcher' : null,
          createdAt: '2026-07-10T08:00:00Z',
        },
      ],
      total: 30,
      limit: 25,
      offset,
      summary: { success: 20, failed: 8, empty: 2, successRate: 66.7, averageLatencyMs: 42.5 },
      providers: ['TencentFetcher', 'AkshareFetcher'],
      dataTypes: ['realtime_quote', 'daily_data'],
    }));
  });

  it('renders status, call outcomes, filters, and pagination', async () => {
    render(<DataSourceCallHistory />);

    expect(await screen.findByText('AStockData')).toBeInTheDocument();
    expect(screen.getByText('a_stock_data → tencent')).toBeInTheDocument();
    expect(screen.getByText('66.7%')).toBeInTheDocument();
    expect(screen.getAllByText('TencentFetcher')).toHaveLength(2);

    fireEvent.change(screen.getByLabelText('结果'), { target: { value: 'failed' } });
    await waitFor(() => expect(getCalls).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'failed', offset: 0 })));
    expect(await screen.findByText('request timeout')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    await waitFor(() => expect(getCalls).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 25 })));
  });
});
