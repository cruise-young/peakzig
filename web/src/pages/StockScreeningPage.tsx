import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BarChart3,
  Bookmark,
  CheckCircle2,
  Clock3,
  Flame,
  Heart,
  History,
  Play,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
} from 'lucide-react';
import {
  alphasiftApi,
  type AlphaSiftCandidate,
  type AlphaSiftScreenBacktestResponse,
  type AlphaSiftScreenHistoryDetail,
  type AlphaSiftScreenHistoryItem,
  type AlphaSiftScreenResponse,
  type AlphaSiftScreenTaskStatus,
  type AlphaSiftStrategy,
} from '../api/alphasift';
import { formatParsedApiError, getParsedApiError, toApiErrorMessage, type ParsedApiError } from '../api/error';
import {
  opportunityRadarApi,
  type OpportunityRadarDirection,
  type OpportunityRadarResponse,
  type ThemeRadarItem,
  type ThemeRadarResponse,
} from '../api/opportunityRadar';
import { AppPage, Button, InlineAlert } from '../components/common';
import { buildStockDetailPayloadFromCandidate, openStockDetailWindow } from '../utils/stockDetailPayload';

const MARKETS = [{ id: 'cn', label: 'A 股' }];
const SCREEN_TASK_STORAGE_KEY = 'dsa.alphasift.activeScreenTask.v1';
const OPPORTUNITY_RADAR_CACHE_KEY = 'dsa.stockScreening.opportunityRadar.v1';
const THEME_RADAR_CACHE_KEY = 'dsa.stockScreening.themeRadar.v1';
const SCREEN_TASK_POLL_INTERVAL_MS = 2000;
const DEFAULT_SCREEN_STOP_LOSS_PCT = 7;
const DEFAULT_SCREEN_TAKE_PROFIT_PCT = 15;
const DEFAULT_SCREEN_STRATEGY = 'momentum_quality';
const CANDIDATE_LIST_CONCEPT_LIMIT = 3;
const CANDIDATE_DETAIL_CONCEPT_LIMIT = 8;
const STRATEGY_DISPLAY_NAMES: Record<string, string> = {
  baihehua: '百合花',
  百合花: '百合花',
  etf_three_day_rebound: 'ETF 三连跌尾盘修复',
  'ETF 三连跌尾盘修复': 'ETF 三连跌尾盘修复',
  balanced_alpha: '平衡选股',
  capital_heat: '资金热度',
  dual_low: '双低选股',
  momentum_quality: '趋势质量',
  oversold_reversal: '超跌反转',
  shrink_pullback: '缩量回踩',
};

type PersistedScreenTask = {
  taskId: string;
  market: string;
  strategy: string;
  maxResults: number;
};

const readPersistedScreenTask = (): PersistedScreenTask | null => {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    const raw = window.sessionStorage.getItem(SCREEN_TASK_STORAGE_KEY);
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw) as Partial<PersistedScreenTask>;
    if (typeof parsed.taskId !== 'string' || !parsed.taskId.trim()) {
      return null;
    }
    const restoredMaxResults = Number(parsed.maxResults);
    return {
      taskId: parsed.taskId,
      market: typeof parsed.market === 'string' && parsed.market.trim() ? parsed.market : 'cn',
      strategy: typeof parsed.strategy === 'string' && parsed.strategy.trim() ? parsed.strategy : DEFAULT_SCREEN_STRATEGY,
      maxResults: Number.isFinite(restoredMaxResults) ? Math.min(100, Math.max(1, restoredMaxResults)) : 5,
    };
  } catch {
    return null;
  }
};

const persistScreenTask = (task: PersistedScreenTask) => {
  try {
    window.sessionStorage.setItem(SCREEN_TASK_STORAGE_KEY, JSON.stringify(task));
  } catch {
    // Session storage is best-effort; polling still works while the page stays mounted.
  }
};

const clearPersistedScreenTask = () => {
  try {
    window.sessionStorage.removeItem(SCREEN_TASK_STORAGE_KEY);
  } catch {
    // Ignore storage cleanup failures.
  }
};

const readSessionJson = <T,>(key: string): T | null => {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    const raw = window.sessionStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
};

const writeSessionJson = (key: string, value: unknown) => {
  try {
    window.sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Session storage is best-effort.
  }
};

const isUnrecoverableScreenTaskError = (error: ParsedApiError) =>
  error.title === '选股任务不可恢复';

const formatRecoverableScreenTaskPollingError = (error: ParsedApiError) => {
  if (error.category === 'upstream_timeout') {
    return '选股任务仍在后台运行，状态轮询暂时超时，将自动重试。';
  }
  if (error.category === 'upstream_network' || error.category === 'local_connection_failed') {
    return '选股任务仍在后台运行，暂时无法连接本地服务获取状态，将自动重试。';
  }
  return formatParsedApiError(error) || '暂时无法获取选股任务状态，稍后将自动重试。';
};

const formatScore = (score: AlphaSiftCandidate['score']) => {
  if (score == null || Number.isNaN(Number(score))) {
    return '-';
  }
  return Number(score).toFixed(2);
};

const formatNumber = (value: unknown, digits = 2) => {
  if (value == null || value === '' || Number.isNaN(Number(value))) {
    return '-';
  }
  return Number(value).toFixed(digits);
};

const formatAmount = (value: unknown) => {
  if (value == null || value === '' || Number.isNaN(Number(value))) {
    return '-';
  }
  const amount = Number(value);
  if (Math.abs(amount) >= 100_000_000) {
    return `${(amount / 100_000_000).toFixed(2)} 亿`;
  }
  if (Math.abs(amount) >= 10_000) {
    return `${(amount / 10_000).toFixed(2)} 万`;
  }
  return amount.toFixed(2);
};

const formatDateTime = (value: string | null | undefined) => {
  if (!value) {
    return '-';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
};

const formatReturnPct = (value: unknown) => {
  const formatted = formatNumber(value);
  if (formatted === '-') {
    return '-';
  }
  return `${Number(value).toFixed(2)}%`;
};

const getReturnClassName = (value: unknown) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return 'text-secondary-text';
  }
  if (numeric > 0) {
    return 'text-red-500';
  }
  if (numeric < 0) {
    return 'text-success';
  }
  return 'text-secondary-text';
};

const getChangePctClassName = (value: unknown) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric) || numeric === 0) {
    return 'text-secondary-text';
  }
  return numeric > 0 ? 'text-red-500' : 'text-success';
};

const QUESTION_REVIEW_FAILURE_MARKERS = [
  '问股未完成',
  '问股报告未完成',
  'unsupported_tool_calling',
  'Agent generation backend configuration error',
];

const cleanCandidateReason = (value: unknown) => {
  if (typeof value !== 'string') {
    return '';
  }
  const text = value.trim();
  if (!text) {
    return '';
  }
  if (!QUESTION_REVIEW_FAILURE_MARKERS.some((marker) => text.includes(marker))) {
    return text;
  }
  const reviewMarker = '；问股复核：';
  if (text.includes(reviewMarker)) {
    return text.split(reviewMarker)[0].replace(/[；;\s]+$/u, '').trim();
  }
  return text.startsWith('问股复核') ? '' : '';
};

const getCandidateReason = (item: AlphaSiftCandidate) => {
  const raw = item.raw || {};
  for (const value of [
    item.dsaBuyReason,
    raw.dsa_buy_reason,
    raw.dsaBuyReason,
    item.alphasiftReason,
    raw.alphasift_reason,
    raw.alphasiftReason,
    item.reason,
  ]) {
    const reason = cleanCandidateReason(value);
    if (reason) {
      return reason;
    }
  }
  const summaries = item.postAnalysisSummaries || {};
  const summary = Object.values(summaries).find((value) => typeof value === 'string' && value.trim());
  if (typeof summary === 'string') {
    return summary;
  }
  return 'AlphaSift 返回候选，但没有给出文字摘要。请查看下方因子、风险和原始字段。';
};

const parseFiniteNumber = (value: unknown) => {
  if (value == null || value === '') {
    return null;
  }
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : null;
};

const getCandidateNumericValue = (item: AlphaSiftCandidate, keys: string[]) => {
  const itemRecord = item as unknown as Record<string, unknown>;
  for (const key of keys) {
    const parsed = parseFiniteNumber(itemRecord[key]);
    if (parsed != null) {
      return parsed;
    }
  }
  const raw = item.raw || {};
  for (const key of keys) {
    const parsed = parseFiniteNumber(raw[key]);
    if (parsed != null) {
      return parsed;
    }
  }
  return null;
};

const appendTextValues = (target: string[], value: unknown) => {
  if (Array.isArray(value)) {
    value.forEach((entry) => appendTextValues(target, entry));
    return;
  }
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    appendTextValues(
      target,
      record.name || record['板块名称'] || record.concept || record.sector || record.industry || record.theme,
    );
    return;
  }
  if (typeof value !== 'string' && typeof value !== 'number') {
    return;
  }
  const text = String(value).trim();
  if (!text) {
    return;
  }
  text
    .split(/[，,、/|]/)
    .map((entry) => entry.trim())
    .filter(Boolean)
    .forEach((entry) => target.push(entry));
};

