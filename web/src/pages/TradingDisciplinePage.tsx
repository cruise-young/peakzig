import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  BrainCircuit,
  CheckCircle2,
  FileCheck2,
  Gauge,
  History,
  Newspaper,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Target,
} from 'lucide-react';
import { useLocation } from 'react-router-dom';
import {
  disciplineApi,
  type DisciplineContext,
  type DisciplineEvaluation,
  type DisciplineProfileResponse,
  type DisciplineProfileSettings,
  type DisciplineRule,
  type TradeCandidateInput,
  type TradePlan,
  type TradingRiskAnalysis,
  type TradingRiskReportSection,
  type TradingRiskReportTemplate,
} from '../api/discipline';
import { getParsedApiError } from '../api/error';
import { AppPage, Badge, Button, Checkbox, InlineAlert, Input, Select } from '../components/common';
import { ResponsibilityChain } from '../components/discipline/ResponsibilityChain';
import { resolveTradeDecisionIntent } from '../utils/tradeDecisionIntent';

type PageTab = 'decision' | 'template' | 'settings' | 'plans';
type HoldingPeriod = '3d' | '5d' | '10d' | 'swing';
type EmotionState = NonNullable<TradeCandidateInput['emotionState']>;

const VERDICT_META = {
  pass: { label: '通过', badge: 'success' as const },
  warn: { label: '待确认', badge: 'warning' as const },
  block: { label: '阻断', badge: 'danger' as const },
};

const RISK_VERDICT_META = {
  buy: { label: '可以买', badge: 'success' as const },
  wait: { label: '等待信号', badge: 'warning' as const },
  avoid: { label: '暂时回避', badge: 'danger' as const },
  reduce: { label: '减仓 / 退出', badge: 'danger' as const },
};

const STATUS_LABELS: Record<string, string> = {
  validated: '待确认', armed: '已确认', open: '执行中', reduced: '已减仓',
  closed: '已结束', cancelled: '已取消', expired: '已过期', blocked: '已阻断',
};

const EMOTION_OPTIONS = [
  { value: 'neutral', label: '未选择 / 中性' },
  { value: 'calm', label: '平静，能执行计划' },
  { value: 'anxious', label: '焦虑，担心亏损' },
  { value: 'fomo', label: '怕错过，想追涨' },
  { value: 'revenge', label: '报复性交易，急于回本' },
  { value: 'overconfident', label: '过度自信' },
  { value: 'fatigued', label: '疲劳，注意力不足' },
];

const numberValue = (value: string): number | null => {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};

const displayNumber = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value) ? '-' : value.toFixed(digits);

const profileChain = (
  profile: DisciplineProfileResponse | null,
  context: DisciplineContext | null,
): DisciplineRule[] => {
  const settings = profile?.active.settings;
  const hasEquity = Boolean(settings?.accountEquity && settings.accountEquity > 0);
  const locked = Boolean(context?.lock.locked);
  return [
    {
      id: 'profile-input', stage: '输入核验', owner: '数据责任', label: '账户与行情输入',
      status: hasEquity ? 'pass' : 'warn', blocking: false,
      summary: hasEquity ? `账户权益 ${settings?.accountEquity?.toFixed(2)} 已纳入风险预算。` : '账户权益尚未配置，开仓候选会被纪律引擎阻断。',
      input: 'Agent 行情、资讯与账户权益', output: '可信交易输入',
    },
    {
      id: 'profile-research', stage: '智能分析', owner: '决策责任', label: 'Agent 决策模板',
      status: 'pass', blocking: false,
      summary: 'Agent 必须按当前模板完成消息面、技术面、入场、仓位和风险判断。',
      input: '实时数据、新闻与报告模板', output: '标准化交易意图',
    },
    {
      id: 'profile-risk', stage: '风险预算', owner: '风险责任', label: '1R 与盈亏比',
      status: hasEquity ? 'pass' : 'block', blocking: !hasEquity,
      summary: `单笔风险 ${settings?.riskPerTradePct ?? '-'}%，最低盈亏比 ${settings?.minRewardRiskRatio ?? '-'}:1。`,
      input: '入场价、止损价、账户权益', output: '允许数量与仓位',
    },
    {
      id: 'profile-execution', stage: '执行闸门', owner: '执行责任', label: '频率、损失与回撤熔断',
      status: locked ? 'block' : 'pass', blocking: locked,
      summary: locked ? `当前已锁定：${context?.lock.reasons.join('、')}` : '当前未触发执行熔断。',
      input: `今日 ${context?.riskState.dailyNewPositions ?? 0} 笔 · 周 ${context?.riskState.weeklyRealizedR ?? 0}R`,
      output: locked ? '禁止确认' : '允许进入确认',
    },
  ];
};

