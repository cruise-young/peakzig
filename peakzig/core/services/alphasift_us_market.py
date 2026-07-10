# -*- coding: utf-8 -*-
"""US market close context used by plutus screening."""

from __future__ import annotations

import inspect
import logging
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from peakzig.providers.us_index_mapping import get_us_index_yf_symbol

logger = logging.getLogger(__name__)

DSA_US_MARKET_CLOSE_CACHE_TTL_SECONDS = 30 * 60
DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS = 12.0
DSA_US_MARKET_CLOSE_SYMBOLS = (
    ("SPX", "标普500"),
    ("IXIC", "纳斯达克综合"),
    ("NDX", "纳斯达克100"),
    ("QQQ", "纳指100ETF"),
    ("SOXX", "费半ETF"),
    ("VIX", "VIX恐慌指数"),
)

_DSA_US_MARKET_CLOSE_LOCK = threading.RLock()
_DSA_US_MARKET_CLOSE_CACHE: Dict[str, Any] = {"ts": 0.0, "payload": None}


def get_dsa_us_market_close_context(*, force_refresh: bool = False) -> Dict[str, Any]:
    """Return a cached, best-effort US close snapshot with bounded yfinance calls."""
    if _env_text(os.getenv("DSA_US_MARKET_CLOSE_ENABLED", "true")).lower() in {"0", "false", "no", "off"}:
        return {
            "enabled": False,
            "status": "disabled",
            "summary": "美股收盘参考已关闭。",
            "indices": [],
            "warnings": ["DSA_US_MARKET_CLOSE_ENABLED=false"],
        }

    now_ts = time.time()
    with _DSA_US_MARKET_CLOSE_LOCK:
        cached = _DSA_US_MARKET_CLOSE_CACHE.get("payload")
        cached_ts = _safe_float(_DSA_US_MARKET_CLOSE_CACHE.get("ts")) or 0.0
        if not force_refresh and isinstance(cached, dict) and now_ts - cached_ts < DSA_US_MARKET_CLOSE_CACHE_TTL_SECONDS:
            return cached
        stale_cached = dict(cached) if isinstance(cached, dict) else None

    timeout_seconds = _safe_float(os.getenv("DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS")) or DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS
    timeout_seconds = max(1.0, timeout_seconds)
    try:
        payload = _fetch_dsa_us_market_close_context(timeout_seconds=timeout_seconds)
        if stale_cached and payload.get("status") == "failed":
            failed_warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
            payload = _dsa_us_market_close_fallback(_env_text(payload.get("summary")) or "美股收盘数据暂不可用", stale_cached=stale_cached)
            payload["warnings"] = _dedupe_strings([*payload.get("warnings", []), *failed_warnings])[:6]
    except TimeoutError:
        payload = _dsa_us_market_close_fallback(
            f"美股收盘数据获取超时（>{_dsa_format_number(timeout_seconds, 0)}s）",
            stale_cached=stale_cached,
        )
    except Exception as exc:  # noqa: BLE001
        payload = _dsa_us_market_close_fallback(
            f"美股收盘数据获取失败：{exc}",
            stale_cached=stale_cached,
        )

    with _DSA_US_MARKET_CLOSE_LOCK:
        _DSA_US_MARKET_CLOSE_CACHE["ts"] = time.time()
        _DSA_US_MARKET_CLOSE_CACHE["payload"] = payload
    return payload


def clear_dsa_us_market_close_cache() -> None:
    """Clear the in-process US market close cache for tests and diagnostics."""
    with _DSA_US_MARKET_CLOSE_LOCK:
        _DSA_US_MARKET_CLOSE_CACHE["ts"] = 0.0
        _DSA_US_MARKET_CLOSE_CACHE["payload"] = None


def _fetch_dsa_us_market_close_context(*, timeout_seconds: float) -> Dict[str, Any]:
    indices: List[Dict[str, Any]] = []
    warnings: List[str] = []
    symbols = _dsa_us_market_close_symbols()
    deadline_ts = time.monotonic() + max(1.0, timeout_seconds)
    per_symbol_timeout = max(0.5, timeout_seconds / max(len(symbols), 1))

    for symbol, name in symbols:
        remaining = deadline_ts - time.monotonic()
        if remaining <= 0.2:
            warnings.append("us_market_close: timeout budget exhausted")
            break
        try:
            item = _fetch_dsa_us_market_close_item(
                symbol=symbol,
                name=name,
                timeout_seconds=min(remaining, per_symbol_timeout),
            )
            if item:
                indices.append(item)
            else:
                warnings.append(f"{symbol}: empty")
        except TimeoutError as exc:
            warnings.append(f"{symbol}: {exc}")
            if deadline_ts - time.monotonic() <= 0.2:
                break
        except Exception as exc:  # noqa: BLE001 - external market context must be best-effort.
            warnings.append(f"{symbol}: {exc}")

    if deadline_ts - time.monotonic() <= 0 and not indices:
        raise TimeoutError("美股收盘数据获取超时")

    if not indices:
        return _dsa_us_market_close_unavailable("美股收盘数据暂不可用", warnings=warnings)

    payload = _summarize_dsa_us_market_close(indices, warnings=warnings)
    return _remove_non_finite_json_values(payload)


