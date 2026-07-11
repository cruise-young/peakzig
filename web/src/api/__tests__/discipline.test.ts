import { beforeEach, describe, expect, it, vi } from 'vitest';
import { disciplineApi, type DisciplineProfileSettings } from '../discipline';

const { get, post, patch, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  put: vi.fn(),
}));

vi.mock('../index', () => ({ default: { get, post, patch, put } }));

const profile: DisciplineProfileSettings = {
  name: '我的纪律',
  enforcementMode: 'enforce',
  accountEquity: 100000,
  riskPerTradePct: 0.5,
  maxSinglePositionPct: 10,
  maxSectorExposurePct: 20,
  maxTotalExposurePct: 50,
  minRewardRiskRatio: 2,
  maxOpenPositions: 5,
  maxDailyNewPositions: 2,
  dailyLossLimitR: 1.5,
  weeklyLossLimitR: 3,
  drawdownLockR: 6,
  allowAveragingDown: false,
  stopCanWiden: false,
  configCooldownHours: 24,
};

describe('disciplineApi', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    patch.mockReset();
    put.mockReset();
  });

  it('writes profile fields with the backend contract', async () => {
    put.mockResolvedValueOnce({
      data: {
        policy_version: 'trading-discipline-v1',
        active: {
          version: 2,
          source: 'user',
          effective_at: '2026-07-10T10:00:00',
          settings: {
            name: '我的纪律',
            enforcement_mode: 'enforce',
            account_equity: 100000,
            risk_per_trade_pct: 0.5,
            max_single_position_pct: 10,
            max_sector_exposure_pct: 20,
            max_total_exposure_pct: 50,
            min_reward_risk_ratio: 2,
            max_open_positions: 5,
            max_daily_new_positions: 2,
            daily_loss_limit_r: 1.5,
            weekly_loss_limit_r: 3,
            drawdown_lock_r: 6,
            allow_averaging_down: false,
            stop_can_widen: false,
            config_cooldown_hours: 24,
          },
        },
        pending: null,
      },
    });

    const response = await disciplineApi.updateProfile(profile);

    expect(put).toHaveBeenCalledWith('/api/v1/discipline/profile', {
      name: '我的纪律',
      enforcement_mode: 'enforce',
      account_equity: 100000,
      risk_per_trade_pct: 0.5,
      max_single_position_pct: 10,
      max_sector_exposure_pct: 20,
      max_total_exposure_pct: 50,
      min_reward_risk_ratio: 2,
      max_open_positions: 5,
      max_daily_new_positions: 2,
      daily_loss_limit_r: 1.5,
      weekly_loss_limit_r: 3,
      drawdown_lock_r: 6,
      allow_averaging_down: false,
      stop_can_widen: false,
      config_cooldown_hours: 24,
    });
    expect(response.active.settings.riskPerTradePct).toBe(0.5);
  });

  it('batch evaluates candidates and preserves client keys', async () => {
    post.mockResolvedValueOnce({
      data: {
        items: [{
          verdict: 'pass',
          enforced: true,
          profile_version: 2,
          profile: {},
          rules: [],
          allowed_position_pct: 5,
          blocked_reasons: [],
          warning_reasons: [],
          client_key: '600519-1',
        }],
      },
    });

    const response = await disciplineApi.evaluateBatch([{
      stockCode: '600519',
      stockName: '贵州茅台',
      action: 'buy',
      entryPrice: 10,
      stopLoss: 9,
      targetPrice: 12,
      invalidation: '跌破平台',
      holdingPeriod: 'swing',
      clientKey: '600519-1',
    }]);

    expect(post).toHaveBeenCalledWith('/api/v1/discipline/evaluate/batch', {
      items: [expect.objectContaining({
        stock_code: '600519',
        entry_price: 10,
        stop_loss: 9,
        target_price: 12,
        holding_period: 'swing',
        client_key: '600519-1',
      })],
    });
    expect(response[0].allowedPositionPct).toBe(5);
    expect(response[0].clientKey).toBe('600519-1');
  });

  it('preserves trading agent provenance in the decision request', async () => {
    post.mockResolvedValueOnce({ data: {
      verdict: 'pass', enforced: true, profile_version: 2, profile: {}, rules: [],
      blocked_reasons: [], warning_reasons: [],
    } });

    await disciplineApi.evaluate({
      stockCode: 'AAPL',
      sourceType: 'trading_agent',
      sourceRef: 'agent-run-42',
      sourcePayload: { model: 'trader-v1', decision_type: 'buy' },
    });

    expect(post).toHaveBeenCalledWith('/api/v1/discipline/evaluate', expect.objectContaining({
      stock_code: 'AAPL',
      source_type: 'trading_agent',
      source_ref: 'agent-run-42',
      source_payload: { model: 'trader-v1', decision_type: 'buy' },
    }));
  });

  it('generates trading risk reports from only the four user inputs', async () => {
    post.mockResolvedValueOnce({ data: {
      report_title: '交易纪律风险报告',
      decision: { score: 82 },
      scoring: { total_score: 82 },
    } });

    const response = await disciplineApi.analyzeRisk({
      stockCode: '512480',
      sector: '半导体',
      holdingPeriod: '5d',
      emotionState: 'calm',
    });

    expect(post).toHaveBeenCalledWith('/api/v1/discipline/analyze', {
      stock_code: '512480',
      sector: '半导体',
      holding_period: '5d',
      emotion_state: 'calm',
    }, { timeout: 300000 });
    expect(response.scoring.totalScore).toBe(82);
  });

  it('writes versioned risk report template fields with snake case', async () => {
    const template = {
      name: '我的风控模板',
      decisionInstruction: '没有信号不得买入',
      buyScoreThreshold: 80,
      watchScoreThreshold: 55,
      minimumResearchCoverage: 60,
      version: 2,
      source: 'user',
      createdAt: '2026-07-11T10:00:00',
      sections: [{
        key: 'technical' as const,
        title: '技术结构',
        enabled: true,
        instruction: '检查趋势和量价',
        weight: 30,
      }],
      researchDimensions: [{
        key: 'technical' as const,
        title: '技术面',
        enabled: true,
        instruction: '检查趋势和量价',
        bullWeight: 16,
        neutralWeight: 10,
        bearWeight: 8,
      }],
    };
    put.mockResolvedValueOnce({ data: {
      ...template,
      decision_instruction: template.decisionInstruction,
      buy_score_threshold: 80,
      watch_score_threshold: 55,
      minimum_research_coverage: 60,
      created_at: template.createdAt,
    } });

    await disciplineApi.updateRiskTemplate(template);

    expect(put).toHaveBeenCalledWith('/api/v1/discipline/risk-template', {
      name: '我的风控模板',
      decision_instruction: '没有信号不得买入',
      buy_score_threshold: 80,
      watch_score_threshold: 55,
      minimum_research_coverage: 60,
      sections: [{
        key: 'technical', title: '技术结构', enabled: true,
        instruction: '检查趋势和量价', weight: 30,
      }],
      research_dimensions: [{
        key: 'technical', title: '技术面', enabled: true,
        instruction: '检查趋势和量价', bull_weight: 16,
        neutral_weight: 10, bear_weight: 8,
      }],
    });
  });

  it('writes concise Feishu notification fields with the report template', async () => {
    const template = {
      name: '通知模板',
      decisionInstruction: '没有信号不得买入',
      buyScoreThreshold: 75,
      watchScoreThreshold: 55,
      minimumResearchCoverage: 60,
      version: 3,
      source: 'user',
      createdAt: '2026-07-11T10:00:00',
      sections: [],
      researchDimensions: [],
      notificationFields: [
        { key: 'decision' as const, title: '决策', enabled: true },
        { key: 'data_sources' as const, title: '来源', enabled: false },
      ],
    };
    put.mockResolvedValueOnce({ data: template });

    await disciplineApi.updateRiskTemplate(template);

    expect(put).toHaveBeenCalledWith('/api/v1/discipline/risk-template', expect.objectContaining({
      notification_fields: [
        { key: 'decision', title: '决策', enabled: true },
        { key: 'data_sources', title: '来源', enabled: false },
      ],
    }));
  });

  it('exports Markdown and sends a risk report to Feishu', async () => {
    const blob = new Blob(['# report'], { type: 'text/markdown' });
    get.mockResolvedValueOnce({ data: blob });
    post.mockResolvedValueOnce({ data: {
      success: true,
      message: '风控报告已发送到飞书',
      request_id: 12,
      channel: 'feishu',
      template_version: 4,
    } });

    const exported = await disciplineApi.downloadRiskMarkdown(12);
    const notified = await disciplineApi.notifyRiskToFeishu(12);

    expect(get).toHaveBeenCalledWith('/api/v1/discipline/risk-requests/12/export/markdown', { responseType: 'blob' });
    expect(exported).toBe(blob);
    expect(post).toHaveBeenCalledWith('/api/v1/discipline/risk-requests/12/notify/feishu');
    expect(notified.templateVersion).toBe(4);
  });
});
