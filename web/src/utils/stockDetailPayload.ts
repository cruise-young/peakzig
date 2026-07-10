import type { AlphaSiftCandidate, AlphaSiftScreenResponse } from '../api/alphasift';
import type { AnalysisReport, NewsIntelItem } from '../types/analysis';
import { formatDateTime } from './format';
import { generateUUID } from './uuid';

const STORAGE_PREFIX = 'dsa.stockDetail.payload.v1.';
const QUESTION_ADVICE_STORAGE_PREFIX = 'dsa.stockDetail.questionAdvice.v1.';
const PAYLOAD_TTL_MS = 24 * 60 * 60 * 1000;
const QUESTION_ADVICE_TTL_MS = 7 * 24 * 60 * 60 * 1000;
const DEFAULT_SCREEN_STOP_LOSS_PCT = 7;
const DEFAULT_SCREEN_TAKE_PROFIT_PCT = 15;

export type StockDetailSource = 'home_report' | 'screening_candidate';
export type StockDetailTone = 'default' | 'success' | 'warning' | 'danger' | 'info';

export type StockDetailField = {
  label: string;
  value?: string | null;
  hint?: string;
  tone?: StockDetailTone;
  wide?: boolean;
};

export type StockDetailSection = {
  id: string;
  title: string;
  eyebrow?: string;
  description?: string;
  fields?: StockDetailField[];
  paragraphs?: string[];
  tags?: string[];
};

export type StockDetailNewsItem = {
  title: string;
  snippet?: string;
  url?: string;
  source?: string;
  publishedDate?: string | null;
};

export type StockDetailPayload = {
  version: 1;
  source: StockDetailSource;
  sourceLabel: string;
  generatedAt: string;
  meta: {
    recordId?: number;
    queryId?: string;
    stockCode: string;
    stockName?: string;
    reportType?: string;
    market?: string;
    createdAt?: string;
    modelUsed?: string;
  };
  headline: {
    title: string;
    subtitle?: string;
    price?: string;
    changePct?: string;
    amount?: string;
    primaryScore?: string;
    primaryAction?: string;
    recommendation?: string;
    riskLevel?: string;
  };
  metrics: StockDetailField[];
  sections: StockDetailSection[];
  boards: string[];
  news: StockDetailNewsItem[];
  warnings: string[];
  trace?: {
    rawResult?: unknown;
    contextSnapshot?: unknown;
  };
};

type StoredStockDetailPayload = {
  expiresAt: number;
  payload: StockDetailPayload;
};

export type StockQuestionAdviceSnapshot = {
  version: 1;
  stockCode: string;
  stockName?: string | null;
  sessionId?: string;
  messageId?: string;
  skillName?: string;
  content: string;
  analysisSummary?: string | null;
  operationAdvice?: string | null;
  generatedAt: string;
};

type StoredStockQuestionAdvice = {
  expiresAt: number;
  payload: StockQuestionAdviceSnapshot;
};

export const STOCK_DETAIL_MODAL_EVENT = 'dsa:stock-detail-open';

export type StockDetailModalEventDetail = {
  payload: StockDetailPayload;
  recordId?: number;
};

const isBrowser = () => typeof window !== 'undefined';

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' ? (value as Record<string, unknown>) : {};

const parseFiniteNumber = (value: unknown): number | null => {
  if (value == null || value === '') {
    return null;
  }
  const parsed = Number(String(value).replace(/%$/, '').trim());
  return Number.isFinite(parsed) ? parsed : null;
};

const formatNumber = (value: unknown, digits = 2): string => {
  const parsed = parseFiniteNumber(value);
  return parsed == null ? '-' : parsed.toFixed(digits);
};

const formatPercent = (value: unknown, digits = 0): string => {
  const parsed = parseFiniteNumber(value);
  if (parsed == null) {
    return '-';
  }
  const normalized = Math.abs(parsed) <= 1 ? parsed * 100 : parsed;
  return `${normalized.toFixed(digits)}%`;
};

const formatChangePct = (value: unknown): string | undefined => {
  const parsed = parseFiniteNumber(value);
  if (parsed == null) {
    return undefined;
  }
  return `${parsed > 0 ? '+' : ''}${parsed.toFixed(2)}%`;
};

const formatAmount = (value: unknown): string => {
  const parsed = parseFiniteNumber(value);
  if (parsed == null) {
    return '-';
  }
  if (Math.abs(parsed) >= 100_000_000) {
    return `${(parsed / 100_000_000).toFixed(2)}亿`;
  }
  if (Math.abs(parsed) >= 10_000) {
    return `${(parsed / 10_000).toFixed(2)}万`;
  }
  return parsed.toFixed(2);
};

