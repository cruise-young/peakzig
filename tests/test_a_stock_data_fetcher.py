# -*- coding: utf-8 -*-
"""Tests for the a-stock-data provider adapter."""

import os
from types import SimpleNamespace
from unittest.mock import patch

from peakzig.providers.a_stock_data_fetcher import AStockDataFetcher
from peakzig.providers.base import DataFetcherManager
from peakzig.providers.realtime_types import RealtimeSource, UnifiedRealtimeQuote
from peakzig.core.config import Config


class _Response:
    status_code = 200
    encoding = "gbk"

    def __init__(self, text: str):
        self.text = text


class _DummyAStockDataFetcher:
    name = "AStockDataFetcher"
    priority = -1

    def __init__(self):
        self.calls = []

    def get_realtime_quote(self, stock_code):
        self.calls.append(stock_code)
        return UnifiedRealtimeQuote(
            code="600519",
            name="AStockDataName",
            price=10.0,
            change_pct=1.0,
            source=RealtimeSource.A_STOCK_DATA,
            volume_ratio=1.2,
            turnover_rate=2.3,
            pe_ratio=20.0,
            pb_ratio=3.0,
            total_mv=1000000000.0,
            circ_mv=800000000.0,
            amplitude=2.1,
        )


class _DummyAkshareFetcher:
    name = "AkshareFetcher"
    priority = 1

    def __init__(self):
        self.calls = []

    def get_realtime_quote(self, stock_code, source="em"):
        self.calls.append((stock_code, source))
        return UnifiedRealtimeQuote(
            code="600519",
            name="AkshareName",
            price=9.0,
            change_pct=-1.0,
            source=RealtimeSource.AKSHARE_QQ,
        )


def _tencent_payload() -> str:
    fields = [""] * 50
    fields[1] = "贵州茅台"
    fields[2] = "600519"
    fields[3] = "170.50"
    fields[4] = "169.00"
    fields[5] = "170.00"
    fields[6] = "1000"
    fields[30] = "20260709150003"
    fields[31] = "1.50"
    fields[32] = "0.89"
    fields[33] = "172.00"
    fields[34] = "168.00"
    fields[35] = "170.50/1000/170500000"
    fields[38] = "2.30"
    fields[39] = "21.5"
    fields[43] = "2.37"
    fields[44] = "8000"
    fields[45] = "21000"
    fields[46] = "8.8"
    fields[49] = "1.28"
    return f'v_sh600519="{"~".join(fields)}";'


def test_a_stock_data_fetcher_parses_tencent_quote():
    fetcher = AStockDataFetcher(enabled=True, realtime_timeout_seconds=1)

    with patch(
        "peakzig.providers.a_stock_data_fetcher.requests.get",
        return_value=_Response(_tencent_payload()),
    ) as mock_get:
        quote = fetcher.get_realtime_quote("600519")

    assert quote is not None
    assert quote.code == "600519"
    assert quote.name == "贵州茅台"
    assert quote.source == RealtimeSource.A_STOCK_DATA
    assert quote.price == 170.5
    assert quote.change_pct == 0.89
    assert quote.volume_ratio == 1.28
    assert quote.turnover_rate == 2.3
    assert quote.pe_ratio == 21.5
    assert quote.pb_ratio == 8.8
    assert quote.provider_timestamp == "2026-07-09T15:00:03+08:00"
    mock_get.assert_called_once()


@patch("peakzig.core.config.get_config")
def test_manager_routes_realtime_quote_to_a_stock_data_first(mock_get_config):
    mock_get_config.return_value = SimpleNamespace(
        enable_realtime_quote=True,
        realtime_source_priority="a_stock_data,tencent",
        realtime_cache_ttl=600,
    )
    primary = _DummyAStockDataFetcher()
    fallback = _DummyAkshareFetcher()
    manager = DataFetcherManager(fetchers=[fallback, primary])

    quote = manager.get_realtime_quote("600519")

    assert quote is not None
    assert quote.source == RealtimeSource.A_STOCK_DATA
    assert primary.calls == ["600519"]
    assert fallback.calls == []


def test_config_removes_a_stock_data_from_default_realtime_priority_when_disabled():
    with patch.dict(os.environ, {"A_STOCK_DATA_ENABLED": "false"}, clear=True):
        assert (
            Config._resolve_realtime_source_priority()
            == "tencent,akshare_sina,efinance,akshare_em"
        )
