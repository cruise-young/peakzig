import type React from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  Building2,
  ChevronDown,
  Droplet,
  Factory,
  Gem,
  Landmark,
  Pickaxe,
  Plane,
  RefreshCw,
  Search,
  Shield,
  Stethoscope,
  Trees,
  Utensils,
  Wrench,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import {
  alphasiftApi,
  type AlphaSiftHotspot,
  type AlphaSiftHotspotDetail,
  type AlphaSiftHotspotsResponse,
} from '../../api/alphasift';
import { toApiErrorMessage } from '../../api/error';
import { Button } from '../common';

const ALPHASIFT_HOTSPOT_NO_CACHE_HINT = 'No cached AlphaSift hotspot snapshot. Click refresh to fetch live hotspots.';
const ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE = 'eastmoney_hotspot_unavailable';

type HotspotThemesPanelProps = {
  className?: string;
  autoLoad?: boolean;
  initialExpanded?: boolean;
};

const truncateMessageDetail = (value: string, maxLength = 96) => {
  const text = value.trim();
  if (text.length <= maxLength) {
    return text;
  }
  return `${text.slice(0, maxLength)}...`;
};

const summarizeAlphaSiftDiagnostic = (value: string) => {
  const text = String(value || '').trim();
  if (!text) {
    return '未知原因';
  }
  if (/timeout|timed out|超时/i.test(text)) {
    return '上游数据源超时';
  }
  if (/remote end closed|connection reset|断开|中断/i.test(text)) {
    return '热点源连接中断';
  }
  if (/unavailable|不可用/i.test(text)) {
    return '热点源暂不可用';
  }
  return truncateMessageDetail(text);
};

const formatHotspotEmptyMessage = (result: AlphaSiftHotspotsResponse) => {
  const message = String(result.message || '').trim();
  const sourceErrors = result.sourceErrors || [];
  if (message && sourceErrors.includes(ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE)) {
    return message;
  }
  if (message === ALPHASIFT_HOTSPOT_NO_CACHE_HINT) {
    return '暂无缓存热点题材，展开后可点击刷新拉取实时数据。';
  }
  const sourceError = sourceErrors[0];
  if (sourceError) {
    return `热点题材暂未返回数据：${summarizeAlphaSiftDiagnostic(sourceError)}`;
  }
  return '热点题材暂未返回数据';
};

const formatNumber = (value: unknown, digits = 2) => {
  if (value === null || value === undefined || value === '') {
    return '-';
  }
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return '-';
  }
  return numeric.toLocaleString('zh-CN', {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  });
};

const formatPercent = (value: unknown) => {
  if (value === null || value === undefined || value === '') {
    return '-';
  }
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) {
    return '-';
  }
  const pct = Math.abs(numeric) <= 1 ? numeric * 100 : numeric;
  return `${formatNumber(pct, 0)}%`;
};

const getRouteTimeLabel = (item: AlphaSiftHotspotDetail['route'][number]) => {
  const rawTime = item.publishedAt || item.date || item.time || '';
  if (!rawTime) {
    return item.source || '待确认';
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(rawTime)) {
    return rawTime;
  }
  const parsed = new Date(rawTime);
  if (!Number.isNaN(parsed.getTime())) {
    return parsed.toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  }
  return rawTime;
};

const getHotspotRouteItems = (detail: AlphaSiftHotspotDetail) => {
  const route = detail.route || [];
  if (route.length > 0) {
    return route;
  }
  return detail.timeline || [];
};

const formatHotspotMetric = (value: unknown, digits = 1) => {
  const formatted = formatNumber(value, digits);
  return formatted === '-' ? '观察中' : formatted;
};

const getHotspotLeadersText = (item: AlphaSiftHotspot) => {
  const leaders = (item.leaders || []).map((value) => String(value).trim()).filter(Boolean);
  if (leaders.length > 0) {
    return leaders.slice(0, 2).join('、');
  }
  return '观察中';
};

const getHotspotSampleText = (item: AlphaSiftHotspot) => {
  if (item.sampleStockCount == null || Number.isNaN(Number(item.sampleStockCount))) {
    return '活跃股观察中';
  }
  return `覆盖 ${item.sampleStockCount} 股`;
};

const formatHotspotUpdatedAt = (value: string | null) => {
  if (!value) {
    return '待刷新';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  });
};

