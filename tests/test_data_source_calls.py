from pathlib import Path
import threading

from peakzig.api.v1.endpoints.data_sources import _provider_status_payload, get_provider_call_history
from peakzig.core.config import Config
from peakzig.core.services.run_diagnostics import (
    ProviderRun,
    activate_run_diagnostic_context,
    current_diagnostic_snapshot,
    record_provider_run,
    reset_run_diagnostic_context,
    set_provider_call_sink,
)
from peakzig.core.services.provider_call_history import ProviderCallHistoryRecorder
from peakzig.core.storage import DatabaseManager


def _database(tmp_path: Path) -> DatabaseManager:
    DatabaseManager.reset_instance()
    Config.reset_instance()
    return DatabaseManager(db_url=f"sqlite:///{tmp_path / 'provider-calls.db'}")


def test_provider_call_history_persists_status_summary_filters_and_sanitizes(tmp_path: Path) -> None:
    database = _database(tmp_path)
    try:
        database.save_provider_call_record({
            "trace_id": "trace-success",
            "data_type": "realtime_quote",
            "provider": "TencentFetcher",
            "operation": "get_realtime_quote",
            "success": True,
            "latency_ms": 18,
            "record_count": 1,
        })
        database.save_provider_call_record({
            "trace_id": "trace-empty",
            "data_type": "daily_data",
            "provider": "AStockDataFetcher",
            "operation": "get_daily_data",
            "success": False,
            "latency_ms": 35,
            "record_count": 0,
            "error_type": "empty",
            "error_message_sanitized": "token=secret-value empty result",
        })
        database.save_provider_call_record({
            "trace_id": "trace-failed",
            "data_type": "news_search",
            "provider": "Tavily",
            "operation": "search_stock_news",
            "success": False,
            "latency_ms": 90,
            "error_type": "timeout",
            "error_message_sanitized": "Authorization: Bearer secret-key timeout",
            "fallback_to": "SearXNG",
        })

        history = database.list_provider_call_records(limit=25)

        assert history["total"] == 3
        assert history["summary"] == {
            "success": 1,
            "failed": 1,
            "empty": 1,
            "success_rate": 33.3,
            "average_latency_ms": 47.7,
        }
        assert "secret-value" not in str(history["items"])
        assert "secret-key" not in str(history["items"])
        assert "<redacted>" in str(history["items"])

        filtered = database.list_provider_call_records(status="empty", provider="AStockDataFetcher")
        assert filtered["total"] == 1
        assert filtered["items"][0]["status"] == "empty"

        response = get_provider_call_history(
            limit=1,
            offset=0,
            provider=None,
            data_type=None,
            status="failed",
            database=database,
        )
        assert response.total == 1
        assert response.items[0].provider == "Tavily"
    finally:
        DatabaseManager.reset_instance()
        Config.reset_instance()


def test_provider_call_sink_records_with_and_without_active_trace() -> None:
    recorded = []
    set_provider_call_sink(recorded.append)
    try:
        record_provider_run(
            data_type="realtime_quote",
            provider="TencentFetcher",
            operation="get_realtime_quote",
            success=True,
            record_count=1,
        )
        assert len(recorded) == 1
        assert recorded[0].trace_id

        token = activate_run_diagnostic_context(trace_id="trace-active")
        try:
            record_provider_run(
                data_type="daily_data",
                provider="AStockDataFetcher",
                operation="get_daily_data",
                success=False,
                error_type="empty",
                error_message="api_key=top-secret empty",
                record_count=0,
            )
            snapshot = current_diagnostic_snapshot()
        finally:
            reset_run_diagnostic_context(token)

        assert snapshot is not None
        assert snapshot["provider_runs"][0]["trace_id"] == "trace-active"
        assert recorded[-1].trace_id == "trace-active"
        assert "top-secret" not in (recorded[-1].error_message_sanitized or "")
    finally:
        set_provider_call_sink(None)


def test_provider_call_history_recorder_writes_asynchronously(monkeypatch) -> None:
    saved = []
    saved_event = threading.Event()

    class FakeDatabase:
        def save_provider_call_record(self, payload, **options) -> None:
            saved.append((payload, options))
            saved_event.set()

    monkeypatch.setattr(
        "peakzig.core.services.provider_call_history.get_config",
        lambda: type("ConfigStub", (), {
            "data_source_call_log_enabled": True,
            "data_source_call_log_retention_days": 14,
            "data_source_call_log_max_records": 800,
        })(),
    )
    recorder = ProviderCallHistoryRecorder(FakeDatabase(), max_queue_size=10)
    recorder.start()
    try:
        recorder.record(ProviderRun(
            trace_id="trace-async",
            data_type="news_search",
            provider="SearXNG",
            operation="search_stock_news",
            success=True,
            latency_ms=12,
            record_count=3,
        ))
        assert saved_event.wait(1.0)
    finally:
        recorder.stop()

    assert saved[0][0]["trace_id"] == "trace-async"
    assert saved[0][1] == {"retention_days": 14, "max_records": 800}


def test_data_source_status_never_returns_credentials() -> None:
    config = Config(
        tushare_token="tushare-secret",
        finnhub_api_key="finnhub-secret",
        longbridge_oauth_client_id="longbridge-secret",
        anspire_api_keys=["search-secret"],
    )

    payload = _provider_status_payload(config)

    serialized = str(payload)
    assert "tushare-secret" not in serialized
    assert "finnhub-secret" not in serialized
    assert "longbridge-secret" not in serialized
    assert "search-secret" not in serialized
    enabled_ids = {
        item["provider_id"]
        for item in payload["providers"]
        if item["enabled"] and item["configured"]
    }
    assert {"tushare", "finnhub", "longbridge", "anspire"}.issubset(enabled_ids)
