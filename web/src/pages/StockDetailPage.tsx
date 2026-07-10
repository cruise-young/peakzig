import type React from 'react';
import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { historyApi } from '../api/history';
import { EmptyState } from '../components/common';
import { DashboardStateBlock } from '../components/dashboard';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import { StockDetailContent } from '../components/stock-detail/StockDetailContent';
import {
  buildStockDetailPayloadFromReport,
  readStockDetailPayload,
  type StockDetailPayload,
} from '../utils/stockDetailPayload';

const getRecordId = (value: string | null): number | null => {
  if (!value) {
    return null;
  }
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
};

const TOKEN_PAYLOAD_RETRY_LIMIT = 10;
const TOKEN_PAYLOAD_RETRY_MS = 80;

const StockDetailPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') || '';
  const recordId = getRecordId(searchParams.get('recordId'));
  const [payload, setPayload] = useState<StockDetailPayload | null>(() => (token ? readStockDetailPayload(token) : null));
  const [loading, setLoading] = useState(Boolean(recordId && !payload));
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [newsLoaded, setNewsLoaded] = useState(false);

  useEffect(() => {
    if (!token || payload) {
      return undefined;
    }

    let disposed = false;
    let timer: number | undefined;
    let attempts = 0;
    if (!recordId) {
      setLoading(true);
    }

    const retry = () => {
      const nextPayload = readStockDetailPayload(token);
      if (disposed) {
        return;
      }
      if (nextPayload) {
        setPayload(nextPayload);
        setLoading(false);
        return;
      }
      attempts += 1;
      if (attempts < TOKEN_PAYLOAD_RETRY_LIMIT) {
        timer = window.setTimeout(retry, TOKEN_PAYLOAD_RETRY_MS);
      } else if (!recordId) {
        setLoading(false);
      }
    };

    timer = window.setTimeout(retry, TOKEN_PAYLOAD_RETRY_MS);
    return () => {
      disposed = true;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [payload, recordId, token]);

  useEffect(() => {
    let disposed = false;

    const load = async () => {
      if (!recordId || newsLoaded) {
        setLoading(false);
        return;
      }
      setLoading(!payload);
      setError(null);

      try {
        const [report, news] = await Promise.all([
          payload ? Promise.resolve(null) : historyApi.getDetail(recordId),
          historyApi.getNews(recordId, 8).catch(() => ({ total: 0, items: [] })),
        ]);
        if (disposed) {
          return;
        }
        if (report) {
          setPayload(buildStockDetailPayloadFromReport(report, news.items));
        } else if (payload && news.items.length > 0) {
          setPayload((current) => current ? {
            ...current,
            news: news.items.map((item) => ({
              title: item.title,
              snippet: item.snippet,
              url: item.url,
            })),
          } : current);
        }
        setNewsLoaded(true);
      } catch (err) {
        if (!disposed) {
          setError(getParsedApiError(err));
        }
      } finally {
        if (!disposed) {
          setLoading(false);
        }
      }
    };

    void load();

    return () => {
      disposed = true;
    };
  }, [newsLoaded, recordId, payload]);

  useEffect(() => {
    if (!payload) {
      document.title = '个股详情 · plutus';
      return;
    }
    document.title = `${payload.headline.title || payload.meta.stockCode} · 个股详情 · plutus`;
  }, [payload]);

  if (loading && !payload) {
    return (
      <main className="plutus-shell stock-detail-page min-h-screen bg-base px-4 py-6 text-foreground md:px-8">
        <div className="stock-detail-modal-shell w-full">
          <DashboardStateBlock title="正在加载个股详情" loading />
        </div>
      </main>
    );
  }

  if (!payload) {
    return (
      <main className="plutus-shell stock-detail-page stock-detail-page--centered min-h-screen bg-base px-4 py-6 text-foreground">
        <div className="stock-detail-modal-shell w-full">
          <EmptyState
            title="未找到个股详情"
            description="详情窗口的临时数据已过期，或缺少历史记录 ID。请回到 Dashboard 重新打开。"
          />
        </div>
      </main>
    );
  }

  return (
    <main className="plutus-shell stock-detail-page min-h-screen bg-base px-4 py-5 text-foreground md:px-8 md:py-7">
      <div className="stock-detail-modal-shell mx-auto w-full space-y-4">
        <StockDetailContent payload={payload} error={error} />
      </div>
    </main>
  );
};

export default StockDetailPage;