const getCandidateConcepts = (item: AlphaSiftCandidate) => {
  const values: string[] = [];
  const raw = item.raw || {};
  const dsaContext = (item.dsaContext || {}) as Record<string, unknown>;
  const fundamentals = (dsaContext.fundamentals || {}) as Record<string, unknown>;
  [
    item.sector,
    item.sectors,
    item.concept,
    item.concepts,
    item.llmSector,
    item.llmTheme,
    item.industry,
    raw.sector,
    raw.sectors,
    raw.industry,
    raw.theme,
    raw.themes,
    raw.concept,
    raw.concepts,
    raw.conceptName,
    raw.conceptNames,
    raw.concept_board,
    raw.concept_boards,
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
    item.llmTags?.slice(0, 3),
    item.postAnalysisTags?.slice(0, 3),
  ].forEach((value) => appendTextValues(values, value));

  return Array.from(new Set(values)).slice(0, 8);
};

const getCandidateConceptText = (item: AlphaSiftCandidate, limit = CANDIDATE_LIST_CONCEPT_LIMIT) => {
  const concepts = getCandidateConcepts(item);
  if (concepts.length === 0) {
    return '-';
  }
  const visibleConcepts = concepts.slice(0, limit);
  const suffix = concepts.length > limit ? ` 等${concepts.length}个` : '';
  return `${visibleConcepts.join(' · ')}${suffix}`;
};

const getCandidateTradePlan = (item: AlphaSiftCandidate) => {
  const stopLoss = getCandidateNumericValue(item, ['stopLoss', 'stop_loss', 'stopPrice', 'stop_price']);
  const takeProfit = getCandidateNumericValue(item, ['takeProfit', 'take_profit', 'targetPrice', 'target_price']);
  const price = parseFiniteNumber(item.price);
  return {
    stopLoss: stopLoss ?? (price != null ? price * (1 - DEFAULT_SCREEN_STOP_LOSS_PCT / 100) : null),
    takeProfit: takeProfit ?? (price != null ? price * (1 + DEFAULT_SCREEN_TAKE_PROFIT_PCT / 100) : null),
    estimated: stopLoss == null || takeProfit == null,
  };
};

const parsePositionPercent = (value: unknown) => {
  if (typeof value === 'string') {
    const text = value.trim();
    if (!text) {
      return null;
    }
    if (/观察仓/.test(text)) {
      return 10;
    }
    if (/轻仓/.test(text)) {
      return 20;
    }
    if (/半仓/.test(text)) {
      return 50;
    }
    if (/重仓/.test(text)) {
      return 60;
    }
    const percentMatch = text.match(/(-?\d+(?:\.\d+)?)\s*%/);
    if (percentMatch) {
      return Number(percentMatch[1]);
    }
    const chengMatch = text.match(/(-?\d+(?:\.\d+)?)\s*成/);
    if (chengMatch) {
      return Number(chengMatch[1]) * 10;
    }
  }
  const numeric = parseFiniteNumber(value);
  if (numeric == null) {
    return null;
  }
  return Math.abs(numeric) <= 1 ? numeric * 100 : numeric;
};

const getCandidatePositionValue = (item: AlphaSiftCandidate, keys: string[]) => {
  const itemRecord = item as unknown as Record<string, unknown>;
  for (const key of keys) {
    const parsed = parsePositionPercent(itemRecord[key]);
    if (parsed != null) {
      return parsed;
    }
  }
  const raw = item.raw || {};
  for (const key of keys) {
    const parsed = parsePositionPercent(raw[key]);
    if (parsed != null) {
      return parsed;
    }
  }
  return null;
};

const getCandidatePositionPlan = (item: AlphaSiftCandidate) => {
  const explicitPosition = getCandidatePositionValue(item, [
    'recommendedPosition',
    'recommended_position',
    'recommendedPositionPct',
    'recommended_position_pct',
    'positionPct',
    'position_pct',
    'buyPosition',
    'buy_position',
    'suggestedPosition',
    'suggested_position',
    'suggestedPositionPct',
    'suggested_position_pct',
    'allocationPct',
    'allocation_pct',
    'targetPosition',
    'target_position',
    'position',
    '仓位',
    '推荐仓位',
  ]);
  if (explicitPosition != null) {
    const percent = Math.max(0, Math.min(100, explicitPosition));
    return {
      percent,
      rawPercent: percent,
      estimated: false,
      normalized: false,
      portfolioTotalBeforeNormalize: percent,
    };
  }

  const score = parseFiniteNumber(item.score ?? item.screenScore) ?? 60;
  let percent = score >= 90 ? 30 : score >= 80 ? 25 : score >= 70 ? 20 : score >= 60 ? 15 : 10;
  const riskLevel = String(item.riskLevel || '').toLowerCase();
  if (riskLevel.includes('high') || riskLevel.includes('高')) {
    percent -= 10;
  } else if (riskLevel.includes('medium') || riskLevel.includes('中')) {
    percent -= 5;
  }
  if ((item.riskFlags || []).length >= 2) {
    percent -= 5;
  }
  const llmConfidence = parseFiniteNumber(item.llmConfidence);
  if (llmConfidence != null) {
    if (llmConfidence >= 0.75) {
      percent += 5;
    } else if (llmConfidence < 0.5) {
      percent -= 5;
    }
  }

  const finalPercent = Math.max(5, Math.min(35, percent));
  return {
    percent: finalPercent,
    rawPercent: finalPercent,
    estimated: true,
    normalized: false,
    portfolioTotalBeforeNormalize: finalPercent,
  };
};

const getPortfolioTargetExposurePct = (candidates: AlphaSiftCandidate[]) => {
  if (candidates.length === 0) {
    return 0;
  }
  const scores = candidates.map(
    (item) => parseFiniteNumber(item.dsaStrategyScore ?? item.score ?? item.screenScore) ?? 60,
  );
  const averageScore = scores.reduce((sum, value) => sum + value, 0) / scores.length;
  let target = averageScore >= 90 ? 75 : averageScore >= 80 ? 60 : averageScore >= 70 ? 45 : 30;
  let highRiskCount = 0;
  let mediumRiskCount = 0;
  let missingDataCount = 0;
  let rejectedCount = 0;

  candidates.forEach((item) => {
    const riskLevel = String(item.riskLevel || '').toLowerCase();
    if (riskLevel.includes('high') || riskLevel.includes('高')) {
      highRiskCount += 1;
    } else if (riskLevel.includes('medium') || riskLevel.includes('中')) {
      mediumRiskCount += 1;
    }
    if (parseFiniteNumber(item.price) == null || getCandidateConcepts(item).length === 0) {
      missingDataCount += 1;
    }
    if (item.dsaScreenDecision === '过滤观察') {
      rejectedCount += 1;
    }
  });

  target -= highRiskCount * 6;
  target -= mediumRiskCount * 3;
  target -= missingDataCount * 3;
  target -= rejectedCount * 4;
  return Math.max(10, Math.min(75, target));
};

const getPortfolioPositionPlans = (candidates: AlphaSiftCandidate[]) => {
  const rawPlans = candidates.map((item) => getCandidatePositionPlan(item));
  const total = rawPlans.reduce((sum, item) => sum + item.percent, 0);
  const targetExposure = getPortfolioTargetExposurePct(candidates);
  const scale = total > targetExposure && targetExposure > 0 ? targetExposure / total : 1;
  return rawPlans.map((item) => ({
    ...item,
    rawPercent: item.percent,
    percent: item.percent * scale,
    normalized: scale < 1,
    portfolioTotalBeforeNormalize: total,
    portfolioTargetExposure: targetExposure,
  }));
};

const getUsMarketCloseTooltip = (context?: AlphaSiftScreenResponse['dsaUsMarketClose']) => {
  if (!context) {
    return '';
  }
  const lines = [context.summary || ''];
  (context.indices || []).slice(0, 8).forEach((item) => {
    const name = item.name || item.symbol || '指数';
    const change = item.changePct == null ? '--' : `${item.changePct >= 0 ? '+' : ''}${formatNumber(item.changePct)}%`;
    const date = item.date ? ` ${item.date}` : '';
    lines.push(`${name}${date} ${change}`);
  });
  if (context.warnings?.length) {
    lines.push(`提示：${context.warnings.join('；')}`);
  }
  return lines.filter(Boolean).join('\n');
};

const toMessageList = (values: string[] | undefined) =>
  Array.isArray(values) ? values.map((value) => String(value).trim()).filter(Boolean) : [];

const KNOWN_SNAPSHOT_SOURCES = new Set(['tushare', 'efinance', 'akshare_em', 'em_datacenter', 'baostock']);
const MAX_MESSAGE_DETAIL_LENGTH = 96;

const truncateMessageDetail = (value: string, maxLength = MAX_MESSAGE_DETAIL_LENGTH) => {
  const text = value.replace(/\s+/g, ' ').trim();
  if (text.length <= maxLength) {
    return text;
  }
  return `${text.slice(0, maxLength - 1)}…`;
};

