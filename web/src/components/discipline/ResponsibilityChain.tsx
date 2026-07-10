import type React from 'react';
import { ArrowDown, Check, CircleMinus, ShieldAlert, X } from 'lucide-react';
import type { DisciplineRule, DisciplineRuleStatus } from '../../api/discipline';
import { Badge } from '../common';
import { cn } from '../../utils/cn';

const STATUS_META: Record<DisciplineRuleStatus, {
  label: string;
  badge: 'success' | 'warning' | 'danger' | 'default';
  icon: React.ComponentType<{ className?: string }>;
  iconClass: string;
  surfaceClass: string;
}> = {
  pass: {
    label: '通过',
    badge: 'success',
    icon: Check,
    iconClass: 'text-success',
    surfaceClass: 'border-success/25 bg-success/5',
  },
  warn: {
    label: '待确认',
    badge: 'warning',
    icon: ShieldAlert,
    iconClass: 'text-warning',
    surfaceClass: 'border-warning/25 bg-warning/5',
  },
  block: {
    label: '阻断',
    badge: 'danger',
    icon: X,
    iconClass: 'text-danger',
    surfaceClass: 'border-danger/25 bg-danger/5',
  },
  skipped: {
    label: '跳过',
    badge: 'default',
    icon: CircleMinus,
    iconClass: 'text-secondary-text',
    surfaceClass: 'border-border/70 bg-surface/35',
  },
};

type ResponsibilityChainProps = {
  rules: DisciplineRule[];
  compact?: boolean;
};

export const ResponsibilityChain: React.FC<ResponsibilityChainProps> = ({ rules, compact = false }) => (
  <ol className="space-y-0" aria-label="交易纪律规则责任链">
    {rules.map((rule, index) => {
      const meta = STATUS_META[rule.status];
      const Icon = meta.icon;
      return (
        <li key={rule.id}>
          <div className={cn(
            'grid min-w-0 grid-cols-[36px_minmax(0,1fr)] gap-3 rounded-lg border px-3 py-3 sm:grid-cols-[36px_minmax(0,1fr)_auto]',
            meta.surfaceClass,
          )}>
            <span className={cn(
              'mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full border border-current/20 bg-card/70',
              meta.iconClass,
            )} aria-hidden="true">
              <Icon className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-mono text-[11px] text-muted-text">{String(index + 1).padStart(2, '0')}</span>
                <span className="text-xs font-semibold text-secondary-text">{rule.owner}</span>
                <span className="text-xs text-muted-text">{rule.stage}</span>
              </div>
              <p className="mt-1 break-words text-sm font-semibold text-foreground">{rule.label}</p>
              {!compact ? (
                <>
                  <p className="mt-1 break-words text-xs leading-5 text-secondary-text">{rule.summary}</p>
                  {(rule.input || rule.output) ? (
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-text">
                      {rule.input ? <span>输入：{rule.input}</span> : null}
                      {rule.output ? <span>输出：{rule.output}</span> : null}
                    </div>
                  ) : null}
                </>
              ) : null}
            </div>
            <Badge variant={meta.badge} className="col-start-2 self-start justify-self-start sm:col-start-3 sm:row-start-1 sm:justify-self-end">
              {meta.label}
            </Badge>
          </div>
          {index < rules.length - 1 ? (
            <div className="flex h-7 items-center pl-[22px] text-muted-text/70" aria-hidden="true">
              <ArrowDown className="h-4 w-4" />
            </div>
          ) : null}
        </li>
      );
    })}
  </ol>
);

