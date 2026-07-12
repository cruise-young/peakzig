import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { buildRiskImageFilename } from '../../utils/tradingRiskRecord';
import TradingDisciplinePage from '../TradingDisciplinePage';

const {
  getProfile, getContext, getPlans, getRiskTemplate, analyzeRisk,
  submitRiskRequest, getRiskRequest, listRiskRequests, cancelRiskRequest,
  downloadRiskMarkdown, notifyRiskToFeishu,
  createPlan, updatePlan, updateProfile, updateRiskTemplate,
} = vi.hoisted(() => ({
  getProfile: vi.fn(), getContext: vi.fn(), getPlans: vi.fn(), getRiskTemplate: vi.fn(),
  analyzeRisk: vi.fn(), createPlan: vi.fn(), updatePlan: vi.fn(),
  submitRiskRequest: vi.fn(), getRiskRequest: vi.fn(), listRiskRequests: vi.fn(), cancelRiskRequest: vi.fn(),
  downloadRiskMarkdown: vi.fn(), notifyRiskToFeishu: vi.fn(),
  updateProfile: vi.fn(), updateRiskTemplate: vi.fn(),
}));

vi.mock('../../api/discipline', () => ({
  disciplineApi: {
    getProfile, getContext, getPlans, getRiskTemplate, analyzeRisk,
    submitRiskRequest, getRiskRequest, listRiskRequests, cancelRiskRequest,
    downloadRiskMarkdown, notifyRiskToFeishu,
    createPlan, updatePlan, updateProfile, updateRiskTemplate,
  },
}));

