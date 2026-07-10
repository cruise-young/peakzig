import type { TradeCandidateInput } from '../api/discipline';

export type TradeDecisionSource = 'manual' | 'trading_agent';

export type TradeDecisionIntent = TradeCandidateInput & {
  sourceType: TradeDecisionSource;
};

export type TradingAgentDecision = Record<string, unknown>;

export type TradeDecisionEnvelope = {
  sourceType: TradeDecisionSource;
  sourceRef?: string | null;
  payload: TradingAgentDecision;
};

export type TradeDecisionAdapter<T> = {
  sourceType: TradeDecisionSource;
  toIntent: (source: T) => TradeDecisionIntent;
};

const getValue = (source: TradingAgentDecision, ...keys: string[]): unknown => {
  for (const key of keys) {
    if (source[key] !== undefined && source[key] !== null) return source[key];
  }
  return undefined;
};

const textValue = (value: unknown): string | null => {
  const text = String(value ?? '').trim();
  return text || null;
};

const numberValue = (value: unknown): number | null => {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
};

const normalizeAction = (value: unknown): string => {
  const action = String(value ?? '').toLowerCase();
  if (['add', 'increase', '加仓'].includes(action)) return 'add';
  if (['watch', 'hold', '观察', '持有'].includes(action)) return 'watch';
  return 'buy';
};

export const createEmptyTradeIntent = (): TradeDecisionIntent => ({
  stockCode: '',
  stockName: '',
  market: 'cn',
  sector: '',
  action: 'buy',
  entryPrice: null,
  stopLoss: null,
  targetPrice: null,
  invalidation: '',
  holdingPeriod: 'swing',
  requestedPositionPct: null,
  lotSize: 100,
  dataQualityLevel: 'medium',
  confidence: null,
  emotionState: 'neutral',
  emotionNote: '',
  isAveragingDown: false,
  sourceType: 'manual',
  sourceRef: null,
  sourcePayload: null,
});

export const tradingAgentDecisionAdapter: TradeDecisionAdapter<TradingAgentDecision> = {
  sourceType: 'trading_agent',
  toIntent: (source) => ({
    ...createEmptyTradeIntent(),
    sourceType: 'trading_agent',
    sourceRef: textValue(getValue(source, 'run_id', 'runId', 'decision_id', 'decisionId')),
    sourcePayload: source,
    stockCode: textValue(getValue(source, 'stock_code', 'stockCode', 'symbol')) || '',
    stockName: textValue(getValue(source, 'stock_name', 'stockName', 'name')),
    market: textValue(getValue(source, 'market')) || 'cn',
    sector: textValue(getValue(source, 'sector', 'theme')),
    action: normalizeAction(getValue(source, 'action', 'decision_type', 'decisionType')),
    entryPrice: numberValue(getValue(source, 'entry_price', 'entryPrice', 'ideal_buy', 'idealBuy')),
    stopLoss: numberValue(getValue(source, 'stop_loss', 'stopLoss')),
    targetPrice: numberValue(getValue(source, 'target_price', 'targetPrice', 'take_profit', 'takeProfit')),
    requestedPositionPct: numberValue(getValue(source, 'position_pct', 'positionPct', 'requested_position_pct')),
    invalidation: textValue(getValue(source, 'invalidation', 'invalidation_condition', 'risk_condition')),
    holdingPeriod: textValue(getValue(source, 'holding_period', 'holdingPeriod')) || 'swing',
    confidence: numberValue(getValue(source, 'confidence')),
    dataQualityLevel: textValue(getValue(source, 'data_quality_level', 'dataQualityLevel')) || 'medium',
  }),
};

export const resolveTradeDecisionIntent = (value: unknown): TradeDecisionIntent | null => {
  if (!value || typeof value !== 'object') return null;
  const source = value as TradingAgentDecision;
  const sourceType = textValue(getValue(source, 'source_type', 'sourceType'));
  if (sourceType === 'trading_agent') {
    const nestedPayload = getValue(source, 'payload', 'result');
    const payload = nestedPayload && typeof nestedPayload === 'object'
      ? nestedPayload as TradingAgentDecision
      : source;
    const intent = tradingAgentDecisionAdapter.toIntent(payload);
    return {
      ...intent,
      sourceRef: textValue(getValue(source, 'source_ref', 'sourceRef')) || intent.sourceRef,
      sourcePayload: payload,
    };
  }
  return null;
};