const valueText = (value: unknown): string | null => {
  if (value == null || value === '') {
    return null;
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : null;
  }
  if (Array.isArray(value)) {
    const text = value.map((item) => valueText(item)).filter(Boolean).join('，');
    return text || null;
  }
  if (typeof value === 'object') {
    const text = Object.values(value as Record<string, unknown>).map((item) => valueText(item)).filter(Boolean).slice(0, 3).join('，');
    return text || null;
  }
  const text = String(value).trim();
  return text || null;
};

const addField = (fields: StockDetailField[], label: string, value: unknown, options: Omit<StockDetailField, 'label' | 'value'> = {}) => {
  const text = valueText(value);
  if (!text) {
    return;
  }
  fields.push({ label, value: text, ...options });
};

const addParagraph = (paragraphs: string[], value: unknown) => {
  const text = valueText(value);
  if (text && !paragraphs.includes(text)) {
    paragraphs.push(text);
  }
};

const uniqueText = (items: unknown[], limit = 12): string[] => {
  const values: string[] = [];
  items.forEach((item) => {
    const text = valueText(item);
    if (!text) {
      return;
    }
    text.split(/[，,、/|]/).map((entry) => entry.trim()).filter(Boolean).forEach((entry) => values.push(entry));
  });
  return Array.from(new Set(values)).slice(0, limit);
};

const getCandidateNumericValue = (candidate: AlphaSiftCandidate, keys: string[]): number | null => {
  const candidateRecord = candidate as unknown as Record<string, unknown>;
  const raw = asRecord(candidate.raw);
  for (const key of keys) {
    const parsed = parseFiniteNumber(candidateRecord[key]);
    if (parsed != null) return parsed;
  }
  for (const key of keys) {
    const parsed = parseFiniteNumber(raw[key]);
    if (parsed != null) return parsed;
  }
  return null;
};

const parsePositionPercent = (value: unknown): number | null => {
  if (typeof value === 'string') {
    if (/观察仓/.test(value)) return 10;
    if (/轻仓/.test(value)) return 20;
    if (/半仓/.test(value)) return 50;
    if (/重仓/.test(value)) return 60;
    const percentMatch = value.match(/(-?\d+(?:\.\d+)?)\s*%/);
    if (percentMatch) return Number(percentMatch[1]);
    const chengMatch = value.match(/(-?\d+(?:\.\d+)?)\s*成/);
    if (chengMatch) return Number(chengMatch[1]) * 10;
  }
  const parsed = parseFiniteNumber(value);
  if (parsed == null) return null;
  return Math.abs(parsed) <= 1 ? parsed * 100 : parsed;
};

const getCandidatePositionValue = (candidate: AlphaSiftCandidate, keys: string[]): number | null => {
  const candidateRecord = candidate as unknown as Record<string, unknown>;
  const raw = asRecord(candidate.raw);
  for (const key of keys) {
    const parsed = parsePositionPercent(candidateRecord[key]);
    if (parsed != null) return parsed;
  }
  for (const key of keys) {
    const parsed = parsePositionPercent(raw[key]);
    if (parsed != null) return parsed;
  }
  return null;
};

const getCandidatePosition = (candidate: AlphaSiftCandidate): number | null => {
  const explicit = getCandidatePositionValue(candidate, [
    'dsaFinalPositionPct',
    'recommendedPosition',
    'recommended_position',
    'recommendedPositionPct',
    'recommended_position_pct',
    'positionPct',
    'position_pct',
    'targetPosition',
    'target_position',
    'position',
    '仓位',
    '推荐仓位',
  ]);
  if (explicit != null) {
    return Math.max(0, Math.min(100, explicit));
  }
  const score = parseFiniteNumber(candidate.dsaRecommendationScore ?? candidate.dsaStrategyScore ?? candidate.score ?? candidate.screenScore);
  if (score == null) {
    return null;
  }
  if (score >= 90) return 30;
  if (score >= 80) return 25;
  if (score >= 70) return 20;
  if (score >= 60) return 15;
  return 10;
};

const getCandidateTradePlan = (candidate: AlphaSiftCandidate) => {
  const stopLoss = getCandidateNumericValue(candidate, ['stopLoss', 'stop_loss', 'stopPrice', 'stop_price']);
  const takeProfit = getCandidateNumericValue(candidate, ['takeProfit', 'take_profit', 'targetPrice', 'target_price']);
  const price = parseFiniteNumber(candidate.price);
  return {
    stopLoss: stopLoss ?? (price != null ? price * (1 - DEFAULT_SCREEN_STOP_LOSS_PCT / 100) : null),
    takeProfit: takeProfit ?? (price != null ? price * (1 + DEFAULT_SCREEN_TAKE_PROFIT_PCT / 100) : null),
  };
};