const NumericField: React.FC<{
  label: string;
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  step?: number;
  min?: number;
  max?: number;
  hint?: string;
}> = ({ label, value, onChange, step = 0.1, min = 0, max, hint }) => (
  <Input
    label={label}
    type="number"
    value={value ?? ''}
    min={min}
    max={max}
    step={step}
    hint={hint}
    onChange={(event) => onChange(numberValue(event.target.value))}
  />
);

const planToInput = (plan: TradePlan): TradeCandidateInput => ({
  stockCode: plan.stockCode,
  stockName: plan.stockName,
  market: plan.market,
  sector: plan.sector,
  action: plan.action,
  entryPrice: plan.entryPrice,
  entryLow: plan.entryLow,
  entryHigh: plan.entryHigh,
  stopLoss: plan.stopLoss,
  targetPrice: plan.targetPrice,
  invalidation: plan.invalidation,
  holdingPeriod: plan.holdingPeriod,
  requestedPositionPct: plan.requestedPositionPct,
  lotSize: plan.lotSize,
  dataQualityLevel: 'medium',
  confidence: 1,
  emotionState: (plan.metadata?.emotion_state as EmotionState | undefined) || 'neutral',
  sourceType: plan.sourceType,
  sourceSignalId: plan.sourceSignalId,
  sourceRef: typeof plan.metadata?.source_ref === 'string' ? plan.metadata.source_ref : null,
  sourcePayload: plan.metadata?.source_payload && typeof plan.metadata.source_payload === 'object'
    ? plan.metadata.source_payload as Record<string, unknown>
    : null,
});

