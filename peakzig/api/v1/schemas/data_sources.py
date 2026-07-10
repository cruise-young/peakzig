# -*- coding: utf-8 -*-
"""Schemas for configurable data sources and provider call history."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class DataSourceProviderStatus(BaseModel):
    """Configuration-only provider status without exposing credentials."""

    provider_id: str
    name: str
    kind: Literal["market", "search"]
    enabled: bool
    configured: bool
    requires_credentials: bool = False
    capabilities: List[str] = Field(default_factory=list)


class DataSourceCallLoggingStatus(BaseModel):
    enabled: bool
    retention_days: int
    max_records: int


class DataSourceStatusResponse(BaseModel):
    generated_at: str
    realtime_source_priority: List[str] = Field(default_factory=list)
    providers: List[DataSourceProviderStatus] = Field(default_factory=list)
    call_logging: DataSourceCallLoggingStatus


class ProviderCallItem(BaseModel):
    id: int
    trace_id: str
    data_type: str
    provider: str
    operation: str
    status: Literal["success", "failed", "empty"]
    success: bool
    latency_ms: Optional[int] = None
    error_type: Optional[str] = None
    error_message_sanitized: Optional[str] = None
    fallback_from: Optional[str] = None
    fallback_to: Optional[str] = None
    cache_hit: Optional[bool] = None
    stale_seconds: Optional[int] = None
    record_count: Optional[int] = None
    created_at: Optional[str] = None


class ProviderCallSummary(BaseModel):
    success: int = 0
    failed: int = 0
    empty: int = 0
    success_rate: float = 0.0
    average_latency_ms: Optional[float] = None


class ProviderCallHistoryResponse(BaseModel):
    items: List[ProviderCallItem] = Field(default_factory=list)
    total: int
    limit: int
    offset: int
    summary: ProviderCallSummary
    providers: List[str] = Field(default_factory=list)
    data_types: List[str] = Field(default_factory=list)
