import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TradingDisciplinePage from '../TradingDisciplinePage';

const {
  getProfile, getContext, getPlans, getRiskTemplate, analyzeRisk,
  createPlan, updatePlan, updateProfile, updateRiskTemplate,
} = vi.hoisted(() => ({
  getProfile: vi.fn(), getContext: vi.fn(), getPlans: vi.fn(), getRiskTemplate: vi.fn(),
  analyzeRisk: vi.fn(), createPlan: vi.fn(), updatePlan: vi.fn(),
  updateProfile: vi.fn(), updateRiskTemplate: vi.fn(),
}));

vi.mock('../../api/discipline', () => ({
  disciplineApi: {
    getProfile, getContext, getPlans, getRiskTemplate, analyzeRisk,
    createPlan, updatePlan, updateProfile, updateRiskTemplate,
  },
}));

const settings = {
  name: '我的纪律', enforcementMode: 'enforce' as const, accountEquity: 100000,
  riskPerTradePct: 0.5, maxSinglePositionPct: 10, maxSectorExposurePct: 20,
  maxTotalExposurePct: 50, minRewardRiskRatio: 2, maxOpenPositions: 5,
  maxDailyNewPositions: 2, dailyLossLimitR: 1.5, weeklyLossLimitR: 3,
  drawdownLockR: 6, allowAveragingDown: false, stopCanWiden: false,
  configCooldownHours: 24,
};

const template = {
  name: '标准交易风控模板',
  decisionInstruction: '没有明确入场信号时不得买入。',
  buyScoreThreshold: 75,
  watchScoreThreshold: 55,
  version: 3,
  source: 'user',
  createdAt: '2026-07-11T10:00:00',
  sections: [
    { key: 'market_news' as const, title: '消息面与市场环境', enabled: true, instruction: '检查最新消息', weight: 20 },
    { key: 'technical' as const, title: '技术结构', enabled: true, instruction: '检查技术结构', weight: 20 },
    { key: 'entry_timing' as const, title: '品种与入场时机', enabled: true, instruction: '检查入场时机', weight: 20 },
    { key: 'position_risk' as const, title: '仓位与退出', enabled: true, instruction: '检查仓位风险', weight: 15 },
    { key: 'discipline' as const, title: '交易纪律', enabled: true, instruction: '检查纪律规则', weight: 15 },
    { key: 'emotion' as const, title: '情绪风险', enabled: true, instruction: '检查用户情绪', weight: 10 },
  ],
};

const evaluation = {
  verdict: 'pass' as const,
  enforced: true,
  profileVersion: 2,
  profile: settings,
  rules: [{
    id: 'audit', stage: '审计留痕', owner: '审计责任', label: '来源快照',
    status: 'pass' as const, summary: '输入来源已固化。', blocking: false,
    input: 'Trading Agent', output: '可追溯决策记录',
  }],
  allowedPositionPct: 5,
  riskAmount: 500,
  rewardRiskRatio: 2.4,
  plannedQuantity: 500,
  blockedReasons: [],
  warningReasons: [],
};

const report = {
  reportTitle: '交易纪律风险报告', queryId: 'q1', traceId: 't1', generatedAt: '2026-07-11T10:00:00',
  stockCode: '512480', stockName: '半导体ETF', instrumentType: 'etf' as const,
  decision: {
    verdict: 'buy' as const, canBuy: true, modelAction: 'buy', operationAdvice: '小仓买入',
    conclusion: '量价确认，可以小仓试错。', confidence: '高', score: 82, scoreLabel: '高分候选',
    reasons: ['平台突破'], riskFlags: [],
  },
  marketNews: { summary: '行业需求改善。', sentiment: '积极', catalysts: ['资金回流'], risks: [], earningsOutlook: '' },
  technical: {
    currentPrice: 1.19, changePct: 0.8, trend: '震荡上行', summary: '均线多头，量价配合。',
    maAnalysis: 'MA5 上穿 MA10', volumeAnalysis: '成交量温和放大', patternAnalysis: '平台突破',
    pricePosition: {}, signalAttribution: {}, dataQuality: 'high',
    entrySignal: { status: 'confirmed' as const, label: '明确入场信号', reasons: ['入场、止损和目标价完整'] },
    timing: {
      phase: 'intraday', bucket: 'morning', label: '早盘', changePct: 0.8,
      action: '按入场信号执行', rationale: '当前涨跌幅未触发时点反向规则。',
      nextCheck: '下一次价格或量能确认', allowsNewPosition: true, score: 85,
    },
  },
  tradePlan: {
    entryPrice: 1.19, entryLow: 1.18, entryHigh: 1.2, stopLoss: 1.14, takeProfit: 1.32,
    aiPositionPct: 5, aiPositionText: '5%', finalPositionPct: 5,
    addConditions: ['只允许盈利加仓'], reduceConditions: ['跌破止损立即退出'],
    invalidation: '跌破 1.14', holdingPeriod: '5d',
  },
  emotion: { state: 'calm', label: '平静', impact: '未触发额外仓位约束。', requiresCooldown: false },
  scoring: {
    totalScore: 82, label: '高分候选', buyScoreThreshold: 75, watchScoreThreshold: 55,
    sections: template.sections.map((section) => ({
      key: section.key, title: section.title, score: 82, weight: section.weight,
      weightedScore: 12, reason: '证据满足模板要求',
    })),
  },
  template,
  candidate: {
    stockCode: '512480', stockName: '半导体ETF', market: 'cn', sector: '半导体', action: 'buy',
    entryPrice: 1.19, stopLoss: 1.14, targetPrice: 1.32, holdingPeriod: '5d',
    requestedPositionPct: 5, emotionState: 'calm', sourceType: 'trading_agent',
  },
  discipline: evaluation,
  phaseDecision: {}, checklist: [],
};

