import type React from 'react';
import { useMemo } from 'react';
import { ArrowLeft, ExternalLink, X } from 'lucide-react';
import type { ParsedApiError } from '../../api/error';
import { ApiErrorAlert, Badge, Button, Card } from '../common';
import type { StockDetailField, StockDetailPayload, StockDetailSection } from '../../utils/stockDetailPayload';

const FieldCard: React.FC<{ field: StockDetailField }> = ({ field }) => (
  <div className={`home-subpanel px-3 py-2 ${field.wide ? 'md:col-span-2' : ''}`} aria-label={field.hint || field.value || undefined}>
    <span className="block text-xs font-semibold text-secondary-text">{field.label}</span>
    <strong
      className={`mt-1 block break-words text-sm leading-6 ${
        field.tone === 'success'
          ? 'text-success'
          : field.tone === 'danger'
            ? 'text-red-500'
            : field.tone === 'warning'
              ? 'text-warning'
              : field.tone === 'info'
                ? 'text-cyan'
                : 'text-foreground'
      }`}
    >
      {field.value || '-'}
    </strong>
    {field.hint ? <span className="mt-1 block text-xs leading-5 text-muted-text">来源：{field.hint}</span> : null}
  </div>
);

const DetailSection: React.FC<{ section: StockDetailSection }> = ({ section }) => {
  const hasFields = Boolean(section.fields?.length);
  const hasParagraphs = Boolean(section.paragraphs?.length);
  const hasTags = Boolean(section.tags?.length);
  if (!hasFields && !hasParagraphs && !hasTags) {
    return null;
  }

  return (
    <Card variant="bordered" padding="md" className="home-panel-card stock-detail-section">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          {section.eyebrow ? <span className="label-uppercase">{section.eyebrow}</span> : null}
          <h2 className="mt-1 text-lg font-semibold text-foreground">{section.title}</h2>
          {section.description ? <p className="mt-1 text-sm leading-6 text-secondary-text">{section.description}</p> : null}
        </div>
        {hasTags ? (
          <div className="flex flex-wrap justify-end gap-2">
            {section.tags?.map((tag) => (
              <Badge key={tag} variant="info">{tag}</Badge>
            ))}
          </div>
        ) : null}
      </div>

      {hasParagraphs ? (
        <div className="mb-4 space-y-2 text-sm leading-7 text-foreground">
          {section.paragraphs?.map((paragraph, index) => (
            <p key={`${section.id}-paragraph-${index}`}>{paragraph}</p>
          ))}
        </div>
      ) : null}

      {hasFields ? (
        <div className="grid gap-2 md:grid-cols-2">
          {section.fields?.map((field, index) => (
            <FieldCard key={`${section.id}-${field.label}-${index}`} field={field} />
          ))}
        </div>
      ) : null}
    </Card>
  );
};