const TradingDisciplinePage: React.FC = () => {
  const location = useLocation();
  const [tab, setTab] = useState<PageTab>('decision');
  const [profile, setProfile] = useState<DisciplineProfileResponse | null>(null);
  const [context, setContext] = useState<DisciplineContext | null>(null);
  const [profileDraft, setProfileDraft] = useState<DisciplineProfileSettings | null>(null);
  const [reportTemplate, setReportTemplate] = useState<TradingRiskReportTemplate | null>(null);
  const [templateDraft, setTemplateDraft] = useState<TradingRiskReportTemplate | null>(null);
  const [stockCode, setStockCode] = useState('');
  const [sector, setSector] = useState('');
  const [holdingPeriod, setHoldingPeriod] = useState<HoldingPeriod>('swing');
  const [emotionState, setEmotionState] = useState<EmotionState>('neutral');
  const [riskReport, setRiskReport] = useState<TradingRiskAnalysis | null>(null);
  const [tradeDraft, setTradeDraft] = useState<TradeCandidateInput | null>(null);
  const [evaluation, setEvaluation] = useState<DisciplineEvaluation | null>(null);
  const [plan, setPlan] = useState<TradePlan | null>(null);
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [planSaving, setPlanSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextProfile, nextContext, nextPlans, nextTemplate] = await Promise.all([
        disciplineApi.getProfile(),
        disciplineApi.getContext(),
        disciplineApi.getPlans({ limit: 50 }),
        disciplineApi.getRiskTemplate(),
      ]);
      setProfile(nextProfile);
      setProfileDraft(nextProfile.pending?.settings || nextProfile.active.settings);
      setContext(nextContext);
      setPlans(nextPlans.items);
      setReportTemplate(nextTemplate);
      setTemplateDraft(nextTemplate);
    } catch (err) {
      setError(getParsedApiError(err).message || '交易风控加载失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    document.title = '交易风控 - peakzig';
    void load();
  }, [load]);

  useEffect(() => {
    const routeState = location.state as { tradeIntent?: unknown } | null;
    const incoming = resolveTradeDecisionIntent(routeState?.tradeIntent);
    if (!incoming) return;
    setStockCode(incoming.stockCode || '');
    setSector(incoming.sector || '');
    setHoldingPeriod((incoming.holdingPeriod as HoldingPeriod | undefined) || 'swing');
    setEmotionState(incoming.emotionState || 'neutral');
    setTradeDraft(incoming);
    setEvaluation(null);
    setRiskReport(null);
    setPlan(null);
    setTab('decision');
    setMessage('已载入智能问股标的，请生成交易纪律风险报告完成实时复核。');
  }, [location.state]);

  const rules = evaluation?.rules || profileChain(profile, context);
  const pendingText = profile?.pending
    ? `v${profile.pending.version} 将于 ${new Date(profile.pending.effectiveAt).toLocaleString('zh-CN')} 生效`
    : null;
  const profileSummary = useMemo(() => profile?.active.settings, [profile]);
  const activeSections = useMemo(
    () => (riskReport?.template.sections || reportTemplate?.sections || []).filter((section) => section.enabled),
    [riskReport, reportTemplate],
  );

  const updateProfileField = <K extends keyof DisciplineProfileSettings>(
    key: K,
    value: DisciplineProfileSettings[K],
  ) => setProfileDraft((current) => current ? { ...current, [key]: value } : current);

  const generateReport = async () => {
    if (!stockCode.trim()) {
      setError('请输入股票代码。');
      return;
    }
    setAnalyzing(true);
    setError(null);
    setMessage(null);
    setPlan(null);
    try {
      const result = await disciplineApi.analyzeRisk({
        stockCode: stockCode.trim(),
        sector: sector.trim() || null,
        holdingPeriod,
        emotionState,
      });
      setRiskReport(result);
      setTradeDraft(result.candidate);
      setEvaluation(result.discipline);
      setReportTemplate(result.template);
      setTemplateDraft(result.template);
    } catch (err) {
      setError(getParsedApiError(err).message || '交易纪律风险报告生成失败');
    } finally {
      setAnalyzing(false);
    }
  };

  const saveProfile = async () => {
    if (!profileDraft) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await disciplineApi.updateProfile(profileDraft);
      setProfile(updated);
      setProfileDraft(updated.pending?.settings || updated.active.settings);
      setContext(await disciplineApi.getContext());
      setMessage(updated.pending ? '规则已进入冷静期，结束后自动生效。' : '规则已生效。');
    } catch (err) {
      setError(getParsedApiError(err).message || '风控规则保存失败');
    } finally {
      setSaving(false);
    }
  };

  const updateTemplateSection = <K extends keyof TradingRiskReportSection>(
    index: number,
    key: K,
    value: TradingRiskReportSection[K],
  ) => setTemplateDraft((current) => current ? {
    ...current,
    sections: current.sections.map((section, sectionIndex) => (
      sectionIndex === index ? { ...section, [key]: value } : section
    )),
  } : current);

  const saveTemplate = async () => {
    if (!templateDraft) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await disciplineApi.updateRiskTemplate(templateDraft);
      setReportTemplate(updated);
      setTemplateDraft(updated);
      setMessage(`报告模板 v${updated.version} 已生效，下一次 Agent 分析将按新模板决策。`);
    } catch (err) {
      setError(getParsedApiError(err).message || '报告模板保存失败');
    } finally {
      setSaving(false);
    }
  };

  const refreshPlans = async () => {
    const result = await disciplineApi.getPlans({ limit: 50 });
    setPlans(result.items);
  };

  const createPlan = async () => {
    if (!tradeDraft) return;
    setPlanSaving(true);
    setError(null);
    try {
      const result = await disciplineApi.createPlan(tradeDraft);
      setPlan(result.plan);
      setEvaluation(result.evaluation);
      await refreshPlans();
      setMessage(result.plan.status === 'blocked' ? '阻断结果已留痕，不能进入执行确认。' : '交易计划已生成，等待最终确认。');
    } catch (err) {
      setError(getParsedApiError(err).message || '交易计划生成失败');
    } finally {
      setPlanSaving(false);
    }
  };

  const armPlan = async () => {
    if (!plan) return;
    setPlanSaving(true);
    setError(null);
    try {
      const updated = await disciplineApi.updatePlan(plan.id, { status: 'armed' });
      setPlan(updated);
      setContext(await disciplineApi.getContext());
      await refreshPlans();
      setMessage('交易计划已确认，规则、模板与输入来源已经固化。');
    } catch (err) {
      setError(getParsedApiError(err).message || '交易计划确认失败');
    } finally {
      setPlanSaving(false);
    }
  };

  const loadPlan = (selected: TradePlan) => {
    const input = planToInput(selected);
    setStockCode(input.stockCode);
    setSector(input.sector || '');
    setHoldingPeriod((input.holdingPeriod as HoldingPeriod | undefined) || 'swing');
    setEmotionState(input.emotionState || 'neutral');
    setTradeDraft(input);
    setEvaluation(null);
    setRiskReport(null);
    setPlan(selected);
    setTab('decision');
    setMessage('已载入历史交易计划，重新生成报告可获取最新行情、消息和评分。');
  };

  const renderReportSection = (section: TradingRiskReportSection) => {
    if (!riskReport) return null;
    const sectionScore = riskReport.scoring.sections.find((item) => item.key === section.key);
    const heading = (
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold text-secondary-text">{section.instruction}</p>
          <h2 className="mt-1 text-base font-semibold text-foreground">{section.title}</h2>
        </div>
        {sectionScore ? <Badge variant={sectionScore.score >= 75 ? 'success' : sectionScore.score >= 55 ? 'warning' : 'danger'}>{sectionScore.score.toFixed(1)} 分</Badge> : null}
      </div>
    );

    if (section.key === 'market_news') return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <p className="text-sm leading-7 text-secondary-text">{riskReport.marketNews.summary}</p>
        <div className="grid gap-5 lg:grid-cols-2">
          <ReportList title="有效催化" items={riskReport.marketNews.catalysts} empty="未发现明确催化" />
          <ReportList title="消息风险" items={riskReport.marketNews.risks} empty="未发现已确认的重大利空" danger />
        </div>
      </section>
    );
    if (section.key === 'technical') return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <p className="text-sm leading-7 text-secondary-text">{riskReport.technical.summary}</p>
        <div className="grid gap-4 lg:grid-cols-3">
          <TextBlock title="均线结构" value={riskReport.technical.maAnalysis} />
          <TextBlock title="量价结构" value={riskReport.technical.volumeAnalysis} />
          <TextBlock title="形态结构" value={riskReport.technical.patternAnalysis} />
        </div>
      </section>
    );
    if (section.key === 'entry_timing') return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
          <Metric label="品种" value={riskReport.instrumentType === 'etf' ? '场内 ETF' : 'A 股个股'} />
          <Metric label="当前价" value={displayNumber(riskReport.technical.currentPrice)} />
          <Metric label="入场区间" value={riskReport.tradePlan.entryLow && riskReport.tradePlan.entryHigh ? `${displayNumber(riskReport.tradePlan.entryLow)} - ${displayNumber(riskReport.tradePlan.entryHigh)}` : displayNumber(riskReport.tradePlan.entryPrice)} />
          <Metric label="入场信号" value={riskReport.technical.entrySignal.label} />
          <Metric label="交易时点" value={riskReport.technical.timing.label} />
          <Metric label="时点动作" value={riskReport.technical.timing.action} />
          <Metric label="持有周期" value={riskReport.tradePlan.holdingPeriod} />
        </div>
        <div className="border-l-2 border-warning/60 pl-3">
          <p className="text-sm leading-6 text-secondary-text">{riskReport.technical.timing.rationale}</p>
          <p className="mt-1 text-xs text-muted-text">下次检查：{riskReport.technical.timing.nextCheck}</p>
        </div>
        <ReportList title="信号依据" items={riskReport.technical.entrySignal.reasons} empty="暂无信号依据" />
      </section>
    );
    if (section.key === 'position_risk') return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Metric label="AI 建议仓位" value={`${displayNumber(riskReport.tradePlan.aiPositionPct)}%`} />
          <Metric label="纪律允许仓位" value={`${displayNumber(riskReport.tradePlan.finalPositionPct)}%`} />
          <Metric label="止损" value={displayNumber(riskReport.tradePlan.stopLoss)} />
          <Metric label="止盈" value={displayNumber(riskReport.tradePlan.takeProfit)} />
          <Metric label="盈亏比" value={riskReport.discipline.rewardRiskRatio == null ? '-' : `${displayNumber(riskReport.discipline.rewardRiskRatio)}:1`} />
        </div>
        <div className="grid gap-5 lg:grid-cols-2">
          <ReportList title="加仓条件" items={riskReport.tradePlan.addConditions} empty="不允许加仓" />
          <ReportList title="减仓 / 退出条件" items={riskReport.tradePlan.reduceConditions} empty="暂无退出条件" danger />
        </div>
      </section>
    );
    if (section.key === 'discipline') return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <ResponsibilityChain rules={riskReport.discipline.rules} />
      </section>
    );
    return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <div className="flex flex-wrap items-center gap-3">
          <Badge variant={riskReport.emotion.requiresCooldown ? 'warning' : 'success'}>{riskReport.emotion.label}</Badge>
          <p className="text-sm leading-7 text-secondary-text">{riskReport.emotion.impact}</p>
        </div>
      </section>
    );
  };

  return (
    <AppPage className="max-w-none space-y-5 px-3 pb-10 pt-3 lg:px-5">
      <header className="border-b border-border/70 pb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <span className="label-uppercase">AI RISK CONTROL</span>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold text-foreground">交易风控</h1>
              <Badge variant={context?.lock.locked ? 'danger' : 'success'}>
                {context?.lock.locked ? '执行锁定' : '风控可用'}
              </Badge>
              <Badge variant="info">规则 v{profile?.active.version ?? '-'}</Badge>
              <Badge variant="default">模板 v{reportTemplate?.version ?? '-'}</Badge>
            </div>
          </div>
          <Button variant="secondary" size="sm" isLoading={loading} onClick={() => void load()}>
            <RefreshCw className="h-4 w-4" />
            刷新状态
          </Button>
        </div>

        <div className="mt-4 grid max-w-3xl grid-cols-2 gap-1 rounded-lg bg-surface/55 p-1 sm:grid-cols-4" role="tablist" aria-label="交易风控页面视图">
          {([
            ['decision', '智能风控', ShieldCheck],
            ['template', '报告模板', FileCheck2],
            ['settings', '风控规则', SlidersHorizontal],
            ['plans', '交易计划', History],
          ] as const).map(([value, label, Icon]) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={tab === value}
              className={`flex h-9 min-w-0 items-center justify-center gap-2 rounded-md px-2 text-sm font-medium ${tab === value ? 'bg-card text-foreground shadow-sm' : 'text-secondary-text hover:text-foreground'}`}
              onClick={() => setTab(value)}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{label}</span>
            </button>
          ))}
        </div>
      </header>

      {error ? <InlineAlert variant="danger" title="操作失败" message={error} /> : null}
      {message ? <InlineAlert variant="success" message={message} /> : null}
      {pendingText ? <InlineAlert variant="warning" title="规则冷静期" message={pendingText} /> : null}

      {tab === 'decision' ? (
        <div className="space-y-6">
          <section className="space-y-4" aria-label="交易风控输入">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-xs font-semibold text-secondary-text">实时行情 · 技术指标 · 最新消息 · Agent 决策</p>
                <h2 className="mt-1 text-base font-semibold text-foreground">生成交易纪律风险报告</h2>
              </div>
              <Button variant="action-primary" isLoading={analyzing} onClick={() => void generateReport()}>
                <BrainCircuit className="h-4 w-4" />
                生成风险报告
              </Button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Input label="股票代码" placeholder="例如 600519 / 512480" value={stockCode} onChange={(event) => setStockCode(event.target.value.trim())} />
              <Input label="板块题材" placeholder="例如 半导体 / 通信" value={sector} onChange={(event) => setSector(event.target.value)} />
              <Select
                label="持有周期"
                value={holdingPeriod}
                onChange={(value) => setHoldingPeriod(value as HoldingPeriod)}
                options={[
                  { value: '3d', label: '3 个交易日' },
                  { value: '5d', label: '5 个交易日' },
                  { value: '10d', label: '10 个交易日' },
                  { value: 'swing', label: '波段' },
                ]}
              />
              <Select label="当前情绪状态" value={emotionState} onChange={(value) => setEmotionState(value as EmotionState)} options={EMOTION_OPTIONS} />
            </div>
          </section>

          {analyzing ? (
            <section className="flex min-h-48 items-center justify-center border-y border-border/70 py-8" aria-live="polite">
              <div className="text-center">
                <RefreshCw className="mx-auto h-6 w-6 animate-spin text-primary" />
                <p className="mt-3 text-sm font-semibold text-foreground">Agent 正在检索行情、技术指标和最新消息</p>
                <p className="mt-1 text-xs text-muted-text">完成后将按模板评分，并经过纪律规则二次裁决</p>
              </div>
            </section>
          ) : null}

          {riskReport && !analyzing ? (
            <article className="space-y-5" aria-label="交易纪律风险报告">
              <section className="border-y border-border/70 bg-surface/30 py-5">
                <div className="flex flex-wrap items-start justify-between gap-5">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant={RISK_VERDICT_META[riskReport.decision.verdict].badge} size="md">
                        {RISK_VERDICT_META[riskReport.decision.verdict].label}
                      </Badge>
                      <span className="text-xs text-muted-text">{riskReport.reportTitle} · 模板 v{riskReport.template.version}</span>
                    </div>
                    <h2 className="mt-3 text-lg font-semibold text-foreground">{riskReport.stockName} <span className="font-mono text-sm text-secondary-text">{riskReport.stockCode}</span></h2>
                    <p className="mt-2 max-w-4xl text-sm leading-7 text-secondary-text">{riskReport.decision.conclusion}</p>
                  </div>
                  <div className="flex h-24 w-24 shrink-0 flex-col items-center justify-center rounded-full border-4 border-primary/25 bg-card">
                    <strong className="text-2xl text-foreground">{riskReport.scoring.totalScore.toFixed(1)}</strong>
                    <span className="text-[11px] text-muted-text">综合评分</span>
                  </div>
                </div>
                <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
                  <Metric icon={Gauge} label="评分结论" value={riskReport.scoring.label} />
                  <Metric icon={Activity} label="模型动作" value={riskReport.decision.operationAdvice} />
                  <Metric icon={Target} label="入场信号" value={riskReport.technical.entrySignal.label} />
                  <Metric icon={ShieldCheck} label="纪律裁决" value={VERDICT_META[riskReport.discipline.verdict].label} />
                  <Metric icon={Newspaper} label="消息情绪" value={riskReport.marketNews.sentiment} />
                  <Metric icon={ShieldAlert} label="最终仓位" value={`${displayNumber(riskReport.tradePlan.finalPositionPct)}%`} />
                </div>
              </section>

              <section className="space-y-3" aria-label="报告评分明细">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-base font-semibold text-foreground">评分明细</h2>
                  <span className="text-xs text-muted-text">买入线 {riskReport.scoring.buyScoreThreshold} · 观察线 {riskReport.scoring.watchScoreThreshold}</span>
                </div>
                <div className="grid gap-x-6 gap-y-3 md:grid-cols-2 xl:grid-cols-3">
                  {riskReport.scoring.sections.map((item) => (
                    <div key={item.key}>
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-medium text-secondary-text">{item.title} · 权重 {item.weight}%</span>
                        <strong className="text-foreground">{item.score.toFixed(1)}</strong>
                      </div>
                      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted/50">
                        <div className={`h-full rounded-full ${item.score >= 75 ? 'bg-success' : item.score >= 55 ? 'bg-warning' : 'bg-danger'}`} style={{ width: `${item.score}%` }} />
                      </div>
                      <p className="mt-1 text-[11px] text-muted-text">{item.reason}</p>
                    </div>
                  ))}
                </div>
              </section>

              {activeSections.map(renderReportSection)}

              <section className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-5">
                <Button size="sm" isLoading={planSaving} onClick={() => void createPlan()}>
                  <FileCheck2 className="h-4 w-4" />
                  {riskReport.discipline.verdict === 'block' ? '记录阻断结果' : '生成交易计划'}
                </Button>
                {plan?.status === 'validated' ? (
                  <Button size="sm" variant="action-primary" isLoading={planSaving} onClick={() => void armPlan()}>
                    <CheckCircle2 className="h-4 w-4" />
                    确认交易计划
                  </Button>
                ) : null}
              </section>
            </article>
          ) : null}

          {!riskReport && !analyzing ? (
            <section className="space-y-4 border-t border-border/70 pt-5" aria-label="风控责任链预览">
              <div>
                <p className="text-xs font-semibold text-secondary-text">执行前置规则</p>
                <h2 className="mt-1 text-base font-semibold text-foreground">报告生成后仍需通过确定性纪律闸门</h2>
              </div>
              {loading ? <p className="text-sm text-secondary-text">正在读取风控规则...</p> : <ResponsibilityChain rules={rules} />}
            </section>
          ) : null}
        </div>
      ) : null}

      {tab === 'template' && templateDraft ? (
        <div className="space-y-6">
          <section className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
            <div>
              <p className="text-xs font-semibold text-secondary-text">当前模板 v{reportTemplate?.version ?? '-'}</p>
              <h2 className="mt-1 text-base font-semibold text-foreground">Agent 填充要求与评分权重</h2>
            </div>
            <Button size="sm" isLoading={saving} onClick={() => void saveTemplate()}>
              <Save className="h-4 w-4" />
              保存模板
            </Button>
          </section>
          <section className="grid gap-3 lg:grid-cols-3">
            <Input label="模板名称" value={templateDraft.name} onChange={(event) => setTemplateDraft({ ...templateDraft, name: event.target.value })} />
            <NumericField label="买入评分线" value={templateDraft.buyScoreThreshold} onChange={(value) => setTemplateDraft({ ...templateDraft, buyScoreThreshold: value ?? 75 })} max={100} />
            <NumericField label="观察评分线" value={templateDraft.watchScoreThreshold} onChange={(value) => setTemplateDraft({ ...templateDraft, watchScoreThreshold: value ?? 55 })} max={100} />
          </section>
          <label className="block text-sm font-medium text-foreground">
            总体决策要求
            <textarea
              className="input-surface input-focus-glow mt-2 min-h-28 w-full resize-y rounded-lg border bg-transparent px-4 py-3 text-sm leading-6 text-foreground focus:outline-none"
              value={templateDraft.decisionInstruction}
              onChange={(event) => setTemplateDraft({ ...templateDraft, decisionInstruction: event.target.value })}
            />
          </label>
          <section className="space-y-0 border-y border-border/70">
            {templateDraft.sections.map((section, index) => (
              <div key={section.key} className="grid gap-3 border-b border-border/60 py-4 last:border-b-0 lg:grid-cols-[180px_110px_minmax(0,1fr)]">
                <div className="space-y-3">
                  <Checkbox label={section.title} checked={section.enabled} onChange={(event) => updateTemplateSection(index, 'enabled', event.target.checked)} />
                  <NumericField label="评分权重 %" value={section.weight} onChange={(value) => updateTemplateSection(index, 'weight', value ?? 0)} max={100} />
                </div>
                <div className="hidden lg:block" />
                <label className="block text-sm font-medium text-foreground">
                  Agent 填充要求
                  <textarea
                    className="input-surface input-focus-glow mt-2 min-h-24 w-full resize-y rounded-lg border bg-transparent px-4 py-3 text-sm leading-6 text-foreground focus:outline-none disabled:opacity-50"
                    value={section.instruction}
                    disabled={!section.enabled}
                    onChange={(event) => updateTemplateSection(index, 'instruction', event.target.value)}
                  />
                </label>
              </div>
            ))}
          </section>
        </div>
      ) : null}

      {tab === 'settings' ? (
        <div className="space-y-6">
          <section className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
            <div>
              <p className="text-xs font-semibold text-secondary-text">当前版本</p>
              <p className="mt-1 text-sm font-semibold text-foreground">v{profile?.active.version ?? '-'} · {profileSummary?.enforcementMode === 'enforce' ? '强制模式' : '观察模式'}</p>
            </div>
            <Button size="sm" isLoading={saving} disabled={!profileDraft} onClick={() => void saveProfile()}>
              <Save className="h-4 w-4" />保存规则
            </Button>
          </section>
          {profileDraft ? (
            <>
              <section className="space-y-3">
                <h2 className="text-sm font-semibold text-foreground">资金与单笔风险</h2>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  <Input label="纪律名称" value={profileDraft.name} onChange={(event) => updateProfileField('name', event.target.value)} />
                  <Select label="执行模式" value={profileDraft.enforcementMode} onChange={(value) => updateProfileField('enforcementMode', value as 'observe' | 'enforce')} options={[{ value: 'enforce', label: '强制阻断' }, { value: 'observe', label: '仅记录预警' }]} />
                  <NumericField label="账户权益" value={profileDraft.accountEquity} onChange={(value) => updateProfileField('accountEquity', value)} step={1000} hint="用于计算 1R 和交易数量" />
                  <NumericField label="单笔风险 %" value={profileDraft.riskPerTradePct} onChange={(value) => updateProfileField('riskPerTradePct', value ?? 0.5)} max={100} />
                  <NumericField label="单票上限 %" value={profileDraft.maxSinglePositionPct} onChange={(value) => updateProfileField('maxSinglePositionPct', value ?? 10)} max={100} />
                  <NumericField label="最低盈亏比" value={profileDraft.minRewardRiskRatio} onChange={(value) => updateProfileField('minRewardRiskRatio', value ?? 2)} max={20} />
                </div>
              </section>
              <section className="space-y-3 border-t border-border/70 pt-5">
                <h2 className="text-sm font-semibold text-foreground">组合额度</h2>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  <NumericField label="同题材上限 %" value={profileDraft.maxSectorExposurePct} onChange={(value) => updateProfileField('maxSectorExposurePct', value ?? 20)} max={100} />
                  <NumericField label="总持仓上限 %" value={profileDraft.maxTotalExposurePct} onChange={(value) => updateProfileField('maxTotalExposurePct', value ?? 50)} max={100} />
                  <NumericField label="最大持仓数" value={profileDraft.maxOpenPositions} onChange={(value) => updateProfileField('maxOpenPositions', Math.round(value ?? 5))} step={1} max={100} />
                </div>
              </section>
              <section className="space-y-3 border-t border-border/70 pt-5">
                <h2 className="text-sm font-semibold text-foreground">执行熔断</h2>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  <NumericField label="每日新开仓数" value={profileDraft.maxDailyNewPositions} onChange={(value) => updateProfileField('maxDailyNewPositions', Math.round(value ?? 2))} step={1} max={100} />
                  <NumericField label="单日停止线 R" value={profileDraft.dailyLossLimitR} onChange={(value) => updateProfileField('dailyLossLimitR', value ?? 1.5)} />
                  <NumericField label="单周停止线 R" value={profileDraft.weeklyLossLimitR} onChange={(value) => updateProfileField('weeklyLossLimitR', value ?? 3)} />
                  <NumericField label="连续回撤锁定 R" value={profileDraft.drawdownLockR} onChange={(value) => updateProfileField('drawdownLockR', value ?? 6)} />
                  <NumericField label="规则冷静期 小时" value={profileDraft.configCooldownHours} onChange={(value) => updateProfileField('configCooldownHours', Math.round(value ?? 24))} step={1} max={168} />
                </div>
                <div className="grid gap-3 pt-2 sm:grid-cols-2">
                  <Checkbox label="允许亏损加仓" checked={profileDraft.allowAveragingDown} onChange={(event) => updateProfileField('allowAveragingDown', event.target.checked)} />
                  <Checkbox label="允许确认后放宽止损" checked={profileDraft.stopCanWiden} onChange={(event) => updateProfileField('stopCanWiden', event.target.checked)} />
                </div>
              </section>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === 'plans' ? (
        <section className="space-y-4" aria-label="交易计划记录">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
            <div><p className="text-xs font-semibold text-secondary-text">审计记录</p><h2 className="mt-1 text-base font-semibold text-foreground">交易计划</h2></div>
            <Button variant="secondary" size="sm" onClick={() => void refreshPlans()}><RefreshCw className="h-4 w-4" />刷新</Button>
          </div>
          <div className="overflow-x-auto rounded-lg border border-border/70">
            <table className="w-full min-w-[820px] border-collapse text-sm">
              <thead className="bg-surface/55 text-left text-xs text-secondary-text">
                <tr><th className="px-3 py-3 font-semibold">标的</th><th className="px-3 py-3 font-semibold">来源</th><th className="px-3 py-3 font-semibold">动作</th><th className="px-3 py-3 font-semibold">裁决</th><th className="px-3 py-3 font-semibold">状态</th><th className="px-3 py-3 font-semibold">允许仓位</th><th className="px-3 py-3 font-semibold">创建时间</th><th className="px-3 py-3 font-semibold" aria-label="操作" /></tr>
              </thead>
              <tbody>
                {plans.map((item) => (
                  <tr key={item.id} className="border-t border-border/60">
                    <td className="px-3 py-3"><p className="font-semibold text-foreground">{item.stockName || item.stockCode}</p><p className="font-mono text-xs text-muted-text">{item.stockCode}</p></td>
                    <td className="px-3 py-3 text-secondary-text">{item.sourceType === 'trading_agent' ? 'Trading Agent' : '手工'}</td>
                    <td className="px-3 py-3 text-secondary-text">{item.action}</td>
                    <td className="px-3 py-3"><Badge variant={VERDICT_META[item.verdict].badge}>{VERDICT_META[item.verdict].label}</Badge></td>
                    <td className="px-3 py-3 text-secondary-text">{STATUS_LABELS[item.status] || item.status}</td>
                    <td className="px-3 py-3 text-secondary-text">{displayNumber(item.allowedPositionPct)}%</td>
                    <td className="px-3 py-3 text-xs text-muted-text">{item.createdAt ? new Date(item.createdAt).toLocaleString('zh-CN') : '-'}</td>
                    <td className="px-3 py-3 text-right"><Button variant="ghost" size="sm" onClick={() => loadPlan(item)}>载入</Button></td>
                  </tr>
                ))}
                {!plans.length ? <tr><td colSpan={8} className="px-3 py-10 text-center text-sm text-muted-text">暂无交易计划</td></tr> : null}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </AppPage>
  );
};

const Metric: React.FC<{ label: string; value: string; icon?: React.ComponentType<{ className?: string }> }> = ({ label, value, icon: Icon }) => (
  <div className="min-w-0 border-l-2 border-border/80 pl-3">
    <div className="flex items-center gap-1.5 text-[11px] text-muted-text">{Icon ? <Icon className="h-3.5 w-3.5" /> : null}{label}</div>
    <p className="mt-1 break-words text-sm font-semibold text-foreground">{value}</p>
  </div>
);

const TextBlock: React.FC<{ title: string; value?: string | null }> = ({ title, value }) => (
  <div className="border-l-2 border-border/80 pl-3">
    <p className="text-xs font-semibold text-foreground">{title}</p>
    <p className="mt-2 text-sm leading-6 text-secondary-text">{value || '暂无有效数据'}</p>
  </div>
);

const ReportList: React.FC<{ title: string; items: string[]; empty: string; danger?: boolean }> = ({ title, items, empty, danger }) => (
  <div>
    <p className={`text-xs font-semibold ${danger ? 'text-danger' : 'text-foreground'}`}>{title}</p>
    {items.length ? <ul className="mt-2 space-y-2 text-sm leading-6 text-secondary-text">{items.map((item) => <li key={item} className="border-l-2 border-border/80 pl-3">{item}</li>)}</ul> : <p className="mt-2 text-sm text-muted-text">{empty}</p>}
  </div>
);

export default TradingDisciplinePage;