const summarizeAlphaSiftDiagnostic = (detail: string) => {
  if (/trade_cal returned no open trading days/i.test(detail)) {
    return '交易日历暂无可用开市日';
  }
  if (/too many requests|rate limit|http\s*429/i.test(detail)) {
    return '请求过于频繁';
  }
  if (/403 forbidden|forbidden|access denied/i.test(detail)) {
    return '访问被拒绝';
  }
  if (/timeout|timed out/i.test(detail)) {
    return '请求超时';
  }
  if (/RemoteDisconnected|Connection aborted|ProtocolError|ConnectionPool|Max retries exceeded|ProxyError|NameResolutionError/i.test(detail)) {
    return '网络连接中断';
  }
  if (/missing .*api key|GEMINI_API_KEY|GOOGLE_API_KEY|gemini_api_key/i.test(detail)) {
    return '缺少可用 LLM API Key';
  }
  if (/returned no data|empty/i.test(detail)) {
    return '未返回可用数据';
  }

  const withoutUrl = detail
    .replace(/https?:\/\/\S+/gi, 'URL')
    .replace(/\bwith url:\s*\S+/gi, 'with url: URL')
    .replace(/\burl:\s*\S+/gi, 'url: URL');
  return truncateMessageDetail(withoutUrl);
};

const parseSourceDiagnostic = (value: string) => {
  const match = value.match(/^([a-zA-Z0-9_-]+)\s*[:：]\s*(.+)$/);
  if (!match) {
    return null;
  }
  return {
    source: match[1],
    detail: match[2],
  };
};

const normalizeScreenMessageKey = (value: string) => {
  const formatted = formatScreenMessage(value);
  return formatted ? formatted.trim().toLowerCase() : value.trim().toLowerCase();
};

const formatScreenMessage = (value: string) => {
  if (/^DSA provider context applied \d+ of \d+ candidates/i.test(value)) {
    return '';
  }
  if (/^LLM ranking failed/i.test(value)) {
    return `LLM 重排失败：${summarizeAlphaSiftDiagnostic(value)}，已回退到本地因子评分。`;
  }

  const snapshotFallback = value.match(/^Snapshot source fallback:\s*(.+)$/i);
  if (snapshotFallback) {
    const parsed = parseSourceDiagnostic(snapshotFallback[1]);
    if (parsed) {
      return `数据源降级：${parsed.source}（${summarizeAlphaSiftDiagnostic(parsed.detail)}）`;
    }
    return `数据源降级：${summarizeAlphaSiftDiagnostic(snapshotFallback[1])}`;
  }

  const parsed = parseSourceDiagnostic(value);
  if (parsed && KNOWN_SNAPSHOT_SOURCES.has(parsed.source.toLowerCase())) {
    return `数据源降级：${parsed.source}（${summarizeAlphaSiftDiagnostic(parsed.detail)}）`;
  }
  return truncateMessageDetail(value);
};

const getScreenMessages = (meta: AlphaSiftScreenResponse | null) => {
  if (!meta) {
    return [];
  }
  const messages: string[] = [];
  const seen = new Set<string>();
  [...toMessageList(meta.warnings), ...toMessageList(meta.sourceErrors), ...toMessageList(meta.llmParseErrors)].forEach(
    (value) => {
      const key = normalizeScreenMessageKey(value);
      if (seen.has(key)) {
        return;
      }
      const message = formatScreenMessage(value);
      if (!message) {
        return;
      }
      seen.add(key);
      messages.push(message);
    },
  );
  return messages;
};

const isRunningScreenTask = (status: string | undefined | null) => status === 'pending' || status === 'processing';

const formatScreenTaskFailure = (value: string | null | undefined) => {
  const text = String(value || '').trim();
  if (!text) {
    return '选股任务失败，请稍后重试。';
  }
  return `选股任务失败：${summarizeAlphaSiftDiagnostic(text)}`;
};

const formatScreenTaskInterrupted = (value: string | null | undefined) => {
  const text = String(value || '').trim();
  if (!text) {
    return '选股任务已因服务重启中断，请重新提交。';
  }
  return `选股任务已中断：${summarizeAlphaSiftDiagnostic(text)}`;
};

const ScreenAlertMessage: React.FC<{ messages: string[] }> = ({ messages }) => {
  if (messages.length <= 1) {
    return <span>{messages[0]}</span>;
  }
  return (
    <ul className="list-disc space-y-1 pl-4">
      {messages.map((message) => (
        <li key={message}>{message}</li>
      ))}
    </ul>
  );
};

const getLatestScreenHistoryItem = (items: AlphaSiftScreenHistoryItem[]) => {
  return items.reduce<AlphaSiftScreenHistoryItem | null>((latest, item) => {
    if (!latest) {
      return item;
    }
    const itemTime = Date.parse(item.createdAt || '');
    const latestTime = Date.parse(latest.createdAt || '');
    const normalizedItemTime = Number.isFinite(itemTime) ? itemTime : 0;
    const normalizedLatestTime = Number.isFinite(latestTime) ? latestTime : 0;
    if (normalizedItemTime !== normalizedLatestTime) {
      return normalizedItemTime > normalizedLatestTime ? item : latest;
    }
    return item.id > latest.id ? item : latest;
  }, null);
};

const formatStockChangeText = (value: unknown) => {
  const formatted = formatNumber(value);
  return formatted === '-' ? '行情待取' : `${formatted}%`;
};

const formatRadarScore = (value: unknown) => {
  if (value == null || value === '' || Number.isNaN(Number(value))) {
    return '--';
  }
  return `${Math.round(Number(value))}`;
};