const getHotspotStrength = (item: AlphaSiftHotspot, index: number) => {
  const heat = Number(item.heatScore ?? 0);
  const changePct = Number(item.changePct ?? 0);
  if (index === 0 || heat >= 90 || changePct >= 8) {
    return { label: '强势领先', className: 'bg-red-500/10 text-red-500' };
  }
  if (heat >= 80 || changePct >= 5) {
    return { label: '强势', className: 'bg-blue-500/10 text-blue-500' };
  }
  return { label: '较强', className: 'bg-cyan/10 text-cyan' };
};

const HOTSPOT_ICON_RULES: Array<{
  pattern: RegExp;
  icon: React.ComponentType<{ className?: string }>;
  className: string;
}> = [
  { pattern: /金|银|铜|铝|铅|锌|钼|钴|镍|贵金属|矿|有色/, icon: Pickaxe, className: 'bg-orange-500/10 text-orange-500' },
  { pattern: /黄金|珠宝/, icon: Gem, className: 'bg-amber-500/10 text-amber-500' },
  { pattern: /油|气|能源|煤/, icon: Droplet, className: 'bg-yellow-700/10 text-yellow-700' },
  { pattern: /金融|券商|银行|保险|资本/, icon: Landmark, className: 'bg-orange-500/10 text-orange-500' },
  { pattern: /航空|机场|航天|运输/, icon: Plane, className: 'bg-blue-500/10 text-blue-500' },
  { pattern: /林业|农业|种植/, icon: Trees, className: 'bg-emerald-500/10 text-emerald-500' },
  { pattern: /医疗|诊断|卫生|医药/, icon: Stethoscope, className: 'bg-teal-500/10 text-teal-500' },
  { pattern: /食品|餐饮|酒/, icon: Utensils, className: 'bg-violet-500/10 text-violet-500' },
  { pattern: /工业|制造|修理|机械|设备/, icon: Wrench, className: 'bg-blue-500/10 text-blue-500' },
  { pattern: /租赁|地产|建筑/, icon: Building2, className: 'bg-emerald-500/10 text-emerald-500' },
  { pattern: /电|芯片|算力|AI|机器人/, icon: Factory, className: 'bg-indigo-500/10 text-indigo-500' },
  { pattern: /保险|安全/, icon: Shield, className: 'bg-blue-500/10 text-blue-500' },
];

const getHotspotIcon = (topic: string) => {
  const match = HOTSPOT_ICON_RULES.find((rule) => rule.pattern.test(topic));
  return match || { icon: Activity, className: 'bg-cyan/10 text-cyan' };
};

const MiniSparkline: React.FC<{ score?: number | null; selected?: boolean }> = ({ score, selected }) => {
  const normalizedScore = Number.isFinite(Number(score)) ? Math.max(0, Math.min(100, Number(score))) : 65;
  const lift = Math.max(0, Math.min(16, normalizedScore / 7));
  const path = `M2 35 C12 ${32 - lift / 4}, 16 ${34 - lift / 2}, 24 ${28 - lift / 3} S38 ${29 - lift}, 46 ${23 - lift / 2} S62 ${24 - lift}, 72 ${16 - lift / 3} S86 ${15 - lift}, 94 ${7}`;
  return (
    <svg className="h-8 w-20" viewBox="0 0 96 40" aria-hidden="true">
      <path d={`${path} L94 40 L2 40 Z`} fill={selected ? 'rgba(249,115,22,0.14)' : 'rgba(59,130,246,0.12)'} />
      <path d={path} fill="none" stroke={selected ? '#f97316' : '#3b82f6'} strokeLinecap="round" strokeWidth="2" />
    </svg>
  );
};

