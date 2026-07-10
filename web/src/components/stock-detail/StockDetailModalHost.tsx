import type React from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { historyApi } from '../../api/history';
import type { ParsedApiError } from '../../api/error';
import { getParsedApiError } from '../../api/error';
import {
  STOCK_DETAIL_MODAL_EVENT,
  type StockDetailModalEventDetail,
  type StockDetailPayload,
} from '../../utils/stockDetailPayload';
import { StockDetailContent } from './StockDetailContent';

const MODAL_TITLE_ID = 'stock-detail-modal-title';

type ModalState = {
  payload: StockDetailPayload;
  recordId?: number;
  newsLoaded: boolean;
};

export const StockDetailModalHost: React.FC = () => {
  const [state, setState] = useState<ModalState | null>(null);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const dialogRef = useRef<HTMLElement | null>(null);

  const close = useCallback(() => {
    setState(null);
    setError(null);
  }, []);

  useEffect(() => {
    const open = (event: Event) => {
      const detail = (event as CustomEvent<StockDetailModalEventDetail>).detail;
      if (!detail?.payload) {
        return;
      }
      setState({
        payload: detail.payload,
        recordId: detail.recordId,
        newsLoaded: false,
      });
      setError(null);
    };

    window.addEventListener(STOCK_DETAIL_MODAL_EVENT, open);
    return () => window.removeEventListener(STOCK_DETAIL_MODAL_EVENT, open);
  }, []);

  useEffect(() => {
    if (!state) {
      return undefined;
    }

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.setTimeout(() => dialogRef.current?.focus(), 0);

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        close();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [close, state]);

  useEffect(() => {
    if (!state?.recordId || state.newsLoaded) {
      return undefined;
    }

    let disposed = false;
    const loadNews = async () => {
      try {
        const news = await historyApi.getNews(state.recordId as number, 8);
        if (disposed || news.items.length === 0) {
          return;
        }
        setState((current) => current ? {
          ...current,
          payload: {
            ...current.payload,
            news: news.items.map((item) => ({
              title: item.title,
              snippet: item.snippet,
              url: item.url,
            })),
          },
          newsLoaded: true,
        } : current);
      } catch (err) {
        if (!disposed) {
          setError(getParsedApiError(err));
          setState((current) => current ? { ...current, newsLoaded: true } : current);
        }
      }
    };

    void loadNews();
    return () => {
      disposed = true;
    };
  }, [state?.newsLoaded, state?.recordId]);

  if (!state) {
    return null;
  }

  return (
    <div
      className="stock-detail-modal-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          close();
        }
      }}
    >
      <section
        ref={dialogRef}
        className="plutus-shell stock-detail-modal-window"
        role="dialog"
        aria-modal="true"
        aria-labelledby={MODAL_TITLE_ID}
        tabIndex={-1}
      >
        <StockDetailContent
          payload={state.payload}
          error={error}
          titleId={MODAL_TITLE_ID}
          onClose={close}
        />
      </section>
    </div>
  );
};
