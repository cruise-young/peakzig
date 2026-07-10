import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { HotspotThemesPanel } from '../HotspotThemesPanel';

const {
  getAlphaSiftStatus,
  getHotspotDetail,
  getHotspots,
  navigate,
} = vi.hoisted(() => ({
  getAlphaSiftStatus: vi.fn(),
  getHotspotDetail: vi.fn(),
  getHotspots: vi.fn(),
  navigate: vi.fn(),
}));

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => navigate,
  };
});

vi.mock('../../../api/alphasift', () => ({
  alphasiftApi: {
    getStatus: () => getAlphaSiftStatus(),
    getHotspotDetail: (payload: unknown) => getHotspotDetail(payload),
    getHotspots: (payload: unknown) => getHotspots(payload),
  },
}));

const noCacheHint = 'No cached AlphaSift hotspot snapshot. Click refresh to fetch live hotspots.';

const aiHotspot = {
  rank: 1,
  topic: 'AI算力',
  name: 'AI算力',
  heatScore: 92,
  changePct: 6.2,
  leaders: ['中际旭创'],
  sampleStockCount: 8,
};

const aiHotspotDetail = {
  enabled: true,
  provider: 'akshare',
  topic: 'AI算力',
  name: 'AI算力',
  canonicalTopic: '算力',
  summary: 'AI算力 盘中发酵，资金围绕光模块和服务器方向扩散。',
  qualityStatus: 'fresh',
  missingFields: [],
  fallbackUsed: false,
  stale: false,
  sourceErrors: [],
  route: [{
    title: '盘中发酵',
    description: '海外算力订单预期带动板块活跃。',
    source: 'eastmoney_board_change',
    publishedAt: '2026-07-07T09:30:00+08:00',
  }],
  timeline: [],
  stocks: [{
    code: '300000',
    name: '中际旭创',
    role: '核心龙头',
    hotStockScore: 88,
    source: 'leader_stocks',
    sourceConfidence: 0.65,
    fallbackUsed: false,
  }],
  stockCount: 1,
};

describe('HotspotThemesPanel', () => {
  beforeEach(() => {
    getAlphaSiftStatus.mockReset();
    getHotspots.mockReset();
    getHotspotDetail.mockReset();
    navigate.mockReset();

    getAlphaSiftStatus.mockResolvedValue({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    getHotspots.mockResolvedValue({
      enabled: true,
      provider: 'akshare',
      hotspots: [aiHotspot],
      hotspotCount: 1,
      cachedAt: '2026-07-07T10:00:00+08:00',
    });
    getHotspotDetail.mockResolvedValue(aiHotspotDetail);
  });

  it('loads hotspot themes, shows details, and opens stock analysis', async () => {
    render(<HotspotThemesPanel />);

    await waitFor(() => {
      expect(getHotspots).toHaveBeenCalledWith({ provider: 'akshare', top: 12, refresh: false });
    });

    fireEvent.click(screen.getByRole('button', { name: /展开热点题材/ }));
    fireEvent.click(await screen.findByRole('button', { name: /AI算力/ }));

    await waitFor(() => {
      expect(getHotspotDetail).toHaveBeenCalledWith({ topic: 'AI算力', provider: 'akshare', refresh: false });
    });
    expect(await screen.findByText('标准题材：算力')).toBeInTheDocument();
    expect(screen.getByText('盘中发酵')).toBeInTheDocument();
    expect(screen.getByText('中际旭创')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /分析 中际旭创/ }));

    expect(navigate).toHaveBeenCalledWith('/', {
      state: {
        stockCode: '300000',
        stockName: '中际旭创',
        autoAnalyze: true,
        selectionSource: 'alphasift_hotspot',
      },
    });
  });

  it('localizes the backend no-cache hint', async () => {
    getHotspots.mockResolvedValueOnce({
      enabled: true,
      provider: 'akshare',
      hotspots: [],
      hotspotCount: 0,
      message: noCacheHint,
      sourceErrors: [],
    });

    render(<HotspotThemesPanel />);

    expect(await screen.findByText('暂无缓存热点题材，展开后可点击刷新拉取实时数据。')).toBeInTheDocument();
    expect(screen.queryByText(/No cached AlphaSift/)).not.toBeInTheDocument();
  });

  it('uses prefetched hotspot details without requesting them again', async () => {
    getHotspots.mockResolvedValueOnce({
      enabled: true,
      provider: 'akshare',
      hotspots: [aiHotspot],
      hotspotCount: 1,
      cachedAt: '2026-07-07T10:00:00+08:00',
      details: {
        AI算力: aiHotspotDetail,
      },
    });

    render(<HotspotThemesPanel />);

    await waitFor(() => expect(getHotspots).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: /展开热点题材/ }));
    fireEvent.click(await screen.findByRole('button', { name: /AI算力/ }));

    expect(await screen.findByText('AI算力 盘中发酵，资金围绕光模块和服务器方向扩散。')).toBeInTheDocument();
    expect(getHotspotDetail).not.toHaveBeenCalled();
  });
});