const QUESTION_REVIEW_FAILURE_MARKERS = [
  '问股未完成',
  '问股报告未完成',
  'unsupported_tool_calling',
  'Agent generation backend configuration error',
];

const cleanCandidateReason = (value: unknown): string => {
  const text = valueText(value);
  if (!text) return '';
  if (!QUESTION_REVIEW_FAILURE_MARKERS.some((marker) => text.includes(marker))) {
    return text;
  }
  const reviewMarker = '；问股复核：';
  if (text.includes(reviewMarker)) {
    return text.split(reviewMarker)[0].replace(/[；;\s]+$/u, '').trim();
  }
  return text.startsWith('问股复核') ? '' : '';
};

const getCandidateReason = (candidate: AlphaSiftCandidate): string | null => {
  const raw = asRecord(candidate.raw);
  for (const value of [
    candidate.dsaBuyReason,
    raw.dsa_buy_reason,
    raw.dsaBuyReason,
    candidate.alphasiftReason,
    raw.alphasift_reason,
    raw.alphasiftReason,
    candidate.reason,
  ]) {
    const text = cleanCandidateReason(value);
    if (text) return text;
  }
  const summaries = candidate.postAnalysisSummaries || {};
  return Object.values(summaries).map((item) => valueText(item)).find(Boolean) || null;
};

const getCandidateConcepts = (candidate: AlphaSiftCandidate): string[] => {
  const raw = asRecord(candidate.raw);
  const dsaContext = asRecord(candidate.dsaContext);
  const fundamentals = asRecord(dsaContext.fundamentals);
  return uniqueText([
    candidate.sector,
    candidate.sectors,
    candidate.concept,
    candidate.concepts,
    candidate.llmSector,
    candidate.llmTheme,
    candidate.industry,
    raw.sector,
    raw.sectors,
    raw.industry,
    raw.theme,
    raw.themes,
    raw.concept,
    raw.concepts,
    raw.board,
    raw.boards,
    raw.plate,
    raw.plates,
    raw.bkName,
    raw.bk_names,
    dsaContext.belong_boards,
    dsaContext.belongBoards,
    fundamentals.belong_boards,
    fundamentals.belongBoards,
    candidate.llmTags,
    candidate.postAnalysisTags,
  ]);
};

const mapNews = (items: Array<NewsIntelItem | NonNullable<AlphaSiftCandidate['dsaNews']>[number]> = []): StockDetailNewsItem[] =>
  items
    .map((item) => ({
      title: item.title || item.snippet || '',
      snippet: 'snippet' in item ? item.snippet : undefined,
      url: 'url' in item ? item.url : undefined,
      source: 'source' in item ? item.source : undefined,
      publishedDate: 'publishedDate' in item ? item.publishedDate : undefined,
    }))
    .filter((item) => item.title);

const formatRankingItems = (items: Array<{ name?: string; changePct?: number; source?: string }> | undefined): string | null =>
  items?.length ? items.slice(0, 5).map((item) => `${item.name || '-'}${item.changePct != null ? ` ${formatChangePct(item.changePct)}` : ''}`).join('，') : null;

const normalizeStockAdviceKey = (stockCode: unknown): string => {
  const text = valueText(stockCode);
  if (!text) {
    return '';
  }
  return text.replace(/\s+/g, '').toUpperCase();
};

