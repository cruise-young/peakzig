# -*- coding: utf-8 -*-
"""a-stock-data inspired provider.

The upstream project is a Codex skill that documents a Tongdaxin/Tencent-first
A-share data policy. This adapter makes that policy visible inside DSA's normal
DataFetcherManager routing without introducing a separate execution surface.
"""

from __future__ import annotations

import logging
import os
import random
import time
from datetime import datetime
from typing import Any, Optional

import requests

from .base import DataFetchError, is_bse_code, normalize_stock_code
from .pytdx_fetcher import PytdxFetcher
from .realtime_types import (
    RealtimeSource,
    UnifiedRealtimeQuote,
    get_realtime_circuit_breaker,
    safe_float,
    safe_int,
)

logger = logging.getLogger(__name__)


_TENCENT_REALTIME_ENDPOINT = "qt.gtimg.cn/q"
_DEFAULT_PRIORITY = -1
_DEFAULT_REALTIME_TIMEOUT_SECONDS = 6.0

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
]


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def _parse_int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _parse_float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _to_tencent_symbol(stock_code: str) -> str:
    code = normalize_stock_code(stock_code)
    if not code.isdigit() or len(code) != 6:
        return ""
    if is_bse_code(code):
        return f"bj{code}"
    if code.startswith(("6", "5", "9")):
        return f"sh{code}"
    return f"sz{code}"


def _normalize_tencent_volume(fields: list[str]) -> Optional[int]:
    if len(fields) <= 6 or not fields[6]:
        return None

    raw_volume = safe_int(fields[6])
    if raw_volume is None:
        return None

    price = safe_float(fields[3]) if len(fields) > 3 else None
    turnover_rate = safe_float(fields[38]) if len(fields) > 38 else None
    circ_mv_yi = safe_float(fields[44]) if len(fields) > 44 and fields[44] else None
    circ_mv = circ_mv_yi * 100000000 if circ_mv_yi is not None else None

    if price and price > 0 and turnover_rate and turnover_rate > 0 and circ_mv and circ_mv > 0:
        expected_volume = (circ_mv / price) * (turnover_rate / 100)
        if expected_volume > 0:
            raw_delta = abs(raw_volume - expected_volume)
            hand_volume = raw_volume * 100
            hand_delta = abs(hand_volume - expected_volume)
            return raw_volume if raw_delta <= hand_delta else hand_volume

    return raw_volume * 100


def _parse_tencent_amount(fields: list[str]) -> Optional[float]:
    if len(fields) > 35 and fields[35]:
        parts = fields[35].split("/")
        if len(parts) >= 3:
            amount = safe_float(parts[2])
            if amount is not None:
                return amount

    amount_wan = safe_float(fields[37]) if len(fields) > 37 and fields[37] else None
    return amount_wan * 10000 if amount_wan is not None else None