describe('TradingDisciplinePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getProfile.mockResolvedValue({
      policyVersion: 'trading-discipline-v1',
      active: { version: 2, source: 'user', effectiveAt: '2026-07-10T10:00:00', settings },
      pending: null,
    });
    getContext.mockResolvedValue({
      policyVersion: 'trading-discipline-v1',
      profile: { version: 2, source: 'user', effectiveAt: '2026-07-10T10:00:00', settings },
      pendingProfile: null, activePlan: null,
      riskState: { totalExposurePct: 0, openPositions: 0, dailyNewPositions: 0, dailyRealizedR: 0, weeklyRealizedR: 0, drawdownR: 0 },
      lock: { locked: false, reasons: [] }, summary: {},
    });
    getPlans.mockResolvedValue({ items: [], total: 0 });
    getRiskTemplate.mockResolvedValue(template);
    analyzeRisk.mockResolvedValue(report);
  });

  it('keeps the main workflow to four user inputs and generates the scored report', async () => {
    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);

    expect(await screen.findByRole('heading', { name: '交易风控' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: '智能风控' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('股票代码')).toBeInTheDocument();
    expect(screen.getByLabelText('板块题材')).toBeInTheDocument();
    expect(screen.getByLabelText('持有周期')).toBeInTheDocument();
    expect(screen.getByLabelText('当前情绪状态')).toBeInTheDocument();
    expect(screen.queryByLabelText('计划入场价')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('止损价')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('目标价')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('申请仓位 %')).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('股票代码'), { target: { value: '512480' } });
    fireEvent.change(screen.getByLabelText('板块题材'), { target: { value: '半导体' } });
    fireEvent.change(screen.getByLabelText('持有周期'), { target: { value: '5d' } });
    fireEvent.change(screen.getByLabelText('当前情绪状态'), { target: { value: 'calm' } });
    fireEvent.click(screen.getByRole('button', { name: '生成风险报告' }));

    await waitFor(() => expect(analyzeRisk).toHaveBeenCalledWith({
      stockCode: '512480', sector: '半导体', holdingPeriod: '5d', emotionState: 'calm',
    }));
    expect(await screen.findByRole('article', { name: '交易纪律风险报告' })).toBeInTheDocument();
    expect(screen.getAllByText('82.0').length).toBeGreaterThan(0);
    expect(screen.getByText('场内 ETF')).toBeInTheDocument();
    expect(screen.getAllByText('明确入场信号').length).toBeGreaterThan(0);
    expect(screen.getByText('早盘')).toBeInTheDocument();
    expect(screen.getByText('按入场信号执行')).toBeInTheDocument();
    expect(screen.getByText('纪律允许仓位')).toBeInTheDocument();
  });

  it('edits and versions the Agent report template separately from the four inputs', async () => {
    updateRiskTemplate.mockResolvedValue({ ...template, version: 4, name: '我的风控模板' });
    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);
    await screen.findByRole('heading', { name: '交易风控' });

    fireEvent.click(screen.getByRole('tab', { name: '报告模板' }));
    fireEvent.change(screen.getByLabelText('模板名称'), { target: { value: '我的风控模板' } });
    fireEvent.click(screen.getByRole('button', { name: '保存模板' }));

    await waitFor(() => expect(updateRiskTemplate).toHaveBeenCalledWith(expect.objectContaining({ name: '我的风控模板' })));
    expect(await screen.findByText(/报告模板 v4 已生效/)).toBeInTheDocument();
  });
});