const stripMarkdownSyntax = (value: string): string =>
  value
    .replace(/[`*_#>]/g, '')
    .replace(/\[(.*?)\]\([^)]*\)/g, '$1')
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/u, '')
    .trim();

const compactAdviceText = (value: unknown, maxLength = 1800): string | null => {
  const text = valueText(value);
  if (!text) {
    return null;
  }
  const compacted = text.replace(/\r\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  if (compacted.length <= maxLength) {
    return compacted;
  }
  return `${compacted.slice(0, maxLength).replace(/\s+$/u, '')}...`;
};

const extractLabeledAdviceBlock = (content: string, labels: string[]): string | null => {
  const lines = content.split(/\r?\n/);
  for (let index = 0; index < lines.length; index += 1) {
    const line = stripMarkdownSyntax(lines[index] || '');
    if (!line) {
      continue;
    }
    const matchedLabel = labels.find((label) => line.includes(label));
    if (!matchedLabel) {
      continue;
    }

    const inlineValue = line
      .replace(new RegExp(`^\\s*${matchedLabel}\\s*[：:]?\\s*`, 'u'), '')
      .replace(/^[：:]\s*/u, '')
      .trim();
    if (inlineValue && inlineValue !== matchedLabel) {
      return compactAdviceText(inlineValue, 360);
    }

    const collected: string[] = [];
    for (let next = index + 1; next < lines.length && collected.length < 4; next += 1) {
      const nextLine = stripMarkdownSyntax(lines[next] || '');
      if (!nextLine) {
        if (collected.length > 0) break;
        continue;
      }
      if (/^(一、|二、|三、|四、|五、|六、|七、|八、|\d+\s*[.、]|#{1,6}\s*)/u.test(lines[next] || '')) {
        break;
      }
      collected.push(nextLine);
    }
    if (collected.length > 0) {
      return compactAdviceText(collected.join('；'), 360);
    }
  }
  return null;
};

const deriveQuestionAdviceSummary = (content: string) =>
  extractLabeledAdviceBlock(content, ['分析摘要', '核心分析', '核心结论', '综合结论', '分析结论', '结论']);

const deriveQuestionOperationAdvice = (content: string) =>
  extractLabeledAdviceBlock(content, ['操作建议', '交易建议', '操作结论', '建议操作', '买卖建议', '仓位建议']);

export const rememberStockQuestionAdvice = (input: {
  stockCode: string;
  stockName?: string | null;
  sessionId?: string;
  messageId?: string;
  skillName?: string;
  content: string;
}) => {
  if (!isBrowser()) {
    return;
  }
  const stockCode = normalizeStockAdviceKey(input.stockCode);
  const content = compactAdviceText(input.content, 5000);
  if (!stockCode || !content) {
    return;
  }
  const payload: StockQuestionAdviceSnapshot = {
    version: 1,
    stockCode,
    stockName: input.stockName || null,
    sessionId: input.sessionId,
    messageId: input.messageId,
    skillName: input.skillName,
    content,
    analysisSummary: deriveQuestionAdviceSummary(content),
    operationAdvice: deriveQuestionOperationAdvice(content),
    generatedAt: new Date().toISOString(),
  };
  const stored: StoredStockQuestionAdvice = {
    expiresAt: Date.now() + QUESTION_ADVICE_TTL_MS,
    payload,
  };
  try {
    window.localStorage.setItem(`${QUESTION_ADVICE_STORAGE_PREFIX}${stockCode}`, JSON.stringify(stored));
  } catch {
    // Local question-stock advice is best-effort context for the detail modal.
  }
};

export const readStockQuestionAdvice = (stockCode: unknown): StockQuestionAdviceSnapshot | null => {
  if (!isBrowser()) {
    return null;
  }
  const key = normalizeStockAdviceKey(stockCode);
  if (!key) {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(`${QUESTION_ADVICE_STORAGE_PREFIX}${key}`);
    if (!raw) {
      return null;
    }
    const stored = JSON.parse(raw) as Partial<StoredStockQuestionAdvice>;
    if (!stored.payload || typeof stored.expiresAt !== 'number' || stored.expiresAt < Date.now()) {
      window.localStorage.removeItem(`${QUESTION_ADVICE_STORAGE_PREFIX}${key}`);
      return null;
    }
    return stored.payload;
  } catch {
    return null;
  }
};

const buildLatestQuestionAdviceSection = (stockCode: unknown): StockDetailSection | null => {
  const advice = readStockQuestionAdvice(stockCode);
  if (!advice) {
    return null;
  }
  const fields: StockDetailField[] = [];
  addField(fields, '操作建议', advice.operationAdvice, { wide: true, tone: 'info' });
  addField(fields, '分析摘要', advice.analysisSummary, { wide: true });
  addField(fields, '问股时间', formatDateTime(advice.generatedAt));
  addField(fields, '问股技能', advice.skillName);
  addField(fields, '会话 ID', advice.sessionId);
  return {
    id: 'latest-question-advice',
    eyebrow: '问股',
    title: '最新问股结论',
    description: '来自问股 / AI 建议页面最近一次针对该股票的回复。',
    paragraphs: [compactAdviceText(advice.content, 1200)].filter(Boolean) as string[],
    fields,
  };
};

const getReportSummaryField = (
  report: AlphaSiftCandidate['dsaDecisionReport'] | undefined,
  ...keys: string[]
): string | null => {
  const summary = asRecord(report?.summary);
  for (const key of keys) {
    const text = valueText(summary[key]);
    if (text) {
      return text;
    }
  }
  return null;
};

export const buildStockDetailPayloadFromReport = (
  report: AnalysisReport,
  newsItems: NewsIntelItem[] = [],
): StockDetailPayload => {
  const { meta, summary, strategy, details } = report;
  const fields: StockDetailField[] = [];
  addField(fields, '股票代码', meta.stockCode);
  addField(fields, '当前价格', meta.currentPrice != null ? formatNumber(meta.currentPrice) : null, { tone: 'info' });
  addField(fields, '涨跌幅', formatChangePct(meta.changePct), { tone: meta.changePct != null && meta.changePct >= 0 ? 'danger' : 'success' });
  addField(fields, '操作动作', summary.actionLabel || summary.action);
  addField(fields, '情绪分', `${summary.sentimentScore}/100`, { tone: 'info' });
  addField(fields, '情绪标签', summary.sentimentLabel);
  addField(fields, '分析时间', formatDateTime(meta.createdAt));
  addField(fields, '模型', meta.modelUsed);

  const coreFields: StockDetailField[] = [];
  addField(coreFields, '操作建议', summary.operationAdvice, { wide: true });
  addField(coreFields, '趋势预测', summary.trendPrediction, { wide: true });
  addField(coreFields, '操作动作', summary.actionLabel || summary.action);
  addField(coreFields, '情绪分', `${summary.sentimentScore}/100`);

  const tradeFields: StockDetailField[] = [];
  addField(tradeFields, '理想买点', strategy?.idealBuy);
  addField(tradeFields, '次级买点', strategy?.secondaryBuy);
  addField(tradeFields, '止损位', strategy?.stopLoss, { tone: 'success' });
  addField(tradeFields, '止盈位', strategy?.takeProfit, { tone: 'danger' });

  const boardFields: StockDetailField[] = [];
  addField(boardFields, '所属板块', details?.belongBoards?.map((item) => item.name).filter(Boolean).join('，'), { wide: true });
  addField(boardFields, '行业领涨', formatRankingItems(details?.sectorRankings?.top), { wide: true });
  addField(boardFields, '行业承压', formatRankingItems(details?.sectorRankings?.bottom), { wide: true });
  addField(boardFields, '概念领涨', formatRankingItems(details?.conceptRankings?.top), { wide: true });
  addField(boardFields, '概念承压', formatRankingItems(details?.conceptRankings?.bottom), { wide: true });

  const contextFields: StockDetailField[] = [];
  const overview = details?.analysisContextPackOverview;
  addField(contextFields, '数据质量分', overview?.dataQuality?.overallScore != null ? `${overview.dataQuality.overallScore}/100` : null);
  addField(contextFields, '质量等级', overview?.dataQuality?.level);
  addField(contextFields, '新闻结果数', overview?.metadata?.newsResultCount);
  addField(contextFields, '触发来源', overview?.metadata?.triggerSource);
  addField(contextFields, '输入块', overview?.blocks?.map((block) => `${block.label}:${block.status}`).join('，'), { wide: true });
  addField(contextFields, '数据限制', overview?.dataQuality?.limitations?.join('，'), { wide: true });

  return {
    version: 1,
    source: 'home_report',
    sourceLabel: 'Dashboard 历史报告',
    generatedAt: new Date().toISOString(),
    meta: {
      recordId: meta.id,
      queryId: meta.queryId,
      stockCode: meta.stockCode,
      stockName: meta.stockName,
      reportType: meta.reportType,
      createdAt: meta.createdAt,
      modelUsed: meta.modelUsed,
    },
    headline: {
      title: meta.stockName || meta.stockCode,
      subtitle: [meta.stockCode, meta.reportType, meta.id ? `历史 #${meta.id}` : null].filter(Boolean).join(' · '),
      price: meta.currentPrice != null ? formatNumber(meta.currentPrice) : undefined,
      changePct: formatChangePct(meta.changePct),
      primaryScore: `${summary.sentimentScore}/100`,
      primaryAction: summary.actionLabel || summary.action || summary.operationAdvice,
      recommendation: summary.sentimentLabel,
    },
    metrics: fields,
    sections: [
      {
        id: 'core',
        eyebrow: '结论',
        title: '核心结论',
        paragraphs: [summary.analysisSummary || '暂无分析摘要。'],
        fields: coreFields,
      },
      {
        id: 'trade',
        eyebrow: '交易',
        title: '交易计划',
        fields: tradeFields,
      },
      {
        id: 'boards',
        eyebrow: '联动',
        title: '板块联动',
        fields: boardFields,
      },
      {
        id: 'context',
        eyebrow: '数据',
        title: '输入数据块',
        fields: contextFields,
        tags: overview?.warnings || [],
      },
      buildLatestQuestionAdviceSection(meta.stockCode),
    ].filter(Boolean) as StockDetailSection[],
    boards: details?.belongBoards?.map((item) => item.name).filter(Boolean) || [],
    news: mapNews(newsItems),
    warnings: details?.analysisContextPackOverview?.warnings || [],
    trace: {
      rawResult: details?.rawResult,
      contextSnapshot: details?.contextSnapshot,
    },
  };
};

