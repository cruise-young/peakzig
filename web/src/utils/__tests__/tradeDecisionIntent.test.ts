import { describe, expect, it } from 'vitest';
import { createEmptyTradeIntent, resolveTradeDecisionIntent, tradingAgentDecisionAdapter } from '../tradeDecisionIntent';

describe('tradeDecisionIntent', () => {
  it('creates an independent manual pre-trade intent', () => {
    expect(createEmptyTradeIntent()).toMatchObject({
      stockCode: '',
      sourceType: 'manual',
      action: 'buy',
      lotSize: 100,
    });
  });

  it('normalizes a trading agent result into the discipline contract', () => {
    const intent = tradingAgentDecisionAdapter.toIntent({
      run_id: 'agent-run-42',
      stock_code: '600519',
      stock_name: '贵州茅台',
      decision_type: 'buy',
      ideal_buy: 1500,
      stop_loss: 1450,
      take_profit: 1650,
      position_pct: 8,
      invalidation_condition: '跌破关键支撑',
      confidence: 0.82,
    });

    expect(intent).toMatchObject({
      sourceType: 'trading_agent',
      sourceRef: 'agent-run-42',
      stockCode: '600519',
      entryPrice: 1500,
      stopLoss: 1450,
      targetPrice: 1650,
      requestedPositionPct: 8,
      confidence: 0.82,
    });
    expect(intent.sourcePayload).toMatchObject({ run_id: 'agent-run-42' });
  });

  it('accepts a versionable route envelope for future agent integration', () => {
    const intent = resolveTradeDecisionIntent({
      sourceType: 'trading_agent',
      sourceRef: 'task-9000',
      payload: {
        symbol: 'AAPL',
        market: 'us',
        action: 'buy',
        entryPrice: 200,
        stopLoss: 190,
        targetPrice: 225,
      },
    });

    expect(intent).toMatchObject({
      sourceType: 'trading_agent',
      sourceRef: 'task-9000',
      stockCode: 'AAPL',
      market: 'us',
      entryPrice: 200,
    });
  });
});