vi.mock('html-to-image', () => ({ toPng: vi.fn() }));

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
  minimumResearchCoverage: 60,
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
  researchDimensions: [
    ['technical', '技术面', 16, 10, 8],
    ['fundamental', '基本面', 7, 14, 14],
    ['valuation', '估值', 7, 14, 16],
    ['money_flow', '资金面', 16, 8, 7],
    ['sentiment', '市场情绪', 12, 7, 4],
    ['moat', '护城河', 8, 13, 16],
    ['business_model', '商业模式', 8, 12, 14],
    ['industry', '行业景气', 14, 11, 11],
    ['supply_chain', '产业链', 12, 11, 10],
  ].map(([key, title, bullWeight, neutralWeight, bearWeight]) => ({
    key: key as 'technical' | 'fundamental' | 'valuation' | 'money_flow' | 'sentiment' | 'moat' | 'business_model' | 'industry' | 'supply_chain',
    title: title as string,
    enabled: true,
    instruction: `检查${title}`,
    bullWeight: bullWeight as number,
    neutralWeight: neutralWeight as number,
    bearWeight: bearWeight as number,
  })),
  notificationFields: [
    { key: 'decision' as const, title: '决策', enabled: true },
    { key: 'score' as const, title: '评分', enabled: true },
    { key: 'risk_flags' as const, title: '主要风险', enabled: true },
    { key: 'data_sources' as const, title: '关键来源', enabled: false },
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
    totalScore: 82, gateScore: 86, researchScore: 82, researchConfidence: 84, researchCoverage: 100,
    label: '高分候选', buyScoreThreshold: 75, watchScoreThreshold: 55,
    sections: template.sections.map((section) => ({
      key: section.key, title: section.title, score: 82, weight: section.weight,
      weightedScore: 12, reason: '证据满足模板要求',
    })),
  },
  researchFusion: {
    marketRegime: 'bull' as const,
    score: 82,
    confidence: 84,
    coverage: 100,
    minimumCoverage: 60,
    sourceStatus: 'model' as const,
    modelDimensionCount: 9,
    enabledDimensionCount: 9,
    questionCount: 9,
    answeredQuestionCount: 9,
    supportedQuestionCount: 9,
    unknownQuestionCount: 0,
    answerCoverage: 100,
    questionCoverage: 100,
    criticalQuestionCoverage: 100,
    consistency: '基本一致',
    gatePassed: true,
    gateReasons: [],
    dimensions: template.researchDimensions.map((dimension) => ({
      key: dimension.key,
      title: dimension.title,
      score: 82,
      confidence: 84,
      effectiveScore: 76.9,
      direction: 'bullish' as const,
      dataStatus: 'available' as const,
      summary: `${dimension.title}证据偏多。`,
      checks: [{
        key: `${dimension.key}-check`,
        question: `${dimension.title}必答问题`,
        critical: true,
        status: 'supported' as const,
        answer: `${dimension.title}答案已核验`,
        value: '测试值',
        benchmark: '测试标准',
        logic: '测试证据支持该结论',
        evidence: [`[${dimension.title}|2026-07-11] 测试证据`],
        sources: ['test-provider'],
        unavailableReason: '',
      }],
      questionCount: 1,
      answeredQuestionCount: 1,
      supportedQuestionCount: 1,
      criticalQuestionCount: 1,
      supportedCriticalCount: 1,
      questionCoverage: 100,
      evidence: [`[${dimension.title}|2026-07-11] 测试证据`],
      risks: [],
      sources: ['test-provider'],
      configuredWeight: dimension.bullWeight,
      weight: dimension.bullWeight,
      weightedContribution: 8,
      vetoTrigger: false,
      vetoReason: '',
      source: 'model',
    })),
    bullArguments: ['[技术面] 平台放量突破'],
    bearArguments: ['[估值] 估值仍需跟踪'],
    conflicts: [],
    conflictResolution: '当前各维度方向基本一致。',
    riskCrossValidation: [{
      risk: '需求恢复不及预期',
      identifiedBy: ['fundamental' as const, 'industry' as const],
      agentCount: 2,
      status: 'high_probability' as const,
      impact: '盈利兑现延后',
      mitigation: '跌破止损位退出',
    }],
    scenarios: [{
      key: 'base' as const,
      label: '基准',
      probability: 60,
      thesis: '需求改善延续',
      trigger: '量价继续确认',
      targetPrice: 1.32,
      upsidePct: 10.9,
      invalidation: '跌破1.14',
    }],
    dataSources: [{ dataPoint: '社区观点', value: '多空分歧加大', source: '淘股吧', date: '2026-07-11', url: 'https://www.tgb.cn/a/123' }],
    advisoryVetoes: [],
    dataQuality: 'high',
  },
  decisionSources: {
    queryId: 'q1', traceId: 't1', querySource: 'trading_risk', modelUsed: 'codex_cli',
    sourceStatus: 'model', dataQuality: 'high', researchCoverage: 100,
    modelDimensionCount: 9, enabledDimensionCount: 9, questionCoverage: 100,
    unknownQuestionCount: 0, diagnosticStatus: 'normal',
    diagnosticReason: '数据与模型调用正常',
    diagnosticComponents: { llm: { status: 'normal', label: 'LLM', message: 'Codex CLI 返回结构化结果' } },
    performance: {
      totalMs: 42000,
      primaryLlmMs: 25000,
      stages: [
        { key: 'prepare', label: '准备模板与交易上下文', durationMs: 1000, status: 'completed' },
        { key: 'primary_analysis', label: '行情、情报与首轮 Agent', durationMs: 35000, status: 'completed' },
        { key: 'matrix_enrichment', label: '缺失问题轻量补充', durationMs: 5000, status: 'completed' },
      ],
    },
    dataSources: [
      { dataPoint: '收盘价', value: '1.19', source: 'test-provider', date: '2026-07-11' },
      { dataPoint: '社区观点', value: '多空分歧加大', source: '淘股吧', date: '2026-07-11', url: 'https://www.tgb.cn/a/123' },
    ],
    dimensions: [{ key: 'technical' as const, title: '技术面', source: 'model', dataStatus: 'available', sources: ['test-provider'], evidence: ['平台突破'] }],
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

const processingRequest = {
  id: 11, recordId: '5124802026071110000001', taskId: 'task-11', queryId: 'task-11', traceId: 'task-11',
  stockCode: '512480', stockName: null, sector: '半导体', holdingPeriod: '5d', emotionState: 'calm',
  status: 'processing' as const, progress: 35, progressMessage: '正在获取行情',
  request: {}, result: null, decisionSources: null, createdAt: '2026-07-11T10:00:00', updatedAt: '2026-07-11T10:00:01',
};

const completedRequest = {
  ...processingRequest,
  status: 'completed' as const,
  progress: 100,
  progressMessage: '风控决策已完成',
  stockName: '半导体ETF',
  decisionVerdict: 'buy' as const,
  decisionScore: 82,
  sourceStatus: 'model',
  researchCoverage: 100,
  modelDimensionCount: 9,
  enabledDimensionCount: 9,
  modelUsed: 'codex_cli',
  result: report,
  decisionSources: report.decisionSources,
  completedAt: '2026-07-11T10:02:00',
};

describe('TradingDisciplinePage', () => {
  it('uses the persistent request record ID as the PNG filename', () => {
    expect(buildRiskImageFilename('5124802026071110000001', '512480')).toBe('5124802026071110000001.png');
  });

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
    listRiskRequests.mockResolvedValue({ items: [], total: 0, page: 1, pageSize: 10, pages: 0 });
    submitRiskRequest.mockResolvedValue(processingRequest);
    getRiskRequest.mockResolvedValue(completedRequest);
    cancelRiskRequest.mockResolvedValue({ ...processingRequest, status: 'cancelled', progressMessage: '风控请求已中断' });
    downloadRiskMarkdown.mockResolvedValue(new Blob(['# report'], { type: 'text/markdown' }));
    notifyRiskToFeishu.mockResolvedValue({ success: true, message: '风控报告已发送到飞书', requestId: 11, channel: 'feishu', templateVersion: 3 });
    createPlan.mockResolvedValue({
      plan: { id: 21, status: 'validated', stockCode: '512480' },
      evaluation,
    });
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

    await waitFor(() => expect(submitRiskRequest).toHaveBeenCalledWith({
      stockCode: '512480', sector: '半导体', holdingPeriod: '5d', emotionState: 'calm',
    }));
    expect(await screen.findByRole('article', { name: '交易纪律风险报告' })).toBeInTheDocument();
    expect(screen.getAllByText('82.0').length).toBeGreaterThan(0);
    expect(screen.getByText('场内 ETF')).toBeInTheDocument();
    expect(screen.getByText('早盘')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '多维决策矩阵' })).toBeInTheDocument();
    const matrixText = screen.getByRole('region', { name: '多维决策矩阵' }).textContent || '';
    expect(matrixText.indexOf('技术面')).toBeLessThan(matrixText.indexOf('基本面'));
    expect(matrixText.indexOf('基本面')).toBeLessThan(matrixText.indexOf('资金面'));
    expect(matrixText.indexOf('资金面')).toBeLessThan(matrixText.indexOf('市场情绪'));
    expect(matrixText.indexOf('市场情绪')).toBeLessThan(matrixText.indexOf('估值'));
    expect(screen.getAllByText('强制必填')).toHaveLength(4);
    expect(screen.getByText('需求恢复不及预期')).toBeInTheDocument();
    expect(screen.getByText('研究闸门通过')).toBeInTheDocument();
    expect(screen.getAllByText('test-provider').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: '淘股吧' }).some((link) => link.getAttribute('href') === 'https://www.tgb.cn/a/123')).toBe(true);
    expect(screen.getByRole('heading', { name: '决策信息来源' })).toBeInTheDocument();
    expect(screen.getByRole('region', { name: '风控执行耗时' })).toHaveTextContent('总计 42.0 秒');
    expect(screen.getByRole('region', { name: '风控执行耗时' })).toHaveTextContent('首轮 LLM 25.0 秒');
    expect(screen.getAllByText('codex_cli').length).toBeGreaterThan(0);
    expect(screen.queryByText('双层评分与最终闸门')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '消息面与市场环境' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '技术结构' })).not.toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: '结论与依据' })).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: '推导逻辑' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '导出文档' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '导出图片' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '发送飞书' }));
    await waitFor(() => expect(notifyRiskToFeishu).toHaveBeenCalledWith(11));

    fireEvent.click(screen.getByRole('button', { name: '执行计划' }));
    const executionRegion = screen.getByRole('region', { name: '用户执行计划' });
    expect(executionRegion).toHaveTextContent('还有 3 项需要填写或确认');
    expect(screen.getByLabelText('买入时间')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByLabelText('买入价格')).toHaveValue(1.19);
    expect(screen.getByLabelText('用户止损线')).toHaveValue(1.14);
    expect(screen.getByLabelText('用户止盈线')).toHaveValue(1.32);
    expect(executionRegion).toHaveTextContent('相对当前价 +0.00%');
    expect(executionRegion).toHaveTextContent('相对买入价 -4.20%');
    expect(executionRegion).toHaveTextContent('相对买入价 +10.92%');
    expect(createPlan).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('买入时间'), { target: { value: '2026-07-13T09:35' } });
    fireEvent.change(screen.getByLabelText('买入数量（手）'), { target: { value: '4' } });
    fireEvent.change(screen.getByLabelText('买入价格'), { target: { value: '1.2' } });
    fireEvent.change(screen.getByLabelText('用户止损线'), { target: { value: '1.13' } });
    fireEvent.change(screen.getByLabelText('用户止盈线'), { target: { value: '1.35' } });
    fireEvent.change(screen.getByLabelText('最终买入原因'), { target: { value: '九维证据通过且量价信号确认' } });
    fireEvent.click(screen.getByRole('button', { name: '执行计划' }));

    await waitFor(() => expect(createPlan).toHaveBeenCalledWith(expect.objectContaining({
      action: 'buy',
      entryPrice: 1.2,
      requestedPositionPct: null,
      requestedQuantity: 400,
      lotSize: 100,
      stopLoss: 1.13,
      targetPrice: 1.35,
      sourcePayload: expect.objectContaining({
        risk_request_id: 11,
        decision_matrix_snapshot: report.researchFusion,
        user_execution: {
          buyTime: '2026-07-13T09:35',
          buyLots: 4,
          buyQuantity: 400,
          buyPrice: 1.2,
          finalReason: '九维证据通过且量价信号确认',
          takeProfit: 1.35,
          stopLoss: 1.13,
        },
      }),
    })));
    expect(executionRegion).toHaveTextContent('九维决策表和用户执行输入已保存，等待最终确认');
    fireEvent.click(screen.getByRole('tab', { name: '请求记录' }));
    expect(screen.getByText('已执行')).toBeInTheDocument();
  });

  it('collapses unsupported optional dimensions but keeps required dimensions readable', async () => {
    const optionalKeys = new Set(['valuation', 'moat', 'business_model', 'industry', 'supply_chain']);
    const sparseReport = {
      ...report,
      researchFusion: {
        ...report.researchFusion,
        dimensions: report.researchFusion.dimensions.map((dimension) => optionalKeys.has(dimension.key) ? {
          ...dimension,
          dataStatus: 'missing' as const,
          evidence: [],
          sources: [],
          checks: dimension.checks.map((check) => ({
            ...check,
            status: 'unknown' as const,
            answer: '未核验：本次分析没有获得足以回答该问题的可验证数据。',
            value: '',
            evidence: [],
            sources: [],
          })),
        } : dimension.key === 'money_flow' ? {
          ...dimension,
          checks: dimension.checks.map((check) => ({
            ...check,
            status: 'unknown' as const,
            answer: '未核验：本次分析没有获得足以回答该问题的可验证数据。',
            value: '',
            evidence: [],
            sources: [],
          })),
        } : dimension),
      },
    };
    getRiskRequest.mockResolvedValue({ ...completedRequest, result: sparseReport });

    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);
    fireEvent.change(await screen.findByLabelText('股票代码'), { target: { value: '512480' } });
    fireEvent.click(screen.getByRole('button', { name: '生成风险报告' }));

    const matrix = await screen.findByRole('region', { name: '多维决策矩阵' });
    expect(matrix).toHaveTextContent('资金面必答问题');
    expect(matrix).toHaveTextContent('市场情绪必答问题');
    expect(matrix).not.toHaveTextContent('估值必答问题');
    expect(matrix).not.toHaveTextContent('护城河必答问题');
    expect(matrix).not.toHaveTextContent('产业链必答问题');
    expect(matrix).toHaveTextContent('本次未获得足以核验“资金面必答问题”的可验证数据');
    expect(screen.getAllByText(/暂无可验证数据，本次不展开子问题/)).toHaveLength(5);
  });

  it('edits and versions the Agent report template separately from the four inputs', async () => {
    updateRiskTemplate.mockResolvedValue({ ...template, version: 4, name: '我的风控模板' });
    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);
    await screen.findByRole('heading', { name: '交易风控' });

    fireEvent.click(screen.getByRole('tab', { name: '报告模板' }));
    expect(screen.getByRole('heading', { name: '九维研究矩阵权重' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '通知字段' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('模板名称'), { target: { value: '我的风控模板' } });
    fireEvent.click(screen.getByRole('button', { name: '保存模板' }));

    await waitFor(() => expect(updateRiskTemplate).toHaveBeenCalledWith(expect.objectContaining({ name: '我的风控模板' })));
    expect(await screen.findByText(/报告模板 v4 已生效/)).toBeInTheDocument();
  });

  it('restores an in-flight request after a page refresh', async () => {
    listRiskRequests.mockResolvedValue({ items: [processingRequest], total: 1, page: 1, pageSize: 10, pages: 1 });
    getRiskRequest.mockResolvedValue(completedRequest);

    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);

    await waitFor(() => expect(getRiskRequest).toHaveBeenCalledWith(11));
    expect(await screen.findByRole('article', { name: '交易纪律风险报告' })).toBeInTheDocument();
  });

  it('opens a historical report at its export actions', async () => {
    const scrollIntoView = vi.fn();
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: scrollIntoView,
    });
    listRiskRequests.mockResolvedValue({
      items: [{ ...completedRequest, result: null }],
      total: 1,
      page: 1,
      pageSize: 10,
      pages: 1,
    });

    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);
    await screen.findByRole('heading', { name: '交易风控' });
    fireEvent.click(screen.getByRole('tab', { name: '请求记录' }));
    fireEvent.click(screen.getByRole('button', { name: '查看' }));
    fireEvent.click(await screen.findByRole('button', { name: '打开完整报告与导出' }));

    expect(await screen.findByRole('button', { name: '导出文档' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '导出图片' })).toBeInTheDocument();
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' }));
  });

  it('keeps core risk settings usable when request history fails', async () => {
    listRiskRequests.mockRejectedValue(new Error('history unavailable'));

    render(<MemoryRouter><TradingDisciplinePage /></MemoryRouter>);

    expect(await screen.findByRole('heading', { name: '交易风控' })).toBeInTheDocument();
    expect(screen.getByLabelText('股票代码')).toBeInTheDocument();
    expect(getRiskTemplate).toHaveBeenCalled();
  });
});
