import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import StockScreeningPage from '../StockScreeningPage';

const {
  enableAlphaSift,
  getAlphaSiftStatus,
  getOpportunityRadar,
  getOpportunityRadarThemes,
  getScreenHistory,
  getScreenHistoryDetail,
  backtestScreenHistory,
  notifyScreenHistory,
  getStrategies,
  getScreenTask,
  buildStockDetailPayloadFromCandidate,
  navigate,
  openStockDetailWindow,
  resetLastScreenResult,
  screenStocks,
  startScreenTask,
} = vi.hoisted(() => {
  let lastScreenResult: unknown = null;
  const screenStocks = vi.fn();
  const startScreenTask = vi.fn(async (payload: unknown) => {
    lastScreenResult = await screenStocks(payload);
    return {
      taskId: 'screen-task-1',
      traceId: 'screen-task-1',
      status: 'pending',
      message: 'AlphaSift 选股任务已提交',
      strategy: 'dual_low',
      market: 'cn',
      maxResults: 3,
    };
  });
  const getScreenTask = vi.fn(async (taskId: string) => {
    void taskId;
    return {
      taskId: 'screen-task-1',
      traceId: 'screen-task-1',
      status: 'completed',
      progress: 100,
      message: '任务执行完成',
      result: lastScreenResult,
    };
  });
  return {
    enableAlphaSift: vi.fn(),
    getAlphaSiftStatus: vi.fn(),
    getOpportunityRadar: vi.fn(),
    getOpportunityRadarThemes: vi.fn(),
    getScreenHistory: vi.fn(),
    getScreenHistoryDetail: vi.fn(),
    backtestScreenHistory: vi.fn(),
    notifyScreenHistory: vi.fn(),
    getStrategies: vi.fn(),
    getScreenTask,
    buildStockDetailPayloadFromCandidate: vi.fn((candidate: { code?: string; name?: string }) => ({
      meta: {
        source: 'screening_candidate',
        stockCode: candidate.code || '',
        stockName: candidate.name || candidate.code || '',
      },
      headline: {
        title: candidate.name || candidate.code || '',
      },
      metrics: [],
      sections: [],
      boards: [],
      news: [],
      warnings: [],
      trace: {},
      sourceLabel: '选股候选',
    })),
    navigate: vi.fn(),
    openStockDetailWindow: vi.fn((payloadInput: unknown) => {
      if (typeof payloadInput === 'function') {
        payloadInput();
      }
    }),
    resetLastScreenResult: () => {
      lastScreenResult = null;
    },
    screenStocks,
    startScreenTask,
  };
});

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => navigate,
  };
});

vi.mock('../../api/alphasift', () => ({
  alphasiftApi: {
    enable: () => enableAlphaSift(),
    getStatus: () => getAlphaSiftStatus(),
    getStrategies: () => getStrategies(),
    getScreenTask: (taskId: string) => getScreenTask(taskId),
    getScreenHistory: (payload: unknown) => getScreenHistory(payload),
    getScreenHistoryDetail: (historyId: number) => getScreenHistoryDetail(historyId),
    backtestScreenHistory: (historyId: number, payload: unknown) => backtestScreenHistory(historyId, payload),
    notifyScreenHistory: (historyId: number) => notifyScreenHistory(historyId),
    screen: (payload: unknown) => screenStocks(payload),
    startScreen: (payload: unknown) => startScreenTask(payload),
  },
}));

vi.mock('../../api/opportunityRadar', () => ({
  opportunityRadarApi: {
    get: (payload: unknown) => getOpportunityRadar(payload),
    getThemes: (payload: unknown) => getOpportunityRadarThemes(payload),
  },
}));

vi.mock('../../utils/stockDetailPayload', () => ({
  buildStockDetailPayloadFromCandidate,
  openStockDetailWindow,
}));

const mockStrategiesResponse = {
  enabled: true,
  strategies: [
    {
      id: 'dual_low',
      name: 'Dual Low',
      title: 'Dual Low',
      description: 'Low valuation strategy',
      category: 'value',
      tag: 'value',
      tags: ['value'],
      marketScope: ['cn'],
    },
  ],
  strategyCount: 1,
};

