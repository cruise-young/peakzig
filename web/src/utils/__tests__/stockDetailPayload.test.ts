import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  STOCK_DETAIL_MODAL_EVENT,
  buildStockDetailPayloadFromCandidate,
  rememberStockQuestionAdvice,
  openStockDetailWindow,
  type StockDetailModalEventDetail,
  type StockDetailPayload,
} from '../stockDetailPayload';

const makePayload = (): StockDetailPayload => ({
  version: 1,
  source: 'screening_candidate',
  sourceLabel: '选股候选',
  generatedAt: '2026-07-08T00:00:00.000Z',
  meta: {
    stockCode: '300001',
    stockName: '测试股份',
  },
  headline: {
    title: '测试股份',
  },
  metrics: [],
  sections: [],
  boards: [],
  news: [],
  warnings: [],
  trace: {},
});

describe('stockDetailPayload', () => {
  afterEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('opens stock detail through an in-page modal event', () => {
    const open = vi.spyOn(window, 'open');
    const listener = vi.fn();
    window.addEventListener(STOCK_DETAIL_MODAL_EVENT, listener);

    openStockDetailWindow(makePayload(), { recordId: 12 });

    expect(open).not.toHaveBeenCalled();
    expect(listener).toHaveBeenCalledTimes(1);
    const event = listener.mock.calls[0]?.[0] as CustomEvent<StockDetailModalEventDetail>;
    expect(event.detail.recordId).toBe(12);
    expect(event.detail.payload.headline.title).toBe('测试股份');

    window.removeEventListener(STOCK_DETAIL_MODAL_EVENT, listener);
  });

  it('does not create links or browser popups for stock detail', () => {
    const open = vi.spyOn(window, 'open');
    const createElement = vi.spyOn(document, 'createElement');

    openStockDetailWindow(makePayload());

    expect(open).not.toHaveBeenCalled();
    expect(createElement).not.toHaveBeenCalledWith('a');
  });

  it('keeps failed question-stock review text out of candidate core reasons', () => {
    const payload = buildStockDetailPayloadFromCandidate({
      rank: 1,
      code: '002558',
      name: '巨人网络',
      score: 73,
      reason: '巨人网络经 AlphaSift 初筛后，peakzig 三轮复核结论为观察等待。',
      dsaBuyReason: (
        '巨人网络经 AlphaSift 初筛后，peakzig 三轮复核结论为观察等待。'
        + '；问股复核：推荐价值判定为问股未完成，保留观察；'
        + '约束项：Agent generation backend configuration error: unsupported_tool_calling'
      ),
      dsaRecommendationReason: '推荐价值判定为问股未完成，保留观察；约束项：unsupported_tool_calling',
      raw: {},
    });

    const coreSection = payload.sections.find((section) => section.id === 'core');
    expect(coreSection?.paragraphs).toContain('巨人网络经 AlphaSift 初筛后，peakzig 三轮复核结论为观察等待。');
    expect(coreSection?.paragraphs?.join(' ')).not.toContain('问股未完成');
    expect(coreSection?.fields?.find((field) => field.label === '推荐理由')).toBeUndefined();
  });

  it('surfaces question-stock analysis summary and operation advice in candidate details', () => {
    const payload = buildStockDetailPayloadFromCandidate({
      rank: 1,
      code: '002812',
      name: '恩捷股份',
      score: 81,
      reason: '趋势质量进入候选。',
      dsaDecisionReport: {
        summary: {
          analysisSummary: '问股认为股价站回短期均线，资金承接改善。',
          operationAdvice: '等待回踩不破五日线低吸，仓位控制在两成以内。',
          actionLabel: '谨慎买入',
          trendPrediction: '短线震荡向上',
          sentimentScore: 76,
          sentimentLabel: '乐观',
        },
      },
      raw: {},
    });

    const coreSection = payload.sections.find((section) => section.id === 'core');
    expect(coreSection?.paragraphs).toContain('问股认为股价站回短期均线，资金承接改善。');
    expect(coreSection?.fields?.find((field) => field.label === '问股操作建议')?.value)
      .toBe('等待回踩不破五日线低吸，仓位控制在两成以内。');

    const reviewSection = payload.sections.find((section) => section.id === 'review');
    expect(reviewSection?.fields?.find((field) => field.label === '问股分析摘要')?.value)
      .toBe('问股认为股价站回短期均线，资金承接改善。');
    expect(reviewSection?.fields?.find((field) => field.label === '问股趋势预测')?.value)
      .toBe('短线震荡向上');
  });

  it('adds the latest manual question-stock reply to stock detail payloads', () => {
    rememberStockQuestionAdvice({
      stockCode: '600519',
      stockName: '贵州茅台',
      sessionId: 'session-question-1',
      messageId: 'assistant-1',
      skillName: '通用分析',
      content: '分析摘要：缩量企稳但上方压力仍在。\n操作建议：不追高，等待回踩确认后再分批低吸。',
    });

    const payload = buildStockDetailPayloadFromCandidate({
      rank: 1,
      code: '600519',
      name: '贵州茅台',
      reason: '历史候选。',
      raw: {},
    });

    const questionSection = payload.sections.find((section) => section.id === 'latest-question-advice');
    expect(questionSection?.title).toBe('最新问股结论');
    expect(questionSection?.fields?.find((field) => field.label === '操作建议')?.value)
      .toBe('不追高，等待回踩确认后再分批低吸。');
    expect(questionSection?.fields?.find((field) => field.label === '分析摘要')?.value)
      .toBe('缩量企稳但上方压力仍在。');
  });
});