const formatRadarGeneratedAt = (value: string | null | undefined) => {
  if (!value) {
    return '待刷新';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
};

const formatRadarDirectionMeta = (item: OpportunityRadarDirection) => {
  const parts = [item.group || '方向'];
  const changeText = formatStockChangeText(item.changePct);
  if (changeText !== '行情待取') {
    parts.push(changeText);
  }
  if (item.flowSide === 'inflow') {
    parts.push(item.flowValue100m == null ? '资金偏强' : `流入 ${Number(item.flowValue100m).toFixed(2)} 亿`);
  } else if (item.flowSide === 'outflow') {
    parts.push(item.flowValue100m == null ? '资金偏弱' : `流出 ${Math.abs(Number(item.flowValue100m)).toFixed(2)} 亿`);
  }
  return parts.join(' · ');
};

const formatThemeMetric = (value: unknown, suffix = '') => {
  const formatted = formatNumber(value);
  return formatted === '-' ? '待确认' : `${formatted}${suffix}`;
};

const formatThemeFlow = (value: unknown) => {
  if (value == null || value === '' || Number.isNaN(Number(value))) {
    return '资金待确认';
  }
  const amount = Number(value);
  if (amount > 0) {
    return `主力流入 ${amount.toFixed(2)} 亿`;
  }
  if (amount < 0) {
    return `主力流出 ${Math.abs(amount).toFixed(2)} 亿`;
  }
  return '主力资金均衡';
};

const formatThemeLeaderText = (item: ThemeRadarItem) => {
  const names = (item.leaders || []).map((leader) => leader.name).filter(Boolean);
  if (names.length > 0) {
    return names.slice(0, 2).join('、');
  }
  const leaderName = String(item.metrics?.leaderName || '').trim();
  return leaderName || '代表股待确认';
};

const getRadarScoreClassName = (score: number | undefined) => {
  const normalized = Number(score ?? 0);
  if (normalized >= 70) {
    return 'text-red-500';
  }
  if (normalized >= 55) {
    return 'text-orange-500';
  }
  if (normalized >= 45) {
    return 'text-cyan';
  }
  return 'text-secondary-text';
};

type CandidateResultsTableProps = {
  candidates: AlphaSiftCandidate[];
  watchedCodes?: Set<string>;
  llmDegraded?: boolean;
  onOpenDetail: (candidate: AlphaSiftCandidate, index: number) => void;
  onToggleWatch?: (candidate: AlphaSiftCandidate) => void;
};

const CandidateResultsTable: React.FC<CandidateResultsTableProps> = ({
  candidates,
  watchedCodes,
  onOpenDetail,
  onToggleWatch,
}) => {
  const portfolioPositionPlans = getPortfolioPositionPlans(candidates);

  return (
    <div className="stock-screening-results-scroll plutus-results-scroll overflow-x-auto overflow-y-auto rounded-lg border border-white/10 [scrollbar-gutter:stable_both-edges]">
      <table className="plutus-terminal-table w-full min-w-[1220px] border-collapse text-sm">
        <thead className="sticky top-0 z-10 text-left text-xs text-secondary-text shadow-[0_1px_0_hsl(var(--border))]">
          <tr>
            <th className="w-[48px] px-3 py-3 font-semibold" aria-label="关注" />
            <th className="px-4 py-3 font-semibold">股票名称</th>
            <th className="px-4 py-3 font-semibold">所在板块</th>
            <th className="px-4 py-3 font-semibold">当前价格</th>
            <th className="px-4 py-3 font-semibold">涨跌幅</th>
            <th className="px-4 py-3 font-semibold">评分</th>
            <th className="px-4 py-3 font-semibold">买入原因（摘要）</th>
            <th className="px-4 py-3 font-semibold">推荐仓位</th>
            <th className="px-4 py-3 font-semibold">止盈止损线</th>
          </tr>
        </thead>
        <tbody>
          {candidates.map((item, index) => {
            const conceptText = getCandidateConceptText(item);
            const fullConceptText = getCandidateConceptText(item, CANDIDATE_DETAIL_CONCEPT_LIMIT);
            const candidateReason = getCandidateReason(item);
            const tradePlan = getCandidateTradePlan(item);
            const positionPlan = portfolioPositionPlans[index] || getCandidatePositionPlan(item);
            const isWatched = Boolean(item.code && watchedCodes?.has(item.code));
            const displayScore = item.dsaStrategyScore ?? item.score;
            return (
              <tr
                key={`${item.rank}-${item.code}`}
                className="cursor-pointer border-t border-border align-top transition-colors hover:bg-hover/50 focus-within:bg-hover/50"
                tabIndex={0}
                aria-label={`打开 ${item.name || item.code || '-'} 个股详情`}
                onClick={() => onOpenDetail(item, index)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    onOpenDetail(item, index);
                  }
                }}
              >
                <td className="px-3 py-3">
                  <div className="flex items-center justify-center">
                    <button
                      className={`grid h-7 w-7 place-items-center rounded-full border transition-colors ${
                        isWatched
                          ? 'border-cyan/50 bg-cyan/15 text-cyan'
                          : 'border-border bg-surface text-secondary-text hover:text-cyan'
                      }`}
                      type="button"
                      aria-label={isWatched ? `取消关注 ${item.name || item.code}` : `关注 ${item.name || item.code}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onToggleWatch?.(item);
                      }}
                    >
                      <Heart className={`h-3.5 w-3.5 ${isWatched ? 'fill-current' : ''}`} />
                    </button>
                  </div>
                </td>
                <td className="px-4 py-3">
                  <span className="block font-semibold text-foreground">{item.name || item.code || '-'}</span>
                  <span className="mt-1 block font-mono text-xs text-secondary-text">
                    {item.code || '-'} · 点击打开个股详情
                  </span>
                </td>
                <td className="px-4 py-3 text-secondary-text">
                  <span className="block max-w-[180px] line-clamp-2" aria-label={fullConceptText}>
                    {conceptText}
                  </span>
                </td>
                <td className="px-4 py-3 whitespace-nowrap text-secondary-text">
                  {formatNumber(item.price)}
                </td>
                <td className="px-4 py-3">
                  <span className={`block whitespace-nowrap text-sm font-semibold ${getChangePctClassName(item.changePct)}`}>
                    {formatNumber(item.changePct)}%
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className="block font-bold text-cyan">{formatScore(displayScore)}</span>
                  {item.dsaStrategyScore != null ? (
                    <span className="mt-1 block whitespace-nowrap text-xs text-secondary-text">peakzig复核</span>
                  ) : null}
                </td>
                <td className="px-4 py-3 text-secondary-text">
                  <span className="plutus-reason-clamp" aria-label={candidateReason}>
                    {candidateReason}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className="block whitespace-nowrap text-sm font-bold text-cyan">
                    {formatNumber(positionPlan.percent, 0)}%
                  </span>
                  <span className="mt-1 block whitespace-nowrap text-xs text-secondary-text">
                    {positionPlan.normalized ? '组合仓位' : positionPlan.estimated ? '估算仓位' : '计划仓位'}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs">
                  <span className="block whitespace-nowrap font-semibold text-red-500">
                    止盈 {formatNumber(tradePlan.takeProfit)}
                  </span>
                  <span className="mt-1 block whitespace-nowrap font-semibold text-success">
                    止损 {formatNumber(tradePlan.stopLoss)}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

type StockScreeningWorkspaceProps = {
  embedded?: boolean;
};

export const StockScreeningWorkspace: React.FC<StockScreeningWorkspaceProps> = ({ embedded = false }) => {
  const [restoredTask] = useState<PersistedScreenTask | null>(() => readPersistedScreenTask());
  const [enabled, setEnabled] = useState(false);
  const [available, setAvailable] = useState(false);
  const [market, setMarket] = useState(restoredTask?.market || 'cn');
  const [strategy, setStrategy] = useState(restoredTask?.strategy || DEFAULT_SCREEN_STRATEGY);
  const [strategies, setStrategies] = useState<AlphaSiftStrategy[]>([]);
  const [maxResults, setMaxResults] = useState(restoredTask?.maxResults || 5);
  const [candidates, setCandidates] = useState<AlphaSiftCandidate[]>([]);
  const historyDetailRequestIdRef = useRef(0);
  const [screenMeta, setScreenMeta] = useState<AlphaSiftScreenResponse | null>(null);
  const [loading, setLoading] = useState(Boolean(restoredTask?.taskId));
  const [enabling, setEnabling] = useState(false);
  const [loadingStrategies, setLoadingStrategies] = useState(false);
  const [error, setError] = useState('');
  const [strategyLoadError, setStrategyLoadError] = useState('');
  const [activeTaskId, setActiveTaskId] = useState<string | null>(restoredTask?.taskId ?? null);
  const [taskProgress, setTaskProgress] = useState(restoredTask?.taskId ? 10 : 0);
  const [taskMessage, setTaskMessage] = useState(restoredTask?.taskId ? '正在恢复选股任务状态...' : '');
  const [radar, setRadar] = useState<OpportunityRadarResponse | null>(() =>
    readSessionJson<OpportunityRadarResponse>(OPPORTUNITY_RADAR_CACHE_KEY),
  );
  const [loadingRadar, setLoadingRadar] = useState(false);
  const [radarError, setRadarError] = useState('');
  const [themeRadar, setThemeRadar] = useState<ThemeRadarResponse | null>(() =>
    readSessionJson<ThemeRadarResponse>(THEME_RADAR_CACHE_KEY),
  );
  const [loadingThemeRadar, setLoadingThemeRadar] = useState(false);
  const [themeRadarError, setThemeRadarError] = useState('');
  const [screenHistory, setScreenHistory] = useState<AlphaSiftScreenHistoryItem[]>([]);
  const [loadingScreenHistory, setLoadingScreenHistory] = useState(false);
  const [screenHistoryError, setScreenHistoryError] = useState('');
  const [selectedHistoryId, setSelectedHistoryId] = useState<number | null>(null);
  const [selectedHistoryDetail, setSelectedHistoryDetail] = useState<AlphaSiftScreenHistoryDetail | null>(null);
  const [loadingHistoryDetail, setLoadingHistoryDetail] = useState(false);
  const [historyBacktest, setHistoryBacktest] = useState<AlphaSiftScreenBacktestResponse | null>(null);
  const [runningHistoryBacktest, setRunningHistoryBacktest] = useState(false);
  const [resendingNotification, setResendingNotification] = useState(false);
  const [notificationMessage, setNotificationMessage] = useState('');
  const [watchedCodes, setWatchedCodes] = useState<string[]>([]);
  const [localActionMessage, setLocalActionMessage] = useState('');
  const activeTaskIdRef = useRef<string | null>(restoredTask?.taskId ?? null);
  const candidatesCountRef = useRef(0);
  const resultsPanelRef = useRef<HTMLElement | null>(null);
  const [historyPanelHeight, setHistoryPanelHeight] = useState<number | null>(null);

  const selectedStrategy = useMemo(() => strategies.find((item) => item.id === strategy), [strategies, strategy]);
  const selectedStrategyTitle = selectedStrategy?.name || selectedStrategy?.title || '自定义策略';
  const selectedStrategyTag = selectedStrategy?.category || selectedStrategy?.tag || selectedStrategy?.tags?.[0] || '自定义';
  const displayedStrategy = selectedStrategy ? selectedStrategyTitle : `自定义策略 (${strategy})`;
  const getStrategyDisplayName = useCallback((strategyId: string | null | undefined) => {
    const normalizedStrategyId = String(strategyId || '').trim();
    if (!normalizedStrategyId) {
      return '-';
    }
    if (STRATEGY_DISPLAY_NAMES[normalizedStrategyId]) {
      return STRATEGY_DISPLAY_NAMES[normalizedStrategyId];
    }
    const matchedStrategy = strategies.find((item) => item.id === normalizedStrategyId);
    return matchedStrategy?.name || matchedStrategy?.title || normalizedStrategyId;
  }, [strategies]);
  const screenMessages = useMemo(() => getScreenMessages(screenMeta), [screenMeta]);
  const llmDegraded = screenMeta?.llmRanked === false;
  const alertMessages = llmDegraded
    ? screenMessages.length > 0
      ? screenMessages
      : ['LLM 重排未完成或未返回判断，当前候选来自 AlphaSift 本地因子评分。']
    : screenMessages;
  const isScreeningEnabled = enabled && available;
  const statusText = isScreeningEnabled ? '选股已开启' : '选股未开启';
  const selectedHistory = screenHistory.find((item) => item.id === selectedHistoryId) || null;
  const selectedHistoryResult = selectedHistoryDetail?.id === selectedHistoryId ? selectedHistoryDetail : null;
  const showingHistoryResult = Boolean(selectedHistoryResult && screenMeta?.historyId === selectedHistoryResult.id);
  const llmDegradedTooltip = ['LLM已降级', ...alertMessages].filter(Boolean).join('\n');
  const showInlineResultAlert = Boolean(screenMeta && alertMessages.length > 0 && !(showingHistoryResult && llmDegraded));
  const currentResultHistoryId = screenMeta?.historyId ?? null;
  const topThemeItems = themeRadar?.themes?.slice(0, 5) || [];
  const watchedCodeSet = useMemo(() => new Set(watchedCodes), [watchedCodes]);

  useEffect(() => {
    const target = resultsPanelRef.current;
    if (!target) {
      return undefined;
    }

    let frame: number | null = null;
    const measure = () => {
      if (frame != null) {
        window.cancelAnimationFrame(frame);
      }
      frame = window.requestAnimationFrame(() => {
        frame = null;
        if (window.innerWidth < 1280) {
          setHistoryPanelHeight(null);
          return;
        }
        const nextHeight = Math.round(target.getBoundingClientRect().height);
        setHistoryPanelHeight((current) => {
          if (nextHeight <= 0) {
            return null;
          }
          return current == null || Math.abs(current - nextHeight) > 1 ? nextHeight : current;
        });
      });
    };

    measure();

    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(measure);
      observer.observe(target);
      window.addEventListener('resize', measure);
      return () => {
        observer.disconnect();
        window.removeEventListener('resize', measure);
        if (frame != null) {
          window.cancelAnimationFrame(frame);
        }
      };
    }

    window.addEventListener('resize', measure);
    return () => {
      window.removeEventListener('resize', measure);
      if (frame != null) {
        window.cancelAnimationFrame(frame);
      }
    };
  }, []);

  const loadRadar = useCallback(async (options: { refresh?: boolean } = {}) => {
    if (!options.refresh) {
      const cachedRadar = readSessionJson<OpportunityRadarResponse>(OPPORTUNITY_RADAR_CACHE_KEY);
      if (cachedRadar) {
        setRadar(cachedRadar);
        setRadarError('');
        setLoadingRadar(false);
        return;
      }
    }
    setLoadingRadar(true);
    setRadarError('');
    try {
      const result = await opportunityRadarApi.get({ market: 'cn', maxDirections: 8 });
      setRadar(result);
      writeSessionJson(OPPORTUNITY_RADAR_CACHE_KEY, result);
    } catch (err) {
      setRadar(null);
      setRadarError(toApiErrorMessage(err, '机会雷达加载失败，请稍后重试。'));
    } finally {
      setLoadingRadar(false);
    }
  }, []);

  const loadThemeRadar = useCallback(async (refresh = false) => {
    if (!refresh) {
      const cachedThemeRadar = readSessionJson<ThemeRadarResponse>(THEME_RADAR_CACHE_KEY);
      if (cachedThemeRadar) {
        setThemeRadar(cachedThemeRadar);
        setThemeRadarError('');
        setLoadingThemeRadar(false);
        return;
      }
    }
    setLoadingThemeRadar(true);
    setThemeRadarError('');
    try {
      const result = await opportunityRadarApi.getThemes({ maxTopics: 8, refresh });
      setThemeRadar(result);
      writeSessionJson(THEME_RADAR_CACHE_KEY, result);
    } catch (err) {
      setThemeRadar(null);
      setThemeRadarError(toApiErrorMessage(err, '关注题材雷达加载失败，请稍后重试。'));
    } finally {
      setLoadingThemeRadar(false);
    }
  }, []);

  const loadScreenHistory = useCallback(async () => {
    setLoadingScreenHistory(true);
    setScreenHistoryError('');
    try {
      const result = await alphasiftApi.getScreenHistory({ page: 1, limit: 10 });
      const historyItems = result.items || [];
      const latestHistory = getLatestScreenHistoryItem(historyItems);
      setScreenHistory(historyItems);
      setSelectedHistoryId((current) => {
        if (current && historyItems.some((item) => item.id === current)) {
          return current;
        }
        if (!activeTaskIdRef.current && candidatesCountRef.current === 0 && latestHistory) {
          setSelectedHistoryDetail(null);
          setHistoryBacktest(null);
          return latestHistory.id;
        }
        setSelectedHistoryDetail(null);
        setHistoryBacktest(null);
        return null;
      });
      if (!historyItems.length) {
        setSelectedHistoryDetail(null);
        setHistoryBacktest(null);
      }
    } catch (err) {
      setScreenHistory([]);
      setSelectedHistoryId(null);
      setSelectedHistoryDetail(null);
      setHistoryBacktest(null);
      setScreenHistoryError(toApiErrorMessage(err, '选股历史加载失败，请稍后重试。'));
    } finally {
      setLoadingScreenHistory(false);
    }
  }, []);

  const selectHistory = useCallback((historyId: number) => {
    setSelectedHistoryId((current) => {
      if (current !== historyId) {
        setHistoryBacktest(null);
        setSelectedHistoryDetail(null);
        setNotificationMessage('');
      }
      return historyId;
    });
  }, []);

  const applyHistoryResult = useCallback((detail: AlphaSiftScreenHistoryDetail) => {
    const historyCandidates = detail.candidates || [];
    const raw = detail.raw || {};
    const rawLlmRanked = raw.llmRanked ?? raw.llm_ranked;
    const rawUsMarketClose = raw.dsaUsMarketClose ?? raw.dsa_us_market_close;
    candidatesCountRef.current = historyCandidates.length;
    setSelectedHistoryDetail(detail);
    setNotificationMessage('');
    setCandidates(historyCandidates);
    setScreenMeta({
      enabled: true,
      candidates: historyCandidates,
      candidateCount: detail.candidateCount ?? historyCandidates.length,
      historyId: detail.id,
      runId: detail.queryId || undefined,
      strategy: detail.strategy,
      market: detail.market,
      llmRanked: typeof rawLlmRanked === 'boolean' ? rawLlmRanked : undefined,
      warnings: Array.isArray(raw.warnings) ? raw.warnings.map(String) : undefined,
      sourceErrors: Array.isArray(raw.sourceErrors) ? raw.sourceErrors.map(String) : undefined,
      llmParseErrors: Array.isArray(raw.llmParseErrors) ? raw.llmParseErrors.map(String) : undefined,
      dsaUsMarketClose:
        rawUsMarketClose && typeof rawUsMarketClose === 'object'
          ? (rawUsMarketClose as AlphaSiftScreenResponse['dsaUsMarketClose'])
          : undefined,
    });
  }, []);

  const loadScreenHistoryDetail = useCallback(async (historyId: number) => {
    const requestId = historyDetailRequestIdRef.current + 1;
    historyDetailRequestIdRef.current = requestId;
    const isCurrentRequest = () => historyDetailRequestIdRef.current === requestId;

    setLoadingHistoryDetail(true);
    setScreenHistoryError('');
    try {
      const detail = await alphasiftApi.getScreenHistoryDetail(historyId);
      if (!isCurrentRequest()) {
        return;
      }
      if (detail.id !== historyId) {
        setSelectedHistoryDetail(null);
        setScreenHistoryError('选股历史详细数据返回的记录与当前选择不一致，请刷新后重试。');
        return;
      }
      applyHistoryResult(detail);
    } catch (err) {
      if (!isCurrentRequest()) {
        return;
      }
      setSelectedHistoryDetail(null);
      setScreenHistoryError(toApiErrorMessage(err, '选股历史详细数据加载失败，请稍后重试。'));
    } finally {
      if (isCurrentRequest()) {
        setLoadingHistoryDetail(false);
      }
    }
  }, [applyHistoryResult]);

  const runHistoryBacktest = useCallback(async (historyId: number) => {
    selectHistory(historyId);
    setRunningHistoryBacktest(true);
    setScreenHistoryError('');
    try {
      const result = await alphasiftApi.backtestScreenHistory(historyId, {
        evalWindowDays: 10,
        maxCandidates: 20,
        stopLossPct: 7,
        takeProfitPct: 15,
      });
      setHistoryBacktest(result);
    } catch (err) {
      setHistoryBacktest(null);
      setScreenHistoryError(toApiErrorMessage(err, '选股历史复盘回测失败，请稍后重试。'));
    } finally {
      setRunningHistoryBacktest(false);
    }
  }, [selectHistory]);

  const resendCurrentResultNotification = useCallback(async () => {
    if (!currentResultHistoryId) {
      return;
    }
    setResendingNotification(true);
    setNotificationMessage('');
    setScreenHistoryError('');
    try {
      const result = await alphasiftApi.notifyScreenHistory(currentResultHistoryId);
      if (result.success) {
        setNotificationMessage(result.message || '选股结果已重新发送到飞书。');
      } else {
        setScreenHistoryError(result.message || '飞书通知发送失败，请检查通知配置。');
      }
    } catch (err) {
      setScreenHistoryError(toApiErrorMessage(err, '飞书通知重新发送失败，请稍后重试。'));
    } finally {
      setResendingNotification(false);
    }
  }, [currentResultHistoryId]);

  const applyScreenResult = useCallback((result: AlphaSiftScreenResponse) => {
    const nextCandidates = result.candidates || [];
    candidatesCountRef.current = nextCandidates.length;
    setNotificationMessage('');
    setScreenMeta(result);
    setCandidates(nextCandidates);
    void loadScreenHistory();
  }, [loadScreenHistory]);

  const clearScreeningResults = () => {
    candidatesCountRef.current = 0;
    setCandidates([]);
    setScreenMeta(null);
  };

  const loadStrategies = useCallback(async () => {
    setLoadingStrategies(true);
    try {
      setStrategyLoadError('');
      const result = await alphasiftApi.getStrategies();
      const loadedStrategies = result.strategies || [];
      setStrategies(loadedStrategies);
      if (loadedStrategies.length > 0) {
        setStrategy((currentStrategy) =>
          loadedStrategies.some((item) => item.id === currentStrategy) || currentStrategy !== DEFAULT_SCREEN_STRATEGY
            ? currentStrategy
            : loadedStrategies[0].id,
        );
      }
    } catch (err) {
      setStrategies([]);
      setStrategyLoadError(err instanceof Error ? err.message : 'AlphaSift 策略列表加载失败');
    } finally {
      setLoadingStrategies(false);
    }
  }, []);

  useEffect(() => {
    activeTaskIdRef.current = activeTaskId;
  }, [activeTaskId]);

  useEffect(() => {
    candidatesCountRef.current = candidates.length;
  }, [candidates.length]);

  useEffect(() => {
    let active = true;
    alphasiftApi
      .getStatus()
      .then((status) => {
        if (!active) {
          return;
        }
        setEnabled(status.enabled);
        setAvailable(status.available);
        if (status.enabled && status.available) {
          void loadStrategies();
        }
      })
      .catch(() => {
        if (active) {
          setEnabled(false);
          setAvailable(false);
        }
      });
    return () => {
      active = false;
    };
  }, [loadStrategies]);

  useEffect(() => {
    void loadRadar();
  }, [loadRadar]);

  useEffect(() => {
    void loadThemeRadar(false);
  }, [loadThemeRadar]);

  useEffect(() => {
    void loadScreenHistory();
  }, [loadScreenHistory]);

  useEffect(() => {
    if (!selectedHistoryId) {
      setSelectedHistoryDetail(null);
      return;
    }
    void loadScreenHistoryDetail(selectedHistoryId);
  }, [loadScreenHistoryDetail, selectedHistoryId]);

  useEffect(() => {
    if (!activeTaskId) {
      return undefined;
    }

    const pollingTaskId = activeTaskId;
    let active = true;
    let timer: ReturnType<typeof window.setTimeout> | undefined;

    function finishTask() {
      clearPersistedScreenTask();
      setActiveTaskId(null);
      setLoading(false);
    }

    function applyTaskStatus(task: AlphaSiftScreenTaskStatus) {
      const nextProgress = Number(task.progress ?? 0);
      setTaskProgress(Number.isFinite(nextProgress) ? nextProgress : 0);
      setTaskMessage(task.message || '');

      if (task.status === 'completed') {
        if (task.result) {
          applyScreenResult(task.result);
          setError('');
        } else {
          setError('选股任务已完成，但服务端未返回候选结果。');
          setCandidates([]);
          setScreenMeta(null);
        }
        finishTask();
        return;
      }

      if (task.status === 'failed') {
        setCandidates([]);
        setScreenMeta(null);
        setError(formatScreenTaskFailure(task.error || task.message));
        finishTask();
        return;
      }

      if (task.status === 'interrupted') {
        setCandidates([]);
        setScreenMeta(null);
        setError(formatScreenTaskInterrupted(task.error || task.message));
        finishTask();
        return;
      }

      if (isRunningScreenTask(task.status)) {
        setLoading(true);
        timer = window.setTimeout(pollTask, SCREEN_TASK_POLL_INTERVAL_MS);
        return;
      }

      setError(`选股任务返回未知状态：${task.status || 'unknown'}`);
      finishTask();
    }

    async function pollTask() {
      try {
        const task = await alphasiftApi.getScreenTask(pollingTaskId);
        if (!active) {
          return;
        }
        applyTaskStatus(task);
      } catch (err) {
        if (!active) {
          return;
        }
        const parsedError = getParsedApiError(err);
        if (isUnrecoverableScreenTaskError(parsedError)) {
          setError(formatParsedApiError(parsedError) || '选股任务不可恢复，请重新提交。');
          setCandidates([]);
          setScreenMeta(null);
          finishTask();
          return;
        }
        setError(formatRecoverableScreenTaskPollingError(parsedError));
        setLoading(true);
        timer = window.setTimeout(pollTask, SCREEN_TASK_POLL_INTERVAL_MS);
      }
    }

    void pollTask();

    return () => {
      active = false;
      if (timer) {
        window.clearTimeout(timer);
      }
    };
  }, [activeTaskId, applyScreenResult]);

  const handleEnable = async () => {
    setEnabling(true);
    setError('');
    try {
      await alphasiftApi.enable();
      setEnabled(true);
      setAvailable(true);
      await loadStrategies();
    } catch (err) {
      try {
        const status = await alphasiftApi.getStatus();
        setEnabled(status.enabled);
        setAvailable(status.available);
      } catch {
        setEnabled(false);
        setAvailable(false);
      }
      setError(err instanceof Error ? err.message : '开启 AlphaSift 失败');
    } finally {
      setEnabling(false);
    }
  };

  const handleStrategyChange = (nextStrategy: string) => {
    if (nextStrategy !== strategy) {
      clearScreeningResults();
    }
    setStrategy(nextStrategy);
  };

  const handleMarketChange = (nextMarket: string) => {
    if (nextMarket !== market) {
      clearScreeningResults();
    }
    setMarket(nextMarket);
  };

  const handleMaxResultsChange = (nextMaxResults: number) => {
    if (nextMaxResults !== maxResults) {
      clearScreeningResults();
    }
    setMaxResults(nextMaxResults);
  };

  const handleSubmit = async () => {
    setLoading(true);
    setError('');
    setScreenMeta(null);
    setTaskProgress(0);
    setTaskMessage('正在提交选股任务...');
    try {
      const task = await alphasiftApi.startScreen({ market, strategy, maxResults });
      persistScreenTask({
        taskId: task.taskId,
        market,
        strategy,
        maxResults,
      });
      setActiveTaskId(task.taskId);
      setTaskProgress(0);
      setTaskMessage(task.message || 'AlphaSift 选股任务已提交');
    } catch (err) {
      setCandidates([]);
      setLoading(false);
      setError(toApiErrorMessage(err, '选股任务提交失败，请稍后重试。'));
    }
  };

  const refreshCockpitData = useCallback(() => {
    setLocalActionMessage('');
    void loadRadar({ refresh: true });
    void loadThemeRadar(true);
    void loadScreenHistory();
  }, [loadRadar, loadScreenHistory, loadThemeRadar]);

  const toggleCandidateWatch = useCallback((candidate: AlphaSiftCandidate) => {
    const code = String(candidate.code || '').trim();
    if (!code) {
      return;
    }
    setWatchedCodes((current) => {
      const exists = current.includes(code);
      setLocalActionMessage(`${candidate.name || code} 已${exists ? '移出' : '加入'}关注列表。`);
      return exists ? current.filter((item) => item !== code) : [...current, code];
    });
  }, []);

  const openCandidateStockDetail = useCallback((candidate: AlphaSiftCandidate) => {
    const marketLabel = MARKETS.find((item) => item.id === market)?.label || market;
    openStockDetailWindow(() => buildStockDetailPayloadFromCandidate(candidate, {
      screenMeta,
      strategyName: displayedStrategy,
      marketLabel,
    }));
  }, [displayedStrategy, market, screenMeta]);

  const actionMessage = notificationMessage || localActionMessage;
  const selectedTheme = topThemeItems[0] || null;
  const marketOverview = radar?.marketOverview;
  const breadthTotal = marketOverview
    ? marketOverview.upCount + marketOverview.downCount + marketOverview.flatCount
    : 0;
  const breadthPct = breadthTotal > 0 ? (marketOverview?.upCount || 0) / breadthTotal : null;
  const leadingDirection = radar?.directions?.[0] || null;
  const netFlow100m = radar?.directions?.reduce((sum, item) => sum + (Number(item.flowValue100m) || 0), 0) ?? null;
  const cockpitUpdatedAt = formatRadarGeneratedAt(radar?.generatedAt || themeRadar?.generatedAt);
  const activeHistoryForBacktest = currentResultHistoryId || selectedHistoryId;
  const strategyActions = historyBacktest?.strategyFix?.actions || [];

  const pageContent = (
    <>
      <section className="plutus-top-ticker">
        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">大盘温度</span>
            <Activity className="h-4 w-4 text-cyan" />
          </div>
          <div className="mt-2 flex items-end gap-2">
            <strong className={`text-2xl font-black leading-none ${getRadarScoreClassName(radar?.composite.score)}`}>
              {radar ? `${formatRadarScore(radar.composite.score)}°C` : '--'}
            </strong>
            <span className="text-xs text-secondary-text">
              {radar?.composite.label || '等待雷达'}
            </span>
          </div>
          <p className="mt-2 text-xs text-secondary-text">
            {leadingDirection ? formatRadarDirectionMeta(leadingDirection) : `较昨日 ${breadthPct == null ? '--' : `${formatNumber(breadthPct * 100, 0)}%上涨家数`}`}
          </p>
        </div>

        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">板块情绪</span>
            <Flame className="h-4 w-4 text-red-500" />
          </div>
          <div className="mt-2 flex items-end gap-2">
            <strong className={`text-2xl font-black leading-none ${getRadarScoreClassName(selectedTheme?.score)}`}>
              {selectedTheme ? formatRadarScore(selectedTheme.score) : '--'}
            </strong>
            <span className="text-xs text-secondary-text">{selectedTheme?.label || '待确认'}</span>
          </div>
          <p className="mt-2 truncate text-xs text-secondary-text">
            {selectedTheme
              ? `涨跌 ${formatThemeMetric(selectedTheme.metrics.avgChangePct, '%')} · ${formatThemeFlow(selectedTheme.metrics.mainNetInflow100m)} · ${formatThemeLeaderText(selectedTheme)}`
              : `活跃 ${themeRadar?.themeCount ?? 0} / 龙头 --`}
          </p>
        </div>

        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">主力资金（今日）</span>
            <BarChart3 className="h-4 w-4 text-red-500" />
          </div>
          <strong className={`mt-2 block text-2xl font-black leading-none ${(netFlow100m || 0) >= 0 ? 'text-red-500' : 'text-success'}`}>
            {netFlow100m == null ? '--' : `${netFlow100m >= 0 ? '+' : ''}${formatNumber(netFlow100m)}亿`}
          </strong>
          <p className="mt-2 text-xs text-secondary-text">{leadingDirection?.stance || radar?.composite.actionBias || '资金活跃度待确认'}</p>
        </div>

        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">成交额变化（较昨日）</span>
            <Activity className="h-4 w-4 text-red-500" />
          </div>
          <strong className="mt-2 block text-2xl font-black leading-none text-red-500">
            {marketOverview ? formatAmount(marketOverview.totalAmount) : '--'}
          </strong>
          <p className="mt-2 text-xs text-secondary-text">
            涨停 {marketOverview?.limitUpCount ?? '--'} / 跌停 {marketOverview?.limitDownCount ?? '--'}
          </p>
        </div>

        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">北向资金（今日）</span>
            <BarChart3 className="h-4 w-4 text-cyan" />
          </div>
          <strong className="mt-2 block text-2xl font-black leading-none text-cyan">待接入</strong>
          <p className="mt-2 text-xs text-secondary-text">当前公开源未稳定返回北向资金</p>
        </div>

        <div className="plutus-stat-tile">
          <div className="flex items-start justify-between gap-3">
            <span className="text-xs font-semibold text-secondary-text">策略状态</span>
            <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11px] ${isScreeningEnabled ? 'bg-success/10 text-success' : 'bg-warning/10 text-warning'}`}>
              <span className={`h-1.5 w-1.5 rounded-full ${isScreeningEnabled ? 'bg-success' : 'bg-warning'}`} />
              {statusText}
            </span>
          </div>
          <p className="mt-2 truncate text-sm font-semibold text-foreground">
            {statusText}：{getStrategyDisplayName(strategy)}
          </p>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-secondary-text">
            <span className="inline-flex items-center gap-1">
              <Clock3 className="h-3.5 w-3.5" />
              更新 {cockpitUpdatedAt} · {selectedStrategyTag}
            </span>
            <Button size="sm" variant="secondary" disabled={loadingRadar || loadingThemeRadar} onClick={refreshCockpitData}>
              <RefreshCw className="h-4 w-4" />
              数据刷新
            </Button>
          </div>
        </div>
      </section>

      {!enabled ? (
        <InlineAlert
          variant="info"
          title="AlphaSift 未开启"
          message="点击后写入 ALPHASIFT_ENABLED=true；开启后即可运行策略筛选。"
          action={
            <Button size="sm" isLoading={enabling} loadingText="开启中..." onClick={() => void handleEnable()}>
              开启 AlphaSift
            </Button>
          }
        />
      ) : null}

      {enabled && !available ? (
        <InlineAlert
          variant="warning"
          title="AlphaSift 适配层不可用"
          message="适配层当前不可用，请确认后端依赖已安装并重启服务。"
        />
      ) : null}

      {loading ? (
        <InlineAlert
          variant="info"
          title="选股任务运行中"
          message={`${taskMessage || '正在执行 AlphaSift 选股'} · 进度 ${taskProgress}% 。任务 ID：${activeTaskId ? activeTaskId.slice(0, 12) : '-'}`}
        />
      ) : null}

      {error ? <InlineAlert variant="danger" title="调用失败" message={error} /> : null}

      {radarError || themeRadarError ? (
        <InlineAlert
          variant="warning"
          title="市场数据部分降级"
          message={[radarError, themeRadarError].filter(Boolean).join('；')}
        />
      ) : null}

      <section className="plutus-panel plutus-strategy-panel plutus-strategy-bar p-4">
        <div className="plutus-strategy-heading flex items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-foreground">策略控制</h2>
          <SlidersHorizontal className="h-4 w-4 text-cyan" />
        </div>

        <div className="plutus-strategy-controls">
          <label className="plutus-control-field">
            <span className="text-xs text-secondary-text">当前策略</span>
            <select
              className="plutus-control-input mt-1"
              value={strategy}
              disabled={loadingStrategies || loading}
              onChange={(event) => handleStrategyChange(event.target.value)}
            >
              {strategies.length > 0 ? (
                strategies.map((item) => (
                  <option key={item.id} value={item.id}>
                    {getStrategyDisplayName(item.id)}策略
                  </option>
                ))
              ) : (
                <option value={strategy}>{getStrategyDisplayName(strategy)}</option>
              )}
            </select>
          </label>

          <label className="sr-only">
            <span className="text-xs text-secondary-text">策略参数</span>
            <input
              className="plutus-control-input mt-1 font-mono"
              value={strategy}
              disabled={loading}
              onChange={(event) => handleStrategyChange(event.target.value)}
            />
          </label>

          {strategies.length > 0 ? (
            <div className="sr-only">
              {strategies.map((item) => (
                <button
                  key={`${item.id}-strategy-chip`}
                  className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                    item.id === strategy
                      ? 'border-cyan/50 bg-cyan/15 text-cyan'
                      : 'border-border bg-surface text-secondary-text hover:text-foreground'
                  }`}
                  type="button"
                  onClick={() => handleStrategyChange(item.id)}
                >
                  {getStrategyDisplayName(item.id)}策略
                </button>
              ))}
            </div>
          ) : null}

          <label className="plutus-control-field">
            <span className="text-xs text-secondary-text">市场</span>
            <select
              className="plutus-control-input mt-1"
              value={market}
              disabled={loading}
              onChange={(event) => handleMarketChange(event.target.value)}
            >
              {MARKETS.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>

          <label className="plutus-control-field plutus-control-field-compact">
            <span className="text-xs text-secondary-text">返回数量</span>
            <input
              className="plutus-control-input mt-1"
              min={1}
              max={100}
              type="number"
              value={maxResults}
              disabled={loading}
              onChange={(event) => handleMaxResultsChange(Math.min(100, Math.max(1, Number(event.target.value) || 1)))}
            />
          </label>

          <div className="plutus-strategy-actions">
            <Button
              className="justify-center"
              isLoading={loading}
              loadingText="运行中..."
              disabled={!isScreeningEnabled || loading}
              onClick={() => void handleSubmit()}
            >
              <Play className="h-4 w-4" />
              运行选股
            </Button>
            <Button
              className="justify-center"
              variant="secondary"
              onClick={() => setLocalActionMessage('当前策略参数已暂存为自定义策略入口，后续可接入持久化。')}
            >
              <Bookmark className="h-4 w-4" />
              保存策略
            </Button>
          </div>
        </div>

        {strategyLoadError ? (
          <p className="mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
            {strategyLoadError}
          </p>
        ) : null}
      </section>

      <div className="plutus-cockpit-grid">
        <aside className="plutus-history-column space-y-3">
          <section
            className="plutus-panel plutus-history-panel p-4"
            style={historyPanelHeight ? { height: historyPanelHeight } : undefined}
          >
            <div className="flex items-center justify-between gap-3">
              <h2 className="inline-flex items-center gap-2 text-base font-semibold text-foreground">
                <History className="h-4 w-4 text-cyan" />
                选股历史
              </h2>
              <Button size="sm" variant="secondary" isLoading={loadingScreenHistory} disabled={loadingScreenHistory} onClick={() => void loadScreenHistory()}>
                <RefreshCw className="h-4 w-4" />
              </Button>
            </div>
            <div className="mt-3 flex rounded-lg border border-border/70 bg-surface/70 p-1 text-xs">
              <button className="flex-1 rounded-md bg-cyan/15 px-2 py-1.5 font-semibold text-cyan" type="button">全部</button>
              <button className="flex-1 rounded-md px-2 py-1.5 text-secondary-text" type="button">我的策略</button>
              <button className="flex-1 rounded-md px-2 py-1.5 text-secondary-text" type="button">收藏</button>
            </div>

            {screenHistoryError ? (
              <p className="mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
                {screenHistoryError}
              </p>
            ) : null}

            <div className="plutus-history-list mt-3 space-y-2">
              {loadingHistoryDetail ? (
                <p className="rounded-lg border border-cyan/20 bg-cyan/10 px-3 py-2 text-xs text-cyan">
                  正在切换历史结果...
                </p>
              ) : null}
              {screenHistory.length > 0 ? (
                screenHistory.slice(0, 8).map((item) => {
                  const selected = selectedHistoryId === item.id;
                  return (
                    <button
                      key={item.id}
                      className={`plutus-history-row ${selected ? 'is-active' : ''}`}
                      type="button"
                      aria-label={`选股历史 ${item.id} ${formatDateTime(item.createdAt)} ${getStrategyDisplayName(item.strategy)} ${item.candidateCount}只`}
                      onClick={() => selectHistory(item.id)}
                    >
                      <span>{formatDateTime(item.createdAt)}</span>
                      <strong>{getStrategyDisplayName(item.strategy)}</strong>
                      <em>{item.candidateCount}只</em>
                    </button>
                  );
                })
              ) : (
                <p className="rounded-lg border border-dashed border-border px-3 py-5 text-center text-sm text-secondary-text">
                  暂无选股历史
                </p>
              )}
            </div>
          </section>

        </aside>

        <main className="plutus-results-column min-w-0 space-y-3">
          <section ref={resultsPanelRef} className="plutus-panel plutus-results-panel p-4">
            <div className="mb-4 flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
              <div>
                <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold text-foreground">
                  <span>选股结果</span>
                  {showingHistoryResult ? (
                    <span className="inline-flex items-center gap-2">
                      <span>· 历史 #{selectedHistoryResult?.id}</span>
                      {llmDegraded ? (
                        <span
                          className="inline-flex items-center rounded-full border border-warning/30 bg-warning/10 px-2 py-0.5 text-[11px] font-semibold leading-none text-warning"
                          aria-label={llmDegradedTooltip}
                        >
                          LLM已降级
                        </span>
                      ) : null}
                    </span>
                  ) : null}
                </h2>
                <p className="mt-1 text-xs text-secondary-text">
                  {showingHistoryResult
                    ? selectedHistory?.summary || '当前展示的是历史候选，点击候选行可打开个股详情。'
                    : `候选 ${candidates.length} 只`}
                </p>
                <div className="mt-2 flex flex-wrap gap-2 text-xs text-secondary-text">
                  <span>{loading ? '选股运行中' : candidates.length > 0 ? '选股完成' : isScreeningEnabled ? '等待运行' : '等待开启'}</span>
                  <span>当前策略：{displayedStrategy} · {MARKETS.find((item) => item.id === market)?.label}</span>
                  <span>peakzig增强：{screenMeta?.dsaEnrichment?.enrichedCount ?? '-'} / {screenMeta?.dsaEnrichment?.requestedCount ?? '-'}</span>
                  {screenMeta?.dsaUsMarketClose?.summary ? (
                    <span aria-label={getUsMarketCloseTooltip(screenMeta.dsaUsMarketClose)}>
                      美股收盘：{screenMeta.dsaUsMarketClose.label || screenMeta.dsaUsMarketClose.bias || '已参考'}
                    </span>
                  ) : null}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  isLoading={resendingNotification}
                  loadingText="发送中..."
                  disabled={!currentResultHistoryId || candidates.length === 0 || resendingNotification}
                  onClick={() => void resendCurrentResultNotification()}
                >
                  <Send className="h-4 w-4" />
                  notify
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  isLoading={runningHistoryBacktest && Boolean(activeHistoryForBacktest)}
                  loadingText="复盘中..."
                  disabled={!activeHistoryForBacktest || candidates.length === 0 || runningHistoryBacktest}
                  onClick={() => {
                    if (activeHistoryForBacktest) {
                      void runHistoryBacktest(activeHistoryForBacktest);
                    }
                  }}
                >
                  <BarChart3 className="h-4 w-4" />
                  review
                </Button>
              </div>
            </div>

            {actionMessage ? (
              <p className="mb-3 rounded-lg border border-success/20 bg-success/10 px-3 py-2 text-sm text-success">
                {actionMessage}
              </p>
            ) : null}

            {showInlineResultAlert ? (
              <InlineAlert
                variant={llmDegraded ? 'warning' : 'info'}
                title={llmDegraded ? 'LLM 已降级' : 'AlphaSift 提示'}
                message={<ScreenAlertMessage messages={alertMessages} />}
              />
            ) : null}

            {candidates.length === 0 ? (
              <div className="plutus-empty-state rounded-lg border border-dashed border-border bg-surface/70 px-5 py-8 text-center">
                <Search className="mx-auto h-8 w-8 text-cyan" />
                <p className="mt-3 text-sm font-medium text-foreground">暂无结果</p>
                <p className="mt-2 text-sm text-secondary-text">运行选股后，这里会展示候选列表和交易计划。</p>
              </div>
            ) : (
              <CandidateResultsTable
                candidates={candidates}
                watchedCodes={watchedCodeSet}
                onOpenDetail={openCandidateStockDetail}
                onToggleWatch={toggleCandidateWatch}
              />
            )}
          </section>
        </main>
      </div>

      {candidates.length > 0 || historyBacktest ? (
        <div className="plutus-bottom-grid">
          <section className="plutus-panel p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div>
              <h2 className="text-base font-semibold text-foreground">
                {historyBacktest ? `历史 #${historyBacktest.historyId} 复盘` : '策略复盘回测'}
              </h2>
              <p className="mt-1 text-xs text-secondary-text">
                {historyBacktest
                  ? `选股日 ${historyBacktest.analysisDate} · 向后 ${historyBacktest.evalWindowDays} 个交易日`
                  : '基于本次选股结果运行复盘后生成收益、胜率和修正建议。'}
              </p>
            </div>
            <Button
              size="sm"
              variant="secondary"
              isLoading={runningHistoryBacktest && Boolean(activeHistoryForBacktest)}
              loadingText="回测中..."
              disabled={!activeHistoryForBacktest || runningHistoryBacktest}
              onClick={() => {
                if (activeHistoryForBacktest) {
                  void runHistoryBacktest(activeHistoryForBacktest);
                }
              }}
            >
              <RefreshCw className="h-4 w-4" />
              刷新报告
            </Button>
          </div>
          <div className="mt-4 grid gap-3 md:grid-cols-[minmax(0,1.2fr)_minmax(260px,0.8fr)]">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse text-sm">
                <thead className="text-left text-xs text-secondary-text">
                  <tr>
                    <th className="px-3 py-2 font-semibold">股票名称</th>
                    <th className="px-3 py-2 font-semibold">区间收益</th>
                    <th className="px-3 py-2 font-semibold">最大回撤</th>
                    <th className="px-3 py-2 font-semibold">胜率</th>
                    <th className="px-3 py-2 font-semibold">盈亏比</th>
                  </tr>
                </thead>
                <tbody>
                  {(historyBacktest?.items || []).slice(0, 6).map((item) => (
                    <tr key={`${item.code}-backtest-row`} className="border-t border-border/70">
                      <td className="px-3 py-2 font-semibold text-foreground">{item.name || item.code}</td>
                      <td className={`px-3 py-2 font-semibold ${getReturnClassName(item.simulatedReturnPct)}`}>
                        {formatReturnPct(item.simulatedReturnPct)}
                      </td>
                      <td className="px-3 py-2 text-success">{formatReturnPct(item.minLow != null && item.startPrice ? ((item.minLow - item.startPrice) / item.startPrice) * 100 : null)}</td>
                      <td className="px-3 py-2 text-secondary-text">{item.simulatedReturnPct != null && item.simulatedReturnPct > 0 ? '100%' : '0%'}</td>
                      <td className="px-3 py-2 text-red-500">{item.hitTakeProfit ? '触发止盈' : item.hitStopLoss ? '触发止损' : '观察'}</td>
                    </tr>
                  ))}
                  {!historyBacktest ? (
                    <tr className="border-t border-border/70">
                      <td colSpan={5} className="px-3 py-8 text-center text-sm text-secondary-text">
                        暂无回测结果，点击“复盘”后生成。
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
            <div className="plutus-subpanel p-4">
              <p className="text-sm font-semibold text-foreground">策略修正建议（AI）</p>
              <p className="mt-2 text-sm leading-6 text-secondary-text">
                {historyBacktest?.strategyFix?.summary || '等待复盘结果后，根据止盈止损触发、胜率、最大回撤和题材延续性生成修正建议。'}
              </p>
              <ul className="mt-3 space-y-2 text-xs leading-5 text-secondary-text">
                {(strategyActions.length ? strategyActions : ['关注强势题材是否延续', '降低缺少成交额确认的候选权重', '保留组合总仓位上限约束']).slice(0, 4).map((action) => (
                  <li key={action} className="flex gap-2">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan" />
                    <span>{action}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
          </section>

          <section className="plutus-panel p-4">
          <h2 className="text-base font-semibold text-foreground">策略修正日志</h2>
          <div className="mt-4 h-28">
            <svg className="h-full w-full" viewBox="0 0 320 120" aria-hidden="true">
              <path d="M10 95 C46 72 66 88 90 62 S134 44 160 50 S205 72 232 40 S282 35 310 18" fill="none" stroke="hsl(var(--primary))" strokeWidth="2.5" />
              <path d="M10 100 C48 82 72 96 105 74 S148 78 180 70 S236 82 310 62" fill="none" stroke="#f59e0b" strokeWidth="2" />
            </svg>
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[360px] border-collapse text-xs">
              <thead className="text-left text-secondary-text">
                <tr>
                  <th className="px-2 py-2 font-semibold">时间</th>
                  <th className="px-2 py-2 font-semibold">调整内容</th>
                  <th className="px-2 py-2 font-semibold">效果</th>
                </tr>
              </thead>
              <tbody>
                {(strategyActions.length ? strategyActions : ['等待复盘生成第一条修正日志']).slice(0, 4).map((action, index) => (
                  <tr key={`${action}-${index}`} className="border-t border-border/70">
                    <td className="px-2 py-2 text-secondary-text">{index === 0 ? '最近' : `T-${index}`}</td>
                    <td className="px-2 py-2 text-foreground">{action}</td>
                    <td className="px-2 py-2 text-success">{historyBacktest ? '已记录' : '待验证'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </section>
        </div>
      ) : null}
    </>
  );

  if (embedded) {
    return (
      <div id="screening-workspace" className="plutus-screening-page plutus-cockpit-page max-w-none space-y-3 pb-8 pt-1">
        {pageContent}
      </div>
    );
  }

  return (
    <AppPage className="plutus-screening-page plutus-cockpit-page max-w-none space-y-3 px-3 pb-8 pt-3 lg:px-4">
      {pageContent}
    </AppPage>
  );

};

const StockScreeningPage: React.FC = () => <StockScreeningWorkspace />;

export default StockScreeningPage;
