# -*- coding: utf-8 -*-
"""Configuration status and sanitized call history for data providers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query

from peakzig.api.deps import get_config_dep, get_database_manager
from peakzig.api.v1.schemas.data_sources import (
    DataSourceStatusResponse,
    ProviderCallHistoryResponse,
)
from peakzig.core.config import Config
from peakzig.core.storage import DatabaseManager

router = APIRouter()


def _provider(
    provider_id: str,
    name: str,
    kind: Literal["market", "search"],
    *,
    enabled: bool,
    configured: bool,
    requires_credentials: bool = False,
    capabilities: Optional[list[str]] = None,
) -> dict:
    return {
        "provider_id": provider_id,
        "name": name,
        "kind": kind,
        "enabled": enabled,
        "configured": configured,
        "requires_credentials": requires_credentials,
        "capabilities": capabilities or [],
    }


def _provider_status_payload(config: Config) -> dict:
    longbridge_configured = bool(
        config.longbridge_oauth_client_id
        or (
            config.longbridge_app_key
            and config.longbridge_app_secret
            and config.longbridge_access_token
        )
    )
    market_providers = [
        _provider(
            "a_stock_data",
            "AStockData",
            "market",
            enabled=config.a_stock_data_enabled,
            configured=True,
            capabilities=["A股实时行情", "A股日线"],
        ),
        _provider("tencent", "腾讯财经", "market", enabled=True, configured=True, capabilities=["A股实时行情"]),
        _provider("akshare", "AkShare", "market", enabled=True, configured=True, capabilities=["行情", "板块", "资金流"]),
        _provider("efinance", "Efinance", "market", enabled=True, configured=True, capabilities=["A股实时行情", "基本面"]),
        _provider("baostock", "BaoStock", "market", enabled=True, configured=True, capabilities=["A股日线"]),
        _provider("yfinance", "YFinance", "market", enabled=True, configured=True, capabilities=["港美股行情", "外围市场"]),
        _provider("pytdx", "PyTDX", "market", enabled=True, configured=True, capabilities=["A股日线"]),
        _provider(
            "tushare",
            "Tushare Pro",
            "market",
            enabled=bool(config.tushare_token),
            configured=bool(config.tushare_token),
            requires_credentials=True,
            capabilities=["行情", "基本面", "资金流"],
        ),
        _provider(
            "tickflow",
            "TickFlow",
            "market",
            enabled=bool(config.tickflow_api_key),
            configured=bool(config.tickflow_api_key),
            requires_credentials=True,
            capabilities=["A股实时行情", "A股日线", "批量行情"],
        ),
        _provider(
            "longbridge",
            "Longbridge",
            "market",
            enabled=longbridge_configured,
            configured=longbridge_configured,
            requires_credentials=True,
            capabilities=["港美股实时行情", "港美股日线"],
        ),
        _provider(
            "finnhub",
            "Finnhub",
            "market",
            enabled=bool(config.finnhub_api_key),
            configured=bool(config.finnhub_api_key),
            requires_credentials=True,
            capabilities=["美股行情"],
        ),
        _provider(
            "alphavantage",
            "Alpha Vantage",
            "market",
            enabled=bool(config.alphavantage_api_key),
            configured=bool(config.alphavantage_api_key),
            requires_credentials=True,
            capabilities=["全球行情"],
        ),
    ]
    search_providers = [
        _provider("anspire", "Anspire Search", "search", enabled=bool(config.anspire_api_keys), configured=bool(config.anspire_api_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider("bocha", "博查", "search", enabled=bool(config.bocha_api_keys), configured=bool(config.bocha_api_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider("tavily", "Tavily", "search", enabled=bool(config.tavily_api_keys), configured=bool(config.tavily_api_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider("brave", "Brave Search", "search", enabled=bool(config.brave_api_keys), configured=bool(config.brave_api_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider("serpapi", "SerpAPI", "search", enabled=bool(config.serpapi_keys), configured=bool(config.serpapi_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider("minimax", "MiniMax Search", "search", enabled=bool(config.minimax_api_keys), configured=bool(config.minimax_api_keys), requires_credentials=True, capabilities=["新闻搜索"]),
        _provider(
            "searxng",
            "SearXNG",
            "search",
            enabled=bool(config.searxng_base_urls) or config.searxng_public_instances_enabled,
            configured=bool(config.searxng_base_urls) or config.searxng_public_instances_enabled,
            capabilities=["新闻搜索"],
        ),
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "realtime_source_priority": [
            item.strip()
            for item in config.realtime_source_priority.split(",")
            if item.strip()
        ],
        "providers": [*market_providers, *search_providers],
        "call_logging": {
            "enabled": config.data_source_call_log_enabled,
            "retention_days": config.data_source_call_log_retention_days,
            "max_records": config.data_source_call_log_max_records,
        },
    }


@router.get("/status", response_model=DataSourceStatusResponse)
def get_data_source_status(config: Config = Depends(get_config_dep)) -> DataSourceStatusResponse:
    """Return configuration-only provider status without exposing credentials."""
    return DataSourceStatusResponse.model_validate(_provider_status_payload(config))


@router.get("/calls", response_model=ProviderCallHistoryResponse)
def get_provider_call_history(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    provider: Optional[str] = Query(None, max_length=96),
    data_type: Optional[str] = Query(None, max_length=64),
    status: Optional[Literal["success", "failed", "empty"]] = None,
    database: DatabaseManager = Depends(get_database_manager),
) -> ProviderCallHistoryResponse:
    """Return paginated, sanitized provider outcomes."""
    payload = database.list_provider_call_records(
        limit=limit,
        offset=offset,
        provider=provider,
        data_type=data_type,
        status=status,
    )
    return ProviderCallHistoryResponse.model_validate(payload)
