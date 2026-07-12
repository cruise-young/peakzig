import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toPng } from 'html-to-image';
import {
  Activity,
  BrainCircuit,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Database,
  Download,
  ExternalLink,
  FileCheck2,
  Gauge,
  History,
  ImageDown,
  ListChecks,
  RefreshCw,
  Save,
  Send,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Square,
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
  type TradingRiskDecisionSources,
  type TradingRiskNotificationField,
  type TradingRiskRequestRecord,
  type TradingRiskResearchDimension,
  type TradingRiskReportSection,
  type TradingRiskReportTemplate,
} from '../api/discipline';
import { getParsedApiError } from '../api/error';
import { AppPage, Badge, Button, Checkbox, InlineAlert, Input, Select } from '../components/common';
import { ResponsibilityChain } from '../components/discipline/ResponsibilityChain';
import { resolveTradeDecisionIntent } from '../utils/tradeDecisionIntent';
import { buildRiskImageFilename } from '../utils/tradingRiskRecord';

type PageTab = 'decision' | 'requests' | 'template' | 'settings' | 'plans';
type HoldingPeriod = '3d' | '5d' | '10d' | 'swing';
type EmotionState = NonNullable<TradeCandidateInput['emotionState']>;
type ExecutionPlanDraft = {
  buyTime: string;
  buyLots: string;
  buyPrice: string;
  finalReason: string;
  takeProfit: string;
  stopLoss: string;
};
type ExecutionPlanFieldErrors = Partial<Record<keyof ExecutionPlanDraft, string>>;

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

const MARKET_REGIME_LABELS = { bull: '偏强 / 牛市', neutral: '震荡 / 中性', bear: '偏弱 / 熊市' } as const;
const RESEARCH_DIMENSION_ORDER = [
  'technical', 'fundamental', 'money_flow', 'sentiment', 'valuation',
  'moat', 'business_model', 'industry', 'supply_chain',
] as const;
const MANDATORY_RESEARCH_DIMENSIONS = new Set(RESEARCH_DIMENSION_ORDER.slice(0, 4));
const COLLAPSE_WITHOUT_EVIDENCE = new Set(['valuation', 'moat', 'business_model', 'industry', 'supply_chain']);
const REQUIRED_GAP_ANSWERS: Record<string, Record<string, string>> = {
  money_flow: {
    main_flow: '本次未获得可验证的主力、超大单及近5日净流入序列，资金方向无法确认，不能作为买入依据。',
    institutional_flow: '本次未获得北向、机构、ETF或融资资金的可比数据，暂不能确认机构资金共振。',
    turnover_structure: '本次未获得可用于近5日和近20日比较的完整成交额与换手序列，异常放量状态无法确认。',
    price_volume: '本次缺少完整量价对照数据，无法确认当前走势属于量价确认、背离还是衰竭。',
    flow_sustainability: '本次未获得连续资金流序列，无法判断资金变化是持续流入还是单日事件驱动。',
    holding_cost: '本次未获得筹码分布、成交密集区和获利盘数据，筹码成本结构无法确认。',
  },
  sentiment: {
    sector_heat: '本次未获得板块近5日相对强度、涨停扩散和上涨广度数据，板块热度无法确认。',
    market_sentiment: '本次未获得指数成交、涨跌家数和赚钱效应的完整数据，整体风险偏好无法确认。',
    catalysts: '本次检索未发现带日期和来源、且可验证的新增催化，当前按无明确催化处理。',
    priced_in: '本次缺少消息发布前后的价格与成交对照，无法判断利好是否兑现，按追高风险未排除处理。',
    market_divergence: '本次缺少价格、资金、消息与社区观点的完整交叉证据，无法确认多空分歧来源。',
    crowding: '本次缺少连涨、换手、板块拥挤度和社区热度的可比数据，无法排除交易拥挤与情绪退潮风险。',
  },
};
const RESEARCH_DIRECTION_META = {
  bullish: { label: '看多', badge: 'success' as const },
  bearish: { label: '看空', badge: 'danger' as const },
  neutral: { label: '中性', badge: 'default' as const },
  unknown: { label: '未知', badge: 'warning' as const },
};
const RISK_STATUS_LABELS = {
  confirmed: '已确认',
  high_probability: '高概率',
  unverified: '待验证',
} as const;

const STATUS_LABELS: Record<string, string> = {
  validated: '待确认', armed: '已确认', open: '执行中', reduced: '已减仓',
  closed: '已结束', cancelled: '已取消', expired: '已过期', blocked: '已阻断',
};

const REQUEST_STATUS_META: Record<string, { label: string; badge: 'default' | 'info' | 'success' | 'warning' | 'danger' }> = {
  pending: { label: '排队中', badge: 'default' },
  processing: { label: '分析中', badge: 'info' },
  cancel_requested: { label: '正在中断', badge: 'warning' },
  completed: { label: '已完成', badge: 'success' },
  executed: { label: '已执行', badge: 'info' },
  failed: { label: '失败', badge: 'danger' },
  cancelled: { label: '已中断', badge: 'default' },
  interrupted: { label: '服务中断', badge: 'warning' },
};