export const HotspotThemesPanel: React.FC<HotspotThemesPanelProps> = ({
  className = '',
  autoLoad = true,
  initialExpanded = false,
}) => {
  const navigate = useNavigate();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [hotspots, setHotspots] = useState<AlphaSiftHotspot[]>([]);
  const [hotspotsUpdatedAt, setHotspotsUpdatedAt] = useState<string | null>(null);
  const [hotspotsExpanded, setHotspotsExpanded] = useState(initialExpanded);
  const [selectedHotspotTopic, setSelectedHotspotTopic] = useState<string | null>(null);
  const selectedHotspotTopicRef = useRef<string | null>(null);
  const hotspotDetailRequestIdRef = useRef(0);
  const hotspotDetailsByTopicRef = useRef<Record<string, AlphaSiftHotspotDetail>>({});
  const [hotspotDetail, setHotspotDetail] = useState<AlphaSiftHotspotDetail | null>(null);
  const [loadingHotspotDetail, setLoadingHotspotDetail] = useState(false);
  const [hotspotDetailError, setHotspotDetailError] = useState('');
  const [loadingHotspots, setLoadingHotspots] = useState(false);
  const [hotspotError, setHotspotError] = useState('');

  const loadHotspotDetail = useCallback(async (topic: string, options: { refresh?: boolean } = {}) => {
    if (!topic) {
      return;
    }
    const cachedDetail = !options.refresh ? hotspotDetailsByTopicRef.current[topic] : null;
    if (cachedDetail) {
      setHotspotDetail(cachedDetail);
      setHotspotDetailError('');
      setLoadingHotspotDetail(false);
      return;
    }
    const requestId = hotspotDetailRequestIdRef.current + 1;
    hotspotDetailRequestIdRef.current = requestId;
    const isCurrentRequest = () => hotspotDetailRequestIdRef.current === requestId;
    const canApplyRequest = () => isCurrentRequest() && selectedHotspotTopicRef.current === topic;
    setLoadingHotspotDetail(true);
    setHotspotDetail((currentDetail) => (currentDetail?.topic === topic ? currentDetail : null));
    setHotspotDetailError('');
    try {
      const detail = await alphasiftApi.getHotspotDetail({ topic, provider: 'akshare', refresh: options.refresh ?? false });
      if (!canApplyRequest()) {
        return;
      }
      hotspotDetailsByTopicRef.current = {
        ...hotspotDetailsByTopicRef.current,
        [topic]: detail,
      };
      setHotspotDetail(detail);
    } catch (err) {
      if (!canApplyRequest()) {
        return;
      }
      setHotspotDetail(null);
      setHotspotDetailError(toApiErrorMessage(err, '热点题材详情加载失败，请稍后重试。'));
    } finally {
      if (isCurrentRequest()) {
        setLoadingHotspotDetail(false);
      }
    }
  }, []);

  const loadHotspots = useCallback(async (refresh = false) => {
    setLoadingHotspots(true);
    setHotspotError('');
    try {
      const result = await alphasiftApi.getHotspots({ provider: 'akshare', top: 12, refresh });
      const nextHotspots = result.hotspots || [];
      const nextDetails = result.details || {};
      hotspotDetailsByTopicRef.current = {
        ...hotspotDetailsByTopicRef.current,
        ...nextDetails,
      };
      const currentTopic = selectedHotspotTopicRef.current;
      const retainedTopic = Boolean(currentTopic && nextHotspots.some((item) => item.topic === currentTopic));
      const nextTopic = retainedTopic ? currentTopic : null;
      setHotspots(nextHotspots);
      setHotspotsUpdatedAt(result.cachedAt || (nextHotspots.length > 0 ? new Date().toISOString() : null));
      setSelectedHotspotTopic(nextTopic);
      selectedHotspotTopicRef.current = nextTopic;
      if (nextTopic && nextDetails[nextTopic]) {
        setHotspotDetail(nextDetails[nextTopic]);
        setLoadingHotspotDetail(false);
      } else if (retainedTopic && refresh && nextTopic) {
        void loadHotspotDetail(nextTopic, { refresh: true });
      } else if (!retainedTopic) {
        setHotspotDetail(null);
      }
      setHotspotDetailError('');
      if (nextHotspots.length === 0) {
        setHotspotError(formatHotspotEmptyMessage(result));
      }
    } catch (err) {
      setHotspotError(toApiErrorMessage(err, '热点题材加载失败，请稍后重试。'));
    } finally {
      setLoadingHotspots(false);
    }
  }, [loadHotspotDetail]);

  const handleHotspotSelect = useCallback((topic: string) => {
    selectedHotspotTopicRef.current = topic;
    setSelectedHotspotTopic(topic);
    const cachedDetail = hotspotDetailsByTopicRef.current[topic];
    if (cachedDetail) {
      setHotspotDetail(cachedDetail);
      setHotspotDetailError('');
      setLoadingHotspotDetail(false);
    } else {
      setHotspotDetail((currentDetail) => (currentDetail?.topic === topic ? currentDetail : null));
    }
  }, []);

  const toggleHotspotsExpanded = useCallback(() => {
    setHotspotsExpanded((expanded) => {
      const nextExpanded = !expanded;
      if (!nextExpanded) {
        selectedHotspotTopicRef.current = null;
        setSelectedHotspotTopic(null);
        setHotspotDetail(null);
        setHotspotDetailError('');
      } else if (hotspots.length === 0 && !loadingHotspots) {
        void loadHotspots(false);
      }
      return nextExpanded;
    });
  }, [hotspots.length, loadHotspots, loadingHotspots]);

  const handleAnalyzeHotspotStock = useCallback((stock: AlphaSiftHotspotDetail['stocks'][number]) => {
    const stockCode = String(stock.code || '').trim();
    if (!stockCode) {
      return;
    }
    const stockName = String(stock.name || stockCode).trim();
    navigate('/', {
      state: {
        stockCode,
        stockName,
        autoAnalyze: true,
        selectionSource: 'alphasift_hotspot',
      },
    });
  }, [navigate]);

  useEffect(() => {
    selectedHotspotTopicRef.current = selectedHotspotTopic;
  }, [selectedHotspotTopic]);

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
        if (status.enabled && status.available && autoLoad) {
          void loadHotspots(false);
        }
      })
      .catch(() => {
        if (!active) {
          return;
        }
        setEnabled(false);
        setAvailable(false);
        setHotspotError('热点题材状态检查失败，请稍后重试。');
      });
    return () => {
      active = false;
    };
  }, [autoLoad, loadHotspots]);

  useEffect(() => {
    if (!hotspotsExpanded || !selectedHotspotTopic) {
      return;
    }
    const cachedDetail = hotspotDetailsByTopicRef.current[selectedHotspotTopic];
    if (!cachedDetail) {
      void loadHotspotDetail(selectedHotspotTopic);
    }
  }, [hotspotsExpanded, loadHotspotDetail, selectedHotspotTopic]);

  const isUnavailable = enabled === false || available === false;
  const statusMessage = isUnavailable
    ? enabled === false
      ? 'AlphaSift 未开启，热点题材暂不可用。'
      : 'AlphaSift 适配层不可用，热点题材暂不可用。'
    : '';

  return (
    <section className={`plutus-panel plutus-hotspot-panel p-4 ${className}`}>
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">热点题材</h2>
          <p className="mt-1 text-xs text-secondary-text">大盘复盘关注的题材热度、发酵路线和概念股。</p>
        </div>
        <div className="flex items-center gap-2">
          {hotspotsExpanded ? (
            <Button size="sm" variant="secondary" isLoading={loadingHotspots} disabled={loadingHotspots || isUnavailable} onClick={() => void loadHotspots(true)}>
              <RefreshCw className="h-4 w-4" />
              刷新热点题材
            </Button>
          ) : null}
          <Button size="sm" variant="secondary" disabled={isUnavailable} onClick={toggleHotspotsExpanded}>
            <ChevronDown className={`h-4 w-4 transition-transform ${hotspotsExpanded ? 'rotate-180' : ''}`} />
            {hotspotsExpanded ? '收起热点题材' : `展开热点题材${hotspots.length ? `（${hotspots.length}）` : ''}`}
          </Button>
        </div>
      </div>
      <p className="mt-1 text-xs text-secondary-text">更新时间：{formatHotspotUpdatedAt(hotspotsUpdatedAt)}</p>

      {statusMessage ? (
        <p className="mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
          {statusMessage}
        </p>
      ) : null}

      {hotspotError ? (
        <p className="mt-3 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
          {hotspotError}
        </p>
      ) : null}

      {!hotspotsExpanded ? (
        <div className="mt-3 rounded-lg border border-border/70 bg-surface/70 px-3 py-3 text-sm text-secondary-text">
          已缓存 {hotspots.length} 个热点题材，展开后查看热度和龙头。
        </div>
      ) : (
        <div className="mt-3 space-y-2">
          {hotspots.length > 0 ? (
            hotspots.slice(0, 5).map((item, index) => {
              const selected = selectedHotspotTopic === item.topic;
              const strength = getHotspotStrength(item, index);
              const iconMeta = getHotspotIcon(item.name || item.topic);
              const Icon = iconMeta.icon;
              return (
                <button
                  key={`${item.topic}-${item.rank ?? index}`}
                  className={`plutus-hotspot-row ${selected ? 'is-active' : ''}`}
                  type="button"
                  onClick={() => handleHotspotSelect(item.topic)}
                >
                  <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${iconMeta.className}`}>
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <strong>{item.name || item.topic}</strong>
                    <span className={`mt-1 inline-flex rounded-md px-1.5 py-0.5 text-[11px] font-semibold ${strength.className}`}>
                      {strength.label}
                    </span>
                    <em>
                      {formatHotspotMetric(item.changePct)}% · {getHotspotSampleText(item)}
                    </em>
                    <em>龙头 {getHotspotLeadersText(item)}</em>
                  </span>
                  <MiniSparkline score={item.heatScore} selected={selected} />
                </button>
              );
            })
          ) : (
            <p className="rounded-lg border border-dashed border-border px-3 py-5 text-center text-sm text-secondary-text">
              点击刷新后拉取热点题材。
            </p>
          )}
        </div>
      )}

      {hotspotsExpanded && selectedHotspotTopic ? (
        <div className="mt-3 rounded-lg border border-border/70 bg-surface/70 p-3">
          {loadingHotspotDetail ? (
            <p className="text-sm text-secondary-text">正在读取发酵路线与概念股...</p>
          ) : hotspotDetailError ? (
            <p className="text-sm text-warning">{hotspotDetailError}</p>
          ) : hotspotDetail ? (
            <div className="space-y-3">
              <div className="flex flex-wrap gap-2 text-xs">
                {hotspotDetail.canonicalTopic ? (
                  <span className="rounded-full bg-cyan/10 px-2 py-1 text-cyan">标准题材：{hotspotDetail.canonicalTopic}</span>
                ) : null}
                {hotspotDetail.qualityStatus ? (
                  <span className="rounded-full bg-surface px-2 py-1 text-secondary-text">质量 {hotspotDetail.qualityStatus}</span>
                ) : null}
                {hotspotDetail.staleAgeHours != null ? (
                  <span className="rounded-full bg-warning/10 px-2 py-1 text-warning">缓存回退 {formatNumber(hotspotDetail.staleAgeHours, 1)}h</span>
                ) : null}
              </div>
              {hotspotDetail.sourceErrors?.length || hotspotDetail.missingFields?.length ? (
                <div className="rounded-lg border border-warning/25 bg-warning/10 px-3 py-2 text-xs leading-5 text-warning">
                  <p>详情数据已降级，展开查看原因</p>
                  {hotspotDetail.missingFields?.length ? <p>缺失字段：{hotspotDetail.missingFields.join('、')}</p> : null}
                  {hotspotDetail.sourceErrors?.length ? <p>{hotspotDetail.sourceErrors.join('；')}</p> : null}
                </div>
              ) : null}
              <p className="text-sm leading-6 text-foreground">{hotspotDetail.summary || '暂无题材摘要。'}</p>
              <p className="text-xs font-semibold text-secondary-text">发酵时间线</p>
              <div className="space-y-2">
                {getHotspotRouteItems(hotspotDetail).slice(0, 2).map((item, index) => (
                  <div key={`${item.title}-${index}`} className="rounded-lg border border-border/70 px-3 py-2 text-xs leading-5 text-secondary-text">
                    <span className="font-semibold text-cyan">{getRouteTimeLabel(item)}</span>
                    <p className="mt-1 text-foreground">{item.title || '-'}</p>
                    {item.description ? <p className="mt-1">{item.description}</p> : null}
                  </div>
                ))}
              </div>
              <p className="text-xs font-semibold text-secondary-text">概念股</p>
              <div className="space-y-2">
                {(hotspotDetail.stocks || []).slice(0, 4).map((stock) => (
                  <div key={`${stock.code}-${stock.name}`} className="rounded-lg border border-border/70 px-3 py-2 text-xs leading-5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">{stock.name || stock.code}</span>
                      <Button size="sm" variant="secondary" onClick={() => handleAnalyzeHotspotStock(stock)}>
                        <Search className="h-4 w-4" />
                        分析 {stock.name || stock.code}
                      </Button>
                    </div>
                    <p className="mt-1 text-secondary-text">
                      {stock.role || '概念股'} · 来源 {stock.source || '公开源'}
                      {stock.sourceConfidence != null ? ` · 置信 ${formatPercent(stock.sourceConfidence)}` : ''}
                      {stock.fallbackUsed ? ' · 回退' : ''}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="text-sm text-secondary-text">选择题材后展示详情。</p>
          )}
        </div>
      ) : null}
    </section>
  );
};

export default HotspotThemesPanel;