def _parse_tencent_timestamp(fields: list[str]) -> Optional[str]:
    if len(fields) <= 30 or not fields[30]:
        return None
    text = fields[30].strip()
    for fmt in ("%Y%m%d%H%M%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).isoformat() + "+08:00"
        except ValueError:
            continue
    return None


class AStockDataFetcher(PytdxFetcher):
    """A-share provider following a-stock-data's Tongdaxin/Tencent-first policy."""

    name = "AStockDataFetcher"
    priority = _DEFAULT_PRIORITY

    def __init__(
        self,
        hosts: Optional[list[tuple[str, int]]] = None,
        *,
        enabled: Optional[bool] = None,
        priority: Optional[int] = None,
        realtime_timeout_seconds: Optional[float] = None,
    ):
        super().__init__(hosts=hosts)
        self.enabled = (
            _parse_bool_env("A_STOCK_DATA_ENABLED", True)
            if enabled is None
            else bool(enabled)
        )
        self.priority = (
            _parse_int_env("A_STOCK_DATA_PRIORITY", _DEFAULT_PRIORITY)
            if priority is None
            else int(priority)
        )
        self.realtime_timeout_seconds = (
            _parse_float_env("A_STOCK_DATA_REALTIME_TIMEOUT_SECONDS", _DEFAULT_REALTIME_TIMEOUT_SECONDS)
            if realtime_timeout_seconds is None
            else float(realtime_timeout_seconds)
        )

    def is_available_for_request(self, capability: str = "") -> bool:
        if not self.enabled:
            return False
        if capability == "daily_data":
            return super().is_available_for_request(capability)
        if capability == "realtime_quote":
            return True
        return True

    def _fetch_raw_data(self, stock_code: str, start_date: str, end_date: str):
        if not self.enabled:
            raise DataFetchError("AStockDataFetcher is disabled")
        return super()._fetch_raw_data(stock_code, start_date, end_date)

    def get_realtime_quote(self, stock_code: str) -> Optional[UnifiedRealtimeQuote]:
        if not self.enabled:
            return None

        code = normalize_stock_code(stock_code)
        symbol = _to_tencent_symbol(code)
        if not symbol:
            return None

        breaker = get_realtime_circuit_breaker()
        source_key = "a_stock_data_tencent"
        if not breaker.is_available(source_key):
            logger.info("[a-stock-data] realtime quote source is in circuit cooldown")
            return None

        started = time.time()
        url = f"http://{_TENCENT_REALTIME_ENDPOINT}={symbol}"
        try:
            response = requests.get(
                url,
                headers={
                    "Referer": "http://finance.qq.com",
                    "User-Agent": random.choice(_USER_AGENTS),
                },
                timeout=self.realtime_timeout_seconds,
            )
            response.encoding = "gbk"
            elapsed = time.time() - started
            if response.status_code != 200:
                breaker.record_failure(source_key, f"HTTP {response.status_code}")
                logger.info(
                    "[a-stock-data] Tencent quote failed for %s: HTTP %s elapsed=%.2fs",
                    code,
                    response.status_code,
                    elapsed,
                )
                return None

            content = response.text.strip()
            if not content or '=""' in content:
                breaker.record_failure(source_key, "empty quote payload")
                return None

            data_start = content.find('"')
            data_end = content.rfind('"')
            if data_start == -1 or data_end <= data_start:
                breaker.record_failure(source_key, "malformed quote payload")
                return None

            fields = content[data_start + 1:data_end].split("~")
            if len(fields) < 45:
                breaker.record_failure(source_key, f"insufficient fields: {len(fields)}")
                return None

            breaker.record_success(source_key)
            quote = UnifiedRealtimeQuote(
                code=code,
                name=fields[1] if len(fields) > 1 else "",
                source=RealtimeSource.A_STOCK_DATA,
                provider_timestamp=_parse_tencent_timestamp(fields),
                price=safe_float(fields[3]),
                change_pct=safe_float(fields[32]) if len(fields) > 32 else None,
                change_amount=safe_float(fields[31]) if len(fields) > 31 else None,
                volume=_normalize_tencent_volume(fields),
                amount=_parse_tencent_amount(fields),
                open_price=safe_float(fields[5]) if len(fields) > 5 else None,
                high=safe_float(fields[33]) if len(fields) > 33 else None,
                low=safe_float(fields[34]) if len(fields) > 34 else None,
                pre_close=safe_float(fields[4]) if len(fields) > 4 else None,
                turnover_rate=safe_float(fields[38]) if len(fields) > 38 else None,
                amplitude=safe_float(fields[43]) if len(fields) > 43 else None,
                pe_ratio=safe_float(fields[39]) if len(fields) > 39 else None,
                pb_ratio=safe_float(fields[46]) if len(fields) > 46 else None,
                volume_ratio=safe_float(fields[49]) if len(fields) > 49 else None,
                circ_mv=(
                    safe_float(fields[44]) * 100000000
                    if len(fields) > 44 and safe_float(fields[44]) is not None
                    else None
                ),
                total_mv=(
                    safe_float(fields[45]) * 100000000
                    if len(fields) > 45 and safe_float(fields[45]) is not None
                    else None
                ),
            )
            logger.info(
                "[a-stock-data] Tencent quote success for %s %s: price=%s pct=%s elapsed=%.2fs",
                code,
                quote.name,
                quote.price,
                quote.change_pct,
                elapsed,
            )
            return quote
        except Exception as exc:
            elapsed = time.time() - started
            breaker.record_failure(source_key, str(exc))
            logger.info(
                "[a-stock-data] Tencent quote error for %s: %s elapsed=%.2fs",
                code,
                exc,
                elapsed,
            )
            return None