export const buildStockDetailPayloadFromCandidate = (
  candidate: AlphaSiftCandidate,
  options: {
    screenMeta?: AlphaSiftScreenResponse | null;
    strategyName?: string;
    marketLabel?: string;
  } = {},
): StockDetailPayload => {
  const tradePlan = getCandidateTradePlan(candidate);
  const position = getCandidatePosition(candidate);
  const score = candidate.dsaRecommendationScore ?? candidate.dsaStrategyScore ?? candidate.score ?? candidate.screenScore;
  const concepts = getCandidateConcepts(candidate);
  const profile = candidate.dsaResearchProfile || {};
  const review = candidate.dsaAnalyzeStockReview;
  const report = candidate.dsaDecisionReport;
  const questionAnalysisSummary = getReportSummaryField(report, 'analysisSummary', 'analysis_summary');
  const questionOperationAdvice = getReportSummaryField(report, 'operationAdvice', 'operation_advice');
  const questionTrendPrediction = getReportSummaryField(report, 'trendPrediction', 'trend_prediction');
  const questionActionLabel = getReportSummaryField(report, 'actionLabel', 'action_label', 'action');
  const questionSentimentScore = getReportSummaryField(report, 'sentimentScore', 'sentiment_score');
  const questionSentimentLabel = getReportSummaryField(report, 'sentimentLabel', 'sentiment_label');
  const usMarketClose = candidate.dsaContext?.usMarketClose || candidate.dsaContext?.us_market_close;
  const reason = getCandidateReason(candidate);
  const recommendationReason = cleanCandidateReason(candidate.dsaRecommendationReason || review?.reason);
  const researchRows = candidate.dsaResearchTable || [];
  const factors = Object.entries(candidate.factorScores || {});

  const metrics: StockDetailField[] = [];
  addField(metrics, '股票代码', candidate.code);
  addField(metrics, '当前价格', formatNumber(candidate.price));
  addField(metrics, '涨跌幅', formatChangePct(candidate.changePct), { tone: parseFiniteNumber(candidate.changePct) != null && Number(candidate.changePct) >= 0 ? 'danger' : 'success' });
  addField(metrics, '成交额', formatAmount(candidate.amount));
  addField(metrics, '综合评分', score != null ? `${formatNumber(score)}/100` : null, { tone: 'info' });
  addField(metrics, '推荐仓位', position != null ? `${formatNumber(position, 0)}%` : null, { tone: 'info' });
  addField(metrics, '风险等级', candidate.riskLevel);
  addField(metrics, '筛选结论', candidate.dsaScreenDecision);

  const coreFields: StockDetailField[] = [];
  addField(coreFields, '推荐价值', candidate.dsaRecommendationValue || review?.label);
  addField(coreFields, '是否值得推荐', candidate.dsaHasRecommendationValue == null ? null : candidate.dsaHasRecommendationValue ? '是' : '否');
  addField(coreFields, '问股操作建议', questionOperationAdvice, { wide: true, tone: 'info' });
  addField(coreFields, '问股动作', questionActionLabel);
  addField(coreFields, '问股情绪', [questionSentimentScore ? `${questionSentimentScore}/100` : null, questionSentimentLabel].filter(Boolean).join(' · '));
  addField(coreFields, '推荐理由', recommendationReason, { wide: true });
  addField(coreFields, '筛选结论', candidate.dsaScreenDecision);
  addField(coreFields, '策略名称', candidate.dsaStrategyName || options.strategyName);
  addField(coreFields, 'AlphaSift 原始名次', candidate.alphasiftRank);

  const tradeFields: StockDetailField[] = [];
  addField(tradeFields, '推荐仓位', position != null ? `${formatNumber(position, 0)}%` : null);
  addField(tradeFields, '原始仓位', candidate.dsaRawPositionPct != null ? formatPercent(candidate.dsaRawPositionPct) : null);
  addField(tradeFields, '组合目标仓位', candidate.dsaPortfolioTargetExposurePct != null ? formatPercent(candidate.dsaPortfolioTargetExposurePct) : null);
  addField(tradeFields, '止盈价', formatNumber(tradePlan.takeProfit), { tone: 'danger' });
  addField(tradeFields, '止损价', formatNumber(tradePlan.stopLoss), { tone: 'success' });
  addField(tradeFields, '理想买点', report?.strategy?.idealBuy);
  addField(tradeFields, '次级买点', report?.strategy?.secondaryBuy);
  addField(tradeFields, '问股仓位乘数', candidate.dsaQuestionPositionMultiplier);

  const evidenceFields: StockDetailField[] = [];
  addField(evidenceFields, '技术证据分', profile.technicalScore);
  addField(evidenceFields, '资金证据分', profile.capitalScore);
  addField(evidenceFields, '催化证据分', profile.catalystScore);
  addField(evidenceFields, '支撑证据分', profile.supportScore);
  addField(evidenceFields, '风险扣分', profile.riskPenalty);
  addField(evidenceFields, '证据修正分', profile.scoreAdjustment);
  addField(evidenceFields, '美股收盘', usMarketClose?.summary, { wide: true });
  addField(evidenceFields, '外盘修正', profile.usMarketAdjustment);
  addField(evidenceFields, '外盘风险扣分', profile.usMarketRiskPenalty);
  addField(evidenceFields, '研究摘要', candidate.dsaResearchSummary || candidate.dsaAnalysisSummary, { wide: true });
  researchRows.slice(0, 8).forEach((row) => {
    addField(evidenceFields, row.item || row.project || row.label || '研究项', row.content || row.value, { hint: row.source, wide: true });
  });

  const reviewFields: StockDetailField[] = [];
  addField(reviewFields, '问股状态', review?.status);
  addField(reviewFields, '问股动作', review?.actionLabel || review?.action);
  addField(reviewFields, '问股评分', review?.reportScore ?? review?.recommendationScore);
  addField(reviewFields, '问股分析摘要', questionAnalysisSummary, { wide: true });
  addField(reviewFields, '问股操作建议', questionOperationAdvice, { wide: true, tone: 'info' });
  addField(reviewFields, '问股趋势预测', questionTrendPrediction, { wide: true });
  addField(reviewFields, '问股支持项', review?.supports?.join('，'), { wide: true });
  addField(reviewFields, '问股约束项', review?.blockers?.join('，'), { wide: true });
  candidate.dsaStrategyRounds?.forEach((round) => {
    addField(reviewFields, `复核 ${round.round || ''}${round.name ? ` · ${round.name}` : ''}`, [round.decision, round.summary].filter(Boolean).join('，'), { wide: true });
  });

  const llmFields: StockDetailField[] = [];
  addField(llmFields, 'LLM 判断', candidate.llmThesis, { wide: true });
  addField(llmFields, 'LLM 评分', candidate.llmScore);
  addField(llmFields, 'LLM 置信度', candidate.llmConfidence != null ? formatPercent(candidate.llmConfidence) : null);
  addField(llmFields, 'LLM 板块', candidate.llmSector);
  addField(llmFields, 'LLM 主题', candidate.llmTheme);
  addField(llmFields, 'LLM 关注项', candidate.llmWatchItems?.join('，'), { wide: true });
  addField(llmFields, '失效条件', candidate.llmInvalidators?.join('，'), { wide: true });
  addField(llmFields, '风格匹配', candidate.llmStyleFit);
  addField(llmFields, '主要因子', factors.map(([key, value]) => `${key} ${formatNumber(value)}`).join('，'), { wide: true });

  const riskItems = [...(candidate.riskFlags || []), ...(candidate.llmRisks || [])];
  const warnings = [...(candidate.dsaContext?.warnings || []), ...(profile.dataGaps || [])];
  const paragraphs: string[] = [];
  addParagraph(paragraphs, reason);
  addParagraph(paragraphs, questionAnalysisSummary);
  addParagraph(paragraphs, recommendationReason);
  const latestQuestionAdviceSection = buildLatestQuestionAdviceSection(candidate.code);

  return {
    version: 1,
    source: 'screening_candidate',
    sourceLabel: '选股候选',
    generatedAt: new Date().toISOString(),
    meta: {
      recordId: options.screenMeta?.historyId ?? undefined,
      queryId: options.screenMeta?.runId,
      stockCode: candidate.code,
      stockName: candidate.name,
      reportType: 'screening_candidate',
      market: options.marketLabel,
      createdAt: new Date().toISOString(),
    },
    headline: {
      title: candidate.name || candidate.code,
      subtitle: [candidate.code, options.strategyName, options.marketLabel].filter(Boolean).join(' · '),
      price: formatNumber(candidate.price),
      changePct: formatChangePct(candidate.changePct),
      amount: formatAmount(candidate.amount),
      primaryScore: score != null ? `${formatNumber(score)}/100` : undefined,
      primaryAction: candidate.dsaScreenDecision || review?.actionLabel || review?.action,
      recommendation: candidate.dsaRecommendationValue || review?.label,
      riskLevel: candidate.riskLevel,
    },
    metrics,
    sections: [
      {
        id: 'core',
        eyebrow: '结论',
        title: '核心结论',
        paragraphs,
        fields: coreFields,
      },
      {
        id: 'trade',
        eyebrow: '交易',
        title: '交易计划',
        fields: tradeFields,
      },
      {
        id: 'evidence',
        eyebrow: '研究',
        title: '研究证据',
        fields: evidenceFields,
        tags: [profile.decisionSupport || '', profile.usMarketSensitive ? '外盘敏感' : ''].filter(Boolean),
      },
      {
        id: 'review',
        eyebrow: '复核',
        title: '问股与策略复核',
        fields: reviewFields,
      },
      {
        id: 'llm',
        eyebrow: 'LLM',
        title: 'LLM 与因子',
        fields: llmFields,
      },
      {
        id: 'risk',
        eyebrow: '风险',
        title: '风险与提示',
        fields: [
          { label: '风险标签', value: riskItems.length ? riskItems.join('，') : '无显著风险标签', wide: true },
          { label: '增强提示', value: warnings.length ? warnings.join('，') : '无', wide: true },
        ],
      },
      latestQuestionAdviceSection,
    ].filter(Boolean) as StockDetailSection[],
    boards: concepts,
    news: mapNews(candidate.dsaNews || []),
    warnings,
    trace: {
      rawResult: candidate.raw,
      contextSnapshot: candidate.dsaContext,
    },
  };
};

