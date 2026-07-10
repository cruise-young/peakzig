import type React from 'react';
import { useState, useCallback, useRef, useEffect, useId, useMemo } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Badge, Button, ScrollArea } from '../common';
import { DashboardPanelHeader, DashboardStateBlock } from '../dashboard';
import { StockBarItemComponent } from './StockBarItem';
import type { StockBarItem as StockBarItemType } from '../../types/analysis';
import { useUiLanguage } from '../../contexts/UiLanguageContext';

interface StockBarProps {
  items: StockBarItemType[];
  isLoading: boolean;
  layout?: 'vertical' | 'paged';
  pageSize?: number;
  selectedStockCode?: string;
  selectedRecordId?: number;
  onItemClick: (recordId: number) => void;
  onDeleteStock?: (stockCode: string) => Promise<void> | void;
  isDeleting?: boolean;
  className?: string;
}

/**
 * 个股栏组件：以股票维度展示历史分析记录，每只股票只显示一条。
 * 大盘复盘可作为 MARKET 项参与展示，并按最近分析时间排序。
 */
export const StockBar: React.FC<StockBarProps> = ({
  items,
  isLoading,
  layout = 'vertical',
  pageSize = 4,
  selectedStockCode,
  selectedRecordId,
  onItemClick,
  onDeleteStock,
  isDeleting = false,
  className = '',
}) => {
  const { t } = useUiLanguage();
  const isMarketReview = (code: string) => code === 'MARKET';
  const [selectedCodes, setSelectedCodes] = useState<Set<string>>(new Set());
  const [currentPage, setCurrentPage] = useState(1);
  const selectAllRef = useRef<HTMLInputElement>(null);
  const selectAllId = useId();
  const isPaged = layout === 'paged';

  const normalizedPageSize = Math.max(1, pageSize);
  const pageCount = isPaged ? Math.max(1, Math.ceil(items.length / normalizedPageSize)) : 1;
  const activePage = Math.min(Math.max(1, currentPage), pageCount);
  const renderedItems = useMemo(
    () => {
      if (!isPaged) {
        return items;
      }
      const start = (activePage - 1) * normalizedPageSize;
      return items.slice(start, start + normalizedPageSize);
    },
    [activePage, isPaged, items, normalizedPageSize],
  );
  const selectedCount = [...selectedCodes].filter((code) => items.some((item) => item.stockCode === code)).length;
  const visibleSelectedCount = [...selectedCodes].filter((code) => renderedItems.some((item) => item.stockCode === code)).length;
  const allVisibleSelected = renderedItems.length > 0 && visibleSelectedCount === renderedItems.length;
  const someVisibleSelected = visibleSelectedCount > 0 && !allVisibleSelected;

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someVisibleSelected;
    }
  }, [someVisibleSelected]);

  const toggleCode = useCallback((code: string) => {
    setSelectedCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  }, []);

  const toggleSelectAll = useCallback(() => {
    setSelectedCodes((prev) => {
      const next = new Set(prev);
      if (renderedItems.length === 0) {
        return next;
      }
      if (allVisibleSelected) {
        renderedItems.forEach((item) => next.delete(item.stockCode));
        return next;
      }
      renderedItems.forEach((item) => next.add(item.stockCode));
      return next;
    });
  }, [allVisibleSelected, renderedItems]);

  const handleDeleteSelected = useCallback(async () => {
    if (!onDeleteStock || selectedCodes.size === 0) return;
    const codesToDelete = [...selectedCodes];
    for (const code of codesToDelete) {
      await onDeleteStock(code);
    }
    setSelectedCodes(new Set());
  }, [onDeleteStock, selectedCodes]);

  return (
    <aside className={`glass-card overflow-hidden flex flex-col ${className}`} data-layout={layout}>
      <ScrollArea
        className={isPaged ? 'flex-none overflow-visible' : undefined}
        viewportClassName={isPaged ? 'h-auto p-3 overflow-visible' : 'p-4'}
        testId="home-stock-bar-scroll"
      >
        <div className={isPaged ? 'mb-2 flex items-center justify-between gap-3' : 'mb-4 space-y-3'}>
          <DashboardPanelHeader
            className={isPaged ? 'mb-0 min-w-0 flex-1' : 'mb-1'}
            title={t('stockBar.title')}
            titleClassName="text-sm font-medium"
            leading={(
              <svg className="h-4 w-4 text-primary" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z" />
              </svg>
            )}
            headingClassName="items-center"
            actions={
              selectedCount > 0 ? (
                <Badge variant="info" size="sm" className="animate-in fade-in zoom-in duration-200">
                  {t('common.selectedCount', { count: selectedCount })}
                </Badge>
              ) : isPaged && items.length > 0 ? (
                <span className="text-[11px] text-muted-text">{activePage}/{pageCount} · {t('common.itemsCount', { count: items.length })}</span>
              ) : items.length > 0 ? (
                <span className="text-[11px] text-muted-text">{t('common.itemsCount', { count: items.length })}</span>
              ) : undefined
            }
          />

          {items.length > 0 && (onDeleteStock || (isPaged && pageCount > 1)) && (
            <div className={isPaged ? 'flex shrink-0 items-center gap-2' : 'flex items-center gap-2'}>
              {isPaged && pageCount > 1 ? (
                <div className="flex items-center gap-1">
                  <Button
                    variant="ghost"
                    size="xsm"
                    onClick={() => setCurrentPage(Math.max(1, activePage - 1))}
                    disabled={activePage <= 1}
                    className="h-7 w-7 p-0"
                    aria-label="上一页"
                  >
                    <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="xsm"
                    onClick={() => setCurrentPage(Math.min(pageCount, activePage + 1))}
                    disabled={activePage >= pageCount}
                    className="h-7 w-7 p-0"
                    aria-label="下一页"
                  >
                    <ChevronRight className="h-4 w-4" aria-hidden="true" />
                  </Button>
                </div>
              ) : null}
              {onDeleteStock ? (
                <>
                  <label
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1"
                    htmlFor={selectAllId}
                  >
                    <input
                      id={selectAllId}
                      ref={selectAllRef}
                      type="checkbox"
                      checked={allVisibleSelected}
                      onChange={toggleSelectAll}
                      disabled={isDeleting}
                      aria-label={t('history.selectAllStockAria')}
                      className="h-3.5 w-3.5 cursor-pointer bg-transparent accent-primary focus:ring-primary/30 disabled:opacity-50"
                    />
                    <span className="text-[11px] text-muted-text select-none">{t('common.selectAllCurrent')}</span>
                  </label>
                  <Button
                    variant="danger-subtle"
                    size="xsm"
                    onClick={() => void handleDeleteSelected()}
                    disabled={selectedCount === 0 || isDeleting}
                    isLoading={isDeleting}
                    className="disabled:!border-transparent disabled:!bg-transparent"
                  >
                    {isDeleting ? t('common.deleting') : t('common.delete')}
                  </Button>
                </>
              ) : null}
            </div>
          )}
        </div>

        {isLoading ? (
          <DashboardStateBlock
            loading
            compact
            title={t('stockBar.loading')}
          />
        ) : items.length === 0 ? (
          <DashboardStateBlock
            title={t('stockBar.emptyTitle')}
            description={t('stockBar.emptyDescription')}
            icon={(
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
            )}
          />
        ) : (
          <div className="space-y-1.5" data-testid="home-stock-bar-items">
            {renderedItems.map((item) => {
              const code = item.stockCode || '';
              const isMarket = isMarketReview(code);
              const isSelected = selectedRecordId === item.id || selectedStockCode === code;
              const isChecked = selectedCodes.has(code);

              return (
                <div
                  key={`${code}-${item.id}`}
                  className="flex items-start gap-2 group"
                >
                  {onDeleteStock && (
                    <div className="pt-5">
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={() => toggleCode(code)}
                        disabled={isDeleting}
                        className="h-3.5 w-3.5 cursor-pointer rounded border-subtle-hover bg-transparent accent-primary focus:ring-primary/30 disabled:opacity-50"
                      />
                    </div>
                  )}
                  <StockBarItemComponent
                    item={item}
                    isViewing={isSelected}
                    onClick={onItemClick}
                    onDelete={onDeleteStock}
                    isDeleting={isDeleting}
                    isMarketReview={isMarket}
                  />
                </div>
              );
            })}
          </div>
        )}
      </ScrollArea>
    </aside>
  );
};