def _dsa_us_market_close_symbols() -> List[Tuple[str, str]]:
    configured = _env_text(os.getenv("DSA_US_MARKET_CLOSE_SYMBOLS"))
    if not configured:
        return list(DSA_US_MARKET_CLOSE_SYMBOLS)
    symbols: List[Tuple[str, str]] = []
    for item in re.split(r"[,;，；]+", configured):
        text = item.strip()
        if not text:
            continue
        if ":" in text:
            symbol, name = text.split(":", 1)
        else:
            symbol, name = text, text
        symbol = symbol.strip().upper()
        name = name.strip() or symbol
        if symbol:
            symbols.append((symbol, name))
    return symbols or list(DSA_US_MARKET_CLOSE_SYMBOLS)


def _fetch_dsa_us_market_close_item(*, symbol: str, name: str, timeout_seconds: float) -> Dict[str, Any]:
    yf_symbol, mapped_name = get_us_index_yf_symbol(symbol)
    yf_symbol = yf_symbol or symbol
    display_name = name or mapped_name or symbol
    df = _download_yfinance_history(yf_symbol, timeout_seconds=timeout_seconds)
    if df is None or getattr(df, "empty", True):
        raise RuntimeError("daily data empty")

    close_series = _history_series(df, "Close", yf_symbol)
    if close_series is None:
        close_series = _history_series(df, "Adj Close", yf_symbol)
    if close_series is None:
        raise RuntimeError("close column missing")
    close_series = close_series.dropna()
    if close_series.empty:
        raise RuntimeError("close series empty")

    last_index = close_series.index[-1]
    close = _safe_float(close_series.iloc[-1])
    prev_close = _safe_float(close_series.iloc[-2]) if len(close_series) >= 2 else None
    change_pct = (close / prev_close - 1) * 100 if close is not None and prev_close not in (None, 0) else None

    return {
        "symbol": symbol,
        "name": display_name,
        "date": _format_history_date(last_index),
        "close": close,
        "prev_close": prev_close,
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "source": "YfinanceFetcher",
    }


def _download_yfinance_history(yf_symbol: str, *, timeout_seconds: float) -> pd.DataFrame:
    import yfinance as yf

    kwargs: Dict[str, Any] = {
        "tickers": yf_symbol,
        "period": "10d",
        "interval": "1d",
        "progress": False,
        "auto_adjust": True,
        "threads": False,
    }
    try:
        parameters = inspect.signature(yf.download).parameters
        supports_timeout = "timeout" in parameters or any(param.kind == param.VAR_KEYWORD for param in parameters.values())
    except (TypeError, ValueError):
        supports_timeout = True
    if supports_timeout:
        kwargs["timeout"] = max(0.5, float(timeout_seconds))

    started_at = time.monotonic()
    df = yf.download(**kwargs)
    elapsed = time.monotonic() - started_at
    if elapsed > max(0.5, float(timeout_seconds)) + 0.5:
        logger.warning(
            "[AlphaSift US close] yfinance call exceeded requested timeout: symbol=%s elapsed=%.2fs timeout=%.2fs",
            yf_symbol,
            elapsed,
            timeout_seconds,
        )
    return df


def _history_series(df: pd.DataFrame, field: str, yf_symbol: str) -> Optional[pd.Series]:
    if field in df.columns:
        series = df[field]
        return series if isinstance(series, pd.Series) else None

    if isinstance(df.columns, pd.MultiIndex):
        try:
            if field in df.columns.get_level_values(0):
                frame = df[field]
                if isinstance(frame, pd.Series):
                    return frame
                if yf_symbol in frame.columns:
                    return frame[yf_symbol]
                if len(frame.columns) > 0:
                    return frame.iloc[:, 0]
        except Exception:  # noqa: BLE001
            return None
    return None


def _format_history_date(value: Any) -> str:
    try:
        if hasattr(value, "date"):
            return str(value.date())
    except Exception:  # noqa: BLE001
        pass
    return str(value)[:10] if value is not None else ""