function createDeferred<T>() {
  let resolve: (value: T) => void = () => {};
  let reject: (reason?: unknown) => void = () => {};
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe('StockScreeningPage', () => {
  beforeEach(() => {
    enableAlphaSift.mockReset();
    getAlphaSiftStatus.mockReset();
    getOpportunityRadar.mockReset();
    getOpportunityRadarThemes.mockReset();
    getScreenHistory.mockReset();
    getScreenHistoryDetail.mockReset();
    backtestScreenHistory.mockReset();
    notifyScreenHistory.mockReset();
    getStrategies.mockReset();
    getScreenTask.mockClear();
    buildStockDetailPayloadFromCandidate.mockClear();
    navigate.mockReset();
    openStockDetailWindow.mockClear();
    resetLastScreenResult();
    screenStocks.mockReset();
    startScreenTask.mockClear();
    getStrategies.mockResolvedValue(mockStrategiesResponse);
    getOpportunityRadar.mockResolvedValue({
      market: 'cn',
      generatedAt: '2026-07-06T09:45:00',
      composite: {
        score: 62,
        label: '分化轮动',
        regime: 'rotation',
        actionBias: '精选观察',
        riskLevel: '中',
        summary: '市场分化，优先观察资金与强度共振方向。',
      },
      components: [
        { name: '资金流向', score: 58, label: '均衡拉锯', weight: 0.25 },
        { name: '板块情绪', score: 60, label: '偏热', weight: 0.25 },
      ],
      directions: [
        {
          name: '半导体',
          group: '题材',
          changePct: 3.2,
          flowSide: 'inflow',
          flowValue100m: 8.2,
          dataQuality: 'ok',
          score: 78,
          stance: '主线观察',
          entryHint: '回踩承接后观察。',
          stopLossHint: '跌破启动日低点退出。',
          takeProfitHint: '放量滞涨后分批止盈。',
        },
      ],
      marketOverview: {
        date: '2026-07-06',
        upCount: 3000,
        downCount: 1800,
        flatCount: 100,
        limitUpCount: 60,
        limitDownCount: 8,
        totalAmount: 10000,
      },
      notes: [],
      nextSteps: ['用 AlphaSift 全市场选股筛出方向内候选股'],
      disclaimer: '仅用于投研辅助和交易计划生成，不构成投资建议。',
    });
    getOpportunityRadarThemes.mockResolvedValue({
      generatedAt: '2026-07-06T09:46:00',
      topics: ['创新药', '半导体'],
      themes: [
        {
          topic: '创新药',
          name: '创新药',
          score: 76,
          label: '强势发酵',
          stance: '主线候选',
          components: { priceStrength: 72, breadth: 66, leadership: 80, activity: 78 },
          metrics: {
            avgChangePct: 1.39,
            maxChangePct: 1.39,
            positiveRatio: 1,
            mainNetInflow100m: 0.01,
            eventCount: 1076,
            stockCount: 0,
            leaderName: '万邦医药',
          },
          leaders: [{ code: '301520', name: '万邦医药', role: '大笔买入' }],
          stockCount: 0,
          summary: '创新药公开板块涨跌幅 1.39%；盘中异动 1076 次',
          latestRoute: {},
          entryHint: '优先等板块分歧回流。',
          stopLossHint: '以龙头启动日低点作为失效线。',
          takeProfitHint: '放量滞涨后分批兑现。',
          dataQuality: 'partial',
          sourceErrors: [],
        },
      ],
      themeCount: 1,
      source: {
        type: 'public_composite',
        providers: ['EastMoney public board changes'],
        paidHotListUsed: false,
        cacheUsed: false,
        snapshotAt: '2026-07-06T09:46:00',
      },
      notes: [],
      sourceErrors: [],
      disclaimer: '仅用于投研辅助和交易计划生成，不构成投资建议。',
    });
    getScreenHistory.mockResolvedValue({
      total: 1,
      page: 1,
      limit: 10,
      items: [{
        id: 12,
        queryId: 'screen-task-0',
        createdAt: '2026-07-06T16:05:00',
        strategy: 'dual_low',
        market: 'cn',
        candidateCount: 2,
        score: 72,
        summary: 'AlphaSift 选股完成，候选 2 条。',
        topCandidates: [
          { rank: 1, code: '300000', name: '中际旭创', score: 88 },
          { rank: 2, code: '600000', name: '浦发银行', score: 76 },
        ],
      }],
    });
    getScreenHistoryDetail.mockResolvedValue({
      id: 12,
      queryId: 'screen-task-0',
      createdAt: '2026-07-06T16:05:00',
      strategy: 'dual_low',
      market: 'cn',
      candidateCount: 2,
      score: 72,
      summary: 'AlphaSift 选股完成，候选 2 条。',
      topCandidates: [
        { rank: 1, code: '300000', name: '中际旭创', score: 88 },
        { rank: 2, code: '600000', name: '浦发银行', score: 76 },
      ],
      candidates: [
        {
          rank: 1,
          code: '300000',
          name: '历史通信股',
          score: 88,
          llmScore: 91,
          llmConfidence: 0.8,
          industry: '通信设备',
          price: 100,
          changePct: 3.2,
          amount: 1500000000,
          riskLevel: 'low',
          riskFlags: ['高位震荡'],
          reason: '资金强度和趋势质量共振。',
          recommendedPositionPct: 0.25,
          factorScores: { fund_flow: 88, momentum: 76 },
          dsaResearchProfile: {
            technicalScore: 76,
            capitalScore: 88,
            catalystScore: 70,
            riskPenalty: 4,
            usMarketAdjustment: 2.5,
            usMarketRiskPenalty: 0,
            usMarketSensitive: true,
            scoreAdjustment: 3.2,
            decisionSupport: 'positive',
            summary: '证据偏强，技术 76，资金 88，催化 70，风险扣分 4；美股收盘外围偏暖修正 2.5；关键数据完整',
          },
          dsaContext: {
            usMarketClose: {
              status: 'available',
              label: '外围偏暖',
              summary: '美股收盘外围偏暖：纳斯达克综合 +1.20%，费半ETF +2.30%。',
              indices: [{ symbol: 'IXIC', name: '纳斯达克综合', changePct: 1.2 }],
            },
          },
          dsaResearchTable: [
            { item: '技术面', content: '收盘价100元，站上MA5，momentum 76，趋势结构偏强。', source: 'peakzig 三轮复核' },
            { item: '资金面', content: '成交额15.00亿，fund_flow 88，资金参与度较高。', source: '公开行情/策略因子' },
            { item: '美股收盘', content: '美股收盘外围偏暖：纳斯达克综合 +1.20%，费半ETF +2.30%。', source: 'YFinance' },
            { item: '催化因素', content: '所属行业/概念：通信设备；公开资讯待补充。', source: '公开板块/资讯搜索' },
            { item: '明日观察买点', content: '回踩98元附近承接不破，或放量突破103元。', source: 'peakzig 风控' },
            { item: '止损位', content: '止损93元，跌破且30分钟无法收回退出。', source: '交易计划' },
            { item: '目标涨幅区间', content: '目标价115元，对应约+6.75%~+15%。', source: '交易计划' },
            { item: '风险点', content: '高位震荡，需要跟踪板块退潮。', source: 'peakzig 风控' },
            { item: '综合评分', content: '综合评分88/100；推荐仓位25%。', source: 'peakzig 复核' },
          ],
          raw: {},
        },
        {
          rank: 2,
          code: '600000',
          name: '浦发银行',
          score: 76,
          llmScore: 70,
          industry: '银行',
          price: 10,
          changePct: -0.5,
          amount: 500000000,
          riskLevel: 'medium',
          riskFlags: [],
          reason: '低估值观察。',
          factorScores: { value: 80, stability: 62 },
          raw: {},
        },
      ],
      raw: {
        llmRanked: false,
        warnings: ['LLM ranking failed, falling back to screen_score: Missing gemini_api_key'],
      },
    });
    backtestScreenHistory.mockResolvedValue({
      historyId: 12,
      analysisDate: '2026-07-06',
      evalWindowDays: 10,
      candidateCount: 2,
      completed: 2,
      insufficient: 0,
      errors: 0,
      winRatePct: 50,
      avgSimulatedReturnPct: 1.2,
      best: { rank: 1, code: '300000', name: '中际旭创', evalStatus: 'completed', simulatedReturnPct: 4.5 },
      worst: { rank: 2, code: '600000', name: '浦发银行', evalStatus: 'completed', simulatedReturnPct: -2.1 },
      items: [
        { rank: 1, code: '300000', name: '中际旭创', evalStatus: 'completed', startPrice: 100, simulatedReturnPct: 4.5, firstHit: 'take_profit' },
        { rank: 2, code: '600000', name: '浦发银行', evalStatus: 'completed', startPrice: 10, simulatedReturnPct: -2.1, firstHit: 'stop_loss' },
      ],
      strategyFix: {
        summary: '已完成 2 只候选复盘，胜率 50.0%，平均模拟收益 1.20%',
        actions: ['提高资金强度权重。'],
      },
    });
    notifyScreenHistory.mockResolvedValue({
      historyId: 12,
      success: true,
      status: 'sent',
      message: '选股结果已重新发送到飞书',
    });
    window.sessionStorage.clear();
  });

  it('re-syncs enabled state when AlphaSift availability check fails after config is enabled', async () => {
    getAlphaSiftStatus
      .mockResolvedValueOnce({
        enabled: false,
        available: false,
        installSpecIsDefault: true,
      })
      .mockResolvedValueOnce({
        enabled: true,
        available: false,
        installSpecIsDefault: true,
      });
    enableAlphaSift.mockRejectedValueOnce(new Error('AlphaSift 适配层不可用。请执行 pip install -r requirements.txt'));

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股未开启')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /运行选股/ })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '开启 AlphaSift' }));

    await waitFor(() => expect(getAlphaSiftStatus).toHaveBeenCalledTimes(2));
    expect(screen.getByText('选股未开启')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /运行选股/ })).toBeDisabled();
    expect(screen.getByText(/适配层当前不可用/)).toBeInTheDocument();
    expect(screen.getByText('AlphaSift 适配层不可用。请执行 pip install -r requirements.txt')).toBeInTheDocument();
  });

  it('shows input strategy when strategy is not in preset list', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValue({
      enabled: true,
      candidates: [],
      candidateCount: 0,
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('策略参数'), {
      target: { value: 'custom_strategy_alpha' },
    });

    expect(screen.getByDisplayValue('custom_strategy_alpha')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));
    await waitFor(() => expect(screenStocks).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByText(/自定义策略 \(custom_strategy_alpha\)/)).toBeInTheDocument());
  });

  it('uses supported AlphaSift strategy ids and cn market', async () => {
    getStrategies.mockResolvedValueOnce({
      enabled: true,
      strategies: [
        { id: 'balanced_alpha', name: '平衡选股', description: 'desc', category: '框架' },
        { id: 'capital_heat', name: '资金热度', description: 'desc', category: '动量' },
        { id: 'dual_low', name: '双低', description: 'desc', category: '价值' },
        { id: 'oversold_reversal', name: '超跌', description: 'desc', category: '反转' },
        { id: 'shrink_pullback', name: '缩量回踩', description: 'desc', category: '趋势' },
      ],
      strategyCount: 5,
    });
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValue({
      enabled: true,
      candidates: [],
      candidateCount: 0,
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();

    const marketSelect = screen.getByLabelText('市场') as HTMLSelectElement;
    expect(Array.from(marketSelect.options).map((option) => option.value)).toEqual(['cn']);

    [
      ['平衡选股', 'balanced_alpha'],
      ['资金热度', 'capital_heat'],
      ['超跌', 'oversold_reversal'],
      ['缩量回踩', 'shrink_pullback'],
    ].forEach(([label, id]) => {
      fireEvent.click(screen.getByRole('button', { name: new RegExp(label) }));
      expect(screen.getByDisplayValue(id)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));
    await waitFor(() => expect(screenStocks).toHaveBeenCalledTimes(1));
    expect(screenStocks).toHaveBeenCalledWith({
      market: 'cn',
      strategy: 'shrink_pullback',
      maxResults: 5,
    });
  });

  it('clears previous screening candidates when strategy changes', async () => {
    getStrategies.mockResolvedValueOnce({
      enabled: true,
      strategies: [
        { id: 'dual_low', name: '双低选股', description: 'desc', category: '价值' },
        { id: 'capital_heat', name: '资金热度', description: 'desc', category: '动量' },
      ],
      strategyCount: 2,
    });
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '000001',
          name: '旧策略股票',
          score: 88.5,
          reason: 'old result',
          raw: {},
        },
      ],
      candidateCount: 1,
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect((await screen.findAllByText('旧策略股票')).length).toBeGreaterThan(0);
    expect(screen.getByText('选股完成')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /资金热度/ }));

    expect(screen.queryByText('旧策略股票')).not.toBeInTheDocument();
    expect(screen.getByText('等待运行')).toBeInTheDocument();
    expect(screen.getByText('当前策略：资金热度 · A 股')).toBeInTheDocument();
  });

  it('restores an in-flight screening task after remounting the page', async () => {
    getAlphaSiftStatus.mockResolvedValue({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '000001',
          name: '恢复后的候选',
          score: 88.5,
          reason: 'restored result',
          raw: {},
        },
      ],
      candidateCount: 1,
    });
    getScreenTask
      .mockResolvedValueOnce({
        taskId: 'screen-task-1',
        traceId: 'screen-task-1',
        status: 'processing',
        progress: 35,
        message: '正在执行 AlphaSift 选股',
        result: null,
      })
      .mockResolvedValueOnce({
        taskId: 'screen-task-1',
        traceId: 'screen-task-1',
        status: 'completed',
        progress: 100,
        message: '任务执行完成',
        result: {
          enabled: true,
          candidates: [
            {
              rank: 1,
              code: '000001',
              name: '恢复后的候选',
              score: 88.5,
              reason: 'restored result',
              raw: {},
            },
          ],
          candidateCount: 1,
        },
      });

    const firstRender = render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect(await screen.findByText('选股运行中')).toBeInTheDocument();
    expect(window.sessionStorage.getItem('dsa.alphasift.activeScreenTask.v1')).toContain('screen-task-1');

    firstRender.unmount();
    render(<StockScreeningPage />);

    expect((await screen.findAllByText('恢复后的候选')).length).toBeGreaterThan(0);
    expect(screen.getByText('选股完成')).toBeInTheDocument();
    expect(window.sessionStorage.getItem('dsa.alphasift.activeScreenTask.v1')).toBeNull();
  });

  it('keeps a restored screening task recoverable when status polling times out', async () => {
    getAlphaSiftStatus.mockResolvedValue({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    window.sessionStorage.setItem('dsa.alphasift.activeScreenTask.v1', JSON.stringify({
      taskId: 'screen-task-1',
      market: 'cn',
      strategy: 'dual_low',
      maxResults: 3,
    }));
    getScreenTask.mockRejectedValueOnce(Object.assign(new Error('timeout of 30000ms exceeded'), {
      code: 'ECONNABORTED',
    }));

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股任务运行中')).toBeInTheDocument();
    await waitFor(() => expect(getScreenTask).toHaveBeenCalledTimes(1));
    expect(screen.getByText('选股运行中')).toBeInTheDocument();
    expect(screen.getByText('选股任务仍在后台运行，状态轮询暂时超时，将自动重试。')).toBeInTheDocument();
    expect(screen.queryByText(/连接上游服务超时/)).not.toBeInTheDocument();
    expect(window.sessionStorage.getItem('dsa.alphasift.activeScreenTask.v1')).toContain('screen-task-1');
  });

  it('caps recommended positions to a confidence-based portfolio target', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: Array.from({ length: 5 }, (_, index) => ({
        rank: index + 1,
        code: `30000${index}`,
        name: `组合股${index + 1}`,
        industry: '半导体',
        price: 10 + index,
        score: 95,
        reason: '强势候选。',
        recommendedPositionPct: 0.3,
        raw: {},
      })),
      candidateCount: 5,
      llmRanked: true,
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect((await screen.findAllByText('组合股1')).length).toBeGreaterThan(0);
    expect(screen.getByText('300000 · 点击打开个股详情')).toBeInTheDocument();
    expect(screen.getAllByText('15%').length).toBeGreaterThanOrEqual(5);
    expect(screen.getAllByText('组合仓位').length).toBeGreaterThanOrEqual(5);
    fireEvent.click(screen.getByText('300000 · 点击打开个股详情'));
    expect(openStockDetailWindow).toHaveBeenCalledTimes(1);
    expect(buildStockDetailPayloadFromCandidate).toHaveBeenCalledWith(
      expect.objectContaining({ code: '300000', name: '组合股1' }),
      expect.objectContaining({ strategyName: 'Dual Low', marketLabel: 'A 股' }),
    );
  });

  it('surfaces AlphaSift LLM fallback instead of showing empty LLM fields as normal', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '000001',
          name: '平安银行',
          score: 88.5,
          reason: '本地后置评分: value_quality',
          amount: 1042000000,
          factorScores: {
            value: 87.44,
            liquidity: 93.33,
          },
          raw: {},
        },
      ],
      candidateCount: 1,
      snapshotCount: 5193,
      afterFilterCount: 20,
      llmRanked: false,
      warnings: ['LLM ranking failed, falling back to screen_score: Missing gemini_api_key'],
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect(await screen.findByText('LLM 已降级')).toBeInTheDocument();
    expect(screen.getByText(/缺少可用 LLM API Key/)).toBeInTheDocument();
    expect(screen.queryByText(/Missing gemini_api_key/)).not.toBeInTheDocument();
    expect(screen.getByText('000001 · 点击打开个股详情')).toBeInTheDocument();
    fireEvent.click(screen.getByText('000001 · 点击打开个股详情'));
    expect(openStockDetailWindow).toHaveBeenCalledTimes(1);
    expect(buildStockDetailPayloadFromCandidate).toHaveBeenCalledWith(
      expect.objectContaining({ code: '000001', name: '平安银行' }),
      expect.objectContaining({ strategyName: 'Dual Low', marketLabel: 'A 股' }),
    );
  });

  it('deduplicates AlphaSift snapshot fallback warnings and source errors', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '601919',
          name: '中远海控',
          score: 82.88,
          llmScore: 82,
          riskLevel: 'low',
          raw: {},
        },
      ],
      candidateCount: 1,
      llmRanked: true,
      warnings: ['Snapshot source fallback: tushare: tushare trade_cal returned no open trading days'],
      sourceErrors: ['tushare: tushare trade_cal returned no open trading days'],
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect(await screen.findByText('AlphaSift 提示')).toBeInTheDocument();
    expect(screen.getAllByText('数据源降级：tushare（交易日历暂无可用开市日）')).toHaveLength(1);
    expect(screen.queryByText(/trade_cal returned no open trading days/)).not.toBeInTheDocument();
  });

  it('shows selected screening history data in the stock results section', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股历史')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /选股历史 12/ }));
    await waitFor(() => expect(getScreenHistoryDetail).toHaveBeenCalledWith(12));
    expect(await screen.findByRole('heading', { name: /选股结果.*历史 #12/ })).toBeInTheDocument();
    const degradedBadge = screen.getByText('LLM已降级');
    expect(degradedBadge).toHaveAttribute('aria-label', expect.stringContaining('LLM 重排失败：缺少可用 LLM API Key'));
    expect(screen.queryByText('LLM 已降级')).not.toBeInTheDocument();
    expect(screen.getByText('双低选股')).toBeInTheDocument();
    expect(screen.getAllByText('通信设备').length).toBeGreaterThan(0);
    expect(screen.getAllByText('历史通信股').length).toBeGreaterThan(0);
    expect(screen.getAllByText('3.20%').some((element) => element.classList.contains('text-red-500'))).toBe(true);
    expect(screen.getByText('300000 · 点击打开个股详情')).toBeInTheDocument();
    expect(screen.queryByText('300000 · 点击展开详情')).not.toBeInTheDocument();
    expect(screen.queryByText('300000 · 收起详情')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('300000 · 点击打开个股详情'));
    expect(openStockDetailWindow).toHaveBeenCalledTimes(1);
    expect(buildStockDetailPayloadFromCandidate).toHaveBeenCalledWith(
      expect.objectContaining({ code: '300000', name: '历史通信股' }),
      expect.objectContaining({ screenMeta: expect.objectContaining({ historyId: 12 }), strategyName: 'Dual Low', marketLabel: 'A 股' }),
    );

    fireEvent.click(screen.getByRole('button', { name: /review/ }));
    await waitFor(() => expect(backtestScreenHistory).toHaveBeenCalledWith(12, {
      evalWindowDays: 10,
      maxCandidates: 20,
      stopLossPct: 7,
      takeProfitPct: 15,
    }));
    expect(await screen.findByText('历史 #12 复盘')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /notify/ }));
    await waitFor(() => expect(notifyScreenHistory).toHaveBeenCalledWith(12));
    expect(await screen.findByText('选股结果已重新发送到飞书')).toBeInTheDocument();
  });

  it('loads the latest screening history result by default', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    getScreenHistory.mockResolvedValueOnce({
      total: 2,
      page: 1,
      limit: 10,
      items: [
        {
          id: 12,
          queryId: 'screen-task-12',
          createdAt: '2026-07-06T16:05:00',
          strategy: 'dual_low',
          market: 'cn',
          candidateCount: 1,
          score: 72,
          summary: '旧历史。',
          topCandidates: [{ rank: 1, code: '300012', name: '旧历史股', score: 72 }],
        },
        {
          id: 13,
          queryId: 'screen-task-13',
          createdAt: '2026-07-07T16:05:00',
          strategy: 'dual_low',
          market: 'cn',
          candidateCount: 1,
          score: 89,
          summary: '新历史。',
          topCandidates: [{ rank: 1, code: '300013', name: '新历史股', score: 89 }],
        },
      ],
    });
    getScreenHistoryDetail.mockResolvedValueOnce({
      id: 13,
      queryId: 'screen-task-13',
      createdAt: '2026-07-07T16:05:00',
      strategy: 'dual_low',
      market: 'cn',
      candidateCount: 1,
      score: 89,
      summary: '新历史。',
      topCandidates: [{ rank: 1, code: '300013', name: '新历史股', score: 89 }],
      candidates: [
        {
          rank: 1,
          code: '300013',
          name: '新历史股',
          score: 89,
          llmScore: 90,
          industry: '半导体',
          price: 50,
          changePct: 2.1,
          amount: 200000000,
          riskLevel: 'low',
          riskFlags: [],
          reason: '默认展示最新历史。',
          factorScores: { fund_flow: 89 },
          raw: {},
        },
      ],
      raw: {},
    });

    render(<StockScreeningPage />);

    await waitFor(() => expect(getScreenHistoryDetail).toHaveBeenCalledWith(13));
    expect(await screen.findByRole('heading', { name: /选股结果.*历史 #13/ })).toBeInTheDocument();
    expect(screen.getAllByText('新历史股').length).toBeGreaterThan(0);
    expect(screen.getAllByText('默认展示最新历史。').length).toBeGreaterThan(0);
  });

  it('switches screening history details and ignores stale detail responses', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    getScreenHistory.mockResolvedValueOnce({
      total: 2,
      page: 1,
      limit: 10,
      items: [
        {
          id: 12,
          queryId: 'screen-task-12',
          createdAt: '2026-07-06T16:05:00',
          strategy: 'dual_low',
          market: 'cn',
          candidateCount: 1,
          score: 72,
          summary: '旧历史。',
          topCandidates: [{ rank: 1, code: '300012', name: '旧历史股', score: 72 }],
        },
        {
          id: 13,
          queryId: 'screen-task-13',
          createdAt: '2026-07-07T16:05:00',
          strategy: 'dual_low',
          market: 'cn',
          candidateCount: 1,
          score: 89,
          summary: '新历史。',
          topCandidates: [{ rank: 1, code: '300013', name: '新历史股', score: 89 }],
        },
      ],
    });

    const staleDetail = createDeferred<unknown>();
    getScreenHistoryDetail.mockImplementation((historyId: number) => {
      if (historyId === 12) {
        return staleDetail.promise;
      }
      return Promise.resolve({
        id: 13,
        queryId: 'screen-task-13',
        createdAt: '2026-07-07T16:05:00',
        strategy: 'dual_low',
        market: 'cn',
        candidateCount: 1,
        score: 89,
        summary: '新历史。',
        topCandidates: [{ rank: 1, code: '300013', name: '新历史股', score: 89 }],
        candidates: [
          {
            rank: 1,
            code: '300013',
            name: '新历史股',
            score: 89,
            llmScore: 90,
            industry: '半导体',
            price: 50,
            changePct: 2.1,
            amount: 200000000,
            riskLevel: 'low',
            riskFlags: [],
            reason: '新历史资金强度更高。',
            factorScores: { fund_flow: 89 },
            raw: {},
          },
        ],
        raw: {},
      });
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股历史')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /选股历史 12/ }));
    await waitFor(() => expect(getScreenHistoryDetail).toHaveBeenCalledWith(12));

    fireEvent.click(screen.getByRole('button', { name: /选股历史 13/ }));

    await waitFor(() => expect(getScreenHistoryDetail).toHaveBeenCalledWith(13));
    expect(await screen.findByRole('heading', { name: /选股结果.*历史 #13/ })).toBeInTheDocument();
    expect(screen.getAllByText('新历史股').length).toBeGreaterThan(0);
    expect(screen.getAllByText('新历史资金强度更高。').length).toBeGreaterThan(0);

    await act(async () => {
      staleDetail.resolve({
        id: 12,
        queryId: 'screen-task-12',
        createdAt: '2026-07-06T16:05:00',
        strategy: 'dual_low',
        market: 'cn',
        candidateCount: 1,
        score: 72,
        summary: '旧历史。',
        topCandidates: [{ rank: 1, code: '300012', name: '旧历史股', score: 72 }],
        candidates: [
          {
            rank: 1,
            code: '300012',
            name: '旧历史股',
            score: 72,
            llmScore: 70,
            industry: '通信设备',
            price: 20,
            changePct: 1,
            amount: 100000000,
            riskLevel: 'medium',
            riskFlags: [],
            reason: '旧历史不应覆盖。',
            factorScores: { fund_flow: 72 },
            raw: {},
          },
        ],
        raw: {},
      });
    });

    expect(screen.getByRole('heading', { name: /选股结果.*历史 #13/ })).toBeInTheDocument();
    expect(screen.getAllByText('新历史股').length).toBeGreaterThan(0);
    expect(screen.queryByText('旧历史不应覆盖。')).not.toBeInTheDocument();
  });

  it('sanitizes long AlphaSift source diagnostics and keeps the alert constrained', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '600016',
          name: '民生银行',
          score: 80.12,
          raw: {},
        },
      ],
      candidateCount: 1,
      llmRanked: true,
      warnings: [
        "Snapshot source fallback: efinance: HTTPConnectionPool(host='push2.eastmoney.com', port=80): Max retries exceeded with url: /api/qt/clist/get?pn=1&pz=200&po=1&fields=f12%2Cf14%2Cf2%2Cf3 (Caused by ProtocolError('Connection aborted.', RemoteDisconnected('Remote end closed connection without response')))",
        "Snapshot source fallback: akshare_em: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))",
      ],
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    const efinanceWarning = await screen.findByText('数据源降级：efinance（网络连接中断）');
    const alert = efinanceWarning.closest('[role="alert"]');
    expect(alert).toHaveClass('max-w-full');
    expect(efinanceWarning).toBeInTheDocument();
    expect(screen.getByText('数据源降级：akshare_em（网络连接中断）')).toBeInTheDocument();
    expect(screen.queryByText(/HTTPConnectionPool/)).not.toBeInTheDocument();
    expect(screen.queryByText(/\/api\/qt\/clist\/get/)).not.toBeInTheDocument();
    expect(screen.queryByText(/RemoteDisconnected/)).not.toBeInTheDocument();
  });

  it('shows peakzig enrichment summary, news, and enrichment metadata', async () => {
    getAlphaSiftStatus.mockResolvedValueOnce({
      enabled: true,
      available: true,
      installSpecIsDefault: true,
    });
    screenStocks.mockResolvedValueOnce({
      enabled: true,
      candidates: [
        {
          rank: 1,
          code: '600519',
          name: '贵州茅台',
          score: 91.2,
          reason: 'AlphaSift pick',
          dsaAnalysisSummary: 'peakzig行情：现价 1688，涨跌幅 1.2%；peakzig新闻：贵州茅台最新公告',
          dsaNews: [{ title: '贵州茅台最新公告', source: '测试源' }],
          dsaContext: {
            enriched: true,
            warnings: ['stock_news_unavailable'],
          },
          raw: {},
        },
      ],
      candidateCount: 1,
      dsaEnrichment: {
        enabled: true,
        requestedCount: 1,
        enrichedCount: 1,
      },
    });

    render(<StockScreeningPage />);

    expect(await screen.findByText('选股已开启')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /运行选股/ }));

    expect(await screen.findByText('peakzig增强：1 / 1')).toBeInTheDocument();
    expect(screen.getByText('600519 · 点击打开个股详情')).toBeInTheDocument();

    fireEvent.click(screen.getByText('600519 · 点击打开个股详情'));
    expect(openStockDetailWindow).toHaveBeenCalledTimes(1);
    expect(buildStockDetailPayloadFromCandidate).toHaveBeenCalledWith(
      expect.objectContaining({
        code: '600519',
        name: '贵州茅台',
        dsaAnalysisSummary: expect.stringContaining('peakzig行情：现价 1688'),
      }),
      expect.objectContaining({ strategyName: 'Dual Low', marketLabel: 'A 股' }),
    );
    expect(screen.queryByText('peakzig 增强摘要')).not.toBeInTheDocument();
    expect(screen.queryByText('peakzig 新闻')).not.toBeInTheDocument();
    expect(screen.queryByText('stock_news_unavailable')).not.toBeInTheDocument();
  });
});