export const saveStockDetailPayload = (payload: StockDetailPayload, token: string = generateUUID()): string => {
  if (!isBrowser()) {
    return token;
  }
  try {
    const stored: StoredStockDetailPayload = {
      expiresAt: Date.now() + PAYLOAD_TTL_MS,
      payload,
    };
    window.localStorage.setItem(`${STORAGE_PREFIX}${token}`, JSON.stringify(stored));
  } catch {
    // Opening the route still works for recordId-based pages; storage is best-effort for screening payloads.
  }
  return token;
};

export const readStockDetailPayload = (token: string): StockDetailPayload | null => {
  if (!isBrowser() || !token) {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(`${STORAGE_PREFIX}${token}`);
    if (!raw) {
      return null;
    }
    const stored = JSON.parse(raw) as Partial<StoredStockDetailPayload>;
    if (!stored.payload || typeof stored.expiresAt !== 'number' || stored.expiresAt < Date.now()) {
      window.localStorage.removeItem(`${STORAGE_PREFIX}${token}`);
      return null;
    }
    return stored.payload;
  } catch {
    return null;
  }
};

export const buildStockDetailUrl = (params: { token?: string; recordId?: number }): string => {
  const url = new URL('/stock-detail', isBrowser() ? window.location.origin : 'http://localhost');
  if (params.token) {
    url.searchParams.set('token', params.token);
  }
  if (params.recordId != null) {
    url.searchParams.set('recordId', String(params.recordId));
  }
  return isBrowser() ? `${url.pathname}${url.search}` : `${url.pathname}${url.search}`;
};

export const openStockDetailWindow = (
  payloadInput: StockDetailPayload | (() => StockDetailPayload),
  options: { recordId?: number } = {},
) => {
  if (!isBrowser()) {
    return;
  }
  let payloadFactory: (() => StockDetailPayload) | null = null;
  let preparedPayload: StockDetailPayload | null = null;
  if (typeof payloadInput === 'function') {
    payloadFactory = payloadInput;
  } else {
    preparedPayload = payloadInput;
  }

  const payload = preparedPayload ?? payloadFactory?.();
  if (!payload) {
    return;
  }
  const recordId = options.recordId ?? payload.meta.recordId;

  window.dispatchEvent(new CustomEvent<StockDetailModalEventDetail>(STOCK_DETAIL_MODAL_EVENT, {
    detail: {
      payload,
      recordId,
    },
  }));
};