def _summarize_dsa_us_market_close(indices: List[Dict[str, Any]], *, warnings: List[str]) -> Dict[str, Any]:
    by_symbol = {str(item.get("symbol") or "").upper(): item for item in indices}
    spx = _safe_float((by_symbol.get("SPX") or {}).get("change_pct"))
    ixic = _safe_float((by_symbol.get("IXIC") or {}).get("change_pct"))
    ndx = _safe_float((by_symbol.get("NDX") or {}).get("change_pct"))
    qqq = _safe_float((by_symbol.get("QQQ") or {}).get("change_pct"))
    soxx = _safe_float((by_symbol.get("SOXX") or {}).get("change_pct"))
    vix = _safe_float((by_symbol.get("VIX") or {}).get("change_pct"))
    growth_values = [value for value in (ixic, ndx, qqq, soxx) if value is not None]
    growth_avg = sum(growth_values) / len(growth_values) if growth_values else None

    risk_penalty = 0.0
    broad_adjustment = 0.0
    tech_adjustment = 0.0
    if spx is not None:
        broad_adjustment += 1.5 if spx >= 0.5 else -1.5 if spx <= -0.8 else 0.0
    if growth_avg is not None:
        tech_adjustment += 4.0 if growth_avg >= 1.0 else 2.0 if growth_avg >= 0.35 else -4.0 if growth_avg <= -1.2 else -2.0 if growth_avg <= -0.45 else 0.0
    if soxx is not None:
        tech_adjustment += 2.0 if soxx >= 1.2 else -2.5 if soxx <= -1.5 else 0.0
    if vix is not None:
        if vix >= 8.0:
            risk_penalty += 5.0
            broad_adjustment -= 1.0
            tech_adjustment -= 1.5
        elif vix <= -5.0:
            broad_adjustment += 0.5
            tech_adjustment += 0.5

    if (growth_avg is not None and growth_avg >= 0.7 and (spx is None or spx >= -0.2) and (vix is None or vix < 6.0)):
        bias = "risk_on"
        label = "外围偏暖"
    elif (growth_avg is not None and growth_avg <= -0.7) or (spx is not None and spx <= -1.0) or (vix is not None and vix >= 8.0):
        bias = "risk_off"
        label = "外围偏弱"
    elif growth_avg is None and spx is None:
        bias = "unknown"
        label = "外围缺口"
    else:
        bias = "mixed"
        label = "外围分化"

    summary_items = []
    for symbol in ("SPX", "IXIC", "NDX", "SOXX", "VIX"):
        item = by_symbol.get(symbol)
        if not item:
            continue
        summary_items.append(f"{item.get('name') or symbol} {_dsa_signed_pct(item.get('change_pct'))}")
    summary = f"美股收盘{label}：{'，'.join(summary_items[:5]) or '暂无核心指数'}"
    return {
        "enabled": True,
        "status": "available" if len(indices) >= 3 else "partial",
        "generated_at": _utc_now_iso(),
        "bias": bias,
        "label": label,
        "summary": summary,
        "growth_change_pct": round(growth_avg, 2) if growth_avg is not None else None,
        "broad_change_pct": round(spx, 2) if spx is not None else None,
        "score_adjustment": round(max(-5.0, min(5.0, broad_adjustment)), 2),
        "technology_score_adjustment": round(max(-7.0, min(7.0, tech_adjustment)), 2),
        "risk_penalty": round(max(0.0, min(8.0, risk_penalty)), 2),
        "indices": indices,
        "warnings": _dedupe_strings(warnings)[:6],
    }


def _dsa_us_market_close_fallback(message: str, *, stale_cached: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if isinstance(stale_cached, dict) and stale_cached:
        payload = dict(stale_cached)
        warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
        payload["warnings"] = _dedupe_strings([*warnings, message])[:6]
        payload["stale"] = True
        payload["cache_warning"] = message
        return payload
    return _dsa_us_market_close_unavailable(message)


def _dsa_us_market_close_unavailable(message: str, *, warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "enabled": True,
        "status": "failed",
        "generated_at": _utc_now_iso(),
        "bias": "unknown",
        "label": "外围缺口",
        "summary": message,
        "score_adjustment": 0.0,
        "technology_score_adjustment": 0.0,
        "risk_penalty": 0.0,
        "indices": [],
        "warnings": _dedupe_strings(warnings or [message])[:6],
    }


def _dsa_signed_pct(value: Any) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    sign = "+" if numeric > 0 else ""
    return f"{sign}{_dsa_format_number(numeric)}%"


def _dsa_format_number(value: Any, digits: int = 2) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    text = f"{numeric:.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _env_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _dedupe_strings(values: List[Any]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        text = _env_text(value)
        if not text or text in seen:
            continue
        result.append(text)
        seen.add(text)
    return result


def _remove_non_finite_json_values(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _remove_non_finite_json_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_remove_non_finite_json_values(item) for item in value]
    return value


__all__ = [
    "clear_dsa_us_market_close_cache",
    "get_dsa_us_market_close_context",
]