const REQUEST_PAGE_SIZE = 10;
const EMPTY_EXECUTION_PLAN: ExecutionPlanDraft = {
  buyTime: '',
  buyLots: '',
  buyPrice: '',
  finalReason: '',
  takeProfit: '',
  stopLoss: '',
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

const inputNumber = (value: number | null | undefined) =>
  value == null || !Number.isFinite(value) || value <= 0 ? '' : String(value);

const executionDraftFromReport = (report: TradingRiskAnalysis): ExecutionPlanDraft => ({
  ...EMPTY_EXECUTION_PLAN,
  buyPrice: inputNumber(report.technical.currentPrice || report.tradePlan.entryPrice),
  stopLoss: inputNumber(report.tradePlan.stopLoss),
  takeProfit: inputNumber(report.tradePlan.takeProfit),
});

const relativeChangeHint = (value: string, base: string | number | null | undefined, baseLabel: string) => {
  const parsedValue = numberValue(value);
  const parsedBase = typeof base === 'string' ? numberValue(base) : base;
  if (parsedValue == null || parsedBase == null || !Number.isFinite(parsedBase) || parsedBase <= 0) return undefined;
  const changePct = (parsedValue / parsedBase - 1) * 100;
  return `相对${baseLabel} ${changePct >= 0 ? '+' : ''}${changePct.toFixed(2)}%`;
};

const displayDuration = (milliseconds: number | null | undefined) => {
  if (milliseconds == null || !Number.isFinite(milliseconds)) return '-';
  const seconds = Math.max(0, milliseconds) / 1000;
  return seconds < 60 ? `${seconds.toFixed(1)} 秒` : `${Math.floor(seconds / 60)} 分 ${Math.round(seconds % 60)} 秒`;
};

const requestDurationMs = (request: TradingRiskRequestRecord) => {
  if (!request.startedAt) return null;
  const end = request.completedAt || request.updatedAt;
  const duration = new Date(end).getTime() - new Date(request.startedAt).getTime();
  return Number.isFinite(duration) && duration >= 0 ? duration : null;
};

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

const WeightField: React.FC<{
  label: string;
  value: number;
  onChange: (value: number) => void;
}> = ({ label, value, onChange }) => (
  <label className="block">
    <span className="sr-only">{label}</span>
    <input
      aria-label={label}
      className="input-surface input-focus-glow h-9 w-full rounded-md border bg-transparent px-2 text-right font-mono text-xs text-foreground focus:outline-none"
      type="number"
      min={0}
      max={100}
      step={0.1}
      value={value}
      onChange={(event) => onChange(numberValue(event.target.value) ?? 0)}
    />
  </label>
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
  const [riskRequests, setRiskRequests] = useState<TradingRiskRequestRecord[]>([]);
  const [requestPage, setRequestPage] = useState(1);
  const [requestPages, setRequestPages] = useState(0);
  const [requestTotal, setRequestTotal] = useState(0);
  const [requestsLoading, setRequestsLoading] = useState(false);
  const [activeRiskRequest, setActiveRiskRequest] = useState<TradingRiskRequestRecord | null>(null);
  const [selectedRiskRequest, setSelectedRiskRequest] = useState<TradingRiskRequestRecord | null>(null);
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
  const [reportAction, setReportAction] = useState<'markdown' | 'image' | 'feishu' | null>(null);
  const [executionDraft, setExecutionDraft] = useState<ExecutionPlanDraft>(EMPTY_EXECUTION_PLAN);
  const [executionFieldErrors, setExecutionFieldErrors] = useState<ExecutionPlanFieldErrors>({});
  const [executionError, setExecutionError] = useState<string | null>(null);
  const [executionMessage, setExecutionMessage] = useState<string | null>(null);
  const [focusReportActions, setFocusReportActions] = useState(false);
  const reportActionsRef = useRef<HTMLElement | null>(null);
  const reportRef = useRef<HTMLElement | null>(null);
  const executionSectionRef = useRef<HTMLElement | null>(null);

  const loadRiskRequests = useCallback(async (page: number, restoreInFlight = false) => {
    setRequestsLoading(true);
    try {
      const result = await disciplineApi.listRiskRequests(page, REQUEST_PAGE_SIZE);
      setRiskRequests(result.items);
      setRequestPage(result.page);
      setRequestPages(result.pages);
      setRequestTotal(result.total);
      const inFlight = restoreInFlight
        ? result.items.find((item) => ['pending', 'processing', 'cancel_requested'].includes(item.status))
        : undefined;
      if (inFlight) {
        setActiveRiskRequest((current) => current || inFlight);
        setSelectedRiskRequest((current) => current || inFlight);
        setAnalyzing(true);
      }
    } catch (err) {
      setError(getParsedApiError(err).message || '风控请求记录加载失败');
    } finally {
      setRequestsLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    void loadRiskRequests(1, true);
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
  }, [loadRiskRequests]);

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

  useEffect(() => {
    if (!focusReportActions || tab !== 'decision' || !riskReport || !reportActionsRef.current) return;
    reportActionsRef.current.focus({ preventScroll: true });
    reportActionsRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
    setFocusReportActions(false);
  }, [focusReportActions, riskReport, tab]);

  const rules = evaluation?.rules || profileChain(profile, context);
  const pendingText = profile?.pending
    ? `v${profile.pending.version} 将于 ${new Date(profile.pending.effectiveAt).toLocaleString('zh-CN')} 生效`
    : null;
  const profileSummary = useMemo(() => profile?.active.settings, [profile]);
  const activeSections = useMemo(
    () => (riskReport?.template.sections || reportTemplate?.sections || []).filter((section) => section.enabled),
    [riskReport, reportTemplate],
  );
  const orderedResearchDimensions = useMemo(() => {
    const dimensions = [...(riskReport?.researchFusion.dimensions || [])];
    return dimensions.sort((left, right) => (
      RESEARCH_DIMENSION_ORDER.indexOf(left.key) - RESEARCH_DIMENSION_ORDER.indexOf(right.key)
    ));
  }, [riskReport]);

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
    setRiskReport(null);
    setEvaluation(null);
    setExecutionDraft(EMPTY_EXECUTION_PLAN);
    setExecutionFieldErrors({});
    setExecutionError(null);
    setExecutionMessage(null);
    try {
      const request = await disciplineApi.submitRiskRequest({
        stockCode: stockCode.trim(),
        sector: sector.trim() || null,
        holdingPeriod,
        emotionState,
      });
      setActiveRiskRequest(request);
      setSelectedRiskRequest(request);
      setMessage(`风控请求 ${request.recordId} 已提交。`);
      void loadRiskRequests(1);
    } catch (err) {
      setError(getParsedApiError(err).message || '交易纪律风险报告生成失败');
      setAnalyzing(false);
    }
  };

  const hydrateRiskReport = useCallback((result: TradingRiskAnalysis) => {
    setRiskReport(result);
    setTradeDraft(result.candidate);
    setEvaluation(result.discipline);
    setReportTemplate(result.template);
    setTemplateDraft(result.template);
    setExecutionDraft(executionDraftFromReport(result));
    setExecutionFieldErrors({});
    setExecutionError(null);
    setExecutionMessage(null);
  }, []);

  const activeRequestId = activeRiskRequest?.id;
  const activeRequestStatus = activeRiskRequest?.status;

  useEffect(() => {
    if (!activeRequestId || !activeRequestStatus || ['completed', 'failed', 'cancelled', 'interrupted'].includes(activeRequestStatus)) {
      return undefined;
    }
    let disposed = false;
    const poll = async () => {
      try {
        const next = await disciplineApi.getRiskRequest(activeRequestId);
        if (disposed) return;
        setActiveRiskRequest(next);
        setSelectedRiskRequest(next);
        if (next.status === 'completed' && next.result) {
          hydrateRiskReport(next.result);
          setAnalyzing(false);
          setMessage(`风控请求 ${next.recordId} 已完成并留痕。`);
          void loadRiskRequests(requestPage);
        } else if (next.status === 'failed') {
          setAnalyzing(false);
          setError(next.errorMessage || '风控分析失败。');
          void loadRiskRequests(requestPage);
        } else if (next.status === 'cancelled' || next.status === 'interrupted') {
          setAnalyzing(false);
          setMessage(next.status === 'cancelled' ? '风控请求已中断并保留记录。' : '服务中断，风控请求记录已保留。');
          void loadRiskRequests(requestPage);
        }
      } catch (err) {
        if (!disposed) {
          setAnalyzing(false);
          setError(getParsedApiError(err).message || '风控任务状态读取失败');
        }
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 1500);
    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, [activeRequestId, activeRequestStatus, hydrateRiskReport, loadRiskRequests, requestPage]);

  const cancelRiskRequest = async () => {
    if (!activeRiskRequest) return;
    try {
      const next = await disciplineApi.cancelRiskRequest(activeRiskRequest.id);
      setActiveRiskRequest(next);
      setSelectedRiskRequest(next);
      if (next.status === 'cancelled') setAnalyzing(false);
      void loadRiskRequests(requestPage);
    } catch (err) {
      setError(getParsedApiError(err).message || '中断风控请求失败');
    }
  };

  const showRiskRequestDetail = async (requestId: number) => {
    try {
      const detail = await disciplineApi.getRiskRequest(requestId);
      setSelectedRiskRequest(detail);
    } catch (err) {
      setError(getParsedApiError(err).message || '风控请求详情加载失败');
    }
  };

  const loadRiskRequestReport = () => {
    if (!selectedRiskRequest?.result) return;
    hydrateRiskReport(selectedRiskRequest.result);
    setStockCode(selectedRiskRequest.stockCode);
    setSector(selectedRiskRequest.sector || '');
    setHoldingPeriod(selectedRiskRequest.holdingPeriod as HoldingPeriod);
    setEmotionState(selectedRiskRequest.emotionState as EmotionState);
    setFocusReportActions(true);
    setTab('decision');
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

  const updateResearchDimension = <K extends keyof TradingRiskResearchDimension>(
    index: number,
    key: K,
    value: TradingRiskResearchDimension[K],
  ) => setTemplateDraft((current) => current ? {
    ...current,
    researchDimensions: current.researchDimensions.map((dimension, dimensionIndex) => (
      dimensionIndex === index ? { ...dimension, [key]: value } : dimension
    )),
  } : current);

  const updateNotificationField = <K extends keyof TradingRiskNotificationField>(
    index: number,
    key: K,
    value: TradingRiskNotificationField[K],
  ) => setTemplateDraft((current) => current ? {
    ...current,
    notificationFields: (current.notificationFields || []).map((field, fieldIndex) => (
      fieldIndex === index ? { ...field, [key]: value } : field
    )),
  } : current);

  const reportRequestId = selectedRiskRequest?.result ? selectedRiskRequest.id : null;
  const reportRecordId = selectedRiskRequest?.result ? selectedRiskRequest.recordId : null;

  const downloadRiskMarkdown = async () => {
    if (!reportRequestId || !riskReport) return;
    setReportAction('markdown');
    setError(null);
    try {
      const blob = await disciplineApi.downloadRiskMarkdown(reportRequestId);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `交易风控-${riskReport.stockCode}-${reportRequestId}.md`;
      anchor.click();
      URL.revokeObjectURL(url);
      setMessage('Markdown 风控报告已导出。');
    } catch (err) {
      setError(getParsedApiError(err).message || 'Markdown 报告导出失败');
    } finally {
      setReportAction(null);
    }
  };

  const downloadRiskImage = async () => {
    if (!reportRef.current || !riskReport) return;
    setReportAction('image');
    setError(null);
    try {
      const backgroundChannels = getComputedStyle(document.documentElement).getPropertyValue('--background').trim();
      const backgroundColor = backgroundChannels ? `hsl(${backgroundChannels})` : '#0f1115';
      const dataUrl = await toPng(reportRef.current, {
        backgroundColor,
        cacheBust: true,
        pixelRatio: 2,
        filter: (node) => !(node instanceof HTMLElement && node.dataset.exportIgnore === 'true'),
      });
      const anchor = document.createElement('a');
      anchor.href = dataUrl;
      anchor.download = buildRiskImageFilename(reportRecordId, riskReport.stockCode);
      anchor.click();
      setMessage('风控报告图片已导出。');
    } catch (err) {
      setError(getParsedApiError(err).message || '报告图片导出失败');
    } finally {
      setReportAction(null);
    }
  };

  const sendRiskToFeishu = async () => {
    if (!reportRequestId) return;
    setReportAction('feishu');
    setError(null);
    try {
      const result = await disciplineApi.notifyRiskToFeishu(reportRequestId);
      if (!result.success) {
        setError(result.message);
        return;
      }
      setMessage(`${result.message}，使用通知模板 v${result.templateVersion}。`);
    } catch (err) {
      setError(getParsedApiError(err).message || '飞书发送失败');
    } finally {
      setReportAction(null);
    }
  };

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

  const updateExecutionField = (key: keyof ExecutionPlanDraft, value: string) => {
    setExecutionDraft((current) => ({ ...current, [key]: value }));
    setExecutionFieldErrors((current) => {
      if (!current[key]) return current;
      const next = { ...current };
      delete next[key];
      return next;
    });
    setExecutionError(null);
    setExecutionMessage(null);
  };

  const createPlan = async () => {
    if (!tradeDraft || !riskReport) return;
    const buyLots = numberValue(executionDraft.buyLots);
    const buyPrice = numberValue(executionDraft.buyPrice);
    const stopLoss = numberValue(executionDraft.stopLoss);
    const takeProfit = numberValue(executionDraft.takeProfit);
    const fieldErrors: ExecutionPlanFieldErrors = {};
    if (!executionDraft.buyTime) fieldErrors.buyTime = '请选择买入时间';
    if (buyLots == null) fieldErrors.buyLots = '请输入买入数量';
    else if (buyLots <= 0 || !Number.isInteger(buyLots)) fieldErrors.buyLots = '买入数量必须是大于 0 的整数手';
    if (buyPrice == null) fieldErrors.buyPrice = '请输入并确认买入价格';
    else if (buyPrice <= 0) fieldErrors.buyPrice = '买入价格必须大于 0';
    if (stopLoss == null) fieldErrors.stopLoss = '请输入自定止损线';
    else if (stopLoss <= 0) fieldErrors.stopLoss = '止损线必须大于 0';
    if (takeProfit == null) fieldErrors.takeProfit = '请输入自定止盈线';
    else if (takeProfit <= 0) fieldErrors.takeProfit = '止盈线必须大于 0';
    if (!executionDraft.finalReason.trim()) fieldErrors.finalReason = '请填写最终买入原因';
    if (Object.keys(fieldErrors).length) {
      setExecutionFieldErrors(fieldErrors);
      setExecutionError(`还有 ${Object.keys(fieldErrors).length} 项需要填写或确认。`);
      setExecutionMessage(null);
      setError(null);
      window.requestAnimationFrame(() => {
        executionSectionRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
      });
      return;
    }
    const confirmedBuyLots = buyLots as number;
    const confirmedBuyQuantity = confirmedBuyLots * 100;
    const confirmedBuyPrice = buyPrice as number;
    const confirmedStopLoss = stopLoss as number;
    const confirmedTakeProfit = takeProfit as number;
    setPlanSaving(true);
    setError(null);
    setExecutionError(null);
    setExecutionMessage(null);
    try {
      const userExecution = {
        buyTime: executionDraft.buyTime,
        buyLots: confirmedBuyLots,
        buyQuantity: confirmedBuyQuantity,
        buyPrice: confirmedBuyPrice,
        finalReason: executionDraft.finalReason.trim(),
        takeProfit: confirmedTakeProfit,
        stopLoss: confirmedStopLoss,
      };
      const result = await disciplineApi.createPlan({
        ...tradeDraft,
        action: 'buy',
        entryPrice: confirmedBuyPrice,
        requestedPositionPct: null,
        requestedQuantity: confirmedBuyQuantity,
        lotSize: 100,
        stopLoss: confirmedStopLoss,
        targetPrice: confirmedTakeProfit,
        dataQualityLevel: riskReport.researchFusion.gatePassed ? tradeDraft.dataQualityLevel : 'poor',
        invalidation: `用户止损线 ${confirmedStopLoss.toFixed(2)}；${tradeDraft.invalidation || '九维交易逻辑失效'}`,
        sourcePayload: {
          ...(tradeDraft.sourcePayload || {}),
          risk_request_id: reportRequestId,
          decision_matrix_snapshot: riskReport.researchFusion,
          decision_snapshot: riskReport.decision,
          user_execution: userExecution,
        },
      });
      setPlan(result.plan);
      setEvaluation(result.evaluation);
      await refreshPlans();
      if (result.plan.status !== 'blocked' && reportRequestId != null) {
        const markExecuted = (item: TradingRiskRequestRecord | null) => item?.id === reportRequestId
          ? { ...item, status: 'executed' as const, progress: 100, progressMessage: `交易计划 #${result.plan.id} 已执行` }
          : item;
        const executedRecord = markExecuted(selectedRiskRequest) || markExecuted(activeRiskRequest);
        setRiskRequests((current) => current.some((item) => item.id === reportRequestId)
          ? current.map((item) => markExecuted(item) || item)
          : executedRecord ? [executedRecord, ...current] : current);
        setSelectedRiskRequest(markExecuted);
        setActiveRiskRequest(markExecuted);
      }
      const resultMessage = result.plan.status === 'blocked' ? '九维决策表和用户执行输入已留痕，当前计划被纪律阻断。' : '九维决策表和用户执行输入已保存，等待最终确认。';
      setExecutionMessage(resultMessage);
      setMessage(resultMessage);
    } catch (err) {
      const errorMessage = getParsedApiError(err).message || '交易计划生成失败';
      setExecutionError(errorMessage);
      setError(errorMessage);
    } finally {
      setPlanSaving(false);
    }
  };

  const armPlan = async () => {
    if (!plan) return;
    setPlanSaving(true);
    setError(null);
    setExecutionError(null);
    setExecutionMessage(null);
    try {
      const updated = await disciplineApi.updatePlan(plan.id, { status: 'armed' });
      setPlan(updated);
      setContext(await disciplineApi.getContext());
      await refreshPlans();
      setExecutionMessage('交易计划已确认，规则、模板与输入来源已经固化。');
      setMessage('交易计划已确认，规则、模板与输入来源已经固化。');
    } catch (err) {
      const errorMessage = getParsedApiError(err).message || '交易计划确认失败';
      setExecutionError(errorMessage);
      setError(errorMessage);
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
    if (!riskReport || section.key !== 'discipline') return null;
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

    return (
      <section key={section.key} className="space-y-4 border-t border-border/70 pt-5">
        {heading}
        <ResponsibilityChain rules={riskReport.discipline.rules} />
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

        <div className="mt-4 grid max-w-4xl grid-cols-2 gap-1 rounded-lg bg-surface/55 p-1 sm:grid-cols-5" role="tablist" aria-label="交易风控页面视图">
          {([
            ['decision', '智能风控', ShieldCheck],
            ['requests', '请求记录', ListChecks],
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
            <section className="space-y-4 border-y border-border/70 py-5" aria-live="polite" aria-label="风控分析进度">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="flex items-start gap-3">
                  <RefreshCw className="mt-0.5 h-5 w-5 animate-spin text-primary" />
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold text-foreground">{activeRiskRequest?.progressMessage || 'Agent 正在准备风控分析'}</p>
                      <Badge variant={REQUEST_STATUS_META[activeRiskRequest?.status || 'pending']?.badge || 'default'}>
                        {REQUEST_STATUS_META[activeRiskRequest?.status || 'pending']?.label || '处理中'}
                      </Badge>
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted-text">请求 {activeRiskRequest?.recordId || '-'} · 完成、失败或中断都会保留记录</p>
                  </div>
                </div>
                <Button
                  variant="danger-subtle"
                  size="sm"
                  disabled={!activeRiskRequest || activeRiskRequest.status === 'cancel_requested'}
                  onClick={() => void cancelRiskRequest()}
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                  {activeRiskRequest?.status === 'cancel_requested' ? '正在中断' : '中断分析'}
                </Button>
              </div>
              <div>
                <div className="flex items-center justify-between text-xs text-muted-text">
                  <span>执行进度</span>
                  <strong className="font-mono text-foreground">{activeRiskRequest?.progress ?? 0}%</strong>
                </div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-muted/50">
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-300"
                    style={{ width: `${Math.max(0, Math.min(100, activeRiskRequest?.progress ?? 0))}%` }}
                  />
                </div>
              </div>
            </section>
          ) : null}

          {riskReport && !analyzing ? (
            <>
              <section
                ref={reportActionsRef}
                tabIndex={-1}
                className="scroll-mt-4 flex flex-wrap items-center justify-between gap-3 border-y border-border/70 py-3 outline-none"
                aria-label="报告导出与通知"
              >
                <p className="text-xs text-muted-text">请求 {reportRecordId || '-'} · 文档保留完整审计信息，飞书使用精简通知模板</p>
                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="secondary" size="sm" isLoading={reportAction === 'markdown'} disabled={!reportRequestId || reportAction !== null} onClick={() => void downloadRiskMarkdown()}>
                    <Download className="h-4 w-4" />导出文档
                  </Button>
                  <Button variant="secondary" size="sm" isLoading={reportAction === 'image'} disabled={reportAction !== null} onClick={() => void downloadRiskImage()}>
                    <ImageDown className="h-4 w-4" />导出图片
                  </Button>
                  <Button size="sm" isLoading={reportAction === 'feishu'} disabled={!reportRequestId || reportAction !== null} onClick={() => void sendRiskToFeishu()}>
                    <Send className="h-4 w-4" />发送飞书
                  </Button>
                </div>
              </section>
              <article ref={reportRef} className="space-y-5 bg-background px-1 py-2" aria-label="交易纪律风险报告">
              <section className="border-y border-border/70 bg-surface/30 py-5">
                <div className="flex flex-wrap items-start justify-between gap-5">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant={RISK_VERDICT_META[riskReport.decision.verdict].badge} size="md">
                        {RISK_VERDICT_META[riskReport.decision.verdict].label}
                      </Badge>
                      <Badge variant="default">{riskReport.instrumentType === 'etf' ? '场内 ETF' : 'A 股个股'}</Badge>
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
                <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
                  <Metric icon={Activity} label="模型动作" value={riskReport.decision.operationAdvice} />
                  <Metric icon={BrainCircuit} label="研究融合" value={`${displayNumber(riskReport.researchFusion.score, 1)} 分`} />
                  <Metric icon={Gauge} label="证据覆盖" value={`${displayNumber(riskReport.researchFusion.coverage, 1)}%`} />
                  <Metric icon={Target} label="当前价格" value={displayNumber(riskReport.technical.currentPrice)} />
                  <Metric icon={Activity} label="交易时点" value={riskReport.technical.timing.label} />
                  <Metric icon={ShieldCheck} label="纪律裁决" value={VERDICT_META[riskReport.discipline.verdict].label} />
                  <Metric icon={ShieldAlert} label="最终仓位" value={`${displayNumber(riskReport.tradePlan.finalPositionPct)}%`} />
                </div>
              </section>

              <DecisionSourcePanel sources={riskReport.decisionSources} />

              <section className="space-y-4" aria-label="多维决策矩阵">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-xs font-semibold text-secondary-text">研究判断层 · 纪律闸门之前</p>
                    <h2 className="mt-1 text-base font-semibold text-foreground">多维决策矩阵</h2>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={riskReport.researchFusion.gatePassed ? 'success' : 'danger'}>{riskReport.researchFusion.gatePassed ? '研究闸门通过' : '研究闸门未通过'}</Badge>
                    <Badge variant="info">{MARKET_REGIME_LABELS[riskReport.researchFusion.marketRegime]}</Badge>
                    <Badge variant={riskReport.researchFusion.gatePassed ? 'success' : 'warning'}>{riskReport.researchFusion.consistency}</Badge>
                    <Badge variant={riskReport.researchFusion.coverage >= riskReport.researchFusion.minimumCoverage ? 'success' : 'danger'}>
                      覆盖 {riskReport.researchFusion.coverage.toFixed(1)}%
                    </Badge>
                    <Badge variant={(riskReport.researchFusion.questionCoverage ?? 0) === 100 ? 'success' : 'danger'}>
                      问题证据 {riskReport.researchFusion.questionCoverage == null ? '-' : `${riskReport.researchFusion.questionCoverage.toFixed(1)}%`}
                    </Badge>
                    <Badge variant={(riskReport.researchFusion.unknownQuestionCount ?? 0) === 0 ? 'success' : 'warning'}>
                      未核验 {riskReport.researchFusion.unknownQuestionCount ?? '-'}
                    </Badge>
                  </div>
                </div>
                <p className="text-xs text-muted-text">
                  Agent 结构化维度 {riskReport.researchFusion.modelDimensionCount}/{riskReport.researchFusion.enabledDimensionCount} · 融合置信度 {riskReport.researchFusion.confidence.toFixed(1)}% · 来源 {riskReport.researchFusion.sourceStatus === 'model' ? '完整模型矩阵' : riskReport.researchFusion.sourceStatus === 'mixed' ? '模型与兼容数据混合' : '兼容报告回退'}
                </p>
                {riskReport.researchFusion.mandatoryEnrichment?.attempted ? (
                  <p className="border-l-2 border-primary/60 pl-3 text-xs leading-5 text-secondary-text">
                    AI 联网补充已触发：补回 {riskReport.researchFusion.mandatoryEnrichment.resolvedCount ?? 0} 项，仍有 {riskReport.researchFusion.mandatoryEnrichment.remainingCount ?? 0} 项未核验
                    {riskReport.researchFusion.mandatoryEnrichment.error ? ` · ${riskReport.researchFusion.mandatoryEnrichment.error}` : ''}
                  </p>
                ) : null}
                {!riskReport.researchFusion.gatePassed && riskReport.researchFusion.gateReasons.length ? (
                  <ReportList title="研究闸门未通过原因" items={riskReport.researchFusion.gateReasons} empty="" danger />
                ) : null}

                <div className="overflow-x-auto border-y border-border/70">
                  <table className="w-full min-w-[980px] border-collapse text-left text-xs">
                    <thead className="bg-surface/45 text-muted-text">
                      <tr>
                        <th className="w-48 px-3 py-3 font-semibold">九维决策</th>
                        <th className="w-72 px-3 py-3 font-semibold">关键问题</th>
                        <th className="px-3 py-3 font-semibold">结论与依据</th>
                        <th className="w-24 px-3 py-3 font-semibold">状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60">
                      {orderedResearchDimensions.flatMap((dimension) => {
                        const suppliedChecks = dimension.checks || [];
                        const hasEvidence = dimension.dataStatus !== 'missing';
                        if (COLLAPSE_WITHOUT_EVIDENCE.has(dimension.key) && !hasEvidence) {
                          return [(
                            <tr key={`${dimension.key}-collapsed`} className="align-top">
                              <td className="border-r border-border/60 px-3 py-3">
                                <p className="font-semibold text-foreground">{dimension.title}</p>
                                <div className="mt-2 flex flex-wrap items-center gap-2">
                                  <Badge variant={RESEARCH_DIRECTION_META[dimension.direction].badge}>{RESEARCH_DIRECTION_META[dimension.direction].label}</Badge>
                                  <span className="font-mono text-foreground">{dimension.effectiveScore.toFixed(1)} 分</span>
                                </div>
                              </td>
                              <td colSpan={3} className="px-3 py-4 text-secondary-text">
                                暂无可验证数据，本次不展开子问题。该维度按中性处理，不参与买入依据。
                              </td>
                            </tr>
                          )];
                        }
                        const checks = suppliedChecks.length ? suppliedChecks : [{
                          key: 'legacy-report',
                          question: '历史报告未包含九维必答问题合同',
                          critical: true,
                          status: 'unknown' as const,
                          answer: dimension.summary,
                          value: '',
                          benchmark: '重新发起风控请求后生成完整问题表',
                          logic: '历史结果只保留维度摘要，不能作为完整执行证据。',
                          evidence: dimension.evidence,
                          sources: dimension.sources,
                          unavailableReason: '历史请求生成于问题合同启用之前。',
                        }];
                        return checks.map((check, index) => {
                          const requiredGap = check.status === 'unknown' && REQUIRED_GAP_ANSWERS[dimension.key];
                          const displayedAnswer = requiredGap
                            ? REQUIRED_GAP_ANSWERS[dimension.key][check.key] || `本次未获得足以核验“${check.question}”的可验证数据，当前无法确认，按风险未排除处理。`
                            : check.answer;
                          return (
                            <tr key={`${dimension.key}-${check.key}`} className="align-top">
                            {index === 0 ? (
                              <td rowSpan={checks.length} className="border-r border-border/60 px-3 py-3">
                                <p className="font-semibold text-foreground">{dimension.title}</p>
                                {MANDATORY_RESEARCH_DIMENSIONS.has(dimension.key) ? <p className="mt-1 text-[11px] font-semibold text-danger">强制必填</p> : null}
                                <div className="mt-2 flex flex-wrap items-center gap-2">
                                  <Badge variant={RESEARCH_DIRECTION_META[dimension.direction].badge}>{RESEARCH_DIRECTION_META[dimension.direction].label}</Badge>
                                  <span className="font-mono text-foreground">{dimension.effectiveScore.toFixed(1)} 分</span>
                                </div>
                                <p className="mt-2 leading-5 text-muted-text">权重 {dimension.weight.toFixed(1)}% · 置信度 {dimension.confidence.toFixed(0)}%</p>
                                <p className="mt-1 leading-5 text-muted-text">问题证据 {dimension.questionCoverage == null ? '-' : `${dimension.questionCoverage.toFixed(1)}%`}</p>
                                <p className="mt-2 leading-5 text-secondary-text">{dimension.summary}</p>
                              </td>
                            ) : null}
                            <td className="px-3 py-3 font-medium leading-5 text-foreground">
                              {check.question}
                              {check.critical ? <span className="ml-1 text-danger">*</span> : null}
                            </td>
                            <td className="px-3 py-3 leading-5 text-secondary-text">
                              <p className="font-medium text-foreground">{displayedAnswer}</p>
                              {check.value ? <p className="mt-1 font-mono text-foreground">数值：{check.value}</p> : null}
                              {check.logic && check.logic !== displayedAnswer ? <p className="mt-1">逻辑：{check.logic}</p> : null}
                              {check.evidence.some((item) => item !== displayedAnswer) ? <p className="mt-1">证据：{check.evidence.filter((item) => item !== displayedAnswer).slice(0, 3).join('；')}</p> : null}
                              {check.sources.length ? <p className="mt-1 text-muted-text">来源：{check.sources.slice(0, 3).join('；')}</p> : null}
                              {check.benchmark ? <p className="mt-1 text-muted-text">标准：{check.benchmark}</p> : null}
                              {check.unavailableReason && !requiredGap ? <p className="mt-1 text-danger">{check.unavailableReason}</p> : null}
                            </td>
                            <td className="px-3 py-3">
                              <Badge variant={check.status === 'supported' ? 'success' : check.status === 'risk' ? 'danger' : check.status === 'partial' ? 'warning' : 'default'}>
                                {check.status === 'supported' ? '已核验' : check.status === 'risk' ? '风险' : check.status === 'partial' ? '部分' : requiredGap ? '证据不足' : '未核验'}
                              </Badge>
                            </td>
                          </tr>
                          );
                        });
                      })}
                    </tbody>
                  </table>
                </div>

                {riskReport.researchFusion.conflicts.length || riskReport.researchFusion.conflictResolution ? (
                  <div className="space-y-2 border-l-2 border-warning/60 pl-3">
                    <p className="text-xs font-semibold text-foreground">冲突仲裁</p>
                    {riskReport.researchFusion.conflicts.map((item) => <p key={item.summary} className="text-sm leading-6 text-secondary-text">{item.summary}</p>)}
                    {riskReport.researchFusion.conflictResolution ? <p className="text-sm leading-6 text-muted-text">{riskReport.researchFusion.conflictResolution}</p> : null}
                  </div>
                ) : null}

                {riskReport.researchFusion.riskCrossValidation.length ? (
                  <div className="overflow-x-auto border-y border-border/70">
                    <table className="w-full min-w-[760px] border-collapse text-left text-xs">
                      <thead className="bg-surface/45 text-muted-text">
                        <tr>
                          <th className="px-3 py-3 font-semibold">交叉风险</th>
                          <th className="px-3 py-3 font-semibold">识别维度</th>
                          <th className="px-3 py-3 font-semibold">确认状态</th>
                          <th className="px-3 py-3 font-semibold">影响</th>
                          <th className="px-3 py-3 font-semibold">缓解 / 退出</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {riskReport.researchFusion.riskCrossValidation.map((item) => (
                          <tr key={item.risk} className="align-top">
                            <td className="px-3 py-3 font-medium text-foreground">{item.risk}</td>
                            <td className="px-3 py-3 text-secondary-text">{item.identifiedBy.map((key) => orderedResearchDimensions.find((dimension) => dimension.key === key)?.title || key).join('、') || '-'}</td>
                            <td className="px-3 py-3"><Badge variant={item.status === 'confirmed' ? 'danger' : item.status === 'high_probability' ? 'warning' : 'default'}>{RISK_STATUS_LABELS[item.status]}</Badge></td>
                            <td className="px-3 py-3 text-secondary-text">{item.impact || '-'}</td>
                            <td className="px-3 py-3 text-secondary-text">{item.mitigation || '-'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}

                {riskReport.researchFusion.scenarios.length ? (
                  <div className="overflow-x-auto border-y border-border/70">
                    <table className="w-full min-w-[760px] border-collapse text-left text-xs">
                      <thead className="bg-surface/45 text-muted-text">
                        <tr>
                          <th className="px-3 py-3 font-semibold">情景</th>
                          <th className="px-3 py-3 text-right font-semibold">概率</th>
                          <th className="px-3 py-3 font-semibold">核心假设</th>
                          <th className="px-3 py-3 font-semibold">验证条件</th>
                          <th className="px-3 py-3 text-right font-semibold">目标价 / 空间</th>
                          <th className="px-3 py-3 font-semibold">失效条件</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {riskReport.researchFusion.scenarios.map((scenario) => (
                          <tr key={scenario.key} className="align-top">
                            <td className="whitespace-nowrap px-3 py-3 font-semibold text-foreground">{scenario.label}</td>
                            <td className="whitespace-nowrap px-3 py-3 text-right text-secondary-text">{scenario.probability == null ? '-' : `${scenario.probability.toFixed(0)}%`}</td>
                            <td className="px-3 py-3 text-secondary-text">{scenario.thesis || '-'}</td>
                            <td className="px-3 py-3 text-secondary-text">{scenario.trigger || '-'}</td>
                            <td className="whitespace-nowrap px-3 py-3 text-right text-secondary-text">
                              {displayNumber(scenario.targetPrice)}{scenario.upsidePct == null ? '' : ` / ${scenario.upsidePct.toFixed(1)}%`}
                            </td>
                            <td className="px-3 py-3 text-secondary-text">{scenario.invalidation || '-'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}

              </section>

              <section ref={executionSectionRef} className="space-y-4 border-y border-border/70 py-5" aria-label="用户执行计划">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-xs font-semibold text-secondary-text">USER EXECUTION</p>
                    <h2 className="mt-1 text-base font-semibold text-foreground">用户最终执行确认</h2>
                  </div>
                  <Badge variant={riskReport.researchFusion.gatePassed ? 'success' : 'danger'}>
                    {riskReport.researchFusion.gatePassed ? '九维证据完整' : '九维证据未完成'}
                  </Badge>
                </div>
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
                  <Input
                    label="买入时间"
                    type="datetime-local"
                    required
                    error={executionFieldErrors.buyTime}
                    value={executionDraft.buyTime}
                    onChange={(event) => updateExecutionField('buyTime', event.target.value)}
                  />
                  <Input
                    label="买入数量（手）"
                    type="number"
                    min="1"
                    step="1"
                    required
                    error={executionFieldErrors.buyLots}
                    hint={numberValue(executionDraft.buyLots) ? `1 手 = 100 股；共 ${(numberValue(executionDraft.buyLots) || 0) * 100} 股` : '1 手 = 100 股'}
                    value={executionDraft.buyLots}
                    onChange={(event) => updateExecutionField('buyLots', event.target.value)}
                  />
                  <Input
                    label="买入价格"
                    type="number"
                    min="0.01"
                    step="0.01"
                    required
                    error={executionFieldErrors.buyPrice}
                    hint={relativeChangeHint(executionDraft.buyPrice, riskReport.technical.currentPrice, '当前价')}
                    value={executionDraft.buyPrice}
                    onChange={(event) => updateExecutionField('buyPrice', event.target.value)}
                  />
                  <Input
                    label="用户止损线"
                    type="number"
                    min="0.01"
                    step="0.01"
                    required
                    error={executionFieldErrors.stopLoss}
                    hint={relativeChangeHint(executionDraft.stopLoss, executionDraft.buyPrice, '买入价')}
                    value={executionDraft.stopLoss}
                    onChange={(event) => updateExecutionField('stopLoss', event.target.value)}
                  />
                  <Input
                    label="用户止盈线"
                    type="number"
                    min="0.01"
                    step="0.01"
                    required
                    error={executionFieldErrors.takeProfit}
                    hint={relativeChangeHint(executionDraft.takeProfit, executionDraft.buyPrice, '买入价')}
                    value={executionDraft.takeProfit}
                    onChange={(event) => updateExecutionField('takeProfit', event.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor="execution-final-reason" className="block text-sm font-medium text-foreground">最终买入原因</label>
                  <textarea
                    id="execution-final-reason"
                    required
                    aria-invalid={Boolean(executionFieldErrors.finalReason) || undefined}
                    aria-describedby={executionFieldErrors.finalReason ? 'execution-final-reason-error' : undefined}
                    className={`input-surface input-focus-glow mt-2 min-h-28 w-full resize-y rounded-lg border bg-transparent px-4 py-3 text-sm leading-6 text-foreground focus:outline-none ${executionFieldErrors.finalReason ? 'border-danger/40' : ''}`}
                    value={executionDraft.finalReason}
                    onChange={(event) => updateExecutionField('finalReason', event.target.value)}
                  />
                  {executionFieldErrors.finalReason ? <p id="execution-final-reason-error" role="alert" className="mt-2 text-xs text-danger">{executionFieldErrors.finalReason}</p> : null}
                </div>
                {executionError ? <InlineAlert variant="danger" title="执行计划尚未提交" message={executionError} /> : null}
                {executionMessage ? <InlineAlert variant="success" message={executionMessage} /> : null}
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" isLoading={planSaving} onClick={() => void createPlan()}>
                    <FileCheck2 className="h-4 w-4" />
                    执行计划
                  </Button>
                  {plan?.status === 'validated' ? (
                    <Button size="sm" variant="action-primary" isLoading={planSaving} onClick={() => void armPlan()}>
                      <CheckCircle2 className="h-4 w-4" />
                      确认交易计划
                    </Button>
                  ) : null}
                </div>
              </section>

              {activeSections.map(renderReportSection)}

              </article>
            </>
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

      {tab === 'requests' ? (
        <section className="space-y-5" aria-label="风控决策请求记录">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
            <div>
              <p className="text-xs font-semibold text-secondary-text">REQUEST AUDIT</p>
              <h2 className="mt-1 text-base font-semibold text-foreground">风控决策请求</h2>
              <p className="mt-1 text-xs text-muted-text">共 {requestTotal} 条，每页 {REQUEST_PAGE_SIZE} 条</p>
            </div>
            <Button variant="secondary" size="sm" isLoading={requestsLoading} onClick={() => void loadRiskRequests(requestPage)}>
              <RefreshCw className="h-4 w-4" />刷新
            </Button>
          </div>

          <div className="overflow-x-auto rounded-lg border border-border/70">
            <table className="w-full min-w-[1080px] border-collapse text-sm">
              <thead className="bg-surface/55 text-left text-xs text-secondary-text">
                <tr>
                  <th className="px-3 py-3 font-semibold">请求 / 标的</th>
                  <th className="px-3 py-3 font-semibold">状态</th>
                  <th className="px-3 py-3 font-semibold">进度</th>
                  <th className="px-3 py-3 font-semibold">决策</th>
                  <th className="px-3 py-3 font-semibold">评分 / 覆盖</th>
                  <th className="px-3 py-3 font-semibold">信息来源</th>
                  <th className="px-3 py-3 font-semibold">耗时</th>
                  <th className="px-3 py-3 font-semibold">创建时间</th>
                  <th className="px-3 py-3 font-semibold" aria-label="操作" />
                </tr>
              </thead>
              <tbody>
                {riskRequests.map((item) => {
                  const statusMeta = REQUEST_STATUS_META[item.status] || { label: item.status, badge: 'default' as const };
                  return (
                    <tr key={item.id} className="border-t border-border/60 align-top">
                      <td className="px-3 py-3">
                        <p className="font-mono text-xs font-semibold text-foreground">{item.recordId}</p>
                        <p className="mt-1 text-xs text-muted-text">{item.stockName || item.stockCode} · {item.stockCode}</p>
                      </td>
                      <td className="px-3 py-3"><Badge variant={statusMeta.badge}>{statusMeta.label}</Badge></td>
                      <td className="px-3 py-3">
                        <p className="font-mono text-xs text-foreground">{item.progress}%</p>
                        <p className="mt-1 max-w-52 text-xs leading-5 text-muted-text">{item.progressMessage || '-'}</p>
                      </td>
                      <td className="px-3 py-3 text-secondary-text">{item.decisionVerdict ? RISK_VERDICT_META[item.decisionVerdict]?.label || item.decisionVerdict : '-'}</td>
                      <td className="px-3 py-3 text-xs text-secondary-text">
                        <p>{item.decisionScore == null ? '-' : `${item.decisionScore.toFixed(1)} 分`}</p>
                        <p className="mt-1">覆盖 {item.researchCoverage == null ? '-' : `${item.researchCoverage.toFixed(1)}%`}</p>
                      </td>
                      <td className="px-3 py-3 text-xs text-secondary-text">
                        <p>{formatSourceStatus(item.sourceStatus)}</p>
                        <p className="mt-1">{item.modelUsed || '-'}</p>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-secondary-text">{displayDuration(requestDurationMs(item))}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-xs text-muted-text">{new Date(item.createdAt).toLocaleString('zh-CN')}</td>
                      <td className="px-3 py-3 text-right"><Button variant="ghost" size="sm" onClick={() => void showRiskRequestDetail(item.id)}>查看</Button></td>
                    </tr>
                  );
                })}
                {!riskRequests.length ? <tr><td colSpan={9} className="px-3 py-10 text-center text-sm text-muted-text">暂无风控请求记录</td></tr> : null}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between gap-3">
            <Button variant="secondary" size="sm" disabled={requestPage <= 1 || requestsLoading} onClick={() => void loadRiskRequests(requestPage - 1)}>
              <ChevronLeft className="h-4 w-4" />上一页
            </Button>
            <span className="text-xs text-muted-text">第 {requestPage} / {Math.max(1, requestPages)} 页</span>
            <Button variant="secondary" size="sm" disabled={requestPage >= requestPages || requestsLoading} onClick={() => void loadRiskRequests(requestPage + 1)}>
              下一页<ChevronRight className="h-4 w-4" />
            </Button>
          </div>

          {selectedRiskRequest ? (
            <section className="space-y-4 border-t border-border/70 pt-5" aria-label="风控请求详情">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-mono text-xs font-semibold text-secondary-text">请求 {selectedRiskRequest.recordId}</p>
                  <h2 className="mt-1 text-base font-semibold text-foreground">{selectedRiskRequest.stockName || selectedRiskRequest.stockCode} · 决策来源详情</h2>
                </div>
                {selectedRiskRequest.result ? <Button size="sm" onClick={loadRiskRequestReport}>打开完整报告与导出</Button> : null}
              </div>
              {selectedRiskRequest.errorMessage ? <InlineAlert variant="danger" title="请求失败" message={selectedRiskRequest.errorMessage} /> : null}
              <DecisionSourcePanel sources={selectedRiskRequest.decisionSources || undefined} compact />
            </section>
          ) : null}
        </section>
      ) : null}

      {tab === 'template' && templateDraft ? (
        <div className="space-y-6">
          <section className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
            <div>
              <p className="text-xs font-semibold text-secondary-text">当前模板 v{reportTemplate?.version ?? '-'}</p>
              <h2 className="mt-1 text-base font-semibold text-foreground">Agent 填充要求、融合权重与评分闸门</h2>
            </div>
            <Button size="sm" isLoading={saving} onClick={() => void saveTemplate()}>
              <Save className="h-4 w-4" />
              保存模板
            </Button>
          </section>
          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Input label="模板名称" value={templateDraft.name} onChange={(event) => setTemplateDraft({ ...templateDraft, name: event.target.value })} />
            <NumericField label="买入评分线" value={templateDraft.buyScoreThreshold} onChange={(value) => setTemplateDraft({ ...templateDraft, buyScoreThreshold: value ?? 75 })} max={100} />
            <NumericField label="观察评分线" value={templateDraft.watchScoreThreshold} onChange={(value) => setTemplateDraft({ ...templateDraft, watchScoreThreshold: value ?? 55 })} max={100} />
            <NumericField label="最低证据覆盖率 %" value={templateDraft.minimumResearchCoverage} onChange={(value) => setTemplateDraft({ ...templateDraft, minimumResearchCoverage: value ?? 60 })} max={100} />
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
          <section className="space-y-4 border-t border-border/70 pt-5">
            <div>
              <p className="text-xs font-semibold text-secondary-text">飞书 Markdown</p>
              <h2 className="mt-1 text-sm font-semibold text-foreground">通知字段</h2>
              <p className="mt-1 text-xs leading-5 text-muted-text">只发送启用字段；完整报告仍保留在 Markdown 文档和图片中。</p>
            </div>
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
              {(templateDraft.notificationFields || []).map((field, index) => (
                <div key={field.key} className="grid grid-cols-[auto_minmax(0,1fr)] items-end gap-3 border-b border-border/60 pb-3">
                  <Checkbox
                    label={field.title}
                    checked={field.enabled}
                    onChange={(event) => updateNotificationField(index, 'enabled', event.target.checked)}
                  />
                  <Input
                    label="显示名称"
                    value={field.title}
                    onChange={(event) => updateNotificationField(index, 'title', event.target.value)}
                  />
                </div>
              ))}
            </div>
          </section>
          <section className="space-y-3 border-t border-border/70 pt-5">
            <div>
              <p className="text-xs font-semibold text-secondary-text">市场环境自适应</p>
              <h2 className="mt-1 text-sm font-semibold text-foreground">九维研究矩阵权重</h2>
              <p className="mt-1 text-xs leading-5 text-muted-text">Agent 只填事实、方向与置信度，系统按牛市、震荡或熊市权重重新计算；缺失维度按中性且零置信处理。</p>
            </div>
            <div className="overflow-x-auto border-y border-border/70">
              <table className="w-full min-w-[920px] border-collapse text-left text-xs">
                <thead className="bg-surface/45 text-muted-text">
                  <tr>
                    <th className="px-3 py-3 font-semibold">启用 / 维度</th>
                    <th className="px-3 py-3 text-right font-semibold">牛市权重</th>
                    <th className="px-3 py-3 text-right font-semibold">震荡权重</th>
                    <th className="px-3 py-3 text-right font-semibold">熊市权重</th>
                    <th className="px-3 py-3 font-semibold">Agent 分析要求</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {templateDraft.researchDimensions.map((dimension, index) => (
                    <tr key={dimension.key} className="align-top">
                      <td className="w-44 px-3 py-3">
                        <Checkbox label={dimension.title} checked={dimension.enabled} onChange={(event) => updateResearchDimension(index, 'enabled', event.target.checked)} />
                      </td>
                      <td className="w-32 px-3 py-3"><WeightField label={`${dimension.title}牛市权重`} value={dimension.bullWeight} onChange={(value) => updateResearchDimension(index, 'bullWeight', value)} /></td>
                      <td className="w-32 px-3 py-3"><WeightField label={`${dimension.title}震荡权重`} value={dimension.neutralWeight} onChange={(value) => updateResearchDimension(index, 'neutralWeight', value)} /></td>
                      <td className="w-32 px-3 py-3"><WeightField label={`${dimension.title}熊市权重`} value={dimension.bearWeight} onChange={(value) => updateResearchDimension(index, 'bearWeight', value)} /></td>
                      <td className="min-w-80 px-3 py-3">
                        <label className="block font-medium text-foreground">
                          <span className="sr-only">{dimension.title}分析要求</span>
                          <textarea
                            aria-label={`${dimension.title}分析要求`}
                            className="input-surface input-focus-glow min-h-20 w-full resize-y rounded-lg border bg-transparent px-3 py-2 text-xs leading-5 text-foreground focus:outline-none disabled:opacity-50"
                            value={dimension.instruction}
                            disabled={!dimension.enabled}
                            onChange={(event) => updateResearchDimension(index, 'instruction', event.target.value)}
                          />
                        </label>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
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
                <tr><th className="px-3 py-3 font-semibold">标的</th><th className="px-3 py-3 font-semibold">来源</th><th className="px-3 py-3 font-semibold">动作</th><th className="px-3 py-3 font-semibold">裁决</th><th className="px-3 py-3 font-semibold">状态</th><th className="px-3 py-3 font-semibold">允许数量 / 仓位</th><th className="px-3 py-3 font-semibold">创建时间</th><th className="px-3 py-3 font-semibold" aria-label="操作" /></tr>
              </thead>
              <tbody>
                {plans.map((item) => (
                  <tr key={item.id} className="border-t border-border/60">
                    <td className="px-3 py-3"><p className="font-semibold text-foreground">{item.stockName || item.stockCode}</p><p className="font-mono text-xs text-muted-text">{item.stockCode}</p></td>
                    <td className="px-3 py-3 text-secondary-text">{item.sourceType === 'trading_agent' ? 'Trading Agent' : '手工'}</td>
                    <td className="px-3 py-3 text-secondary-text">{item.action}</td>
                    <td className="px-3 py-3"><Badge variant={VERDICT_META[item.verdict].badge}>{VERDICT_META[item.verdict].label}</Badge></td>
                    <td className="px-3 py-3 text-secondary-text">{STATUS_LABELS[item.status] || item.status}</td>
                    <td className="px-3 py-3 text-secondary-text">
                      <p>{item.plannedQuantity == null ? '-' : `${item.plannedQuantity / 100} 手 · ${item.plannedQuantity} 股`}</p>
                      <p className="mt-1 text-xs text-muted-text">{displayNumber(item.allowedPositionPct)}%</p>
                    </td>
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

const formatSourceStatus = (status?: string | null) => {
  if (status === 'model') return '完整模型矩阵';
  if (status === 'mixed') return '模型与兼容数据';
  if (status === 'legacy_fallback') return '兼容报告回退';
  return status || '-';
};

const DecisionSourcePanel: React.FC<{
  sources?: TradingRiskDecisionSources | null;
  compact?: boolean;
}> = ({ sources, compact = false }) => {
  if (!sources) {
    return (
      <section className="border-y border-border/70 py-4" aria-label="决策信息来源">
        <p className="text-sm text-muted-text">当前请求尚未生成决策来源信息。</p>
      </section>
    );
  }
  const diagnostics = Object.entries(sources.diagnosticComponents || {});
  const dimensions = (sources.dimensions || []).filter((item) => item.sources.length || item.evidence.length);
  const visibleDimensions = compact ? dimensions.slice(0, 4) : dimensions;
  const visibleDataSources = compact ? (sources.dataSources || []).slice(0, 5) : (sources.dataSources || []);
  return (
    <section className="space-y-4 border-y border-border/70 py-5" aria-label="决策信息来源">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold text-secondary-text"><Database className="h-4 w-4" />DECISION PROVENANCE</div>
          <h2 className="mt-1 text-base font-semibold text-foreground">决策信息来源</h2>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge variant={sources.sourceStatus === 'model' ? 'success' : sources.sourceStatus === 'mixed' ? 'warning' : 'danger'}>{formatSourceStatus(sources.sourceStatus)}</Badge>
          <Badge variant={sources.diagnosticStatus === 'normal' ? 'success' : sources.diagnosticStatus === 'failed' ? 'danger' : 'warning'}>{sources.diagnosticStatus || '诊断未知'}</Badge>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8">
        <Metric label="模型 / 后端" value={sources.modelUsed || '-'} />
        <Metric label="数据质量" value={sources.dataQuality || '-'} />
        <Metric label="证据覆盖率" value={sources.researchCoverage == null ? '-' : `${sources.researchCoverage.toFixed(1)}%`} />
        <Metric label="模型维度" value={`${sources.modelDimensionCount ?? 0}/${sources.enabledDimensionCount ?? 0}`} />
        <Metric label="问题证据" value={sources.questionCoverage == null ? '-' : `${sources.questionCoverage.toFixed(1)}%`} />
        <Metric label="未核验问题" value={sources.unknownQuestionCount == null ? '-' : String(sources.unknownQuestionCount)} />
        <Metric label="Query ID" value={sources.queryId || '-'} />
        <Metric label="Trace ID" value={sources.traceId || '-'} />
      </div>

      {sources.diagnosticReason ? <p className="border-l-2 border-warning/60 pl-3 text-sm leading-6 text-secondary-text">{sources.diagnosticReason}</p> : null}

      {sources.performance?.stages?.length ? (
        <section className="space-y-3 border-t border-border/60 pt-3" aria-label="风控执行耗时">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-semibold text-foreground">执行耗时</p>
            <p className="text-xs text-muted-text">
              总计 {displayDuration(sources.performance.totalMs)}
              {sources.performance.primaryLlmMs == null ? '' : ` · 首轮 LLM ${displayDuration(sources.performance.primaryLlmMs)}`}
            </p>
          </div>
          <div className="space-y-2">
            {sources.performance.stages.map((stage) => {
              const width = sources.performance?.totalMs
                ? Math.max(2, Math.min(100, stage.durationMs / sources.performance.totalMs * 100))
                : 0;
              return (
                <div key={stage.key} className="grid grid-cols-[minmax(120px,180px)_minmax(120px,1fr)_70px] items-center gap-3 text-xs">
                  <span className="truncate text-secondary-text" title={stage.label}>{stage.label}</span>
                  <div className="h-1.5 overflow-hidden rounded-full bg-muted/50">
                    <div className={`h-full rounded-full ${stage.status === 'degraded' ? 'bg-warning' : stage.status === 'skipped' ? 'bg-muted-text' : 'bg-primary'}`} style={{ width: `${width}%` }} />
                  </div>
                  <span className="text-right font-mono text-foreground">{displayDuration(stage.durationMs)}</span>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      {diagnostics.length ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {diagnostics.map(([key, item]) => (
            <div key={key} className="border-l-2 border-border/80 pl-3">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-xs font-semibold text-foreground">{item.label || key}</p>
                <Badge variant={item.status === 'normal' || item.status === 'success' ? 'success' : item.status === 'failed' ? 'danger' : 'warning'}>{item.status || 'unknown'}</Badge>
              </div>
              <p className="mt-1 text-xs leading-5 text-muted-text">{item.message || item.provider || '-'}</p>
            </div>
          ))}
        </div>
      ) : null}

      {visibleDataSources.length ? (
        <div className="overflow-x-auto border-t border-border/60 pt-3">
          <table className="w-full min-w-[680px] border-collapse text-left text-xs">
            <thead className="text-muted-text"><tr><th className="px-2 py-2 font-semibold">数据点</th><th className="px-2 py-2 font-semibold">值</th><th className="px-2 py-2 font-semibold">来源</th><th className="px-2 py-2 font-semibold">日期</th></tr></thead>
            <tbody className="divide-y divide-border/50">
              {visibleDataSources.map((item, index) => (
                <tr key={`${item.dataPoint}-${item.source}-${index}`}><td className="px-2 py-2 text-foreground">{item.dataPoint || '-'}</td><td className="px-2 py-2 text-secondary-text">{item.value || '-'}</td><td className="px-2 py-2 text-secondary-text">{item.url ? <a className="inline-flex items-center gap-1 text-primary hover:underline" href={item.url} target="_blank" rel="noreferrer">{item.source || '查看来源'}<ExternalLink className="h-3.5 w-3.5" /></a> : item.source || '-'}</td><td className="px-2 py-2 text-secondary-text">{item.date || '-'}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {visibleDimensions.length ? (
        <div className="space-y-2 border-t border-border/60 pt-3">
          {visibleDimensions.map((item) => (
            <div key={item.key} className="grid gap-1 py-1 sm:grid-cols-[140px_minmax(0,1fr)]">
              <p className="text-xs font-semibold text-foreground">{item.title}</p>
              <p className="text-xs leading-5 text-secondary-text">
                来源：{item.sources.join('、') || item.source || '-'}{item.evidence.length ? ` · 证据：${item.evidence.slice(0, 2).join('；')}` : ''}
              </p>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
};

const Metric: React.FC<{ label: string; value: string; icon?: React.ComponentType<{ className?: string }> }> = ({ label, value, icon: Icon }) => (
  <div className="min-w-0 border-l-2 border-border/80 pl-3">
    <div className="flex items-center gap-1.5 text-[11px] text-muted-text">{Icon ? <Icon className="h-3.5 w-3.5" /> : null}{label}</div>
    <p className="mt-1 break-words text-sm font-semibold text-foreground">{value}</p>
  </div>
);

const ReportList: React.FC<{ title: string; items: string[]; empty: string; danger?: boolean }> = ({ title, items, empty, danger }) => (
  <div>
    <p className={`text-xs font-semibold ${danger ? 'text-danger' : 'text-foreground'}`}>{title}</p>
    {items.length ? <ul className="mt-2 space-y-2 text-sm leading-6 text-secondary-text">{items.map((item) => <li key={item} className="border-l-2 border-border/80 pl-3">{item}</li>)}</ul> : <p className="mt-2 text-sm text-muted-text">{empty}</p>}
  </div>
);

export default TradingDisciplinePage;