const JsonTrace: React.FC<{ title: string; value: unknown }> = ({ title, value }) => {
  if (!value) {
    return null;
  }
  return (
    <details className="home-subpanel overflow-hidden">
      <summary className="cursor-pointer px-3 py-2 text-sm font-semibold text-foreground">{title}</summary>
      <pre className="max-h-80 overflow-auto border-t border-border/70 p-3 text-xs leading-5 text-secondary-text">
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
};

interface StockDetailContentProps {
  payload: StockDetailPayload;
  error?: ParsedApiError | null;
  titleId?: string;
  onClose?: () => void;
  showHeaderAction?: boolean;
}

export const StockDetailContent: React.FC<StockDetailContentProps> = ({
  payload,
  error = null,
  titleId,
  onClose,
  showHeaderAction = true,
}) => {
  const metricRows = useMemo(() => payload.metrics || [], [payload.metrics]);

  return (
    <div className="space-y-4">
      <header className="home-report-hero home-panel-card rounded-xl p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className="home-accent-chip px-2 py-0.5 text-xs">{payload.sourceLabel}</span>
              {payload.meta.recordId ? <span className="home-accent-chip px-2 py-0.5 text-xs">历史 #{payload.meta.recordId}</span> : null}
              {payload.meta.market ? <span className="home-accent-chip px-2 py-0.5 text-xs">{payload.meta.market}</span> : null}
            </div>
            <h1 id={titleId} className="break-words text-3xl font-black leading-tight text-foreground md:text-4xl">
              {payload.headline.title}
            </h1>
            {payload.headline.subtitle ? (
              <p className="mt-2 text-sm leading-6 text-secondary-text">{payload.headline.subtitle}</p>
            ) : null}
            <div className="mt-4 flex flex-wrap items-end gap-4">
              {payload.headline.price ? (
                <div>
                  <span className="block text-xs font-semibold text-secondary-text">当前价格</span>
                  <strong className="mt-1 block text-3xl font-black leading-none text-foreground">{payload.headline.price}</strong>
                </div>
              ) : null}
              {payload.headline.changePct ? (
                <div>
                  <span className="block text-xs font-semibold text-secondary-text">涨跌幅</span>
                  <strong className={`mt-1 block text-xl font-bold ${payload.headline.changePct.startsWith('-') ? 'text-success' : 'text-red-500'}`}>
                    {payload.headline.changePct}
                  </strong>
                </div>
              ) : null}
              {payload.headline.primaryScore ? (
                <div>
                  <span className="block text-xs font-semibold text-secondary-text">综合分</span>
                  <strong className="mt-1 block text-xl font-bold text-cyan">{payload.headline.primaryScore}</strong>
                </div>
              ) : null}
              {payload.headline.recommendation ? (
                <Badge variant="success" size="md">{payload.headline.recommendation}</Badge>
              ) : null}
              {payload.headline.riskLevel ? (
                <Badge variant="warning" size="md">{payload.headline.riskLevel}</Badge>
              ) : null}
            </div>
          </div>

          {showHeaderAction ? (
            <div className="flex shrink-0 flex-wrap gap-2">
              <Button variant="secondary" size="sm" onClick={onClose || (() => window.history.length > 1 ? window.history.back() : window.close())}>
                {onClose ? <X className="h-4 w-4" /> : <ArrowLeft className="h-4 w-4" />}
                {onClose ? '关闭' : '返回'}
              </Button>
            </div>
          ) : null}
        </div>
      </header>

      {error ? <ApiErrorAlert error={error} /> : null}

      <section className="grid gap-2 sm:grid-cols-2">
        {metricRows.map((field, index) => (
          <FieldCard key={`${field.label}-${index}`} field={field} />
        ))}
      </section>

      <div className="grid gap-4">
        <div className="space-y-4">
          {payload.sections.map((section) => (
            <DetailSection key={section.id} section={section} />
          ))}
        </div>

        <aside className="space-y-4">
          {payload.boards.length > 0 ? (
            <Card variant="bordered" padding="md" className="home-panel-card">
              <span className="label-uppercase">板块</span>
              <h2 className="mt-1 text-lg font-semibold text-foreground">板块概念</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {payload.boards.map((board) => (
                  <span key={board} className="home-accent-chip px-2 py-0.5 text-xs">{board}</span>
                ))}
              </div>
            </Card>
          ) : null}

          {payload.news.length > 0 ? (
            <Card variant="bordered" padding="md" className="home-panel-card">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <span className="label-uppercase">资讯</span>
                  <h2 className="mt-1 text-lg font-semibold text-foreground">新闻研报</h2>
                </div>
              </div>
              <div className="mt-3 space-y-3">
                {payload.news.slice(0, 8).map((item, index) => (
                  <div key={`${item.title}-${index}`} className="home-subpanel home-news-item px-3 py-2">
                    <p className="text-sm font-semibold leading-6 text-foreground">{item.title}</p>
                    {item.snippet ? <p className="mt-1 text-xs leading-5 text-secondary-text">{item.snippet}</p> : null}
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-text">
                      {item.source ? <span>{item.source}</span> : null}
                      {item.publishedDate ? <span>{item.publishedDate}</span> : null}
                      {item.url ? (
                        <a className="inline-flex items-center gap-1 text-cyan hover:underline" href={item.url} target="_blank" rel="noopener noreferrer">
                          打开链接
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          ) : null}

          {payload.warnings.length > 0 ? (
            <Card variant="bordered" padding="md" className="home-panel-card">
              <span className="label-uppercase">提示</span>
              <h2 className="mt-1 text-lg font-semibold text-foreground">数据提示</h2>
              <div className="mt-3 space-y-2">
                {payload.warnings.map((warning) => (
                  <p key={warning} className="rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs leading-5 text-warning">
                    {warning}
                  </p>
                ))}
              </div>
            </Card>
          ) : null}

          <Card variant="bordered" padding="md" className="home-panel-card">
            <span className="label-uppercase">追溯</span>
            <h2 className="mt-1 text-lg font-semibold text-foreground">原始数据</h2>
            <div className="mt-3 space-y-2">
              <JsonTrace title="原始分析结果" value={payload.trace?.rawResult} />
              <JsonTrace title="上下文快照" value={payload.trace?.contextSnapshot} />
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
};
