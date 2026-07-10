# -*- coding: utf-8 -*-
"""AlphaSift service facade and DSA runtime bridge."""

from __future__ import annotations

import importlib
import hashlib
import inspect
import json
import logging
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from peakzig.core.auth import COOKIE_NAME, is_auth_enabled, refresh_auth_state, verify_session
from peakzig.core.config import Config, DEFAULT_ALPHASIFT_INSTALL_SPEC, get_configured_llm_models
from peakzig.core.services.alphasift_us_market import get_dsa_us_market_close_context as _get_dsa_us_market_close_context

logger = logging.getLogger(__name__)

ALPHASIFT_DSA_ADAPTER_MODULE = "alphasift.dsa_adapter"
ALPHASIFT_EXPECTED_MISSING_MODULES = frozenset({"alphasift", ALPHASIFT_DSA_ADAPTER_MODULE})
ALLOWED_ALPHASIFT_INSTALL_SPECS = frozenset({DEFAULT_ALPHASIFT_INSTALL_SPEC})
_ALPHASIFT_INSTALL_LOCK = threading.RLock()
ALPHASIFT_MANAGED_LITELLM_PROVIDERS = frozenset({"gemini", "vertex_ai", "anthropic", "openai", "deepseek"})
_ALPHASIFT_RUNTIME_ENV_LOCK = threading.RLock()
DSA_ENRICHMENT_MAX_CANDIDATES = 5
DSA_PRE_RANK_CONTEXT_MAX_CANDIDATES = 3
DSA_ALPHASIFT_LLM_CANDIDATE_MULTIPLIER = 2
DSA_ALPHASIFT_LLM_MAX_CANDIDATES = 12
DSA_SCREEN_REVIEW_POOL_MULTIPLIER = 3
DSA_SCREEN_STRATEGY_NAME = "peakzig 三轮复核策略"
DSA_SCREEN_REVIEW_ROUNDS = 3
DSA_SCREEN_MAX_PORTFOLIO_EXPOSURE_PCT = 75.0
DSA_ANALYZE_STOCK_SKILL_ID = "analyze-stock"
DSA_BAIHEHUA_STRATEGY_ID = "baihehua"
DSA_BAIHEHUA_STRATEGY_NAME = "百合花"
DSA_BAIHEHUA_ADAPTER_STRATEGY = "capital_heat"
DSA_BAIHEHUA_STRATEGY_ALIASES = frozenset({DSA_BAIHEHUA_STRATEGY_ID, DSA_BAIHEHUA_STRATEGY_NAME})
DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ID = "etf_three_day_rebound"
DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME = "ETF 三连跌尾盘修复"
DSA_ETF_THREE_DAY_REBOUND_ADAPTER_STRATEGY = "oversold_reversal"
DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ALIASES = frozenset(
    {
        DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ID,
        DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME,
        "ETF三连跌",
        "ETF修复",
        "ETF尾盘低吸",
        "ETF均值回归",
    }
)
DSA_ON_EXCHANGE_ETF_PREFIXES = ("51", "52", "56", "58", "15", "16", "18")
DSA_ETF_REBOUND_MIN_AMOUNT = 100_000_000.0
DSA_ETF_REBOUND_SEED_UNIVERSE: Tuple[Tuple[str, str, str], ...] = (
    ("510300", "沪深300ETF", "宽基ETF"),
    ("510500", "中证500ETF", "宽基ETF"),
    ("510050", "上证50ETF", "宽基ETF"),
    ("159915", "创业板ETF", "宽基ETF"),
    ("588000", "科创50ETF", "宽基ETF"),
    ("512480", "半导体ETF", "半导体ETF"),
    ("512760", "芯片ETF", "半导体ETF"),
    ("159995", "芯片ETF", "半导体ETF"),
    ("515880", "通信ETF", "通信ETF"),
    ("512880", "证券ETF", "证券ETF"),
    ("512660", "军工ETF", "军工ETF"),
    ("512010", "医药ETF", "医药ETF"),
    ("512170", "医疗ETF", "医疗ETF"),
    ("159928", "消费ETF", "消费ETF"),
    ("512800", "银行ETF", "金融ETF"),
    ("515790", "光伏ETF", "新能源ETF"),
)
DSAScreenProgressCallback = Callable[[int, str], None]
DSA_BAIHEHUA_THEME_KEYWORDS = (
    "光刻",
    "半导体",
    "芯片",
    "新材料",
    "电子化学",
    "面板",
    "oled",
    "颜料",
    "涂料",
    "油墨",
    "锂电",
    "电池",
    "国产替代",
)
DSA_ALPHASIFT_DAILY_FETCH_RETRIES = 3
DSA_ALPHASIFT_SNAPSHOT_SOURCE_PRIORITY = "sina,efinance,akshare_em,em_datacenter"
DSA_ALPHASIFT_SNAPSHOT_SOURCE_PRIORITY_WITH_TUSHARE = "tushare,sina,efinance,akshare_em,em_datacenter"
DSA_ALPHASIFT_CANDIDATE_CONTEXT_PROVIDERS = "news,fund_flow,announcement,quote"
DSA_ALPHASIFT_DATA_DIR = Path("data") / "alphasift"
DSA_ALPHASIFT_HOTSPOT_CACHE_PATH = DSA_ALPHASIFT_DATA_DIR / "hotspots.json"
DSA_ALPHASIFT_HOTSPOT_HISTORY_PATH = DSA_ALPHASIFT_DATA_DIR / "hotspot.history.jsonl"
DSA_ALPHASIFT_MIN_HOTSPOT_CACHE_COUNT = 3
DSA_ALPHASIFT_HOTSPOT_DETAIL_CACHE_TTL_SECONDS = 30 * 60
DSA_ALPHASIFT_HOTSPOT_EVENT_SUMMARY_MAX_CHARS = 90
DSA_ALPHASIFT_HOTSPOT_PREFETCH_DETAIL_COUNT = 8
DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE = "eastmoney_hotspot_unavailable"


def _emit_dsa_screen_progress(
    progress_callback: Optional[DSAScreenProgressCallback],
    progress: int,
    message: str,
) -> None:
    """Best-effort progress reporting for long-running AlphaSift screening."""
    if progress_callback is None:
        return
    try:
        progress_callback(max(0, min(99, int(progress))), message)
    except Exception as exc:  # noqa: BLE001
        logger.debug("AlphaSift progress callback failed: %s", exc)


DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_MESSAGE = "热点源连接中断，暂无可用缓存。"
DSA_ALPHASIFT_HOTSPOT_CONNECTIVITY_ERROR_MARKERS = (
    "remote disconnected",
    "remote end closed connection",
    "connection aborted",
    "connection reset",
    "connection refused",
    "connection timed out",
    "read timed out",
    "connecttimeout",
    "readtimeout",
    "max retries exceeded",
    "chunkedencodingerror",
    "protocolerror",
    "incompleteread",
)
_DSA_FETCHER_MANAGER_LOCK = threading.RLock()
_DSA_FETCHER_MANAGER: Any = None
_FUNDAMENTAL_BLOCKS = ("valuation", "growth", "earnings", "institution", "capital_flow", "boards")
_ALPHASIFT_LITELLM_COMPLETION_ROUTES: ContextVar[Optional[Tuple[Dict[str, Any], ...]]] = ContextVar(
    "alphasift_litellm_completion_routes",
    default=None,
)
_ALPHASIFT_LITELLM_COMPLETION_ATTR = "_alphasift_litellm_completion_bridge"
_ALPHASIFT_LITELLM_COMPLETION_LOCK = threading.Lock()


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


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _resolve_alphasift_data_dir() -> Path:
    configured = _env_text(os.getenv("ALPHASIFT_DATA_DIR"))
    if configured:
        return Path(configured)
    return DSA_ALPHASIFT_DATA_DIR


def _alphasift_hotspot_cache_path() -> Path:
    if _env_text(os.getenv("ALPHASIFT_DATA_DIR")):
        return _resolve_alphasift_data_dir() / "hotspots.json"
    return DSA_ALPHASIFT_HOTSPOT_CACHE_PATH


def _alphasift_hotspot_history_path() -> Path:
    if _env_text(os.getenv("ALPHASIFT_DATA_DIR")):
        return _resolve_alphasift_data_dir() / "hotspot.history.jsonl"
    return DSA_ALPHASIFT_HOTSPOT_HISTORY_PATH


def _alphasift_hotspot_detail_cache_dir() -> Path:
    return _resolve_alphasift_data_dir() / "hotspot_details"


def _alphasift_hotspot_detail_cache_path(*, provider: str, topic: str) -> Path:
    provider_text = re.sub(r"[^A-Za-z0-9_.-]+", "_", _env_text(provider) or "akshare")
    digest = hashlib.sha1(f"{provider_text}\0{_env_text(topic)}".encode("utf-8")).hexdigest()
    return _alphasift_hotspot_detail_cache_dir() / f"{provider_text}.{digest}.json"


def _parse_cache_datetime(value: Any) -> Optional[datetime]:
    text = _env_text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_alphasift_hotspot_detail_cache(
    *,
    provider: str,
    topic: str,
    allow_stale: bool = False,
) -> Optional[Dict[str, Any]]:
    cache_path = _alphasift_hotspot_detail_cache_path(provider=provider, topic=topic)
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.warning("Failed to read AlphaSift hotspot detail cache from %s: %s", cache_path, exc)
        return None

    payload = raw.get("payload") if isinstance(raw, dict) else None
    if not isinstance(payload, dict):
        return None
    cached_at = raw.get("cached_at") or payload.get("cached_at")
    cached_dt = _parse_cache_datetime(cached_at)
    if cached_dt is None:
        return None
    age_seconds = max(0.0, (datetime.now(timezone.utc) - cached_dt).total_seconds())
    stale = age_seconds > DSA_ALPHASIFT_HOTSPOT_DETAIL_CACHE_TTL_SECONDS
    if stale and not allow_stale:
        return None

    cached = _ensure_hotspot_detail_compat_fields(dict(payload))
    cached.update({
        "enabled": True,
        "provider": provider or cached.get("provider") or "akshare",
        "cache_used": True,
        "cached_at": cached_at,
        "stale": bool(cached.get("stale") or stale),
    })
    if stale:
        cached["fallback_used"] = True
        cached["stale_age_seconds"] = round(age_seconds, 1)
    return _remove_non_finite_json_values(cached)


def _write_alphasift_hotspot_detail_cache(*, provider: str, topic: str, payload: Dict[str, Any]) -> None:
    cache_path = _alphasift_hotspot_detail_cache_path(provider=provider, topic=topic)
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cleaned = _remove_non_finite_json_values(_ensure_hotspot_detail_compat_fields(dict(payload)))
        cached_at = _utc_now_iso()
        cache_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "provider": provider or cleaned.get("provider") or "akshare",
                    "topic": topic,
                    "cached_at": cached_at,
                    "payload": cleaned,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        logger.warning("Failed to write AlphaSift hotspot detail cache for %s: %s", topic, exc)


def _ensure_hotspot_detail_compat_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Keep old and new AlphaSift hotspot detail consumers on the same shape."""
    stocks = payload.get("stocks")
    leader_stocks = payload.get("leader_stocks")
    if not isinstance(stocks, list):
        stocks = []
    if not isinstance(leader_stocks, list) or not leader_stocks:
        nested_leader_stocks = _extract_nested_hotspot_leader_stocks(payload)
        leader_stocks = nested_leader_stocks or (leader_stocks if isinstance(leader_stocks, list) else [])
    if not stocks and leader_stocks:
        stocks = leader_stocks
    if not leader_stocks and stocks:
        leader_stocks = stocks
    payload["stocks"] = stocks
    payload["leader_stocks"] = leader_stocks
    payload["stock_count"] = len(stocks)
    return payload


def _extract_nested_hotspot_leader_stocks(payload: Dict[str, Any]) -> List[Any]:
    for key in ("summary_detail", "summary"):
        summary = payload.get(key)
        if not isinstance(summary, dict):
            continue
        leader_stocks = summary.get("leader_stocks")
        if isinstance(leader_stocks, list) and leader_stocks:
            return leader_stocks
    return []


def _load_alphasift_hotspot_cache(*, provider: str, top: int) -> Optional[Dict[str, Any]]:
    cache_path = _alphasift_hotspot_cache_path()
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except Exception as exc:
        logger.warning("Failed to read AlphaSift hotspot cache from %s: %s", cache_path, exc)
        return None

    payload = _normalize_alphasift_hotspot_cache_payload(raw)
    if not isinstance(payload, dict):
        return None
    hotspots = payload.get("hotspots")
    if not isinstance(hotspots, list) or not hotspots:
        return None

    top_count = max(1, min(int(top or 12), 50))
    if len(hotspots) < min(DSA_ALPHASIFT_MIN_HOTSPOT_CACHE_COUNT, top_count):
        logger.info(
            "Ignoring AlphaSift hotspot cache with too few rows: %s < %s",
            len(hotspots),
            min(DSA_ALPHASIFT_MIN_HOTSPOT_CACHE_COUNT, top_count),
        )
        return None

    selected = hotspots[:top_count]
    cached = dict(payload)
    cached.update({
        "enabled": True,
        "provider": provider or payload.get("provider") or "akshare",
        "hotspots": selected,
        "hotspot_count": len(selected),
        "cache_used": True,
        "cached_at": raw.get("cached_at") or payload.get("cached_at"),
    })
    cached["source_errors"] = list(cached.get("source_errors") or [])
    return _remove_non_finite_json_values(cached)


def _normalize_alphasift_hotspot_cache_payload(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    payload = raw.get("payload")
    if isinstance(payload, dict):
        return payload
    hotspots = raw.get("hotspots")
    if not isinstance(hotspots, list):
        return None
    metadata_raw = raw.get("metadata")
    metadata: Dict[str, Any] = metadata_raw if isinstance(metadata_raw, dict) else {}
    cached_at = raw.get("cached_at") or raw.get("generated_at") or metadata.get("generated_at")
    return {
        "enabled": True,
        "provider": _env_text(metadata.get("provider")) or "akshare",
        "provider_used": _env_text(metadata.get("provider_used")),
        "fallback_used": False,
        "cache_used": False,
        "cached_at": cached_at,
        "schema_version": raw.get("schema_version") or metadata.get("schema_version"),
        "source_errors": _list_text_values(raw.get("source_errors") or metadata.get("source_errors")),
        "stale": bool(raw.get("stale") or metadata.get("stale") or False),
        "stale_age_hours": raw.get("stale_age_hours") or metadata.get("stale_age_hours"),
        "hotspots": hotspots,
        "hotspot_count": len(hotspots),
    }


def _hotspot_route_has_external_event(route: Any) -> bool:
    if not isinstance(route, list):
        return False
    generated_sources = {"", "eastmoney_board_change", "fallback", "dsa_topic_catalyst", "ths_info"}
    for item in route:
        if not isinstance(item, dict):
            continue
        source = _env_text(item.get("source"))
        if source and source not in generated_sources:
            return True
    return False


def _has_configured_hotspot_news_source(config: Config) -> bool:
    fields = (
        "bocha_api_keys",
        "tavily_api_keys",
        "anspire_api_keys",
        "brave_api_keys",
        "serpapi_api_keys",
        "minimax_api_keys",
        "searxng_base_urls",
    )
    return any(bool(getattr(config, field, None)) for field in fields)


def _build_hotspot_event_routes_from_search(topic: str, config: Config) -> List[Dict[str, Any]]:
    topic_text = _env_text(topic)
    if not topic_text or not _has_configured_hotspot_news_source(config):
        return []
    try:
        from peakzig.core.search_service import SearchService

        service = SearchService(
            bocha_keys=getattr(config, "bocha_api_keys", None),
            tavily_keys=getattr(config, "tavily_api_keys", None),
            anspire_keys=getattr(config, "anspire_api_keys", None),
            brave_keys=getattr(config, "brave_api_keys", None),
            serpapi_keys=getattr(config, "serpapi_api_keys", None),
            minimax_keys=getattr(config, "minimax_api_keys", None),
            searxng_base_urls=getattr(config, "searxng_base_urls", None),
            searxng_public_instances_enabled=False,
            news_max_age_days=int(getattr(config, "news_max_age_days", 3) or 3),
            news_strategy_profile=getattr(config, "news_strategy_profile", "short"),
        )
        response = service.search_stock_news(
            topic_text,
            topic_text,
            max_results=3,
            focus_keywords=[topic_text, "A股", "题材", "催化", "涨价"],
        )
    except Exception as exc:
        logger.info("AlphaSift hotspot event search skipped for %s: %s", topic_text, exc)
        return []

    if not bool(getattr(response, "success", False)):
        return []
    today = datetime.now().date().isoformat()
    event_parts: List[str] = []
    sources: List[str] = []
    first_url = ""
    first_date = ""
    first_published = ""
    for result in list(getattr(response, "results", []) or [])[:2]:
        title = _env_text(getattr(result, "title", ""))
        snippet = _env_text(getattr(result, "snippet", ""))
        if not title and not snippet:
            continue
        event_text = _compact_hotspot_news_text(title=title, snippet=snippet)
        if event_text:
            event_parts.append(event_text)
        published = _env_text(getattr(result, "published_date", ""))
        source = _env_text(getattr(result, "source", "")) or _env_text(getattr(response, "provider", "")) or "news_search"
        if source and source not in sources:
            sources.append(source)
        if not first_url:
            first_url = _env_text(getattr(result, "url", ""))
        if not first_date:
            first_date = _extract_date_text(published) or _extract_date_text(event_text)
        if not first_published:
            first_published = published
    if not event_parts:
        return []
    description = _summarize_hotspot_news_event(
        topic=topic_text,
        title="",
        snippet="；".join(event_parts),
        config=config,
    )
    date = first_date or _extract_date_text(description) or today
    return [{
        "title": "消息催化",
        "description": description,
        "source": ",".join(sources) if sources else "news_search",
        "date": date,
        "published_at": first_published or date,
        "url": first_url,
    }]


def _summarize_hotspot_news_event(*, topic: str, title: str, snippet: str, config: Config) -> str:
    compact_text = _compact_hotspot_news_text(title=title, snippet=snippet)
    llm_summary = _summarize_hotspot_news_event_with_llm(topic=topic, text=compact_text, config=config)
    if llm_summary:
        return _truncate_text(llm_summary, DSA_ALPHASIFT_HOTSPOT_EVENT_SUMMARY_MAX_CHARS)
    return _summarize_hotspot_news_event_locally(topic=topic, text=compact_text)


def _summarize_hotspot_news_event_locally(*, topic: str, text: str) -> str:
    cleaned = _strip_hotspot_news_noise(text)
    if not cleaned:
        return ""
    catalyst = _extract_hotspot_catalyst_phrase(cleaned)
    impacts = _extract_hotspot_impact_phrases(cleaned)
    if catalyst and impacts:
        summary = f"{catalyst}，带动{impacts}发酵。"
    elif catalyst:
        summary = f"{catalyst}，市场关注{topic}相关产业链机会。"
    else:
        summary = _first_meaningful_hotspot_sentence(cleaned)
    summary = _truncate_text(summary, DSA_ALPHASIFT_HOTSPOT_EVENT_SUMMARY_MAX_CHARS).rstrip(".。…")
    return _truncate_text(f"{summary}。", DSA_ALPHASIFT_HOTSPOT_EVENT_SUMMARY_MAX_CHARS)


def _strip_hotspot_news_noise(text: str) -> str:
    cleaned = _normalize_inline_text(text)
    cleaned = re.sub(r"【[^】]{1,24}】", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]{1,24}\]", " ", cleaned)
    cleaned = re.sub(r"\b20\d{2}[-/.年]\d{1,2}[-/.月]\d{1,2}[日号]?\b", " ", cleaned)
    cleaned = re.sub(r"\b\d{1,2}:\d{2}\b", " ", cleaned)
    cleaned = re.sub(r"\([^)]{0,18}\d+\.\d+[^)]{0,18}\)", " ", cleaned)
    cleaned = re.sub(r"（[^）]{0,18}\d+\.\d+[^）]{0,18}）", " ", cleaned)
    cleaned = re.sub(r"截至[^。；;]*", " ", cleaned)
    cleaned = re.sub(r"(建议关注|后续建议|风险提示|投资建议)[^。；;]*", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" ，,；;。.")


def _extract_hotspot_catalyst_phrase(text: str) -> str:
    patterns = (
        r"以[^，。；;]{1,12}代[^，。；;]{1,12}",
        r"[^，。；;]{1,18}(涨价|价格上行|供需偏紧|供应紧张|资源增储|订单增长|政策催化|出口管制|减产|并购重组|技术突破)[^，。；;]{0,24}",
        r"[^，。；;]{1,18}(替代|国产替代|需求增长|景气上行)[^，。；;]{0,24}",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return _normalize_inline_text(match.group(0)).strip(" ，,；;。.")
    return ""


def _extract_hotspot_impact_phrases(text: str) -> str:
    impacts: List[str] = []
    keyword_groups = (
        ("小金属", ("小金属", "钼", "钨", "锑", "锗", "铟")),
        ("有色金属", ("有色", "铜", "铝", "锌", "铅")),
        ("相关个股", ("涨停", "异动", "走强", "大涨", "拉升")),
        ("产业链", ("产业链", "上游", "下游", "材料", "资源")),
    )
    for label, keywords in keyword_groups:
        if any(keyword in text for keyword in keywords) and label not in impacts:
            impacts.append(label)
    return "、".join(impacts[:3])


def _first_meaningful_hotspot_sentence(text: str) -> str:
    sentences = [
        _normalize_inline_text(item).strip(" ，,；;。.")
        for item in re.split(r"[。！？!?；;]", text)
        if _normalize_inline_text(item)
    ]
    for sentence in sentences:
        if len(sentence) >= 8 and not re.search(r"(现价|成交额|涨跌幅|换手率|建议关注|截至)", sentence):
            return sentence
    return sentences[0] if sentences else text


def _compact_hotspot_news_text(*, title: str, snippet: str) -> str:
    title_text = _normalize_inline_text(title)
    snippet_text = _normalize_inline_text(snippet)
    if title_text and snippet_text.startswith(title_text):
        snippet_text = snippet_text[len(title_text):].lstrip(" ：:，,。;；")
    if title_text and snippet_text == title_text:
        snippet_text = ""
    text = "。".join(part for part in (title_text, snippet_text) if part)
    text = re.sub(r"(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}[日号]?)\s+\d{1,2}:\d{2}", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _normalize_inline_text(value: Any) -> str:
    text = _env_text(value)
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _truncate_text(text: str, max_chars: int) -> str:
    text = _normalize_inline_text(text)
    if len(text) <= max_chars:
        return text
    sentence_parts = re.split(r"(?<=[。！？!?；;])", text)
    summary = ""
    for part in sentence_parts:
        if not part:
            continue
        if len(summary) + len(part) > max_chars:
            break
        summary += part
    if summary:
        return summary.rstrip("，,；;：: ")[:max_chars].rstrip("，,；;：: ") + "..."
    return text[: max(0, max_chars - 3)].rstrip("，,；;：: ") + "..."


def _summarize_hotspot_news_event_with_llm(*, topic: str, text: str, config: Config) -> str:
    model, _fallback_models = _resolve_alphasift_llm_models(config)
    if not _env_text(model) or not text:
        return ""
    try:
        import litellm

        prompt = (
            "请把下面新闻压缩成一句 A 股热点题材催化摘要。"
            "要求：不超过 70 个中文字符，只保留事件、影响方向和相关链条；"
            "不要输出完整报道、股票价格流水、免责声明或投资建议。\n\n"
            f"题材：{topic}\n新闻：{text}"
        )
        with _alphasift_litellm_headers(config):
            response = litellm.completion(
                model=model,
                messages=[
                    {"role": "system", "content": "你是A股题材事件摘要助手，只输出一句短摘要。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=120,
                timeout=8,
            )
        return _clean_hotspot_llm_summary(_extract_litellm_message_content(response))
    except Exception as exc:
        logger.info("AlphaSift hotspot LLM event summary skipped for %s: %s", topic, exc)
        return ""


def _extract_litellm_message_content(response: Any) -> str:
    try:
        choices = response.get("choices") if isinstance(response, dict) else getattr(response, "choices", None)
        if choices:
            choice = choices[0]
            message = choice.get("message") if isinstance(choice, dict) else getattr(choice, "message", None)
            if isinstance(message, dict):
                return _env_text(message.get("content"))
            return _env_text(getattr(message, "content", ""))
    except Exception:
        return ""
    return ""


def _clean_hotspot_llm_summary(text: str) -> str:
    summary = _normalize_inline_text(text).strip(" 　\"'“”‘’")
    summary = re.sub(r"^(摘要|总结|消息催化|事件催化)\s*[:：]\s*", "", summary)
    return summary


def _extract_date_text(text: str) -> str:
    match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", text or "")
    if not match:
        return ""
    year, month, day = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def _hotspot_rows_are_thin(rows: List[Any], *, top: int) -> bool:
    if len(rows) < min(DSA_ALPHASIFT_MIN_HOTSPOT_CACHE_COUNT, max(1, top)):
        return True
    rich_count = 0
    metric_count = 0
    for item in rows:
        if not isinstance(item, dict):
            continue
        if item.get("change_pct") is not None or item.get("changePct") is not None:
            rich_count += 1
        if (
            item.get("trend_score") is not None
            or item.get("trendScore") is not None
            or item.get("persistence_score") is not None
            or item.get("persistenceScore") is not None
        ):
            metric_count += 1
    return rich_count == 0 or metric_count == 0


def _snake_to_camel(value: str) -> str:
    parts = value.split("_")
    return parts[0] + "".join(part[:1].upper() + part[1:] for part in parts[1:])


def _enrich_hotspot_rows_from_provider(rows: List[Any], provider: Any, *, top: int) -> List[Dict[str, Any]]:
    try:
        provider_rows = provider.hotspot_rows(top=max(top, len(rows), 30))
    except Exception as exc:
        logger.warning("AlphaSift hotspot metric enrichment failed: %s", exc)
        return [dict(item) if isinstance(item, dict) else item for item in rows]
    by_topic: Dict[str, Dict[str, Any]] = {}
    for item in provider_rows or []:
        if not isinstance(item, dict):
            continue
        topic = _env_text(item.get("topic") or item.get("name"))
        if topic:
            by_topic[topic] = item
        name = _env_text(item.get("name"))
        if name and "·" in name:
            by_topic[name.split("·")[-1].strip()] = item
    enriched: List[Dict[str, Any]] = []
    for raw in rows:
        if not isinstance(raw, dict):
            enriched.append(raw)
            continue
        item = dict(raw)
        topic = _env_text(item.get("topic") or item.get("name"))
        provider_item = by_topic.get(topic)
        if not provider_item:
            enriched.append(item)
            continue
        for key in (
            "change_pct",
            "heat_score",
            "trend_score",
            "persistence_score",
            "observations",
            "stage",
            "state",
            "sample_stock_count",
            "leaders",
            "theme_group",
        ):
            camel_key = _snake_to_camel(key)
            if item.get(key) in (None, "", [], {}) and item.get(camel_key) in (None, "", [], {}):
                value = provider_item.get(key)
                if value not in (None, "", [], {}):
                    item[key] = value
        if item.get("name") in (None, "", topic):
            item["name"] = provider_item.get("name") or topic
        enriched.append(item)
    return enriched


def _write_alphasift_hotspot_cache(payload: Dict[str, Any]) -> None:
    cache_path = _alphasift_hotspot_cache_path()
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cached_at = _utc_now_iso()
        cache_payload = dict(payload)
        cache_payload["cache_used"] = False
        cache_payload["cached_at"] = cached_at
        cache_path.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "generated_at": cached_at,
                    "cached_at": cached_at,
                    "metadata": {
                        "schema_version": 2,
                        "asset_type": "hotspot_cache",
                        "provider": cache_payload.get("provider"),
                        "provider_used": cache_payload.get("provider_used"),
                        "row_count": len(cache_payload.get("hotspots") or []),
                        "source_errors": _list_text_values(cache_payload.get("source_errors")),
                    },
                    "hotspots": cache_payload.get("hotspots") or [],
                    "payload": cache_payload,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        logger.warning("Failed to write AlphaSift hotspot cache to %s: %s", cache_path, exc)


def _hotspot_topic_from_row(row: Any) -> str:
    if not isinstance(row, dict):
        return ""
    return _env_text(row.get("topic") or row.get("name") or row.get("canonical_topic"))


def _attach_cached_hotspot_details(
    payload: Dict[str, Any],
    *,
    provider: str,
    top: int,
) -> Dict[str, Any]:
    rows = payload.get("hotspots")
    if not isinstance(rows, list) or not rows:
        return payload
    details = dict(payload.get("details") if isinstance(payload.get("details"), dict) else {})
    for row in rows[:max(0, min(int(top or 0), DSA_ALPHASIFT_HOTSPOT_PREFETCH_DETAIL_COUNT))]:
        topic = _hotspot_topic_from_row(row)
        if not topic or topic in details:
            continue
        cached = _load_alphasift_hotspot_detail_cache(provider=provider, topic=topic)
        if cached is not None:
            details[topic] = cached
    if details:
        attached = dict(payload)
        attached["details"] = _remove_non_finite_json_values(details)
        return attached
    return payload


def _empty_alphasift_hotspot_payload(
    *,
    provider: str,
    provider_used: str = "",
    source_errors: Optional[List[str]] = None,
    message: str = "",
) -> Dict[str, Any]:
    return {
        "enabled": True,
        "provider": provider,
        "provider_used": provider_used,
        "fallback_used": False,
        "cache_used": False,
        "cached_at": None,
        "source_errors": list(source_errors or []),
        "stale": False,
        "stale_age_hours": None,
        "hotspots": [],
        "hotspot_count": 0,
        "message": message,
    }


def _is_known_eastmoney_hotspot_connectivity_error(exc: BaseException) -> bool:
    retryable_types: List[Any] = [ConnectionError, TimeoutError]
    try:
        import requests

        retryable_types.extend(
            [
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
                requests.exceptions.ChunkedEncodingError,
            ]
        )
    except Exception:
        pass
    try:
        import http.client

        retryable_types.extend([http.client.RemoteDisconnected, http.client.IncompleteRead])
    except Exception:
        pass
    try:
        import urllib3.exceptions

        retryable_types.extend(
            [
                urllib3.exceptions.ProtocolError,
                urllib3.exceptions.MaxRetryError,
                urllib3.exceptions.ReadTimeoutError,
                urllib3.exceptions.ConnectTimeoutError,
            ]
        )
    except Exception:
        pass

    retryable_tuple = tuple(retryable_types)
    pending: List[BaseException] = [exc]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        current_id = id(current)
        if current_id in seen:
            continue
        seen.add(current_id)
        if isinstance(current, retryable_tuple):
            return True
        message = f"{current.__class__.__name__}: {current}".lower()
        if any(marker in message for marker in DSA_ALPHASIFT_HOTSPOT_CONNECTIVITY_ERROR_MARKERS):
            return True
        cause = getattr(current, "__cause__", None)
        context = getattr(current, "__context__", None)
        if isinstance(cause, BaseException):
            pending.append(cause)
        if isinstance(context, BaseException):
            pending.append(context)
    return False


def _should_return_eastmoney_hotspot_unavailable(provider_arg: Any, exc: BaseException) -> bool:
    return isinstance(provider_arg, DsaEastMoneyHotspotProvider) and _is_known_eastmoney_hotspot_connectivity_error(exc)


def _has_degraded_eastmoney_hotspot_failure(provider_arg: Any, source_errors: List[str]) -> bool:
    if not isinstance(provider_arg, DsaEastMoneyHotspotProvider):
        return False
    for source_error in source_errors:
        if source_error == DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE:
            return True
        if _is_known_eastmoney_hotspot_connectivity_error(RuntimeError(source_error)):
            return True
    return False


class AlphaSiftStrategyResponse(BaseModel):
    id: str
    name: str = ""
    title: str = ""
    description: str = ""
    category: str = ""
    tag: str = ""
    tags: List[str] = Field(default_factory=list)
    market_scope: List[str] = Field(default_factory=list)
    market: str = ""


class AlphaSiftService:
    """Coordinate AlphaSift calls with DSA-owned runtime capabilities."""

    def __init__(self, config: Config):
        self.config = config

    def status(self) -> Dict[str, Any]:
        adapter_status, available, diagnostics = _get_alphasift_status_snapshot()
        payload = {
            "enabled": bool(self.config.alphasift_enabled),
            "available": available,
            "install_spec_is_default": _is_default_alphasift_install_spec(self.config.alphasift_install_spec),
            "contract_version": adapter_status.get("contract_version"),
            "version": adapter_status.get("version"),
            "strategy_count": adapter_status.get("strategy_count"),
        }
        source_health = _get_alphasift_source_health_snapshot()
        if source_health:
            payload["source_health"] = source_health
        if diagnostics:
            payload["diagnostics"] = diagnostics
        return payload

    def strategies(self) -> Dict[str, Any]:
        _ensure_alphasift_enabled(self.config)
        _ensure_alphasift_available_for_use()
        strategies = _list_strategies()
        return {
            "enabled": True,
            "strategies": strategies,
            "strategy_count": len(strategies),
        }

    def install(self, *, request: Request) -> Dict[str, Any]:
        _ensure_alphasift_install_access(request)
        _ensure_alphasift_enabled(self.config)
        return _install_alphasift(self.config)

    def hotspots(
        self,
        *,
        provider: str = "",
        top: int = 12,
        refresh: bool = False,
        include_details: bool = False,
    ) -> Dict[str, Any]:
        _ensure_alphasift_enabled(self.config)
        _ensure_alphasift_available_for_use()
        provider_name, provider_arg = _resolve_hotspot_provider(provider)
        top_count = max(1, min(int(top or 12), 50))
        if not refresh:
            cached = _load_alphasift_hotspot_cache(provider=provider_name, top=top_count)
            if cached is not None:
                return _attach_cached_hotspot_details(cached, provider=provider_name, top=top_count) if include_details else cached
            return _empty_alphasift_hotspot_payload(
                provider=provider_name,
                message="No cached AlphaSift hotspot snapshot. Click refresh to fetch live hotspots.",
            )

        hotspot_module = _import_alphasift_hotspot()
        discover_hotspots = _get_adapter_callable(
            hotspot_module,
            "discover_hotspots",
            "discover_hotspots() is not callable.",
        )

        try:
            with _alphasift_runtime_env(self.config):
                raw = discover_hotspots(
                    provider=provider_arg,
                    top=top_count,
                    history_path=_alphasift_hotspot_history_path(),
                    fallback_cache_path=_alphasift_hotspot_cache_path(),
                )
        except HTTPException:
            raise
        except Exception as exc:
            cached = _load_alphasift_hotspot_cache(provider=provider_name, top=top_count)
            if cached is not None:
                errors = list(cached.get("source_errors") or [])
                errors.append(f"live refresh failed: {exc}")
                cached["source_errors"] = errors
                cached["fallback_used"] = True
                cached["cache_used"] = True
                return _attach_cached_hotspot_details(cached, provider=provider_name, top=top_count) if include_details else cached
            if not _should_return_eastmoney_hotspot_unavailable(provider_arg, exc):
                diagnostics = _log_unexpected_alphasift_exception("hotspot_refresh", exc)
                raise HTTPException(
                    status_code=424,
                    detail={
                        "error": "alphasift_hotspot_refresh_failed",
                        "message": f"AlphaSift hotspot refresh failed: {exc}",
                        "diagnostics": diagnostics,
                    },
                ) from exc
            logger.warning("AlphaSift hotspot live refresh failed without cache: %s", exc)
            return _empty_alphasift_hotspot_payload(
                provider=provider_name,
                provider_used=type(provider_arg).__name__,
                source_errors=[DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE],
                message=DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_MESSAGE,
            )

        items = _remove_non_finite_json_values(_to_plain(raw))
        if not isinstance(items, list):
            items = []
        selected = items[:top_count]
        source_errors = _list_text_values(getattr(raw, "source_errors", []))
        direct_hotspot_fallback_used = False
        if isinstance(provider_arg, DsaEastMoneyHotspotProvider) and _hotspot_rows_are_thin(selected, top=top_count):
            try:
                direct_hotspots = provider_arg.hotspot_rows(top=top_count)
            except Exception as exc:
                logger.warning("AlphaSift DSA direct hotspot fallback failed: %s", exc)
                direct_hotspots = []
                source_errors.append(f"dsa_direct_hotspots_failed: {exc}")
            if len(direct_hotspots) > len(selected):
                selected = direct_hotspots
                direct_hotspot_fallback_used = True
                source_errors.append("AlphaSift hotspot rows were thin; used DSA EastMoney board-change rows.")
        if isinstance(provider_arg, DsaEastMoneyHotspotProvider) and selected:
            selected = _enrich_hotspot_rows_from_provider(selected, provider_arg, top=top_count)
        if not selected and source_errors:
            cached = _load_alphasift_hotspot_cache(provider=provider_name, top=top_count)
            if cached is not None:
                errors = list(cached.get("source_errors") or [])
                errors.extend(source_errors)
                cached["source_errors"] = errors
                cached["fallback_used"] = True
                cached["cache_used"] = True
                return _attach_cached_hotspot_details(cached, provider=provider_name, top=top_count) if include_details else cached
            if _has_degraded_eastmoney_hotspot_failure(provider_arg, source_errors):
                return _empty_alphasift_hotspot_payload(
                    provider=provider_name,
                    provider_used=str(getattr(raw, "provider_used", "") or type(provider_arg).__name__),
                    source_errors=[DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_CODE],
                    message=DSA_ALPHASIFT_HOTSPOT_UNAVAILABLE_MESSAGE,
                )

        payload = {
            "enabled": True,
            "provider": provider_name,
            "provider_used": "dsa_eastmoney_board_change" if direct_hotspot_fallback_used else str(getattr(raw, "provider_used", "")),
            "fallback_used": direct_hotspot_fallback_used or bool(getattr(raw, "fallback_used", False)),
            "cache_used": False,
            "cached_at": None,
            "source_errors": source_errors,
            "stale": bool(getattr(raw, "stale", False)),
            "stale_age_hours": getattr(raw, "stale_age_hours", None),
            "hotspots": selected,
            "hotspot_count": len(selected),
        }
        if selected and include_details:
            payload = self._prefetch_hotspot_details(payload, provider=provider_name, refresh=False)
        if selected:
            _write_alphasift_hotspot_cache(payload)
        return payload

    def _prefetch_hotspot_details(self, payload: Dict[str, Any], *, provider: str, refresh: bool) -> Dict[str, Any]:
        rows = payload.get("hotspots")
        if not isinstance(rows, list) or not rows:
            return payload
        details = dict(payload.get("details") if isinstance(payload.get("details"), dict) else {})
        source_errors = _list_text_values(payload.get("source_errors"))
        for row in rows[:DSA_ALPHASIFT_HOTSPOT_PREFETCH_DETAIL_COUNT]:
            topic = _hotspot_topic_from_row(row)
            if not topic or (topic in details and not refresh):
                continue
            try:
                details[topic] = self.hotspot_detail(topic=topic, provider=provider, refresh=refresh)
            except HTTPException as exc:
                source_errors.append(f"hotspot_detail_prefetch_failed:{topic}:{exc.detail}")
            except Exception as exc:
                source_errors.append(f"hotspot_detail_prefetch_failed:{topic}:{exc}")
        attached = dict(payload)
        if details:
            attached["details"] = _remove_non_finite_json_values(details)
        if source_errors:
            attached["source_errors"] = source_errors
        return attached

    def hotspot_detail(self, *, topic: str, provider: str = "", refresh: bool = False) -> Dict[str, Any]:
        _ensure_alphasift_enabled(self.config)
        _ensure_alphasift_available_for_use()
        topic_text = _env_text(topic)
        if not topic_text:
            raise HTTPException(
                status_code=400,
                detail={"error": "alphasift_hotspot_topic_required", "message": "热点题材名称不能为空。"},
            )
        provider_name, provider_arg = _resolve_hotspot_provider(provider)
        if not isinstance(provider_arg, DsaEastMoneyHotspotProvider):
            provider_arg = DsaEastMoneyHotspotProvider()
        cached = None if refresh else _load_alphasift_hotspot_detail_cache(provider=provider_name, topic=topic_text)
        if cached is not None:
            return cached
        normalized: Dict[str, Any] = {}
        hotspot_helper_error: str = ""
        try:
            try:
                hotspot_module = _import_alphasift_hotspot()
                get_hotspot_detail = getattr(hotspot_module, "get_hotspot_detail", None)
            except Exception:
                get_hotspot_detail = None
            with _alphasift_runtime_env(self.config):
                if callable(get_hotspot_detail) and type(provider_arg) is DsaEastMoneyHotspotProvider:
                    try:
                        detail = get_hotspot_detail(
                            topic_text,
                            provider=provider_arg,
                            top_stocks=30,
                            history_path=_alphasift_hotspot_history_path(),
                            fallback_cache_path=_alphasift_hotspot_cache_path(),
                        )
                        normalized = _normalize_alphasift_hotspot_detail(
                            detail,
                            provider=provider_name,
                            requested_topic=topic_text,
                        )
                        normalized = _merge_provider_hotspot_route_fallback(
                            normalized,
                            provider=provider_arg,
                            topic=topic_text,
                        )
                    except Exception as exc:
                        hotspot_helper_error = f"{exc}"
                        logger.warning(
                            "AlphaSift contract hotspot detail fallback to provider for topic=%s: %s",
                            topic_text,
                            hotspot_helper_error,
                        )
                else:
                    normalized = provider_arg.hotspot_detail(topic_text)
                if not normalized:
                    normalized = provider_arg.hotspot_detail(topic_text)
        except Exception as exc:
            stale_cached = _load_alphasift_hotspot_detail_cache(
                provider=provider_name,
                topic=topic_text,
                allow_stale=True,
            )
            if stale_cached is not None:
                source_errors = _list_text_values(stale_cached.get("source_errors"))
                source_errors.append(f"alphasift_hotspot_detail_stale_cache: {exc}")
                stale_cached["source_errors"] = source_errors
                stale_cached["fallback_used"] = True
                return stale_cached
            raise HTTPException(
                status_code=424,
                detail={"error": "alphasift_hotspot_detail_failed", "message": f"AlphaSift hotspot detail failed: {exc}"},
            ) from exc
        if hotspot_helper_error:
            source_errors = _list_text_values(normalized.get("source_errors"))
            source_errors.append(f"alphasift_hotspot_detail_fallback: {hotspot_helper_error}")
            normalized["source_errors"] = source_errors
            normalized["fallback_used"] = True
            normalized["provider"] = provider_name
        if not _hotspot_route_has_external_event(normalized.get("route")):
            search_routes = _build_hotspot_event_routes_from_search(topic_text, self.config)
            if search_routes:
                route = normalized.get("route")
                normalized["route"] = search_routes + (route if isinstance(route, list) else [])
        normalized = _ensure_hotspot_detail_compat_fields(normalized)
        normalized["enabled"] = True
        normalized["provider"] = provider_name
        cleaned = _remove_non_finite_json_values(normalized)
        _write_alphasift_hotspot_detail_cache(provider=provider_name, topic=topic_text, payload=cleaned)
        return cleaned

    def screen(
        self,
        *,
        strategy: str,
        market: str,
        max_results: int,
        progress_callback: Optional[DSAScreenProgressCallback] = None,
    ) -> Dict[str, Any]:
        _ensure_alphasift_enabled(self.config)
        _ensure_alphasift_available_for_use()
        _ensure_supported_market(market)
        _ensure_supported_strategy(strategy)
        requested_results = max(1, int(max_results or 1))
        review_pool_max_results = requested_results * DSA_SCREEN_REVIEW_POOL_MULTIPLIER
        screen_strategy = _resolve_alphasift_screen_strategy(strategy)

        adapter = _get_dsa_adapter()
        screen = _get_adapter_callable(adapter, "screen", "screen() 不可调用。")
        try:
            _emit_dsa_screen_progress(
                progress_callback,
                20,
                f"正在获取 AlphaSift 初筛池：策略 {strategy}，目标 {requested_results} 只，复核池 {review_pool_max_results} 只",
            )
            raw = _call_alphasift_screen(screen, screen_strategy, market, review_pool_max_results, self.config)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"error": "alphasift_screen_rejected", "message": str(exc)},
            ) from exc
        except (TypeError, KeyError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "alphasift_invalid_input", "message": f"AlphaSift 参数非法：{exc}"},
            ) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=424,
                detail={"error": "alphasift_screen_failed", "message": f"AlphaSift 选股运行失败：{exc}"},
            ) from exc

        raw_data = _to_plain(raw)
        if not isinstance(raw_data, dict):
            raw_data = {"candidates": raw_data}
        raw_data = _remove_non_finite_json_values(raw_data)
        source_strategy = strategy if _is_dsa_local_screen_strategy(strategy) else raw_data.get("strategy") or strategy

        _emit_dsa_screen_progress(progress_callback, 30, "AlphaSift 初筛完成，正在规范化候选股票")
        candidates = _normalize_candidates(raw_data)
        dsa_etf_rebound_pool: Dict[str, Any] = {}
        if _is_etf_three_day_rebound_strategy(strategy):
            _emit_dsa_screen_progress(progress_callback, 31, "正在构建场内 ETF 候选池并检查三连跌结构")
            candidates, dsa_etf_rebound_pool = _build_dsa_etf_rebound_candidate_pool(
                candidates,
                requested_results=requested_results,
                review_pool_max_results=review_pool_max_results,
            )
        review_pool = candidates[:review_pool_max_results]
        _emit_dsa_screen_progress(
            progress_callback,
            32,
            f"已取得 {len(candidates)} 只候选，进入前 {len(review_pool)} 只复核池增强",
        )
        review_pool, dsa_enrichment = _enrich_candidates_with_dsa(
            review_pool,
            progress_callback=progress_callback,
        )
        _emit_dsa_screen_progress(progress_callback, 43, "候选上下文增强完成，正在读取美股收盘参考")
        dsa_us_market_close = _get_dsa_us_market_close_context()
        _attach_dsa_us_market_close_context(review_pool, dsa_us_market_close)
        review_pool, dsa_screen_strategy = _apply_dsa_screening_strategy(
            review_pool,
            strategy=source_strategy,
            market=raw_data.get("market") or market,
            us_market_close=dsa_us_market_close,
            progress_callback=progress_callback,
        )
        review_pool, dsa_question_stock_review = _apply_dsa_question_stock_review(
            review_pool,
            config=self.config,
            strategy=source_strategy,
            market=raw_data.get("market") or market,
            progress_callback=progress_callback,
        )
        _emit_dsa_screen_progress(progress_callback, 88, "问股复核完成，正在排序并裁剪最终候选")
        selected, dsa_final_selection = _select_dsa_final_screen_candidates(
            review_pool,
            requested_results,
            strategy=source_strategy,
        )
        return {
            "enabled": True,
            "candidates": selected,
            "candidate_count": len(selected),
            "requested_max_results": requested_results,
            "review_pool_multiplier": DSA_SCREEN_REVIEW_POOL_MULTIPLIER,
            "review_pool_max_results": review_pool_max_results,
            "review_pool_count": len(review_pool),
            "run_id": raw_data.get("run_id"),
            "strategy": source_strategy,
            "alphasift_source_strategy": raw_data.get("strategy") or screen_strategy,
            "market": raw_data.get("market") or market,
            "snapshot_count": raw_data.get("snapshot_count"),
            "snapshot_source": raw_data.get("snapshot_source") or "",
            "after_filter_count": raw_data.get("after_filter_count"),
            "llm_ranked": raw_data.get("llm_ranked"),
            "llm_market_view": raw_data.get("llm_market_view") or "",
            "llm_selection_logic": raw_data.get("llm_selection_logic") or "",
            "llm_portfolio_risk": raw_data.get("llm_portfolio_risk") or "",
            "llm_coverage": raw_data.get("llm_coverage"),
            "llm_parse_errors": _list_text_values(raw_data.get("llm_parse_errors")),
            "warnings": _dedupe_strings(_list_text_values(raw_data.get("warnings")) + _list_text_values(dsa_etf_rebound_pool.get("warnings"))),
            "source_errors": _list_text_values(raw_data.get("source_errors")),
            "dsa_us_market_close": dsa_us_market_close,
            "dsa_etf_rebound_pool": dsa_etf_rebound_pool,
            "dsa_enrichment": dsa_enrichment,
            "dsa_screen_strategy": dsa_screen_strategy,
            "dsa_question_stock_review": dsa_question_stock_review,
            "dsa_final_selection": dsa_final_selection,
            "deep_analysis_requested": raw_data.get("deep_analysis_requested"),
            "post_analyzers": raw_data.get("post_analyzers") or [],
            "daily_enriched": raw_data.get("daily_enriched"),
            "daily_enrich_count": raw_data.get("daily_enrich_count"),
            "risk_enabled": raw_data.get("risk_enabled"),
            "portfolio_diversity_enabled": raw_data.get("portfolio_diversity_enabled"),
            "portfolio_concentration_notes": raw_data.get("portfolio_concentration_notes") or [],
        }


def _normalize_alphasift_hotspot_detail(detail: Any, *, provider: str, requested_topic: str) -> Dict[str, Any]:
    raw_value = _remove_non_finite_json_values(_to_plain(detail))
    raw: Dict[str, Any] = raw_value if isinstance(raw_value, dict) else {}
    summary_value = raw.get("summary")
    summary: Dict[str, Any] = summary_value if isinstance(summary_value, dict) else {}
    stocks_value = raw.get("stocks")
    leader_stocks_value = raw.get("leader_stocks")
    stocks: List[Any] = stocks_value if isinstance(stocks_value, list) else []
    leader_stocks: List[Any] = leader_stocks_value if isinstance(leader_stocks_value, list) else []
    timeline_value = raw.get("timeline")
    timeline: List[Any] = timeline_value if isinstance(timeline_value, list) else []
    route_value = raw.get("route")
    route: List[Any] = route_value if isinstance(route_value, list) and route_value else _hotspot_timeline_to_route(timeline)
    source_errors = _list_text_values(raw.get("source_errors") or summary.get("source_errors"))
    topic = _env_text(summary.get("topic") or raw.get("topic") or requested_topic)
    canonical_topic = _env_text(summary.get("canonical_topic") or raw.get("canonical_topic"))
    name = _env_text(summary.get("name") or raw.get("name") or canonical_topic or topic)
    quality_status = _env_text(summary.get("quality_status") or raw.get("quality_status"))
    missing_fields = _list_text_values(summary.get("missing_fields") or raw.get("missing_fields"))
    summary_text_value = raw.get("summary")
    summary_text = (
        summary_text_value
        if isinstance(summary_text_value, str)
        else _build_alphasift_hotspot_summary_text(summary, topic=topic, canonical_topic=canonical_topic)
    )
    return _ensure_hotspot_detail_compat_fields({
        "enabled": True,
        "provider": provider,
        "topic": topic,
        "name": name,
        "canonical_topic": canonical_topic,
        "aliases": _list_text_values(summary.get("aliases") or raw.get("aliases")),
        "summary": summary_text,
        "summary_detail": summary,
        "route": route,
        "timeline": timeline,
        "stocks": stocks,
        "leader_stocks": leader_stocks,
        "source_errors": source_errors,
        "quality_status": quality_status,
        "missing_fields": missing_fields,
        "fallback_used": bool(summary.get("fallback_used") or raw.get("fallback_used") or False),
        "stale": bool(summary.get("stale") or raw.get("stale") or False),
        "stale_age_hours": summary.get("stale_age_hours") or raw.get("stale_age_hours"),
        "resolver_candidates": _list_dict_values(summary.get("resolver_candidates") or raw.get("resolver_candidates")),
    })


def _list_text_values(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = _env_text(value)
        return [text] if text else []
    if not isinstance(value, list):
        text = _env_text(value)
        return [text] if text else []
    return [text for item in value if (text := _env_text(item))]


def _list_dict_values(value: Any) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _hotspot_timeline_to_route(timeline: List[Any]) -> List[Dict[str, Any]]:
    route: List[Dict[str, Any]] = []
    for item in timeline:
        if not isinstance(item, dict):
            continue
        title = _env_text(item.get("title"))
        if not title:
            continue
        date = _env_text(item.get("date") or item.get("published_at"))
        source = _env_text(item.get("source")) or "alphasift_timeline"
        route.append({
            "title": title,
            "description": f"{date}：{title}" if date else title,
            "source": source,
            "url": _env_text(item.get("url")),
            "published_at": date,
        })
    if route:
        return route
    return [{
        "title": "等待发酵",
        "description": "暂未获取到明确催化事件，可继续观察涨跌幅、成交额和核心个股联动。",
        "source": "fallback",
    }]


def _merge_provider_hotspot_route_fallback(
    normalized: Dict[str, Any],
    *,
    provider: "DsaEastMoneyHotspotProvider",
    topic: str,
) -> Dict[str, Any]:
    if _has_meaningful_hotspot_route(normalized.get("route")):
        return normalized
    try:
        provider_detail = provider.hotspot_detail(topic)
    except Exception as exc:
        logger.warning(
            "AlphaSift provider route fallback failed for %s; keeping contract detail route: %s",
            topic,
            exc,
        )
        return normalized

    raw_value = _remove_non_finite_json_values(_to_plain(provider_detail))
    raw: Dict[str, Any] = raw_value if isinstance(raw_value, dict) else {}
    provider_route = raw.get("route")
    if _has_meaningful_hotspot_route(provider_route):
        normalized["route"] = provider_route
        provider_timeline = raw.get("timeline")
        if not normalized.get("timeline") and isinstance(provider_timeline, list):
            normalized["timeline"] = provider_timeline
        return normalized

    provider_timeline = raw.get("timeline")
    if isinstance(provider_timeline, list) and provider_timeline:
        provider_timeline_route = _hotspot_timeline_to_route(provider_timeline)
        if _has_meaningful_hotspot_route(provider_timeline_route):
            normalized["route"] = provider_timeline_route
            normalized["timeline"] = provider_timeline
    return normalized


def _has_meaningful_hotspot_route(route: Any) -> bool:
    if not isinstance(route, list):
        return False
    for item in route:
        if not isinstance(item, dict):
            continue
        title = _env_text(item.get("title"))
        description = _env_text(item.get("description"))
        source = _env_text(item.get("source"))
        if not title and not description:
            continue
        if source == "fallback" and title == "等待发酵":
            continue
        return True
    return False


def _build_alphasift_hotspot_summary_text(summary: Dict[str, Any], *, topic: str, canonical_topic: str) -> str:
    display_topic = canonical_topic or topic
    quality = _env_text(summary.get("quality_status"))
    heat = _safe_float(summary.get("heat_score"))
    stage = _env_text(summary.get("stage"))
    leaders = summary.get("leaders") if isinstance(summary.get("leaders"), list) else []
    parts = [f"{display_topic} 当前热点详情"]
    if heat is not None:
        parts.append(f"热度 {heat:.1f}")
    if stage:
        parts.append(f"阶段 {stage}")
    if leaders:
        parts.append("核心股 " + "、".join(_env_text(item) for item in leaders[:3] if _env_text(item)))
    if quality:
        parts.append(f"质量状态 {quality}")
    return "，".join(part for part in parts if part) + "。"


def _install_alphasift(config: Config) -> Dict[str, Any]:
    with _ALPHASIFT_INSTALL_LOCK:
        install_spec_is_default = _is_default_alphasift_install_spec(config.alphasift_install_spec)
        if _is_alphasift_available():
            _get_dsa_adapter()
            return _build_install_response(
                already_installed=True,
                install_spec_is_default=install_spec_is_default,
            )

        install_spec = _validate_install_spec(config.alphasift_install_spec)

        try:
            _purge_alphasift_modules()
            importlib.invalidate_caches()
            completed = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", install_spec],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=424,
                detail={"error": "alphasift_install_failed", "message": f"修复安装 AlphaSift 失败：{exc}"},
            ) from exc

        if completed.returncode != 0:
            stderr = (completed.stderr or "").strip()
            stdout = (completed.stdout or "").strip()
            detail = stderr or stdout or f"pip exited with code {completed.returncode}"
            raise HTTPException(
                status_code=424,
                detail={
                    "error": "alphasift_install_failed",
                    "message": f"修复安装 AlphaSift 失败：{detail}",
                },
            )

        importlib.invalidate_caches()
        _purge_alphasift_modules()
        adapter_status = _call_alphasift_status()
        if not _is_adapter_available(adapter_status):
            raise HTTPException(
                status_code=424,
                detail={"error": "alphasift_unavailable", "message": "AlphaSift 安装完成，但适配层当前不可用（available=false）。请检查当前 Python 环境和安装状态后重试。"},
            )
        _get_dsa_adapter()

        return _build_install_response(
            already_installed=False,
            install_spec_is_default=_is_default_alphasift_install_spec(install_spec),
        )


def _validate_install_spec(raw_install_spec: str) -> str:
    install_spec = (raw_install_spec or "").strip()
    if not install_spec or install_spec.lower() == "alphasift":
        raise HTTPException(
            status_code=424,
            detail={
                "error": "alphasift_install_spec_missing",
                "message": f"请先将 ALPHASIFT_INSTALL_SPEC 配置为受信任来源：{DEFAULT_ALPHASIFT_INSTALL_SPEC}。",
            },
        )

    if install_spec not in ALLOWED_ALPHASIFT_INSTALL_SPECS:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "alphasift_install_spec_not_allowed",
                "message": (
                    "出于安全考虑，修复安装 AlphaSift 仅允许使用受信任来源："
                    f"{DEFAULT_ALPHASIFT_INSTALL_SPEC}。如需使用本地路径或 wheel，请先手动安装到当前 Python 环境。"
                ),
            },
        )

    return install_spec


def _ensure_alphasift_enabled(config: Config) -> None:
    if not config.alphasift_enabled:
        raise HTTPException(
            status_code=403,
            detail={"error": "alphasift_disabled", "message": "ALPHASIFT_ENABLED is false."},
        )


def _ensure_alphasift_ready(config: Config, *, request: Request) -> None:
    # Backward-compatible helper for tests/extensions. Normal strategies/screen
    # calls no longer mutate the Python environment; AlphaSift is installed with
    # project dependencies and `/install` remains an explicit repair action.
    _ensure_alphasift_available_for_use()


def _ensure_alphasift_available_for_use() -> None:
    _, available, diagnostics = _get_alphasift_status_snapshot()
    if available:
        return
    normalized_diagnostics = _include_alphasift_diagnostic_suffix(diagnostics)
    if _is_missing_alphasift_module(diagnostics):
        raise _alphasift_unavailable_exception(
            "AlphaSift 是 peakzig 的项目依赖，但当前运行环境未安装适配层。请先执行 `pip install -r requirements.txt`，或重建 Docker/桌面后端产物。",
            diagnostics=normalized_diagnostics,
        )
    raise _alphasift_unavailable_exception(
        "AlphaSift 已开启但当前运行时状态异常。已保留异常诊断，避免自动重装掩盖真实问题。",
        diagnostics=normalized_diagnostics,
    )


def _is_missing_alphasift_module(diagnostics: Optional[Dict[str, str]]) -> bool:
    return bool(diagnostics and diagnostics.get("reason") == "missing_module")


def _include_alphasift_diagnostic_suffix(
    diagnostics: Optional[Dict[str, str]],
) -> Optional[Dict[str, str]]:
    if diagnostics is None:
        return None
    if diagnostics.get("reason") == "missing_module":
        return diagnostics
    normalized = dict(diagnostics)
    normalized.setdefault("resolution", "no_auto_install")
    normalized.setdefault(
        "message",
        "请先检查后端日志并修复运行时异常，当前未触发修复安装。",
    )
    return normalized


def _get_alphasift_status_snapshot() -> Tuple[Dict[str, Any], bool, Optional[Dict[str, str]]]:
    try:
        adapter_status = _call_alphasift_status()
    except HTTPException as exc:
        return {}, False, _extract_alphasift_diagnostics(exc)
    except Exception as exc:
        diagnostics = _log_unexpected_alphasift_exception("status_probe", exc)
        return {}, False, diagnostics

    return adapter_status, _is_adapter_available(adapter_status), None


def _get_alphasift_source_health_snapshot() -> Dict[str, Any]:
    health: Dict[str, Any] = {}
    for module_name, key, function_name in (
        ("alphasift.snapshot", "snapshot", "snapshot_source_health_snapshot"),
        ("alphasift.daily", "daily", "daily_source_health_snapshot"),
    ):
        try:
            module = importlib.import_module(module_name)
            snapshot_func = getattr(module, function_name, None)
            if callable(snapshot_func):
                snapshot = _remove_non_finite_json_values(_to_plain(snapshot_func()))
                if snapshot:
                    health[key] = snapshot
        except Exception as exc:
            logger.debug("AlphaSift %s source health snapshot unavailable: %s", key, exc)
    return health


def _ensure_alphasift_install_access(request: Request) -> None:
    if os.getenv("DSA_DESKTOP_MODE") == "true":
        return
    refresh_auth_state()
    if not is_auth_enabled():
        raise HTTPException(
            status_code=403,
            detail={
                "error": "alphasift_install_access_denied",
                "message": "AlphaSift 修复安装仅允许桌面模式或已启用管理员认证的会话。请先启用管理员认证后重试。",
            },
        )

    cookie_val = request.cookies.get(COOKIE_NAME)
    if cookie_val and verify_session(cookie_val):
        return

    raise HTTPException(
        status_code=401,
        detail={
            "error": "alphasift_install_access_denied",
            "message": "AlphaSift 修复安装需要有效管理员会话。",
        },
    )


def _is_alphasift_available() -> bool:
    _, available, _ = _get_alphasift_status_snapshot()
    return available


def _is_adapter_available(adapter_status: Any) -> bool:
    if isinstance(adapter_status, dict):
        return bool(adapter_status.get("available", True))
    return True


def _import_alphasift() -> Any:
    try:
        _prepare_alphasift_runtime_env()
        return importlib.import_module(ALPHASIFT_DSA_ADAPTER_MODULE)
    except ModuleNotFoundError as exc:
        if _is_expected_alphasift_missing(exc):
            diagnostics = {
                "reason": "missing_module",
                "stage": "import_adapter",
                "error_type": exc.__class__.__name__,
                "module": str(getattr(exc, "name", ALPHASIFT_DSA_ADAPTER_MODULE)),
            }
            raise _alphasift_unavailable_exception(
                f"AlphaSift 未安装或未挂载到当前 Python 环境，无法导入 {ALPHASIFT_DSA_ADAPTER_MODULE}：{exc}",
                diagnostics=diagnostics,
            ) from exc
        diagnostics = _log_unexpected_alphasift_exception("import_adapter", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift 适配层导入失败，请检查依赖完整性和当前 Python 环境：{exc}",
            diagnostics=diagnostics,
        ) from exc
    except Exception as exc:
        diagnostics = _log_unexpected_alphasift_exception("import_adapter", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift 适配层导入失败，请检查依赖完整性和当前 Python 环境：{exc}",
            diagnostics=diagnostics,
        ) from exc


def _import_alphasift_hotspot() -> Any:
    try:
        _prepare_alphasift_runtime_env()
        return importlib.import_module("alphasift.hotspot")
    except ModuleNotFoundError as exc:
        if getattr(exc, "name", None) in {"alphasift", "alphasift.hotspot"}:
            diagnostics = {
                "reason": "missing_module",
                "stage": "import_hotspot",
                "error_type": exc.__class__.__name__,
                "module": str(getattr(exc, "name", "alphasift.hotspot")),
            }
            raise _alphasift_unavailable_exception(
                f"AlphaSift hotspot module is unavailable: {exc}",
                diagnostics=diagnostics,
            ) from exc
        diagnostics = _log_unexpected_alphasift_exception("import_hotspot", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift hotspot module import failed: {exc}",
            diagnostics=diagnostics,
        ) from exc
    except Exception as exc:
        diagnostics = _log_unexpected_alphasift_exception("import_hotspot", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift hotspot module import failed: {exc}",
            diagnostics=diagnostics,
        ) from exc


def _prepare_alphasift_runtime_env() -> None:
    if os.getenv("STRATEGIES_DIR"):
        return

    spec = importlib.util.find_spec("alphasift")
    if not spec or not spec.origin:
        return

    package_strategies_dir = Path(spec.origin).resolve().parent / "strategies"
    if package_strategies_dir.is_dir():
        os.environ["STRATEGIES_DIR"] = str(package_strategies_dir)


def _get_dsa_adapter() -> Any:
    adapter = _import_alphasift()
    for attr in ("get_status", "list_strategies", "screen"):
        _get_adapter_callable(adapter, attr, f"{attr}() 不可调用。")
    return adapter


def _get_adapter_callable(adapter: Any, name: str, missing_error: str) -> Any:
    callable_obj = getattr(adapter, name, None)
    if not callable(callable_obj):
        raise HTTPException(
            status_code=424,
            detail={"error": "alphasift_unavailable", "message": f"已导入 alphasift 适配层，但 {missing_error}"},
        )
    return callable_obj


def _call_alphasift_status() -> Dict[str, Any]:
    try:
        adapter = _import_alphasift()
    except ModuleNotFoundError as exc:
        if _is_expected_alphasift_missing(exc):
            logger.warning("AlphaSift import missing expected module during status probe: %s", exc)
            diagnostics = {
                "reason": "missing_module",
                "stage": "import_adapter",
                "error_type": exc.__class__.__name__,
                "module": str(getattr(exc, "name", ALPHASIFT_DSA_ADAPTER_MODULE)),
            }
            raise _alphasift_unavailable_exception(
                f"AlphaSift 未安装或未挂载到当前 Python 环境，无法导入 {ALPHASIFT_DSA_ADAPTER_MODULE}：{exc}",
                diagnostics=diagnostics,
            ) from exc

        diagnostics = _log_unexpected_alphasift_exception("import_adapter", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift 适配层导入失败，请检查依赖完整性和当前 Python 环境：{exc}",
            diagnostics=diagnostics,
        ) from exc
    try:
        get_status = _get_adapter_callable(adapter, "get_status", "get_status() 不可调用。")
    except HTTPException as exc:
        diagnostics = _log_unexpected_alphasift_exception("get_status_callable", exc)
        raise _alphasift_unavailable_exception(
            "AlphaSift 适配层 get_status 不可调用，请检查适配层版本。",
            diagnostics=diagnostics,
        ) from exc
    try:
        result = _to_plain(get_status())
    except Exception as exc:
        diagnostics = _log_unexpected_alphasift_exception("get_status", exc)
        raise _alphasift_unavailable_exception(
            f"AlphaSift 适配层 get_status 调用失败：{exc}",
            diagnostics=diagnostics,
        ) from exc
    if not isinstance(result, dict):
        exc = TypeError(f"get_status returned {type(result).__name__}, expected dict")
        diagnostics = _log_unexpected_alphasift_exception("get_status_result", exc)
        raise _alphasift_unavailable_exception(
            "AlphaSift 适配层 get_status 返回结构非法，请检查适配层版本。",
            diagnostics=diagnostics,
        ) from exc
    return result


def _is_expected_alphasift_missing(exc: ModuleNotFoundError) -> bool:
    return getattr(exc, "name", None) in ALPHASIFT_EXPECTED_MISSING_MODULES


def _purge_alphasift_modules() -> None:
    for module_name in list(sys.modules):
        if module_name == "alphasift" or module_name.startswith("alphasift."):
            sys.modules.pop(module_name, None)


def _alphasift_unavailable_exception(
    message: str,
    *,
    diagnostics: Optional[Dict[str, str]] = None,
) -> HTTPException:
    detail: Dict[str, Any] = {"error": "alphasift_unavailable", "message": message}
    if diagnostics:
        detail["diagnostics"] = diagnostics
    return HTTPException(status_code=424, detail=detail)


def _log_unexpected_alphasift_exception(stage: str, exc: BaseException) -> Dict[str, str]:
    logger.warning("Unexpected AlphaSift %s failure: %s", stage, exc, exc_info=exc.__traceback__ is not None)
    return {
        "reason": "unexpected_exception",
        "stage": stage,
        "error_type": exc.__class__.__name__,
    }


def _extract_alphasift_diagnostics(exc: HTTPException) -> Optional[Dict[str, str]]:
    detail = exc.detail if isinstance(exc.detail, dict) else {}
    diagnostics = detail.get("diagnostics")
    if not isinstance(diagnostics, dict):
        return None
    return {str(key): str(value) for key, value in diagnostics.items()}


def _list_strategies() -> List[Dict[str, Any]]:
    adapter = _get_dsa_adapter()
    list_strategies = _get_adapter_callable(adapter, "list_strategies", "list_strategies() 不可调用。")
    raw = _to_plain(list_strategies())
    if not isinstance(raw, list):
        raise HTTPException(
            status_code=424,
            detail={"error": "alphasift_invalid_result", "message": "AlphaSift list_strategies 返回非列表。"},
        )

    normalized: List[Dict[str, Any]] = []
    for item in raw:
        strategy = _normalize_strategy(item)
        if not strategy.get("id"):
            continue
        normalized.append(strategy)
    return _include_dsa_local_strategies(normalized)


def _include_dsa_local_strategies(strategies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ids = {_env_text(item.get("id")) for item in strategies if isinstance(item, dict)}
    names = {_env_text(item.get("name") or item.get("title")) for item in strategies if isinstance(item, dict)}
    normalized = [*strategies]
    if DSA_BAIHEHUA_STRATEGY_ID not in ids and DSA_BAIHEHUA_STRATEGY_NAME not in names:
        normalized.append(
            _strategy_model(
                id=DSA_BAIHEHUA_STRATEGY_ID,
                name=DSA_BAIHEHUA_STRATEGY_NAME,
                title=DSA_BAIHEHUA_STRATEGY_NAME,
                description=(
                    "题材趋势加速策略：按百合花复盘条件筛选近 5/20 日强势、新高、涨停反馈、"
                    "成交额和换手承接，并偏好光刻胶/新材料/电池等题材共振。"
                ),
                category="题材趋势",
                tag="强趋势",
                tags=["百合花", "题材趋势", "涨停反馈", "新高突破"],
                market_scope=["cn"],
                market="cn",
            )
        )
    if DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ID not in ids and DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME not in names:
        normalized.append(
            _strategy_model(
                id=DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ID,
                name=DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME,
                title=DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME,
                description=(
                    "场内 ETF 短线均值回归策略：只筛交易所上市 ETF，优先主流高流动性宽基/行业 ETF，"
                    "关注连续三天下跌后的尾盘修复机会，并限制补仓次数与退出纪律。"
                ),
                category="ETF修复",
                tag="均值回归",
                tags=["场内ETF", "三连跌", "尾盘修复", "均值回归"],
                market_scope=["cn"],
                market="cn",
            )
        )
    return normalized


def _is_baihehua_strategy(strategy: str) -> bool:
    return _env_text(strategy).lower() in DSA_BAIHEHUA_STRATEGY_ALIASES or _env_text(strategy) in DSA_BAIHEHUA_STRATEGY_ALIASES


def _is_etf_three_day_rebound_strategy(strategy: str) -> bool:
    text = _env_text(strategy)
    return text.lower() in DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ALIASES or text in DSA_ETF_THREE_DAY_REBOUND_STRATEGY_ALIASES


def _is_dsa_local_screen_strategy(strategy: str) -> bool:
    return _is_baihehua_strategy(strategy) or _is_etf_three_day_rebound_strategy(strategy)


def _resolve_alphasift_screen_strategy(strategy: str) -> str:
    if _is_baihehua_strategy(strategy):
        return DSA_BAIHEHUA_ADAPTER_STRATEGY
    if _is_etf_three_day_rebound_strategy(strategy):
        return DSA_ETF_THREE_DAY_REBOUND_ADAPTER_STRATEGY
    return strategy


def _normalize_strategy(raw: Any) -> Dict[str, Any]:
    item = _to_plain(raw)
    if isinstance(item, str):
        return _strategy_model(id=item, name=item, title=item)
    if not isinstance(item, dict):
        value = str(item)
        return _strategy_model(id=value, name=value, title=value)

    tags = item.get("tags") if isinstance(item.get("tags"), list) else []
    market_scope = item.get("market_scope") or item.get("marketScope") or []
    if not isinstance(market_scope, list):
        market_scope = [str(market_scope)] if market_scope else []

    strategy_id = str(
        item.get("id")
        or item.get("strategy")
        or item.get("strategy_id")
        or item.get("name")
        or "",
    )
    name = str(item.get("name") or item.get("title") or strategy_id)
    category = str(item.get("category") or item.get("tag") or "")
    return _strategy_model(
        id=strategy_id,
        name=name,
        title=str(item.get("title") or name),
        description=str(item.get("description") or ""),
        category=category,
        tag=str(item.get("tag") or category),
        tags=[str(tag) for tag in tags],
        market_scope=[str(market) for market in market_scope],
        market=str(item.get("market") or item.get("market_id") or ""),
    )


def _strategy_model(**kwargs: Any) -> Dict[str, Any]:
    normalized = AlphaSiftStrategyResponse(**kwargs)
    try:
        return normalized.model_dump()
    except AttributeError:
        return normalized.dict()


def _ensure_supported_strategy(strategy: str) -> None:
    strategies = _list_strategies()
    if not strategies:
        return

    ids = {item.get("id") for item in strategies if item.get("id")}
    if strategy in ids:
        return

    # 兼容“策略列表为空时手动输入”以及“用户手动覆盖策略参数”场景，
    # 策略由适配层进行最终校验，因此在列表外仍保持透传。


def _call_alphasift_screen(screen: Any, strategy: str, market: str, max_results: int, config: Config) -> Any:
    signature = inspect.signature(screen)
    params = signature.parameters
    supports_var_kwargs = any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in params.values())
    positional_params = [
        parameter
        for parameter in params.values()
        if parameter.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    supports_var_positional = any(parameter.kind == inspect.Parameter.VAR_POSITIONAL for parameter in params.values())

    supports_max_results = "max_results" in params or supports_var_kwargs
    supports_max_output = "max_output" in params or supports_var_kwargs
    supports_use_llm = "use_llm" in params or supports_var_kwargs
    supports_context = "context" in params or supports_var_kwargs

    kwargs: Dict[str, Any] = {"market": market}
    if supports_max_results:
        kwargs["max_results"] = max_results
    elif supports_max_output:
        kwargs["max_output"] = max_results
    else:
        kwargs["max_results"] = max_results

    if supports_use_llm:
        kwargs["use_llm"] = True
    if supports_context:
        kwargs["context"] = _build_alphasift_context(config, max_results=max_results)

    with (
        _alphasift_runtime_env(config, max_results=max_results),
        _alphasift_dsa_daily_history_provider(),
        _alphasift_litellm_headers(config),
    ):
        try:
            return screen(strategy, **kwargs)
        except TypeError as exc:
            message = str(exc)
            signature_mismatch = ("keyword" in message and "argument" in message) or (
                "positional" in message and "given" in message
            )
            if not signature_mismatch:
                raise
            if "context" in kwargs:
                retry_kwargs = dict(kwargs)
                retry_kwargs.pop("context", None)
                try:
                    return screen(strategy, **retry_kwargs)
                except TypeError as retry_exc:
                    exc = retry_exc
            if not (supports_var_kwargs or supports_var_positional or len(positional_params) >= 3):
                raise exc
            return screen(strategy, market, max_results)


@contextmanager
def _alphasift_runtime_env(config: Config, *, max_results: Optional[int] = None) -> Iterator[None]:
    updates = _build_alphasift_runtime_env(config, max_results=max_results)
    if not updates:
        yield
        return

    sentinel = object()
    with _ALPHASIFT_RUNTIME_ENV_LOCK:
        previous = {key: os.environ.get(key, sentinel) for key in updates}
        os.environ.update(updates)
        try:
            yield
        finally:
            for key, value in previous.items():
                if value is sentinel:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value  # type: ignore[assignment]


@contextmanager
def _alphasift_dsa_daily_history_provider() -> Iterator[None]:
    try:
        daily_module = importlib.import_module("alphasift.daily")
    except Exception:
        yield
        return

    original_fetch = getattr(daily_module, "fetch_daily_history", None)
    if not callable(original_fetch):
        yield
        return

    def fetch_daily_history_with_dsa(
        code: str,
        *,
        lookback_days: int = 120,
        source: str = "akshare",
        retries: int = 2,
    ) -> Any:
        try:
            dsa_df, dsa_source = get_dsa_daily_history(code, lookback_days=lookback_days)
            normalized = _normalize_dsa_daily_history(dsa_df)
            if normalized is not None and not normalized.empty:
                normalized.attrs["source"] = f"dsa:{dsa_source}"
                return normalized
        except Exception as exc:
            logger.warning(
                "AlphaSift DSA daily history fetch failed for %s; falling back to AlphaSift source %s: %s",
                code,
                source,
                exc,
            )
        return original_fetch(code, lookback_days=lookback_days, source=source, retries=retries)

    with _ALPHASIFT_RUNTIME_ENV_LOCK:
        setattr(daily_module, "fetch_daily_history", fetch_daily_history_with_dsa)
        try:
            yield
        finally:
            setattr(daily_module, "fetch_daily_history", original_fetch)


def _resolve_alphasift_snapshot_source_priority(config: Config) -> str:
    token = _env_text(getattr(config, "tushare_token", None) or os.getenv("TUSHARE_TOKEN"))
    if token:
        return DSA_ALPHASIFT_SNAPSHOT_SOURCE_PRIORITY_WITH_TUSHARE
    return DSA_ALPHASIFT_SNAPSHOT_SOURCE_PRIORITY


def _build_alphasift_runtime_env(config: Config, *, max_results: Optional[int] = None) -> Dict[str, str]:
    # Bridge runtime only: only inject resolved DSA values for this request/process scope.
    # User .env/config is never rewritten here; unset channels/models are not silently migrated.
    # 与 LiteLLM provider/model、openai-compatible `api_base` 与 headers 注入语义保持一致，
    # 参见 https://docs.litellm.ai/docs/providers 与
    # https://docs.litellm.ai/docs/proxy/configs#the-model_list-key
    env: Dict[str, str] = {}

    def put(key: str, value: Any) -> None:
        text = _env_text(value)
        if text:
            env[key] = text

    def put_default(key: str, value: Any) -> None:
        if os.getenv(key) not in (None, ""):
            return
        put(key, value)

    litellm_model, fallback_models = _resolve_alphasift_llm_models(config)
    put("LITELLM_MODEL", litellm_model)
    if fallback_models:
        put("LITELLM_FALLBACK_MODELS", ",".join(fallback_models))
    put("LITELLM_CONFIG", config.litellm_config_path)
    if os.getenv("LLM_TEMPERATURE") not in (None, ""):
        put("LLM_TEMPERATURE", config.llm_temperature)

    channels = _normalize_dsa_llm_channels(config)
    if channels:
        put("LLM_CHANNELS", ",".join(channel["name"] for channel in channels))
        for channel in channels:
            prefix = channel["name"].upper()
            put(f"LLM_{prefix}_ENABLED", "true")
            put(f"LLM_{prefix}_PROTOCOL", channel.get("protocol"))
            put(f"LLM_{prefix}_BASE_URL", channel.get("base_url"))
            put(f"LLM_{prefix}_API_KEYS", ",".join(channel.get("api_keys") or []))
            put(f"LLM_{prefix}_MODELS", ",".join(channel.get("models") or []))
            if channel.get("extra_headers"):
                put(
                    f"LLM_{prefix}_EXTRA_HEADERS",
                    json.dumps(channel.get("extra_headers"), ensure_ascii=False),
                )

    gemini_keys = _dedupe_strings([
        *(config.gemini_api_keys or []),
        *_channel_keys_for_provider(channels, {"gemini", "vertex_ai"}),
    ])
    anthropic_keys = _dedupe_strings([
        *(config.anthropic_api_keys or []),
        *_channel_keys_for_provider(channels, {"anthropic"}),
    ])
    openai_keys = _dedupe_strings([
        *(config.openai_api_keys or []),
        *_channel_keys_for_provider(channels, {"openai"}),
    ])
    deepseek_keys = _dedupe_strings([
        *(config.deepseek_api_keys or []),
        *_channel_keys_for_provider(channels, {"deepseek"}),
    ])

    _put_provider_keys(env, "GEMINI", gemini_keys)
    _put_provider_keys(env, "ANTHROPIC", anthropic_keys)
    _put_provider_keys(env, "OPENAI", openai_keys)
    _put_provider_keys(env, "DEEPSEEK", deepseek_keys)

    put("OPENAI_BASE_URL", config.openai_base_url or _first_channel_base_url(channels, {"openai"}))
    put_default("DAILY_SOURCE", "auto")
    put_default("DAILY_FETCH_RETRIES", str(DSA_ALPHASIFT_DAILY_FETCH_RETRIES))
    put_default("DAILY_FETCH_MAX_WORKERS", "1")
    put("LLM_CANDIDATE_CONTEXT_ENABLED", "false")
    put_default("LLM_CANDIDATE_CONTEXT_PROVIDERS", DSA_ALPHASIFT_CANDIDATE_CONTEXT_PROVIDERS)
    put_default("LLM_CANDIDATE_MULTIPLIER", str(DSA_ALPHASIFT_LLM_CANDIDATE_MULTIPLIER))
    put_default("LLM_MAX_CANDIDATES", str(_resolve_dsa_llm_max_candidates(max_results)))
    put_default("SNAPSHOT_SOURCE_PRIORITY", _resolve_alphasift_snapshot_source_priority(config))
    alphasift_data_dir = _resolve_alphasift_data_dir()
    put_default("ALPHASIFT_DATA_DIR", str(alphasift_data_dir))
    put_default("ALPHASIFT_FALLBACK_SNAPSHOT_PATH", str(alphasift_data_dir / "snapshot.last_good.json"))
    put_default("ALPHASIFT_DAILY_HISTORY_CACHE_DIR", str(alphasift_data_dir / "daily_history"))
    put_default("ALPHASIFT_INDUSTRY_PROVIDER_CACHE_DIR", str(alphasift_data_dir / "industry_provider_cache"))
    return env


def _resolve_hotspot_provider(provider: str) -> Tuple[str, Any]:
    requested = (provider or "").strip()
    if requested.lower() == "akshare":
        return requested, DsaEastMoneyHotspotProvider()
    if requested:
        return requested, requested
    configured = (os.getenv("INDUSTRY_PROVIDER") or "").strip()
    if configured.lower() == "akshare":
        return configured, DsaEastMoneyHotspotProvider()
    if configured:
        return configured, configured
    return "akshare", DsaEastMoneyHotspotProvider()


class DsaEastMoneyHotspotProvider:
    """Minimal EastMoney board provider for AlphaSift hotspot scoring."""

    _BASE_URL = "https://push2.eastmoney.com/api/qt/clist/get"
    _HTTP_TIMEOUT_SECONDS = 8
    _COMMON_PARAMS = {
        "pn": "1",
        "po": "1",
        "np": "1",
        "ut": "bd1d9ddb04089700cf9c27f6f7426281",
        "fltt": "2",
        "invt": "2",
        "fid": "f12",
        "fields": "f2,f3,f4,f12,f13,f14,f104,f105,f128,f136,f140,f141,f207",
    }
    _BROAD_BOARD_KEYWORDS = (
        "融资融券",
        "深股通",
        "沪股通",
        "创业板",
        "昨日",
        "机构重仓",
        "富时罗素",
        "MSCI",
        "标普",
        "上证",
        "深证",
        "中证",
        "HS300",
        "证金",
        "QFII",
        "基金",
        "转融券",
        "预增",
        "预盈",
        "亏损",
        "低价",
        "小盘股",
        "中盘股",
        "百元股",
        "破发",
        "破增发",
        "趋势股",
        "广东板块",
        "江苏板块",
        "浙江板块",
        "上海板块",
        "深圳特区",
        "央国企",
        "国企改革",
        "专精特新",
        "其他",
        "Ⅱ",
        "Ⅲ",
    )
    _CHANGE_EVENT_LABELS = {
        4: "快速拉升",
        8: "快速回落",
        16: "大幅上涨",
        32: "大幅下跌",
        64: "有大笔买入",
        128: "有大笔卖出",
        8193: "火箭发射",
        8194: "高台跳水",
        8201: "大笔买入",
        8202: "大笔卖出",
        8203: "封涨停板",
        8204: "打开涨停板",
        8207: "有打开跌停板",
        8208: "封跌停板",
        8209: "向上缺口",
        8210: "向下缺口",
        8211: "60日新高",
        8212: "60日新低",
        8213: "60日大幅上涨",
        8214: "60日大幅下跌",
        8215: "竞价上涨",
        8216: "竞价下跌",
        8217: "高开",
        8218: "低开",
        8219: "放量",
        8220: "缩量",
        8221: "向上突破",
        8222: "向下破位",
    }
    _METAL_TOPIC_GROUPS = {
        "钼": "小金属",
        "钨": "小金属",
        "钴": "小金属",
        "镍": "小金属",
        "锑": "小金属",
        "铟": "小金属",
        "锗": "小金属",
        "铅锌": "工业金属",
        "铜": "工业金属",
        "铝": "工业金属",
        "锡": "工业金属",
        "黄金": "贵金属",
        "白银": "贵金属",
        "贵金属": "贵金属",
    }
    def __init__(self) -> None:
        import requests

        self._board_changes_raw_cache: Any = None
        self._board_changes_frame_cache: Any = None
        self._constituent_cache: Dict[Tuple[str, str], Any] = {}
        self._session = requests.Session()
        self._request_lock = threading.RLock()
        self._last_request_ts = 0.0
        self._min_request_interval = 0.25

    def _eastmoney_get_once(self, url: str, **kwargs: Any) -> Any:
        with self._request_lock:
            elapsed = time.monotonic() - self._last_request_ts
            if elapsed < self._min_request_interval:
                time.sleep(self._min_request_interval - elapsed)
            try:
                return self._session.get(url, **kwargs)
            finally:
                self._last_request_ts = time.monotonic()

    def _eastmoney_get(self, url: str, **kwargs: Any) -> Any:
        import requests

        retryable_errors = (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.ChunkedEncodingError,
        )
        delays = (0.3, 0.8)
        last_error: Optional[BaseException] = None
        for attempt in range(len(delays) + 1):
            try:
                return self._eastmoney_get_once(url, **kwargs)
            except retryable_errors as exc:
                last_error = exc
                if attempt >= len(delays):
                    break
                logger.warning(
                    "AlphaSift EastMoney hotspot request failed; retrying attempt=%s: %s",
                    attempt + 1,
                    exc,
                )
                time.sleep(delays[attempt])
        assert last_error is not None
        raise last_error

    def stock_board_concept_name_em(self) -> Any:
        frame = self._fetch_board_changes_with_fallback()
        if frame is not None and not frame.empty:
            return frame
        frame = self._fetch_rankings_with_fallback("concept")
        if frame is not None and not frame.empty:
            return frame
        return self._fetch_board_names(source_fs="m:90 t:3 f:!50")

    def stock_board_industry_name_em(self) -> Any:
        concept_frame = self._fetch_board_changes_with_fallback()
        if concept_frame is not None and not concept_frame.empty:
            import pandas as pd

            return pd.DataFrame()
        frame = self._fetch_rankings_with_fallback("industry")
        if frame is not None and not frame.empty:
            return frame
        return self._fetch_board_names(source_fs="m:90 t:2 f:!50")

    def hotspot_rows(self, *, top: int = 12) -> List[Dict[str, Any]]:
        import pandas as pd

        frame = self.stock_board_concept_name_em()
        df = pd.DataFrame(frame)
        if df.empty:
            return []
        rows: List[Dict[str, Any]] = []
        for index, row in df.head(max(1, min(top, 50))).iterrows():
            name = _env_text(row.get("name") or row.get("板块名称") or row.get("行业名称") or row.get("名称"))
            if not name:
                continue
            change_pct = _safe_float(row.get("change_pct") or row.get("涨跌幅"))
            event_count = int(_safe_float(row.get("event_count") or row.get("observations")) or 0)
            leader = _env_text(row.get("leader"))
            leaders_raw = row.get("leaders")
            leaders = _list_text_values(leaders_raw) or ([leader] if leader else [])
            heat_score = _safe_float(row.get("heat_score"))
            if heat_score is None:
                heat_score = min(99.0, max(1.0, max(change_pct or 0.0, 0.0) * 9.0 + event_count / 120.0))
            trend_score = _safe_float(row.get("trend_score"))
            if trend_score is None:
                trend_score = self._derive_trend_score(change_pct=change_pct, event_count=event_count)
            persistence_score = _safe_float(row.get("persistence_score"))
            if persistence_score is None:
                persistence_score = self._derive_persistence_score(event_count=event_count)
            stage = _env_text(row.get("stage") or row.get("state")) or self._derive_hotspot_stage(
                change_pct=change_pct,
                event_count=event_count,
            )
            display_name = self._display_hotspot_name(name)
            rows.append({
                "topic": name,
                "name": display_name,
                "theme_group": self._hotspot_group(name),
                "source": "dsa_eastmoney_board_change",
                "rank": len(rows) + 1,
                "change_pct": change_pct,
                "heat_score": round(float(heat_score), 2),
                "trend_score": trend_score,
                "persistence_score": persistence_score,
                "observations": event_count,
                "state": stage,
                "stage": stage,
                "sample_stock_count": int(_safe_float(row.get("sample_stock_count")) or len(leaders)),
                "leaders": leaders,
            })
        return rows

    def stock_board_concept_cons_em(self, symbol: str = "") -> Any:
        cached = self._get_constituent_cache("concept", symbol)
        if cached is not None:
            return cached
        frames = [self._fetch_eastmoney_constituents(symbol, source="concept")]
        try:
            frames.append(self._fetch_ths_constituents(symbol))
        except Exception as exc:
            logger.warning(
                "AlphaSift THS constituent fetch failed for %s; falling back to alternative sources: %s",
                symbol,
                exc,
            )
        frames.append(self._fallback_constituents(symbol))
        frames.append(self._related_hotspot_constituents(symbol))
        frame = self._merge_constituent_frames(frames)
        self._set_constituent_cache("concept", symbol, frame)
        return frame

    def stock_board_industry_cons_em(self, symbol: str = "") -> Any:
        cached = self._get_constituent_cache("industry", symbol)
        if cached is not None:
            return cached
        frame = self._merge_constituent_frames([
            self._fetch_eastmoney_constituents(symbol, source="industry"),
            self._fallback_constituents(symbol),
        ])
        self._set_constituent_cache("industry", symbol, frame)
        return frame

    def hotspot_detail(self, topic: str) -> Dict[str, Any]:
        try:
            summary = self._find_board_change(topic)
        except Exception as exc:
            logger.warning(
                "AlphaSift board-change summary fetch failed for %s; continuing without summary: %s",
                topic,
                exc,
            )
            summary = {}
        if self._is_industry_hotspot(topic):
            stocks = self._normalize_constituent_records(self.stock_board_industry_cons_em(topic))
        else:
            stocks = self._normalize_constituent_records(self.stock_board_concept_cons_em(topic))
        stocks = self._enrich_constituent_quotes(stocks)
        route = self._build_hotspot_route(topic, summary)
        info = self._fetch_ths_info(topic)
        if info:
            route.append({
                "title": "同花顺板块概况",
                "description": "；".join(f"{key} {value}" for key, value in list(info.items())[:4]),
                "source": "ths_info",
            })
        if not stocks and summary:
            stock_code = _env_text(summary.get("板块异动最频繁个股及所属类型-股票代码"))
            stock_name = _env_text(summary.get("板块异动最频繁个股及所属类型-股票名称"))
            if stock_code or stock_name:
                stocks.append({
                    "code": stock_code,
                    "name": stock_name,
                    "role": "异动核心",
                    "change_pct": None,
                    "hot_stock_score": 60.0,
                })
        return _ensure_hotspot_detail_compat_fields({
            "topic": topic,
            "name": self._display_hotspot_name(topic),
            "canonical_topic": topic,
            "summary": self._build_hotspot_summary(topic, summary),
            "route": route,
            "stocks": stocks[:30],
            "leader_stocks": stocks[:30],
            "stock_count": len(stocks),
            "source_errors": [],
        })

    def _fetch_board_changes(self) -> Any:
        import pandas as pd

        if self._board_changes_frame_cache is not None:
            return self._board_changes_frame_cache.copy()

        df = self._fetch_board_changes_raw()
        if df is None or df.empty:
            return pd.DataFrame()
        rows = []
        for index, row in df.iterrows():
            topic = _env_text(row.get("板块名称"))
            if not topic or self._is_broad_board(topic):
                continue
            change_pct = _safe_float(row.get("涨跌幅"))
            event_count = int(_safe_float(row.get("板块异动总次数")) or 0)
            leader = _env_text(row.get("板块异动最频繁个股及所属类型-股票名称"))
            heat_score = min(99.0, max(1.0, event_count / 120.0 + max(change_pct or 0.0, 0.0) * 9.0))
            trend_score = self._derive_trend_score(change_pct=change_pct, event_count=event_count)
            persistence_score = self._derive_persistence_score(event_count=event_count)
            leaders = [leader] if leader else []
            stage = self._derive_hotspot_stage(change_pct=change_pct, event_count=event_count)
            rows.append({
                "name": topic,
                "change_pct": change_pct,
                "rank": index + 1,
                "heat_score": heat_score,
                "trend_score": trend_score,
                "persistence_score": persistence_score,
                "observations": event_count,
                "state": stage,
                "stage": stage,
                "sample_stock_count": len(leaders),
                "leaders": leaders,
                "leader": leader,
                "event_count": event_count,
            })
        rows.sort(key=lambda item: (item.get("heat_score") or 0, item.get("event_count") or 0), reverse=True)
        frame = pd.DataFrame(rows)
        self._board_changes_frame_cache = frame
        return frame.copy()

    def _fetch_board_changes_raw(self) -> Any:
        import akshare as ak

        if self._board_changes_raw_cache is not None:
            return self._board_changes_raw_cache.copy()
        df = ak.stock_board_change_em()
        self._board_changes_raw_cache = df
        return df.copy() if df is not None else df

    def _fetch_board_changes_with_fallback(self) -> Any:
        import pandas as pd

        try:
            return self._fetch_board_changes()
        except Exception as exc:
            logger.warning("AlphaSift hotspot board-change fetch failed; falling back to ranking/board names: %s", exc)
            return pd.DataFrame()

    def _is_broad_board(self, name: str) -> bool:
        return any(keyword in name for keyword in self._BROAD_BOARD_KEYWORDS)

    def _fetch_rankings(self, source: str) -> Any:
        import pandas as pd

        manager = _get_dsa_fetcher_manager()
        fetch = manager.get_concept_rankings if source == "concept" else manager.get_sector_rankings
        top, _bottom = fetch(100)
        rows = []
        for index, item in enumerate(top or []):
            name = _env_text((item or {}).get("name"))
            if not name:
                continue
            rows.append({
                "name": name,
                "change_pct": (item or {}).get("change_pct"),
                "rank": index + 1,
            })
        return pd.DataFrame(rows)

    def _fetch_rankings_with_fallback(self, source: str) -> Any:
        import pandas as pd

        try:
            return self._fetch_rankings(source)
        except Exception as exc:
            logger.warning("AlphaSift hotspot %s ranking fetch failed; falling back to board names: %s", source, exc)
            return pd.DataFrame()

    def _fetch_board_names(self, *, source_fs: str) -> Any:
        import pandas as pd

        params = dict(self._COMMON_PARAMS)
        params.update({"pz": "100", "fs": source_fs})
        response = self._eastmoney_get(
            self._BASE_URL,
            params=params,
            timeout=self._HTTP_TIMEOUT_SECONDS,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/plain,*/*"},
        )
        response.raise_for_status()
        payload = response.json()
        rows = ((payload.get("data") or {}).get("diff") or []) if isinstance(payload, dict) else []
        normalized = [
            {
                "板块名称": str(row.get("f14") or "").strip(),
                "涨跌幅": row.get("f3"),
                "序号": index + 1,
                "name": str(row.get("f14") or "").strip(),
                "change_pct": row.get("f3"),
                "rank": index + 1,
                "leader": str(row.get("f140") or row.get("f128") or "").strip(),
                "up_count": row.get("f104"),
                "down_count": row.get("f105"),
                "source": "eastmoney_push2_board_spot",
            }
            for index, row in enumerate(rows)
            if str(row.get("f14") or "").strip()
        ]
        return pd.DataFrame(normalized)

    def _find_board_change(self, topic: str) -> Dict[str, Any]:
        df = self._fetch_board_changes_raw()
        if df is None or df.empty:
            return {}
        rows = df[df["板块名称"].astype(str) == topic]
        if rows.empty:
            rows = df[df["板块名称"].astype(str).str.contains(re.escape(topic), case=False, na=False)]
        if rows.empty:
            return {}
        return rows.iloc[0].to_dict()

    def _is_industry_hotspot(self, topic: str) -> bool:
        # EastMoney board-change rows are concept-like hot boards; if the topic is
        # already in that live change set, avoid an extra industry request.
        try:
            concept_frame = self._fetch_board_changes_with_fallback()
            if self._board_frame_contains_topic(concept_frame, topic):
                return False
        except Exception:
            pass
        try:
            frame = self.stock_board_industry_name_em()
        except Exception as exc:
            logger.warning(
                "AlphaSift industry hotspot source check failed for %s; using concept constituents: %s",
                topic,
                exc,
            )
            return False
        return self._board_frame_contains_topic(frame, topic)

    def _derive_trend_score(self, *, change_pct: Optional[float], event_count: int) -> float:
        change_component = max(change_pct or 0.0, 0.0) * 12.0
        event_component = min(event_count / 8.0, 45.0)
        return round(min(99.0, max(1.0, change_component + event_component)), 1)

    def _derive_persistence_score(self, *, event_count: int) -> float:
        return round(min(99.0, max(1.0, event_count / 3.0)), 1)

    def _derive_hotspot_stage(self, *, change_pct: Optional[float], event_count: int) -> str:
        positive_change = max(change_pct or 0.0, 0.0)
        if event_count >= 180 and positive_change >= 3.0:
            return "加速发酵"
        if event_count >= 90:
            return "持续发酵"
        if positive_change >= 5.0:
            return "快速拉升"
        return "初次异动"

    def _hotspot_group(self, topic: str) -> str:
        topic_text = _env_text(topic)
        for keyword, group in self._METAL_TOPIC_GROUPS.items():
            if keyword and keyword in topic_text:
                return group
        return ""

    def _display_hotspot_name(self, topic: str) -> str:
        topic_text = _env_text(topic)
        group = self._hotspot_group(topic_text)
        if group and topic_text != group:
            return f"{group} · {topic_text}"
        return topic_text

    def _board_frame_contains_topic(self, frame: Any, topic: str) -> bool:
        import pandas as pd

        topic_text = _env_text(topic)
        if not topic_text:
            return False
        df = pd.DataFrame(frame)
        if df.empty:
            return False
        for column in ("name", "板块名称", "行业名称", "名称"):
            if column not in df.columns:
                continue
            values = df[column].map(_env_text)
            if bool((values == topic_text).any()):
                return True
        return False

    def _build_hotspot_summary(self, topic: str, summary: Dict[str, Any]) -> str:
        if not summary:
            return f"{topic} 当前暂无可用的板块异动摘要。"
        change_pct = _safe_float(summary.get("涨跌幅"))
        event_count = int(_safe_float(summary.get("板块异动总次数")) or 0)
        leader = _env_text(summary.get("板块异动最频繁个股及所属类型-股票名称"))
        action = _env_text(summary.get("板块异动最频繁个股及所属类型-买卖方向"))
        parts = [f"{topic} 当前涨跌幅 {change_pct:.2f}%" if change_pct is not None else f"{topic} 当前有异动记录"]
        if event_count:
            parts.append(f"盘中异动 {event_count} 次")
        if leader:
            parts.append(f"高频异动个股为 {leader}{f'（{action}）' if action else ''}")
        return "，".join(parts) + "。"

    def _build_hotspot_route(self, topic: str, summary: Dict[str, Any]) -> List[Dict[str, Any]]:
        route_by_date: Dict[str, Dict[str, Any]] = {}
        today = datetime.now().date().isoformat()

        def put_daily_item(*, date: str, title: str, description: str, source: str) -> None:
            day = date or today
            existing = route_by_date.get(day)
            if existing:
                existing["description"] = f"{existing['description']}；{description}"
                if source and source not in str(existing.get("source") or ""):
                    existing["source"] = f"{existing.get('source')},{source}"
                return
            route_by_date[day] = {
                "title": title,
                "description": description,
                "source": source,
                "date": day,
                "published_at": day,
            }

        ths_event = self._fetch_ths_summary_event(topic)
        if ths_event:
            event_date = self._extract_route_date(ths_event) or today
            put_daily_item(
                date=event_date,
                title="题材驱动",
                description=ths_event,
                source="ths_summary",
            )
        if summary:
            change_events = self._parse_change_events(summary.get("板块具体异动类型列表及出现次数"))[:5]
            event_text = "；".join(f"{item['label']}出现 {item['count']} 次" for item in change_events)
            description = self._build_hotspot_summary(topic, summary)
            if event_text:
                description = f"{description} 当日结构：{event_text}。"
            put_daily_item(
                date=today,
                title="当日发酵",
                description=description,
                source="eastmoney_board_change",
            )
        route = [
            route_by_date[date]
            for date in sorted(route_by_date.keys(), reverse=True)
        ]
        if not route:
            route.append({
                "title": "等待发酵",
                "description": "暂未获取到明确催化事件，可继续观察涨跌幅、成交额和核心个股联动。",
                "source": "fallback",
                "date": today,
                "published_at": today,
            })
        return route

    def _extract_route_date(self, text: str) -> str:
        match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", text or "")
        if not match:
            return ""
        year, month, day = match.groups()
        return f"{year}-{int(month):02d}-{int(day):02d}"

    def _parse_change_events(self, raw: Any) -> List[Dict[str, Any]]:
        if isinstance(raw, str):
            try:
                import ast

                raw = ast.literal_eval(raw)
            except Exception:
                raw = []
        events = []
        for item in raw or []:
            if not isinstance(item, dict):
                continue
            event_type = int(_safe_float(item.get("t")) or 0)
            count = int(_safe_float(item.get("ct")) or 0)
            if not count:
                continue
            events.append({
                "type": event_type,
                "label": self._CHANGE_EVENT_LABELS.get(event_type, f"异动类型 {event_type}"),
                "count": count,
            })
        return sorted(events, key=lambda item: item["count"], reverse=True)

    def _fetch_ths_summary_event(self, topic: str) -> str:
        import akshare as ak

        try:
            df = ak.stock_board_concept_summary_ths()
        except Exception:
            return ""
        if df is None or df.empty:
            return ""
        if "概念名称" not in df.columns:
            logger.warning(
                "AlphaSift THS summary missing required column '概念名称'; skip enrichment.",
            )
            return ""
        rows = df[df["概念名称"].astype(str) == topic]
        if rows.empty:
            rows = df[df["概念名称"].astype(str).str.contains(re.escape(topic), case=False, na=False)]
        if rows.empty:
            return ""
        row = rows.iloc[0]
        date = _env_text(row.get("日期"))
        event = _env_text(row.get("驱动事件"))
        return f"{date}：{event}" if date and event else event

    def _fetch_ths_info(self, topic: str) -> Dict[str, str]:
        import akshare as ak

        try:
            df = ak.stock_board_concept_info_ths(symbol=topic)
        except Exception:
            return {}
        if df is None or df.empty or "项目" not in df.columns or "值" not in df.columns:
            return {}
        return {
            _env_text(row.get("项目")): _env_text(row.get("值"))
            for _, row in df.iterrows()
            if _env_text(row.get("项目"))
        }

    def _fetch_eastmoney_constituents(self, topic: str, *, source: str) -> Any:
        import akshare as ak

        try:
            if source == "industry":
                return ak.stock_board_industry_cons_em(symbol=topic)
            return ak.stock_board_concept_cons_em(symbol=topic)
        except Exception:
            return None

    def _fetch_ths_constituents(self, topic: str) -> Any:
        import pandas as pd
        import requests

        code = self._resolve_ths_concept_code(topic)
        if not code:
            return pd.DataFrame()
        url = f"http://q.10jqka.com.cn/gn/detail/code/{code}/"
        response = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "http://q.10jqka.com.cn/gn/"},
            timeout=self._HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        html = response.content.decode("gbk", "ignore")
        rows = []
        seen = set()
        for match in re.finditer(r">(\d{6})<.*?>([^<>\n]{2,12})<", html, re.S):
            code_text = match.group(1)
            name_text = re.sub(r"\s+", "", match.group(2))
            if code_text in seen or not name_text or re.search(r"\d", name_text):
                continue
            seen.add(code_text)
            rows.append({"code": code_text, "name": name_text})
            if len(rows) >= 80:
                break
        return pd.DataFrame(rows)

    def _resolve_ths_concept_code(self, topic: str) -> str:
        import akshare as ak

        try:
            df = ak.stock_board_concept_name_ths()
        except Exception:
            return ""
        if df is None or df.empty:
            return ""
        rows = df[df["name"].astype(str) == topic]
        if rows.empty:
            rows = df[df["name"].astype(str).str.contains(re.escape(topic), case=False, na=False)]
        if rows.empty and topic.endswith("概念"):
            base = topic[:-2]
            rows = df[df["name"].astype(str).str.contains(re.escape(base), case=False, na=False)]
        if rows.empty:
            return ""
        return _env_text(rows.iloc[0].get("code"))

    def _fallback_constituents(self, topic: str) -> Any:
        import pandas as pd

        try:
            summary = self._find_board_change(topic)
        except Exception as exc:
            logger.warning(
                "AlphaSift board-change constituent fallback failed for %s; trying other sources: %s",
                topic,
                exc,
            )
            return pd.DataFrame()
        code = _env_text(summary.get("板块异动最频繁个股及所属类型-股票代码"))
        name = _env_text(summary.get("板块异动最频繁个股及所属类型-股票名称"))
        if not code and not name:
            return pd.DataFrame()
        return pd.DataFrame([{
            "code": code,
            "name": name,
            "change_pct": None,
            "hot_stock_score": 60.0,
        }])

    def _related_hotspot_constituents(self, topic: str) -> Any:
        import pandas as pd

        group = self._hotspot_group(topic)
        if not group:
            return pd.DataFrame()
        try:
            raw = self._fetch_board_changes_raw()
        except Exception:
            return pd.DataFrame()
        df = pd.DataFrame(raw)
        if df.empty:
            return pd.DataFrame()
        rows: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for _, row in df.iterrows():
            board_name = _env_text(row.get("板块名称"))
            if not board_name or self._hotspot_group(board_name) != group:
                continue
            code = _env_text(row.get("板块异动最频繁个股及所属类型-股票代码"))
            name = _env_text(row.get("板块异动最频繁个股及所属类型-股票名称"))
            if not code and not name:
                continue
            key = code or name
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "code": code,
                "name": name,
                "change_pct": _safe_float(row.get("涨跌幅")),
                "role": f"{group}活跃股",
                "hot_stock_score": 35.0,
                "source": "eastmoney_board_change.related_group",
            })
            if len(rows) >= 12:
                break
        return pd.DataFrame(rows)

    def _get_constituent_cache(self, source: str, topic: str) -> Any:
        import pandas as pd

        if not hasattr(self, "_constituent_cache"):
            self._constituent_cache = {}
        frame = self._constituent_cache.get((source, _env_text(topic)))
        if frame is None:
            return None
        return pd.DataFrame(frame).copy()

    def _set_constituent_cache(self, source: str, topic: str, frame: Any) -> None:
        import pandas as pd

        if not hasattr(self, "_constituent_cache"):
            self._constituent_cache = {}
        self._constituent_cache[(source, _env_text(topic))] = pd.DataFrame(frame).copy()

    def _merge_constituent_frames(self, frames: List[Any]) -> Any:
        import pandas as pd

        merged: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for frame in frames:
            df = pd.DataFrame(frame)
            if df.empty:
                continue
            for _, row in df.iterrows():
                code = _env_text(row.get("code") or row.get("代码") or row.get("证券代码"))
                name = _env_text(row.get("name") or row.get("名称") or row.get("股票名称"))
                if not code and not name:
                    continue
                key = code or name
                if key in seen:
                    continue
                seen.add(key)
                record = row.to_dict()
                record.setdefault("code", code)
                record.setdefault("name", name)
                merged.append(record)
        return pd.DataFrame(merged)

    def _enrich_constituent_quotes(self, stocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        codes = [str(item.get("code") or "").strip() for item in stocks if item.get("code")]
        codes = [code for code in codes if code][:12]
        if len(codes) < 4:
            return stocks
        try:
            manager = _get_dsa_fetcher_manager()
            manager.prefetch_realtime_quotes(codes)
        except Exception as exc:
            logger.debug("AlphaSift hotspot quote prefetch skipped: %s", exc)
            return stocks
        quote_by_code: Dict[str, Any] = {}
        for code in codes:
            try:
                quote = manager.get_realtime_quote(code, log_final_failure=False)
            except Exception:
                quote = None
            if quote is not None:
                quote_by_code[code] = quote
        if not quote_by_code:
            return stocks
        enriched: List[Dict[str, Any]] = []
        for item in stocks:
            next_item = dict(item)
            code = str(next_item.get("code") or "").strip()
            quote = quote_by_code.get(code)
            if quote is not None:
                if next_item.get("change_pct") is None:
                    next_item["change_pct"] = _safe_float(getattr(quote, "change_pct", None))
                if next_item.get("amount") is None:
                    next_item["amount"] = _safe_float(getattr(quote, "amount", None))
                if next_item.get("turnover_rate") is None:
                    next_item["turnover_rate"] = _safe_float(getattr(quote, "turnover_rate", None))
                if next_item.get("volume_ratio") is None:
                    next_item["volume_ratio"] = _safe_float(getattr(quote, "volume_ratio", None))
                if next_item.get("hot_stock_score") in (None, 0.0):
                    next_item["hot_stock_score"] = min(99.0, max(1.0, abs(next_item.get("change_pct") or 0.0) * 8.0))
            enriched.append(next_item)
        return enriched

    def _normalize_constituent_records(self, frame: Any) -> List[Dict[str, Any]]:
        import pandas as pd

        df = pd.DataFrame(frame)
        if df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            code = _env_text(row.get("code") or row.get("代码") or row.get("证券代码"))
            name = _env_text(row.get("name") or row.get("名称") or row.get("股票名称"))
            if not code and not name:
                continue
            records.append({
                "code": code,
                "name": name,
                "change_pct": _safe_float(row.get("change_pct") or row.get("涨跌幅") or row.get("涨幅")),
                "amount": _safe_float(row.get("amount") or row.get("成交额") or row.get("成交金额")),
                "turnover_rate": _safe_float(row.get("turnover_rate") or row.get("换手率")),
                "volume_ratio": _safe_float(row.get("volume_ratio") or row.get("量比")),
                "role": _env_text(row.get("role")) or "概念股",
                "hot_stock_score": _safe_float(row.get("hot_stock_score")) or 0.0,
            })
        return records


def _build_alphasift_context(config: Config, *, max_results: Optional[int] = None) -> Dict[str, Any]:
    # context.llm.model/fallback/model_list 与 LiteLLM 路由语义保持一致，
    # 参见 https://docs.litellm.ai/docs/proxy/configs#the-model_list-key
    channels = _normalize_dsa_llm_channels(config)
    litellm_model, fallback_models = _resolve_alphasift_llm_models(config)
    return {
        "llm": {
            "model": litellm_model,
            "fallback_models": fallback_models,
            "temperature": config.llm_temperature,
            "channels": channels,
            "model_list": _build_alphasift_litellm_model_list(config, channels),
            "litellm_config_path": config.litellm_config_path or "",
            "candidate_context_enabled": False,
            "candidate_multiplier": DSA_ALPHASIFT_LLM_CANDIDATE_MULTIPLIER,
            "max_candidates": _resolve_dsa_llm_max_candidates(max_results),
        },
        "dsa": {
            "contract_version": "1",
            "mode": "pre_rank_light",
            "max_candidates": DSA_PRE_RANK_CONTEXT_MAX_CANDIDATES,
            "include_news": False,
            "news_max_results": 0,
            "capabilities": [
                "candidate_context",
                "daily_history",
                "realtime_quote",
                "fundamental_context",
            ],
            "get_candidate_context": get_dsa_candidate_context,
            "get_daily_history": get_dsa_daily_history,
            "get_realtime_quote": get_dsa_realtime_quote,
            "get_fundamental_context": get_dsa_fundamental_context,
        },
    }

@contextmanager
def _alphasift_litellm_headers(config: Config) -> Iterator[None]:
    header_routes = _build_alphasift_litellm_header_routes(config)
    if not header_routes:
        yield
        return

    try:
        litellm_module = importlib.import_module("litellm")
    except Exception:
        yield
        return

    completion = getattr(litellm_module, "completion", None)
    if not callable(completion):
        yield
        return

    bridge_completion = getattr(completion, _ALPHASIFT_LITELLM_COMPLETION_ATTR, None)
    if bridge_completion:
        token = _ALPHASIFT_LITELLM_COMPLETION_ROUTES.set(
            tuple(route.copy() for route in header_routes),
        )
        try:
            yield
        finally:
            _ALPHASIFT_LITELLM_COMPLETION_ROUTES.reset(token)
        return

    original_completion = completion

    def completion_with_dsa_headers(*args: Any, **kwargs: Any) -> Any:
        routes = _ALPHASIFT_LITELLM_COMPLETION_ROUTES.get()
        if routes:
            headers = _match_alphasift_litellm_headers(args, kwargs, routes)
            if headers:
                existing_headers = kwargs.get("extra_headers")
                if isinstance(existing_headers, dict):
                    merged_headers = dict(headers)
                    merged_headers.update(existing_headers)
                    kwargs = dict(kwargs)
                    kwargs["extra_headers"] = merged_headers
                elif existing_headers in (None, ""):
                    kwargs = dict(kwargs)
                    kwargs["extra_headers"] = dict(headers)
        return original_completion(*args, **kwargs)

    setattr(completion_with_dsa_headers, _ALPHASIFT_LITELLM_COMPLETION_ATTR, True)
    setattr(completion_with_dsa_headers, "_alphasift_litellm_completion_original", original_completion)
    completion_with_dsa_headers.__name__ = "completion_with_dsa_headers"

    if completion is not completion_with_dsa_headers:
        with _ALPHASIFT_LITELLM_COMPLETION_LOCK:
            if not getattr(getattr(litellm_module, "completion", None), _ALPHASIFT_LITELLM_COMPLETION_ATTR, False):
                setattr(litellm_module, "completion", completion_with_dsa_headers)

    token = _ALPHASIFT_LITELLM_COMPLETION_ROUTES.set(
        tuple(route.copy() for route in header_routes),
    )
    try:
        yield
    finally:
        _ALPHASIFT_LITELLM_COMPLETION_ROUTES.reset(token)


def _build_alphasift_litellm_model_list(config: Config, channels: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    explicit_model_list = _to_plain(config.llm_model_list or [])
    if isinstance(explicit_model_list, list) and explicit_model_list:
        return explicit_model_list
    return _channel_litellm_model_list(channels)


def _channel_litellm_model_list(channels: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    model_list_builder = getattr(Config, "_channels_to_model_list", None)
    if callable(model_list_builder):
        return _to_plain(model_list_builder(channels))

    model_list: List[Dict[str, Any]] = []
    for channel in channels:
        headers = dict(channel.get("extra_headers") or {})
        base_url = _env_text(channel.get("base_url"))
        for model_name in channel.get("models") or []:
            for api_key in channel.get("api_keys") or []:
                litellm_params: Dict[str, Any] = {"model": model_name}
                if api_key:
                    litellm_params["api_key"] = api_key
                if base_url:
                    litellm_params["api_base"] = base_url
                if headers:
                    litellm_params["extra_headers"] = dict(headers)
                model_list.append({"model_name": model_name, "litellm_params": litellm_params})
    return model_list


def _build_alphasift_litellm_header_routes(config: Config) -> List[Dict[str, Any]]:
    channels = _normalize_dsa_llm_channels(config)
    model_list = _build_alphasift_litellm_model_list(config, channels)
    routes: List[Dict[str, Any]] = []
    for entry in model_list:
        if not isinstance(entry, dict):
            continue
        params = entry.get("litellm_params") or {}
        if not isinstance(params, dict):
            continue
        headers = params.get("extra_headers")
        if not isinstance(headers, dict) or not headers:
            continue
        model_names = _dedupe_strings([
            entry.get("model_name"),
            params.get("model"),
        ])
        if not model_names:
            continue
        routes.append(
            {
                "models": model_names,
                "api_key": _env_text(params.get("api_key")),
                "api_base": _env_text(params.get("api_base") or params.get("base_url")),
                "extra_headers": dict(headers),
            }
        )
    return routes


def _match_alphasift_litellm_headers(
    args: Tuple[Any, ...],
    kwargs: Dict[str, Any],
    routes: List[Dict[str, Any]],
) -> Dict[str, Any]:
    model = _env_text(kwargs.get("model"))
    if not model and args:
        model = _env_text(args[0])
    if not model:
        return {}

    api_key = _env_text(kwargs.get("api_key"))
    api_base = _env_text(kwargs.get("api_base") or kwargs.get("base_url"))
    for route in routes:
        if model not in set(route.get("models") or []):
            continue
        route_api_key = _env_text(route.get("api_key"))
        if route_api_key and api_key and route_api_key != api_key:
            continue
        route_api_base = _env_text(route.get("api_base"))
        if route_api_base and api_base and route_api_base != api_base:
            continue
        headers = route.get("extra_headers")
        return dict(headers) if isinstance(headers, dict) else {}
    return {}


def _resolve_dsa_llm_max_candidates(max_results: Optional[int]) -> int:
    requested = max_results if isinstance(max_results, int) and max_results > 0 else DSA_ENRICHMENT_MAX_CANDIDATES
    dynamic_cap = max(DSA_ALPHASIFT_LLM_MAX_CANDIDATES, requested)
    return min(
        dynamic_cap,
        max(requested, requested * DSA_ALPHASIFT_LLM_CANDIDATE_MULTIPLIER),
    )


def _resolve_alphasift_llm_models(config: Config) -> Tuple[str, List[str]]:
    primary = _env_text(config.litellm_model)
    configured_models = get_configured_llm_models(config.llm_model_list or [])
    configured_model_set = set(configured_models)

    if configured_models and (
        not primary or (primary not in configured_model_set and _is_managed_litellm_model(primary))
    ):
        primary = configured_models[0]

    raw_fallbacks = _dedupe_strings(config.litellm_fallback_models or [])
    if not configured_models:
        return primary, [model for model in raw_fallbacks if model != primary]

    fallback_models: List[str] = []
    seen = {primary} if primary else set()

    for model in raw_fallbacks:
        if model in seen:
            continue
        if model in configured_model_set or not _is_managed_litellm_model(model):
            fallback_models.append(model)
            seen.add(model)

    for model in configured_models:
        if model and model not in seen:
            fallback_models.append(model)
            seen.add(model)

    return primary, fallback_models


def _is_managed_litellm_model(model: str) -> bool:
    text = _env_text(model)
    if not text:
        return False
    provider = text.split("/", 1)[0].lower() if "/" in text else "openai"
    return provider in ALPHASIFT_MANAGED_LITELLM_PROVIDERS


def _normalize_dsa_llm_channels(config: Config) -> List[Dict[str, Any]]:
    channels: List[Dict[str, Any]] = []
    for index, raw in enumerate(config.llm_channels or []):
        if not isinstance(raw, dict):
            continue
        name = _env_text(raw.get("name")) or f"channel{index + 1}"
        api_keys = _dedupe_strings(raw.get("api_keys") if isinstance(raw.get("api_keys"), list) else [])
        models = _dedupe_strings(raw.get("models") if isinstance(raw.get("models"), list) else [])
        channel = {
            "name": name,
            "protocol": _env_text(raw.get("protocol")),
            "base_url": _env_text(raw.get("base_url")),
            "api_keys": api_keys,
            "models": models,
            "extra_headers": raw.get("extra_headers") if isinstance(raw.get("extra_headers"), dict) else {},
            "enabled": bool(raw.get("enabled", True)),
        }
        if channel["enabled"] and (api_keys or models or channel["base_url"] or channel["extra_headers"]):
            channels.append(channel)
    return channels


def _channel_keys_for_provider(channels: List[Dict[str, Any]], providers: set[str]) -> List[str]:
    keys: List[str] = []
    for channel in channels:
        protocol = _env_text(channel.get("protocol")).lower()
        models = channel.get("models") or []
        model_providers = {
            str(model).split("/", 1)[0].lower()
            for model in models
            if isinstance(model, str) and "/" in model
        }
        if protocol in providers or model_providers.intersection(providers):
            keys.extend(channel.get("api_keys") or [])
    return keys


def _first_channel_base_url(channels: List[Dict[str, Any]], providers: set[str]) -> str:
    for channel in channels:
        protocol = _env_text(channel.get("protocol")).lower()
        base_url = _env_text(channel.get("base_url"))
        if base_url and protocol in providers:
            return base_url
    return ""


def _put_provider_keys(env: Dict[str, str], provider: str, keys: List[str]) -> None:
    if not keys:
        return
    env[f"{provider}_API_KEYS"] = ",".join(keys)
    env[f"{provider}_API_KEY"] = keys[0]


def _dedupe_strings(values: Any) -> List[str]:
    result: List[str] = []
    seen: set[str] = set()
    if not isinstance(values, list):
        return result
    for value in values:
        text = _env_text(value)
        if not text or text in seen:
            continue
        result.append(text)
        seen.add(text)
    return result


def _env_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return text


def _get_dsa_fetcher_manager() -> Any:
    global _DSA_FETCHER_MANAGER
    if _DSA_FETCHER_MANAGER is None:
        with _DSA_FETCHER_MANAGER_LOCK:
            if _DSA_FETCHER_MANAGER is None:
                from peakzig.providers import DataFetcherManager

                _DSA_FETCHER_MANAGER = DataFetcherManager()
    return _DSA_FETCHER_MANAGER


def _get_dsa_search_service() -> Any:
    from peakzig.core.search_service import get_search_service

    return get_search_service()


def get_dsa_daily_history(stock_code: str, *, lookback_days: int = 120) -> Tuple[Any, str]:
    from peakzig.core.services.history_loader import load_history_df

    normalized_code = _env_text(stock_code).zfill(6)
    days = max(int(lookback_days or 0), 30)
    return load_history_df(normalized_code, days=days)


def _normalize_dsa_daily_history(raw_df: Any) -> Any:
    if raw_df is None:
        return None

    import pandas as pd

    df = pd.DataFrame(raw_df).copy()
    if df.empty:
        return df

    aliases = {
        "date": ("date", "trade_date", "datetime", "日期"),
        "open": ("open", "开盘"),
        "high": ("high", "最高"),
        "low": ("low", "最低"),
        "close": ("close", "收盘", "price"),
        "volume": ("volume", "vol", "成交量"),
        "amount": ("amount", "成交额"),
    }
    normalized = pd.DataFrame(index=df.index)
    for target, candidates in aliases.items():
        source_column = next((column for column in candidates if column in df.columns), None)
        if source_column is not None:
            normalized[target] = df[source_column]

    if "close" not in normalized.columns:
        return pd.DataFrame()
    for column in ("open", "high", "low"):
        if column not in normalized.columns:
            normalized[column] = normalized["close"]
    if "volume" not in normalized.columns:
        normalized["volume"] = 0

    if "date" in normalized.columns:
        normalized["date"] = normalized["date"].map(_normalize_daily_date_value)

    for column in ("open", "high", "low", "close", "volume", "amount"):
        if column in normalized.columns:
            normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    normalized = normalized.dropna(subset=["close"])
    return normalized.reset_index(drop=True)


def _normalize_daily_date_value(value: Any) -> str:
    text = _env_text(value)
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text


def get_dsa_realtime_quote(stock_code: str) -> Dict[str, Any]:
    manager = _get_dsa_fetcher_manager()
    quote = manager.get_realtime_quote(stock_code, log_final_failure=False)
    if quote is None:
        return {}
    if hasattr(quote, "to_dict") and callable(quote.to_dict):
        return _remove_non_finite_json_values(quote.to_dict())
    payload = _to_plain(quote)
    return _remove_non_finite_json_values(payload if isinstance(payload, dict) else {})


def get_dsa_fundamental_context(stock_code: str) -> Dict[str, Any]:
    manager = _get_dsa_fetcher_manager()
    context = manager.get_fundamental_context(stock_code, budget_seconds=4.0)
    return _compact_fundamental_context(_remove_non_finite_json_values(_to_plain(context)))


def get_dsa_belong_boards(stock_code: str) -> List[Dict[str, Any]]:
    manager = _get_dsa_fetcher_manager()
    boards = manager.get_belong_boards(stock_code)
    if not isinstance(boards, list):
        return []
    normalized: List[Dict[str, Any]] = []
    for item in boards:
        payload = _remove_non_finite_json_values(_to_plain(item))
        if not isinstance(payload, dict):
            continue
        name = _env_text(payload.get("name"))
        if not name:
            continue
        board: Dict[str, Any] = {"name": name}
        board_type = _env_text(payload.get("type"))
        board_code = _env_text(payload.get("code"))
        if board_type:
            board["type"] = board_type
        if board_code:
            board["code"] = board_code
        normalized.append(board)
    return normalized


def search_dsa_stock_news(stock_code: str, stock_name: str = "", max_results: int = 3) -> Dict[str, Any]:
    service = _get_dsa_search_service()
    if not getattr(service, "is_available", False):
        return {
            "success": False,
            "error": "peakzig search service unavailable",
            "results": [],
        }

    response = service.search_stock_news(stock_code, stock_name or stock_code, max_results=max_results)
    results = []
    for item in getattr(response, "results", []) or []:
        results.append(
            {
                "title": getattr(item, "title", ""),
                "snippet": getattr(item, "snippet", ""),
                "url": getattr(item, "url", ""),
                "source": getattr(item, "source", ""),
                "published_date": getattr(item, "published_date", None),
            }
        )
    return _remove_non_finite_json_values(
        {
            "query": getattr(response, "query", ""),
            "provider": getattr(response, "provider", ""),
            "success": bool(getattr(response, "success", False)),
            "error": getattr(response, "error_message", None),
            "results": results,
        }
    )


def get_dsa_candidate_context(
    stock_code: str,
    stock_name: str = "",
    *,
    include_news: bool = False,
    include_fundamentals: bool = True,
    mode: str = "pre_rank_light",
) -> Dict[str, Any]:
    candidate = {"code": stock_code, "name": stock_name, "raw": {}}
    context = _build_dsa_candidate_context(
        candidate,
        include_news=include_news,
        include_fundamentals=include_fundamentals,
        profile=mode or "pre_rank_light",
    )
    return context.get("dsa_context", {})


def _enrich_candidates_with_dsa(
    candidates: List[Dict[str, Any]],
    *,
    progress_callback: Optional[DSAScreenProgressCallback] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    enriched_count = 0
    warnings: List[str] = []
    limit = min(len(candidates), DSA_ENRICHMENT_MAX_CANDIDATES)

    for index, candidate in enumerate(candidates):
        if index >= limit:
            continue
        code = _env_text(candidate.get("code")) or f"rank-{candidate.get('rank', index + 1)}"
        name = _env_text(candidate.get("name")) or code
        _emit_dsa_screen_progress(
            progress_callback,
            32 + int(8 * index / max(limit, 1)),
            f"正在补齐候选上下文 {index + 1}/{limit}：{name}({code})",
        )
        existing_context = candidate.get("dsa_context")
        if (
            isinstance(existing_context, dict)
            and existing_context.get("enriched")
            and _candidate_has_dsa_news(candidate)
        ):
            enriched_count += 1
            existing_warnings = existing_context.get("warnings") or []
            if isinstance(existing_warnings, list):
                warnings.extend(str(item) for item in existing_warnings if item)
            elif existing_warnings:
                warnings.append(str(existing_warnings))
            continue
        try:
            enriched = _build_dsa_candidate_context(
                candidate,
                include_news=True,
                include_fundamentals=True,
                profile="post_rank_full",
            )
            candidate.update(enriched)
            if enriched.get("dsa_context", {}).get("enriched"):
                enriched_count += 1
            warnings.extend(enriched.get("dsa_context", {}).get("warnings") or [])
        except Exception as exc:  # noqa: BLE001 - DSA enrichment must not block screening.
            message = f"{code}: {exc}"
            warnings.append(message)
            logger.warning("DSA enrichment failed for AlphaSift candidate %s: %s", code, exc)
            candidate["dsa_context"] = {
                "enriched": False,
                "warnings": [message],
            }
        _emit_dsa_screen_progress(
            progress_callback,
            34 + int(8 * (index + 1) / max(limit, 1)),
            f"候选上下文已处理 {index + 1}/{limit}：{name}({code})",
        )

    return candidates, {
        "enabled": True,
        "max_candidates": DSA_ENRICHMENT_MAX_CANDIDATES,
        "requested_count": limit,
        "enriched_count": enriched_count,
        "warnings": _dedupe_strings(warnings),
    }


def _dsa_question_stock_review_availability(config: Config) -> Tuple[bool, str]:
    try:
        from peakzig.core.agent.litellm_route_resolution import resolve_agent_litellm_route
        from peakzig.core.llm.backend_registry import (
            AUTO_AGENT_BACKEND_ID,
            CODEX_CLI_BACKEND_ID,
            GENERATION_ONLY_BACKEND_IDS,
            LOCAL_CLI_GENERATION_BACKEND_IDS,
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"Agent 问股路由检查失败：{exc}"

    route = resolve_agent_litellm_route(config)
    if route.available:
        return True, ""

    generation_backend = _env_text(getattr(config, "generation_backend", "")).lower()
    agent_backend = (
        _env_text(getattr(config, "agent_generation_backend", "")).lower()
        or AUTO_AGENT_BACKEND_ID
    )
    if agent_backend == CODEX_CLI_BACKEND_ID:
        return True, ""
    if agent_backend in GENERATION_ONLY_BACKEND_IDS:
        return False, f"当前 Agent 后端 {agent_backend} 不支持 tool calling，已跳过问股复核。"
    if agent_backend == AUTO_AGENT_BACKEND_ID and generation_backend in LOCAL_CLI_GENERATION_BACKEND_IDS:
        return False, (
            f"当前普通生成后端为 {generation_backend}，但 Agent 问股需要支持 tool calling 的 LiteLLM 模型，"
            "已跳过问股复核。"
        )
    return False, f"Agent 问股 LiteLLM 路由不可用（{route.reason or 'no_agent_route'}），已跳过问股复核。"


def _dsa_question_stock_review_available(config: Config) -> bool:
    available, _reason = _dsa_question_stock_review_availability(config)
    return available


def _apply_dsa_question_stock_review(
    candidates: List[Dict[str, Any]],
    *,
    config: Config,
    strategy: str,
    market: str,
    progress_callback: Optional[DSAScreenProgressCallback] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Run one ask-stock decision report after strategy screening."""
    if not candidates:
        _emit_dsa_screen_progress(progress_callback, 86, "无候选股，跳过 analyze-stock 问股复核")
        return candidates, {
            "enabled": True,
            "skill": DSA_ANALYZE_STOCK_SKILL_ID,
            "market": market,
            "source_strategy": strategy,
            "requested_count": 0,
            "completed_count": 0,
            "failed_count": 0,
            "recommended_count": 0,
            "summary": "无候选股，未执行问股复核。",
        }

    review_available, unavailable_reason = _dsa_question_stock_review_availability(config)
    if not review_available:
        _emit_dsa_screen_progress(progress_callback, 86, f"已跳过问股复核：{unavailable_reason}")
        return candidates, {
            "enabled": False,
            "skill": DSA_ANALYZE_STOCK_SKILL_ID,
            "market": market,
            "source_strategy": strategy,
            "requested_count": len(candidates),
            "completed_count": 0,
            "failed_count": 0,
            "recommended_count": 0,
            "skipped_count": len(candidates),
            "reason": unavailable_reason,
            "summary": f"{unavailable_reason} 当前结果仅使用 peakzig 三轮复核。",
        }

    limit = len(candidates)
    completed_count = 0
    failed_count = 0
    warnings: List[str] = []
    _emit_dsa_screen_progress(
        progress_callback,
        60,
        f"开始逐只调用 analyze-stock 问股复核：共 {limit} 只",
    )

    for index, candidate in enumerate(candidates[:limit]):
        code = _env_text(candidate.get("code"))
        name = _env_text(candidate.get("name")) or code or f"rank-{index + 1}"
        start_progress = 60 + int(24 * index / max(limit, 1))
        done_progress = 60 + int(24 * (index + 1) / max(limit, 1))
        if not code:
            failed_count += 1
            warnings.append(f"rank-{index + 1}: missing code")
            _emit_dsa_screen_progress(
                progress_callback,
                done_progress,
                f"问股复核跳过 {index + 1}/{limit}：候选缺少股票代码",
            )
            continue

        try:
            _emit_dsa_screen_progress(
                progress_callback,
                start_progress,
                f"正在问股复核 {index + 1}/{limit}：{name}({code})",
            )
            analysis_result = _run_dsa_question_stock_analysis(candidate)
            review = _build_dsa_question_stock_review(candidate, analysis_result)
            if analysis_result and analysis_result.get("success") and analysis_result.get("report"):
                completed_count += 1
                _emit_dsa_screen_progress(
                    progress_callback,
                    done_progress,
                    f"问股复核完成 {index + 1}/{limit}：{name}({code})",
                )
            else:
                failed_count += 1
                _emit_dsa_screen_progress(
                    progress_callback,
                    done_progress,
                    f"问股复核未返回完整报告 {index + 1}/{limit}：{name}({code})",
                )
        except Exception as exc:  # noqa: BLE001
            failed_count += 1
            warnings.append(f"{code}: {exc}")
            logger.warning("AlphaSift question-stock review failed for %s: %s", code, exc, exc_info=True)
            review = _build_dsa_question_stock_review(candidate, None, error=str(exc))
            _emit_dsa_screen_progress(
                progress_callback,
                done_progress,
                f"问股复核失败 {index + 1}/{limit}：{name}({code})，继续处理下一只",
            )

        _apply_dsa_question_stock_recommendation(candidate, review)

    _rank_candidates_after_question_stock_review(candidates)
    _emit_dsa_screen_progress(
        progress_callback,
        86,
        f"问股复核阶段完成：成功 {completed_count} 只，失败 {failed_count} 只，正在重排候选",
    )

    recommended_count = sum(
        1
        for candidate in candidates
        if bool(candidate.get("dsa_has_recommendation_value"))
    )
    final_exposure_pct = sum(
        _safe_float(candidate.get("dsa_final_position_pct")) or 0.0
        for candidate in candidates
    )

    return candidates, {
        "enabled": True,
        "skill": DSA_ANALYZE_STOCK_SKILL_ID,
        "market": market,
        "source_strategy": strategy,
        "max_candidates": limit,
        "requested_count": limit,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "recommended_count": recommended_count,
        "final_exposure_pct": round(final_exposure_pct, 2),
        "warnings": _dedupe_strings(warnings),
        "summary": (
            f"peakzig 三轮复核后，对前 {limit} 只候选调用问股能力并激活 {DSA_ANALYZE_STOCK_SKILL_ID} "
            f"做单股投研复核；完成 {completed_count} 只，失败 {failed_count} 只，"
            f"最终判定 {recommended_count} 只有推荐价值，建议总仓位 {round(final_exposure_pct, 2)}%。"
        ),
    }


def _run_dsa_question_stock_analysis(candidate: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    code = _env_text(candidate.get("code"))
    if not code:
        return None

    from peakzig.core.services.analysis_service import AnalysisService

    service = AnalysisService()
    query_id = f"alphasift-question-{uuid.uuid4().hex}"
    result = service.analyze_stock(
        stock_code=code,
        report_type="detailed",
        force_refresh=False,
        query_id=query_id,
        trace_id=query_id,
        send_notification=False,
        skills=[DSA_ANALYZE_STOCK_SKILL_ID],
        analysis_phase="auto",
        query_source="alphasift_screen_question_stock",
    )
    if result is None:
        error_message = getattr(service, "last_error", None)
        return {
            "success": False,
            "query_id": query_id,
            "stock_code": code,
            "error": error_message or "问股分析未返回结果",
        }
    result["success"] = True
    return result


def _build_dsa_question_stock_review(
    candidate: Dict[str, Any],
    analysis_result: Optional[Dict[str, Any]],
    *,
    error: str = "",
) -> Dict[str, Any]:
    decision_report = _compact_dsa_decision_report(analysis_result)
    summary = decision_report.get("summary") if isinstance(decision_report.get("summary"), dict) else {}
    strategy_block = decision_report.get("strategy") if isinstance(decision_report.get("strategy"), dict) else {}
    action = _env_text(summary.get("action"))
    action_label = _env_text(summary.get("action_label") or summary.get("operation_advice"))
    report_score = _safe_float(summary.get("sentiment_score"))
    dsa_score = (
        _safe_float(candidate.get("dsa_strategy_score"))
        or _safe_float(candidate.get("score"))
        or _safe_float(candidate.get("screen_score"))
        or 60.0
    )
    combined_score = round((report_score * 0.62 + dsa_score * 0.38) if report_score is not None else dsa_score, 2)

    blockers: List[str] = []
    supports: List[str] = []
    status = "completed" if analysis_result and analysis_result.get("success") and decision_report else "failed"
    if status != "completed":
        blockers.append(_env_text(error) or _env_text((analysis_result or {}).get("error")) or "问股报告未完成")
    if _env_text(candidate.get("dsa_screen_decision")) == "过滤观察":
        blockers.append("peakzig 三轮复核已过滤观察")
    if action in {"sell", "reduce", "avoid", "alert"}:
        blockers.append(f"问股动作偏防守：{action_label or action}")
    if report_score is not None and report_score < 60:
        blockers.append(f"问股评分偏低：{round(report_score, 1)}")
    if action in {"buy", "add"}:
        supports.append(f"问股动作支持：{action_label or action}")
    if report_score is not None and report_score >= 72:
        supports.append(f"问股评分 {round(report_score, 1)}")
    if combined_score >= 75:
        supports.append(f"综合复核分 {combined_score}")

    if blockers and status == "completed":
        label = "无推荐价值" if action in {"sell", "reduce", "avoid", "alert"} or combined_score < 58 else "观察等待"
        has_value = False
        position_multiplier = 0.0 if label == "无推荐价值" else 0.35
    elif status != "completed":
        label = "问股未完成，保留观察"
        has_value = False
        position_multiplier = 0.5 if combined_score >= 72 else 0.25
    elif action in {"buy", "add"} and combined_score >= 72:
        label = "有推荐价值"
        has_value = True
        position_multiplier = 1.0
    elif action == "hold" and combined_score >= 72:
        label = "谨慎推荐"
        has_value = True
        position_multiplier = 0.75
    elif combined_score >= 68:
        label = "观察等待"
        has_value = False
        position_multiplier = 0.45
    else:
        label = "无推荐价值"
        has_value = False
        position_multiplier = 0.0

    stop_loss = _dsa_extract_price_from_report_value(strategy_block.get("stop_loss"))
    take_profit = _dsa_extract_price_from_report_value(strategy_block.get("take_profit"))
    reason = _build_dsa_question_stock_reason(
        label=label,
        action_label=action_label or action,
        combined_score=combined_score,
        report_score=report_score,
        supports=supports,
        blockers=blockers,
        summary_text=_env_text(summary.get("analysis_summary")),
    )
    return {
        "status": status,
        "skill": DSA_ANALYZE_STOCK_SKILL_ID,
        "label": label,
        "has_recommendation_value": has_value,
        "recommendation_score": combined_score,
        "report_score": report_score,
        "dsa_score": dsa_score,
        "action": action,
        "action_label": action_label,
        "position_multiplier": position_multiplier,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "reason": reason,
        "supports": supports,
        "blockers": blockers,
        "decision_report": decision_report,
    }


def _compact_dsa_decision_report(analysis_result: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(analysis_result, dict):
        return {}
    report = analysis_result.get("report") if isinstance(analysis_result.get("report"), dict) else {}
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    strategy_block = report.get("strategy") if isinstance(report.get("strategy"), dict) else {}
    details = report.get("details") if isinstance(report.get("details"), dict) else {}
    decision_signal_summary = (
        analysis_result.get("decision_signal_summary")
        or report.get("decision_signal_summary")
        or {}
    )
    compact: Dict[str, Any] = {
        "query_id": analysis_result.get("query_id"),
        "trace_id": analysis_result.get("trace_id"),
        "stock_code": analysis_result.get("stock_code"),
        "stock_name": analysis_result.get("stock_name"),
        "summary": {
            "analysis_summary": summary.get("analysis_summary"),
            "operation_advice": summary.get("operation_advice"),
            "action": summary.get("action"),
            "action_label": summary.get("action_label"),
            "trend_prediction": summary.get("trend_prediction"),
            "sentiment_score": summary.get("sentiment_score"),
            "sentiment_label": summary.get("sentiment_label"),
        },
        "strategy": {
            "ideal_buy": strategy_block.get("ideal_buy"),
            "secondary_buy": strategy_block.get("secondary_buy"),
            "stop_loss": strategy_block.get("stop_loss"),
            "take_profit": strategy_block.get("take_profit"),
        },
        "details": {
            "risk_warning": _truncate_dsa_text(details.get("risk_warning"), 180),
            "technical_analysis": _truncate_dsa_text(details.get("technical_analysis"), 180),
            "fundamental_analysis": _truncate_dsa_text(details.get("fundamental_analysis"), 180),
        },
        "decision_signal_summary": decision_signal_summary if isinstance(decision_signal_summary, dict) else {},
    }
    return _remove_non_finite_json_values(compact)


def _apply_dsa_question_stock_recommendation(candidate: Dict[str, Any], review: Dict[str, Any]) -> None:
    decision_report = review.get("decision_report") if isinstance(review.get("decision_report"), dict) else {}
    candidate["dsa_analyze_stock_review"] = {
        key: value
        for key, value in review.items()
        if key != "decision_report"
    }
    candidate["dsa_decision_report"] = decision_report
    candidate["dsa_recommendation_value"] = review.get("label")
    candidate["dsa_recommendation_score"] = review.get("recommendation_score")
    candidate["dsa_has_recommendation_value"] = bool(review.get("has_recommendation_value"))
    candidate["dsa_recommendation_reason"] = review.get("reason")

    if review.get("stop_loss") is not None:
        candidate["stop_loss"] = review.get("stop_loss")
    if review.get("take_profit") is not None:
        candidate["take_profit"] = review.get("take_profit")

    base_position_pct = _safe_float(candidate.get("dsa_final_position_pct"))
    if base_position_pct is None:
        raw_position = _safe_float(candidate.get("recommended_position_pct") or candidate.get("recommended_position"))
        if raw_position is not None:
            base_position_pct = raw_position * 100 if abs(raw_position) <= 1 else raw_position
    if base_position_pct is None:
        base_position_pct = 0.0
    multiplier = _safe_float(review.get("position_multiplier"))
    if multiplier is None:
        multiplier = 1.0
    adjusted_position_pct = max(0.0, base_position_pct * multiplier)
    label = _env_text(review.get("label"))
    if label == "观察等待":
        adjusted_position_pct = min(adjusted_position_pct, 5.0)
    elif label == "谨慎推荐":
        adjusted_position_pct = min(adjusted_position_pct, 10.0)
    elif label == "无推荐价值":
        adjusted_position_pct = 0.0

    candidate["dsa_pre_question_position_pct"] = round(base_position_pct, 2)
    candidate["dsa_question_position_multiplier"] = round(multiplier, 4)
    candidate["dsa_final_position_pct"] = round(adjusted_position_pct, 2)
    candidate["recommended_position"] = round(adjusted_position_pct / 100, 4)
    candidate["recommended_position_pct"] = round(adjusted_position_pct / 100, 4)

    if label == "无推荐价值":
        candidate["dsa_screen_decision"] = "过滤观察"
    elif label == "观察等待" and _env_text(candidate.get("dsa_screen_decision")) == "重点观察":
        candidate["dsa_screen_decision"] = "小仓观察"
    elif label in {"有推荐价值", "谨慎推荐"} and not _env_text(candidate.get("dsa_screen_decision")):
        candidate["dsa_screen_decision"] = "小仓观察"

    previous_reason = _env_text(candidate.get("dsa_buy_reason") or candidate.get("reason"))
    review_reason = _env_text(review.get("reason"))
    review_status = _env_text(review.get("status"))
    if review_status != "completed":
        merged_reason = previous_reason
    elif previous_reason and review_reason:
        merged_reason = f"{previous_reason}；问股复核：{review_reason}"
    else:
        merged_reason = review_reason or previous_reason
    if merged_reason:
        candidate["reason"] = merged_reason
        candidate["dsa_buy_reason"] = merged_reason

    rounds = candidate.get("dsa_strategy_rounds") if isinstance(candidate.get("dsa_strategy_rounds"), list) else []
    rounds = list(rounds)
    rounds.append(
        {
            "round": len(rounds) + 1,
            "name": "analyze-stock 问股复核",
            "decision": label or "-",
            "position_pct": round(adjusted_position_pct, 2),
            "summary": review_reason or "问股复核未返回明确摘要。",
        }
    )
    candidate["dsa_strategy_rounds"] = rounds
    candidate["dsa_strategy_iterations"] = len(rounds)
    _refresh_dsa_research_profile(candidate)
    _refresh_dsa_research_table(candidate)


def _rank_candidates_after_question_stock_review(candidates: List[Dict[str, Any]]) -> None:
    candidates.sort(
        key=lambda candidate: (
            1 if bool(candidate.get("dsa_has_recommendation_value")) else 0,
            _dsa_price_action_rank_bucket(candidate),
            _safe_float(candidate.get("dsa_recommendation_score")) or 0.0,
            _dsa_decision_weight(_env_text(candidate.get("dsa_screen_decision"))),
            _safe_float(candidate.get("dsa_strategy_score")) or 0.0,
            _safe_float(candidate.get("score")) or 0.0,
        ),
        reverse=True,
    )
    for rank, candidate in enumerate(candidates, start=1):
        candidate["rank"] = rank


def _select_dsa_final_screen_candidates(
    candidates: List[Dict[str, Any]],
    requested_results: int,
    *,
    strategy: str = "",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    limit = max(1, int(requested_results or 1))
    if _is_etf_three_day_rebound_strategy(strategy):
        selected = list(candidates[:limit])
        for rank, candidate in enumerate(selected, start=1):
            candidate["rank"] = rank
        confirmed_count = sum(1 for candidate in candidates if (_safe_float(candidate.get("etf_down_days")) or 0.0) >= 3)
        return selected, {
            "enabled": True,
            "rule": "etf_three_day_rebound_order",
            "requested_count": limit,
            "review_pool_count": len(candidates),
            "confirmed_three_down_count": confirmed_count,
            "summary": (
                f"ETF 三连跌策略按场内 ETF、三连跌确认、复核分和流动性排序裁剪；"
                f"复核池确认三连跌 {confirmed_count} 只。"
            ),
        }

    non_declining = [candidate for candidate in candidates if _dsa_candidate_has_non_negative_change(candidate)]
    selected = list(non_declining[:limit])
    selected_ids = {id(candidate) for candidate in selected}
    if len(selected) < limit:
        for candidate in candidates:
            if id(candidate) in selected_ids:
                continue
            selected.append(candidate)
            selected_ids.add(id(candidate))
            if len(selected) >= limit:
                break

    for rank, candidate in enumerate(selected, start=1):
        candidate["rank"] = rank

    declining_count = sum(1 for candidate in candidates if _dsa_candidate_is_declining(candidate))
    selected_declining_count = sum(1 for candidate in selected if _dsa_candidate_is_declining(candidate))
    unknown_change_count = sum(1 for candidate in candidates if _dsa_candidate_change_pct(candidate) is None)
    return selected, {
        "enabled": True,
        "rule": "non_negative_change_first",
        "requested_count": limit,
        "review_pool_count": len(candidates),
        "non_declining_count": len(non_declining),
        "declining_count": declining_count,
        "unknown_change_count": unknown_change_count,
        "fallback_declining_count": selected_declining_count,
        "summary": (
            f"最终裁剪优先保留涨跌幅 >= 0 的候选；复核池非负涨幅 {len(non_declining)} 只，"
            f"下跌 {declining_count} 只，最终补入下跌候选 {selected_declining_count} 只。"
        ),
    }


def _dsa_candidate_change_pct(candidate: Dict[str, Any]) -> Optional[float]:
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else {}
    return _safe_float(
        _first_non_empty(
            candidate.get("change_pct"),
            candidate.get("changePct"),
            candidate.get("pct_chg"),
            candidate.get("pctChg"),
            raw.get("change_pct"),
            raw.get("changePct"),
            raw.get("pct_chg"),
            raw.get("pctChg"),
            quote.get("change_pct"),
            quote.get("changePct"),
            quote.get("pct_chg"),
            quote.get("pctChg"),
        )
    )


def _dsa_candidate_has_non_negative_change(candidate: Dict[str, Any]) -> bool:
    change_pct = _dsa_candidate_change_pct(candidate)
    return change_pct is not None and change_pct >= 0


def _dsa_candidate_is_declining(candidate: Dict[str, Any]) -> bool:
    change_pct = _dsa_candidate_change_pct(candidate)
    return change_pct is not None and change_pct < 0


def _dsa_price_action_rank_bucket(candidate: Dict[str, Any]) -> int:
    change_pct = _dsa_candidate_change_pct(candidate)
    if change_pct is None:
        return 1
    if change_pct >= 0:
        return 2
    return 0


def _build_dsa_question_stock_reason(
    *,
    label: str,
    action_label: str,
    combined_score: float,
    report_score: Optional[float],
    supports: List[str],
    blockers: List[str],
    summary_text: str,
) -> str:
    parts = [f"推荐价值判定为{label}"]
    if action_label:
        parts.append(f"问股动作 {action_label}")
    if report_score is not None:
        parts.append(f"问股评分 {round(report_score, 1)}")
    parts.append(f"综合分 {round(combined_score, 1)}")
    if supports:
        parts.append(f"支持项：{'、'.join(supports[:3])}")
    if blockers:
        parts.append(f"约束项：{'、'.join(blockers[:3])}")
    if summary_text:
        parts.append(f"报告摘要：{_truncate_dsa_text(summary_text, 120)}")
    return "；".join(parts)


def _dsa_extract_price_from_report_value(value: Any) -> Optional[float]:
    numeric = _safe_float(value)
    if numeric is not None:
        return numeric
    text = _env_text(value)
    if not text:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    return _safe_float(match.group(0))


def _truncate_dsa_text(value: Any, limit: int = 160) -> str:
    text = " ".join(_env_text(value).split())
    if len(text) <= limit:
        return text
    return f"{text[: max(0, limit - 1)]}…"


def _attach_dsa_us_market_close_context(candidates: List[Dict[str, Any]], context: Dict[str, Any]) -> None:
    if not isinstance(context, dict):
        return
    for candidate in candidates:
        dsa_context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
        dsa_context = dict(dsa_context)
        dsa_context["us_market_close"] = context
        candidate["dsa_context"] = dsa_context


def _dsa_candidate_us_market_close(candidate: Dict[str, Any]) -> Dict[str, Any]:
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    us_context = context.get("us_market_close") if isinstance(context.get("us_market_close"), dict) else {}
    return us_context


def _normalize_dsa_on_exchange_etf_code(code: Any) -> str:
    text = _env_text(code).upper()
    if not text:
        return ""
    text = re.sub(r"^(SH|SZ|SS|BJ)", "", text)
    if "." in text:
        text = text.split(".", 1)[0]
    digits = re.sub(r"\D", "", text)
    if len(digits) == 6 and digits.startswith(DSA_ON_EXCHANGE_ETF_PREFIXES):
        return digits
    return ""


def _dsa_candidate_etf_code(candidate: Dict[str, Any]) -> str:
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    return _normalize_dsa_on_exchange_etf_code(
        candidate.get("code")
        or candidate.get("symbol")
        or candidate.get("stock_code")
        or raw.get("code")
        or raw.get("symbol")
        or raw.get("stock_code")
    )


def _is_dsa_on_exchange_etf_candidate(candidate: Dict[str, Any]) -> bool:
    code = _dsa_candidate_etf_code(candidate)
    if not code:
        return False
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    name = _env_text(candidate.get("name") or raw.get("name")).upper()
    return bool(code and (name.endswith("ETF") or "ETF" in name or code.startswith(DSA_ON_EXCHANGE_ETF_PREFIXES)))


def _dsa_etf_theme_label(name: str, boards: Optional[List[str]] = None) -> str:
    haystack = " ".join([_env_text(name), *(_list_text_values(boards) if boards else [])]).lower()
    theme_keywords = (
        ("半导体ETF", ("半导体", "芯片", "集成电路")),
        ("通信ETF", ("通信", "5g")),
        ("宽基ETF", ("沪深300", "中证500", "上证50", "创业板", "科创50", "科创板", "中证1000", "红利")),
        ("金融ETF", ("证券", "银行", "保险", "金融")),
        ("新能源ETF", ("新能源", "光伏", "电池", "锂电", "汽车")),
        ("医药ETF", ("医药", "医疗", "创新药")),
        ("消费ETF", ("消费", "食品", "酒")),
        ("军工ETF", ("军工", "国防")),
        ("机器人ETF", ("机器人", "人工智能", "ai")),
    )
    for label, keywords in theme_keywords:
        if any(keyword in haystack for keyword in keywords):
            return label
    return "场内ETF"


def _is_dsa_mainstream_etf(name: str, boards: Optional[List[str]] = None) -> bool:
    label = _dsa_etf_theme_label(name, boards)
    if label != "场内ETF":
        return True
    haystack = " ".join([_env_text(name), *(_list_text_values(boards) if boards else [])]).lower()
    return any(keyword in haystack for keyword in ("etf", "宽基", "行业", "指数"))


def _fetch_dsa_etf_spot_candidates(limit: int) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    try:
        import akshare as ak
        import pandas as pd

        frame = ak.fund_etf_spot_em()
        df = pd.DataFrame(frame)
    except Exception as exc:  # noqa: BLE001
        logger.warning("DSA ETF spot universe fetch failed: %s", exc)
        return [], {
            "source": "akshare.fund_etf_spot_em",
            "warnings": [f"etf_spot_unavailable: {exc}"],
        }

    if df.empty:
        return [], {
            "source": "akshare.fund_etf_spot_em",
            "warnings": ["etf_spot_empty"],
        }

    rows: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        code = _normalize_dsa_on_exchange_etf_code(row.get("代码") or row.get("code"))
        if not code:
            continue
        name = _env_text(row.get("名称") or row.get("name")) or code
        theme = _dsa_etf_theme_label(name)
        amount = _safe_float(row.get("成交额") or row.get("amount"))
        rows.append(
            {
                "code": code,
                "name": name,
                "score": 58.0,
                "price": _safe_float(row.get("最新价") or row.get("price")),
                "change_pct": _safe_float(row.get("涨跌幅") or row.get("change_pct")),
                "amount": amount,
                "volume": _safe_float(row.get("成交量") or row.get("volume")),
                "turnover_rate": _safe_float(row.get("换手率") or row.get("turnover_rate")),
                "volume_ratio": _safe_float(row.get("量比") or row.get("volume_ratio")),
                "amplitude": _safe_float(row.get("振幅") or row.get("amplitude")),
                "sector": "场内ETF",
                "sectors": ["场内ETF", theme],
                "concept": theme,
                "concepts": ["场内ETF", theme, "三连跌修复"],
                "dsa_analysis_summary": "场内 ETF 候选，等待三连跌、流动性和尾盘修复结构复核。",
                "raw": _remove_non_finite_json_values(dict(row)),
            }
        )

    rows.sort(key=lambda item: _safe_float(item.get("amount")) or 0.0, reverse=True)
    return rows[: max(1, limit)], {
        "source": "akshare.fund_etf_spot_em",
        "spot_count": len(rows),
        "warnings": [],
    }


def _seed_dsa_etf_rebound_candidates() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for code, name, theme in DSA_ETF_REBOUND_SEED_UNIVERSE:
        rows.append(
            {
                "code": code,
                "name": name,
                "score": 55.0,
                "sector": "场内ETF",
                "sectors": ["场内ETF", theme],
                "concept": theme,
                "concepts": ["场内ETF", theme, "三连跌修复"],
                "dsa_analysis_summary": "主流场内 ETF 种子候选，实时列表不可用时用于继续执行三连跌复核。",
                "raw": {"code": code, "name": name, "source": "dsa_etf_seed_universe"},
            }
        )
    return rows


def _coerce_dsa_etf_rebound_candidate(raw_candidate: Dict[str, Any], *, source: str, rank: int) -> Optional[Dict[str, Any]]:
    candidate = dict(raw_candidate) if isinstance(raw_candidate, dict) else {}
    if not candidate:
        return None
    if not isinstance(candidate.get("raw"), dict):
        candidate = _normalize_candidate(candidate, rank)
    code = _dsa_candidate_etf_code(candidate)
    if not code:
        return None
    name = _env_text(candidate.get("name")) or code
    boards = _dsa_candidate_board_names(candidate)
    theme = _dsa_etf_theme_label(name, boards)
    raw = dict(candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {})
    raw["dsa_etf_source"] = source
    candidate["code"] = code
    candidate["name"] = name
    candidate["sector"] = "场内ETF"
    candidate["sectors"] = _dedupe_strings([*(_list_text_values(candidate.get("sectors"))), "场内ETF", theme])
    candidate["concept"] = candidate.get("concept") or theme
    candidate["concepts"] = _dedupe_strings([*(_list_text_values(candidate.get("concepts"))), "场内ETF", theme, "三连跌修复"])
    candidate["raw"] = raw
    dsa_context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    dsa_context = dict(dsa_context)
    dsa_context["is_on_exchange_etf"] = True
    dsa_context["etf_theme"] = theme
    dsa_context["etf_candidate_source"] = source
    candidate["dsa_context"] = dsa_context
    return candidate


def _attach_dsa_etf_rebound_daily_metrics(candidate: Dict[str, Any]) -> None:
    code = _dsa_candidate_etf_code(candidate)
    if not code:
        return
    warnings: List[str] = []
    try:
        raw_df, source = get_dsa_daily_history(code, lookback_days=20)
        df = _normalize_dsa_daily_history(raw_df)
    except Exception as exc:  # noqa: BLE001
        df = None
        source = ""
        warnings.append(f"etf_daily_history_failed: {exc}")

    down_days = 0
    three_day_return_pct: Optional[float] = None
    avg_amount_5d: Optional[float] = None
    latest_close: Optional[float] = None
    if df is not None and not getattr(df, "empty", True):
        closes = [_safe_float(value) for value in df["close"].tolist() if _safe_float(value) is not None]
        amounts = [_safe_float(value) for value in df["amount"].tolist()] if "amount" in df.columns else []
        latest_close = closes[-1] if closes else None
        if len(closes) >= 2:
            for index in range(len(closes) - 1, 0, -1):
                if closes[index] is not None and closes[index - 1] is not None and closes[index] < closes[index - 1]:
                    down_days += 1
                else:
                    break
        if len(closes) >= 4 and closes[-4]:
            three_day_return_pct = (closes[-1] / closes[-4] - 1.0) * 100.0
        valid_amounts = [value for value in amounts[-5:] if value is not None]
        if valid_amounts:
            avg_amount_5d = sum(valid_amounts) / len(valid_amounts)

    change_pct = _dsa_candidate_change_pct(candidate)
    intraday_third_down = bool(down_days == 2 and change_pct is not None and change_pct < 0)
    effective_down_days = 3 if intraday_third_down else down_days
    if intraday_third_down and three_day_return_pct is not None and change_pct is not None:
        three_day_return_pct = ((1.0 + three_day_return_pct / 100.0) * (1.0 + change_pct / 100.0) - 1.0) * 100.0

    if candidate.get("price") in (None, "") and latest_close is not None:
        candidate["price"] = latest_close
    if candidate.get("amount") in (None, "") and avg_amount_5d is not None:
        candidate["amount"] = avg_amount_5d

    candidate["etf_down_days"] = effective_down_days
    candidate["etf_confirmed_close_down_days"] = down_days
    candidate["etf_intraday_third_down"] = intraday_third_down
    candidate["etf_three_day_return_pct"] = round(three_day_return_pct, 2) if three_day_return_pct is not None else None
    candidate["etf_avg_amount_5d"] = round(avg_amount_5d, 2) if avg_amount_5d is not None else None
    candidate["etf_daily_source"] = source

    dsa_context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    dsa_context = dict(dsa_context)
    existing_warnings = dsa_context.get("warnings") if isinstance(dsa_context.get("warnings"), list) else []
    dsa_context["warnings"] = _dedupe_strings([*existing_warnings, *warnings])
    dsa_context["etf_rebound_metrics"] = {
        "down_days": effective_down_days,
        "confirmed_close_down_days": down_days,
        "intraday_third_down": intraday_third_down,
        "three_day_return_pct": candidate.get("etf_three_day_return_pct"),
        "avg_amount_5d": candidate.get("etf_avg_amount_5d"),
        "daily_source": source,
    }
    candidate["dsa_context"] = dsa_context


def _build_dsa_etf_rebound_candidate_pool(
    candidates: List[Dict[str, Any]],
    *,
    requested_results: int,
    review_pool_max_results: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    discovery_limit = max(24, review_pool_max_results * 3, requested_results * 6)
    evaluation_limit = max(review_pool_max_results, requested_results * 4, 20)
    warnings: List[str] = []
    source_counts = {"alphasift": 0, "spot": 0, "seed": 0}
    merged: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def add(raw_candidate: Dict[str, Any], source: str) -> None:
        candidate = _coerce_dsa_etf_rebound_candidate(raw_candidate, source=source, rank=len(merged) + 1)
        if candidate is None:
            return
        code = _dsa_candidate_etf_code(candidate)
        if not code or code in seen:
            return
        seen.add(code)
        source_counts[source] = source_counts.get(source, 0) + 1
        merged.append(candidate)

    for candidate in candidates:
        if isinstance(candidate, dict) and _is_dsa_on_exchange_etf_candidate(candidate):
            add(candidate, "alphasift")

    spot_candidates, spot_meta = _fetch_dsa_etf_spot_candidates(discovery_limit)
    warnings.extend(_list_text_values(spot_meta.get("warnings")))
    for candidate in spot_candidates:
        add(candidate, "spot")

    for candidate in _seed_dsa_etf_rebound_candidates():
        add(candidate, "seed")

    evaluated: List[Dict[str, Any]] = []
    for candidate in merged[:evaluation_limit]:
        _attach_dsa_etf_rebound_daily_metrics(candidate)
        profile = _etf_three_day_rebound_strategy_profile(
            candidate,
            boards=_dsa_candidate_board_names(candidate),
            news_titles=_dsa_candidate_news_titles(candidate),
            research_titles=_dsa_candidate_research_titles(candidate),
        )
        candidate["dsa_etf_rebound_profile"] = profile
        base_score = _safe_float(candidate.get("score")) or 55.0
        candidate["score"] = round(max(0.0, min(100.0, max(base_score, 55.0) + (_safe_float(profile.get("score_adjustment")) or 0.0))), 2)
        price = _safe_float(candidate.get("price"))
        if price is not None and price > 0:
            if candidate.get("stop_loss") in (None, ""):
                candidate["stop_loss"] = round(price * 0.975, 3)
            if candidate.get("take_profit") in (None, ""):
                candidate["take_profit"] = round(price * 1.015, 3)
        candidate["dsa_analysis_summary"] = _env_text(profile.get("summary")) or candidate.get("dsa_analysis_summary") or ""
        evaluated.append(candidate)

    evaluated.sort(
        key=lambda item: (
            not bool((item.get("dsa_etf_rebound_profile") or {}).get("blocked")),
            1 if (_safe_float(item.get("etf_down_days")) or 0.0) >= 3 else 0,
            _safe_float(item.get("score")) or 0.0,
            _safe_float(item.get("amount")) or _safe_float(item.get("etf_avg_amount_5d")) or 0.0,
        ),
        reverse=True,
    )
    for index, candidate in enumerate(evaluated, start=1):
        candidate["rank"] = index

    return evaluated, {
        "enabled": True,
        "name": DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME,
        "source": spot_meta.get("source") or "local",
        "source_counts": source_counts,
        "spot_count": spot_meta.get("spot_count"),
        "candidate_count": len(evaluated),
        "evaluated_count": len(evaluated),
        "warnings": _dedupe_strings(warnings),
        "summary": (
            f"场内 ETF 候选池：AlphaSift ETF {source_counts.get('alphasift', 0)} 只，"
            f"实时 ETF 列表 {source_counts.get('spot', 0)} 只，种子兜底 {source_counts.get('seed', 0)} 只；"
            f"已复核 {len(evaluated)} 只。"
        ),
    }


def _apply_dsa_screening_strategy(
    candidates: List[Dict[str, Any]],
    *,
    strategy: str,
    market: str,
    us_market_close: Optional[Dict[str, Any]] = None,
    progress_callback: Optional[DSAScreenProgressCallback] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Run DSA's own review after AlphaSift produces a candidate pool."""
    if not candidates:
        _emit_dsa_screen_progress(progress_callback, 58, "AlphaSift 未返回候选，跳过 peakzig 三轮复核")
        return candidates, {
            "enabled": True,
            "name": DSA_SCREEN_STRATEGY_NAME,
            "market": market,
            "source_strategy": strategy,
            "us_market_close": us_market_close if isinstance(us_market_close, dict) else {},
            "rounds": DSA_SCREEN_REVIEW_ROUNDS,
            "iterations": DSA_SCREEN_REVIEW_ROUNDS,
            "target_exposure_pct": 0,
            "raw_exposure_pct": 0,
            "final_exposure_pct": 0,
            "kept_count": 0,
            "watch_count": 0,
            "rejected_count": 0,
            "summary": "AlphaSift 未返回候选，peakzig 复核策略未生成仓位。",
        }

    if isinstance(us_market_close, dict):
        _attach_dsa_us_market_close_context(candidates, us_market_close)

    states: List[Dict[str, Any]] = [{"candidate": candidate, "rounds": []} for candidate in candidates]

    for iteration in range(1, DSA_SCREEN_REVIEW_ROUNDS + 1):
        round_name = {
            1: "研究证据填充与硬过滤",
            2: "技术、资金、催化、风险复核",
            3: "组合仓位与风控复核",
        }.get(iteration, "策略复核")
        _emit_dsa_screen_progress(
            progress_callback,
            46 + int(12 * (iteration - 1) / max(DSA_SCREEN_REVIEW_ROUNDS, 1)),
            f"peakzig 三轮复核 {iteration}/{DSA_SCREEN_REVIEW_ROUNDS}：{round_name}",
        )
        if iteration == 1:
            for state in states:
                candidate = state["candidate"]
                boards = _dsa_candidate_board_names(candidate)
                news_titles = _dsa_candidate_news_titles(candidate)
                research_titles = _dsa_candidate_research_titles(candidate)
                factor_entries = _dsa_factor_entries(candidate)
                warnings = _dsa_candidate_warnings(candidate)
                research_profile = _dsa_research_profile(
                    candidate,
                    boards=boards,
                    news_titles=news_titles,
                    research_titles=research_titles,
                    factor_entries=factor_entries,
                    warnings=warnings,
                )
                if _is_baihehua_strategy(strategy):
                    research_profile = _apply_baihehua_strategy_overlay(
                        candidate,
                        research_profile=research_profile,
                        boards=boards,
                        news_titles=news_titles,
                        research_titles=research_titles,
                    )
                elif _is_etf_three_day_rebound_strategy(strategy):
                    research_profile = _apply_etf_three_day_rebound_strategy_overlay(
                        candidate,
                        research_profile=research_profile,
                        boards=boards,
                        news_titles=news_titles,
                        research_titles=research_titles,
                    )
                candidate["dsa_research_profile"] = research_profile
                _refresh_dsa_research_table(candidate, source_strategy=strategy)
                checks, missing = _dsa_data_checks(
                    candidate,
                    boards=boards,
                    news_titles=news_titles,
                    factor_entries=factor_entries,
                )
                profile_checks = _dsa_research_profile_checks(research_profile)
                checks.extend(profile_checks)
                state.update(
                    {
                        "boards": boards,
                        "news_titles": news_titles,
                        "research_titles": research_titles,
                        "factor_entries": factor_entries,
                        "warnings": warnings,
                        "missing": missing,
                        "research_profile": research_profile,
                    }
                )
                state["rounds"].append(
                    {
                        "round": iteration,
                        "name": "研究证据填充与硬过滤",
                        "decision": "通过" if not missing else "需降权",
                        "checks": checks,
                        "summary": "；".join(checks[:4]) or "候选数据不足，进入低仓位复核。",
                    }
                )
        elif iteration == 2:
            for state in states:
                candidate = state["candidate"]
                adjusted_score = _dsa_adjusted_score(
                    candidate,
                    boards=state.get("boards") or [],
                    news_titles=state.get("news_titles") or [],
                    research_titles=state.get("research_titles") or [],
                    factor_entries=state.get("factor_entries") or [],
                    warnings=state.get("warnings") or [],
                    research_profile=state.get("research_profile") if isinstance(state.get("research_profile"), dict) else {},
                )
                decision = _dsa_decision(
                    candidate,
                    adjusted_score,
                    state.get("boards") or [],
                    research_profile=state.get("research_profile") if isinstance(state.get("research_profile"), dict) else {},
                )
                state["adjusted_score"] = adjusted_score
                state["decision"] = decision
                state["rounds"].append(
                    {
                        "round": iteration,
                        "name": "技术、资金、催化、风险复核",
                        "decision": decision,
                        "summary": _dsa_thesis_summary(
                            candidate,
                            boards=state.get("boards") or [],
                            news_titles=state.get("news_titles") or [],
                            research_titles=state.get("research_titles") or [],
                            factor_entries=state.get("factor_entries") or [],
                            research_profile=state.get("research_profile") if isinstance(state.get("research_profile"), dict) else {},
                        ),
                    }
                )
        else:
            for state in states:
                raw_position_pct = _dsa_raw_position_pct(
                    state["candidate"],
                    adjusted_score=_safe_float(state.get("adjusted_score")) or 0.0,
                    decision=_env_text(state.get("decision")),
                    boards=state.get("boards") or [],
                    research_titles=state.get("research_titles") or [],
                    factor_entries=state.get("factor_entries") or [],
                    research_profile=state.get("research_profile") if isinstance(state.get("research_profile"), dict) else {},
                )
                state["raw_position_pct"] = raw_position_pct
                state["rounds"].append(
                    {
                        "round": iteration,
                        "name": "组合仓位与风控复核",
                        "decision": "保留仓位" if raw_position_pct > 0 else "不配置仓位",
                        "position_pct": round(raw_position_pct, 2),
                        "summary": f"单票原始仓位 {round(raw_position_pct, 2)}%，等待组合目标仓位二次缩放。",
                    }
                )
        _emit_dsa_screen_progress(
            progress_callback,
            46 + int(12 * iteration / max(DSA_SCREEN_REVIEW_ROUNDS, 1)),
            f"peakzig 三轮复核已完成 {iteration}/{DSA_SCREEN_REVIEW_ROUNDS}：{round_name}",
        )

    states.sort(
        key=lambda item: (
            _dsa_decision_weight(_env_text(item.get("decision"))),
            _safe_float(item.get("adjusted_score")) or 0.0,
            _safe_float(item["candidate"].get("score")) or 0.0,
        ),
        reverse=True,
    )

    for state in states:
        candidate = state["candidate"]
        candidate["dsa_strategy_score"] = round(_safe_float(state.get("adjusted_score")) or 0.0, 2)
        candidate["dsa_screen_decision"] = _env_text(state.get("decision"))

    target_exposure_pct = _dsa_portfolio_target_exposure_pct([state["candidate"] for state in states])
    raw_exposure_pct = sum(_safe_float(state.get("raw_position_pct")) or 0.0 for state in states)
    scale = target_exposure_pct / raw_exposure_pct if raw_exposure_pct > target_exposure_pct > 0 else 1.0
    final_exposure_pct = 0.0
    kept_count = 0
    watch_count = 0
    rejected_count = 0

    for rank, state in enumerate(states, start=1):
        candidate = state["candidate"]
        original_rank = candidate.get("rank")
        if original_rank is not None and candidate.get("alphasift_rank") is None:
            candidate["alphasift_rank"] = original_rank
        candidate["rank"] = rank

        raw_position_pct = _safe_float(state.get("raw_position_pct")) or 0.0
        final_position_pct = raw_position_pct * scale
        final_exposure_pct += final_position_pct
        if final_position_pct > 0:
            kept_count += 1
        elif _env_text(state.get("decision")) == "过滤观察":
            rejected_count += 1
        else:
            watch_count += 1

        trade_plan = _dsa_trade_plan(candidate)
        if candidate.get("stop_loss") in (None, "") and trade_plan.get("stop_loss") is not None:
            candidate["stop_loss"] = trade_plan["stop_loss"]
        if candidate.get("take_profit") in (None, "") and trade_plan.get("take_profit") is not None:
            candidate["take_profit"] = trade_plan["take_profit"]

        rounds = state.get("rounds") or []
        if rounds:
            rounds[-1]["position_pct"] = round(final_position_pct, 2)
            rounds[-1]["summary"] = (
                f"组合目标仓位 {round(target_exposure_pct, 2)}%，"
                f"单票原始仓位 {round(raw_position_pct, 2)}%，"
                f"最终仓位 {round(final_position_pct, 2)}%。"
            )

        research_summary = _dsa_research_summary(
            news_titles=state.get("news_titles") or [],
            research_titles=state.get("research_titles") or [],
        )
        buy_reason = _dsa_buy_reason(
            candidate,
            source_strategy=strategy,
            boards=state.get("boards") or [],
            factor_entries=state.get("factor_entries") or [],
            adjusted_score=_safe_float(state.get("adjusted_score")) or 0.0,
            decision=_env_text(state.get("decision")),
            research_summary=research_summary,
            final_position_pct=final_position_pct,
            trade_plan=trade_plan,
        )

        if candidate.get("reason") and not candidate.get("alphasift_reason"):
            candidate["alphasift_reason"] = candidate.get("reason")
        candidate["reason"] = buy_reason
        candidate["dsa_buy_reason"] = buy_reason
        candidate["dsa_research_summary"] = research_summary
        candidate["dsa_strategy_name"] = DSA_SCREEN_STRATEGY_NAME
        candidate["dsa_research_profile"] = state.get("research_profile") if isinstance(state.get("research_profile"), dict) else {}
        candidate["dsa_strategy_iterations"] = DSA_SCREEN_REVIEW_ROUNDS
        candidate["dsa_strategy_rounds"] = rounds
        candidate["dsa_strategy_score"] = round(_safe_float(state.get("adjusted_score")) or 0.0, 2)
        candidate["dsa_screen_decision"] = _env_text(state.get("decision"))
        candidate["dsa_raw_position_pct"] = round(raw_position_pct, 2)
        candidate["dsa_final_position_pct"] = round(final_position_pct, 2)
        candidate["dsa_portfolio_target_exposure_pct"] = round(target_exposure_pct, 2)
        candidate["recommended_position"] = round(final_position_pct / 100, 4)
        candidate["recommended_position_pct"] = round(final_position_pct / 100, 4)
        _refresh_dsa_research_table(candidate, source_strategy=strategy)

    reviewed = [state["candidate"] for state in states]
    _emit_dsa_screen_progress(
        progress_callback,
        58,
        f"peakzig 三轮复核完成：保留 {kept_count} 只，观察 {watch_count} 只，过滤 {rejected_count} 只",
    )
    return reviewed, {
        "enabled": True,
        "name": DSA_SCREEN_STRATEGY_NAME,
        "market": market,
        "source_strategy": strategy,
        "source_strategy_name": _dsa_strategy_display_name(strategy),
        "us_market_close": us_market_close if isinstance(us_market_close, dict) else {},
        "rounds": DSA_SCREEN_REVIEW_ROUNDS,
        "iterations": DSA_SCREEN_REVIEW_ROUNDS,
        "target_exposure_pct": round(target_exposure_pct, 2),
        "raw_exposure_pct": round(raw_exposure_pct, 2),
        "final_exposure_pct": round(final_exposure_pct, 2),
        "kept_count": kept_count,
        "watch_count": watch_count,
        "rejected_count": rejected_count,
        "summary": (
            f"先使用 AlphaSift {_dsa_strategy_display_name(strategy)} 形成候选池，再由 peakzig 从数据完整性、题材/研报/资金、"
            f"组合仓位风控三轮复核；目标总仓位 {round(target_exposure_pct, 2)}%，"
            f"实际建议 {round(final_exposure_pct, 2)}%。"
        ),
    }


def _append_dsa_text_values(target: List[str], value: Any) -> None:
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _append_dsa_text_values(target, item)
        return
    if isinstance(value, dict):
        for key in ("name", "板块名称", "concept", "sector", "industry", "theme", "板块", "概念"):
            text = _env_text(value.get(key))
            if text:
                target.append(text)
                return
        for key in ("data", "items", "results", "boards", "belong_boards"):
            nested = value.get(key)
            if nested is not None:
                _append_dsa_text_values(target, nested)
        return
    text = _env_text(value)
    if not text:
        return
    for item in re.split(r"[，,、/|]+", text):
        item_text = item.strip()
        if item_text:
            target.append(item_text)


def _dsa_candidate_board_names(candidate: Dict[str, Any]) -> List[str]:
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    fundamentals = context.get("fundamentals") if isinstance(context.get("fundamentals"), dict) else {}
    boards_block = fundamentals.get("boards") if isinstance(fundamentals.get("boards"), dict) else {}
    values: List[str] = []
    for value in (
        candidate.get("sector"),
        candidate.get("sectors"),
        candidate.get("concept"),
        candidate.get("concepts"),
        candidate.get("industry"),
        candidate.get("llm_sector"),
        candidate.get("llm_theme"),
        raw.get("sector"),
        raw.get("sectors"),
        raw.get("concept"),
        raw.get("concepts"),
        raw.get("theme"),
        raw.get("themes"),
        raw.get("industry"),
        context.get("belong_boards"),
        fundamentals.get("belong_boards"),
        boards_block.get("data") if boards_block else None,
    ):
        _append_dsa_text_values(values, value)
    return _dedupe_strings(values)[:8]


def _dsa_candidate_news_items(candidate: Dict[str, Any]) -> List[Dict[str, Any]]:
    news_items = candidate.get("dsa_news")
    if not isinstance(news_items, list):
        context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
        news = context.get("news") if isinstance(context.get("news"), dict) else {}
        news_items = news.get("results") if isinstance(news.get("results"), list) else []
    return [item for item in news_items if isinstance(item, dict)]


def _dsa_candidate_news_titles(candidate: Dict[str, Any], limit: int = 3) -> List[str]:
    titles: List[str] = []
    for item in _dsa_candidate_news_items(candidate):
        title = _env_text(item.get("title") or item.get("snippet"))
        if title:
            titles.append(title)
    return _dedupe_strings(titles)[:limit]


def _dsa_candidate_research_titles(candidate: Dict[str, Any], limit: int = 3) -> List[str]:
    keywords = ("研报", "研究", "评级", "目标价", "券商", "机构", "调研", "深度")
    titles: List[str] = []
    for item in _dsa_candidate_news_items(candidate):
        title = _env_text(item.get("title"))
        snippet = _env_text(item.get("snippet"))
        combined = f"{title} {snippet}"
        if any(keyword in combined for keyword in keywords):
            titles.append(title or snippet)
    return _dedupe_strings(titles)[:limit]


def _dsa_factor_entries(candidate: Dict[str, Any]) -> List[Tuple[str, float]]:
    factors = candidate.get("factor_scores") if isinstance(candidate.get("factor_scores"), dict) else {}
    entries: List[Tuple[str, float]] = []
    for key, value in factors.items():
        numeric = _safe_float(value)
        if numeric is not None:
            entries.append((_env_text(key), numeric))
    return sorted(entries, key=lambda item: item[1], reverse=True)[:6]


def _dsa_candidate_warnings(candidate: Dict[str, Any]) -> List[str]:
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    warnings = context.get("warnings") if isinstance(context.get("warnings"), list) else []
    return [str(item) for item in warnings if item]


def _dsa_data_checks(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    factor_entries: List[Tuple[str, float]],
) -> Tuple[List[str], List[str]]:
    checks: List[str] = []
    missing: List[str] = []
    if _safe_float(candidate.get("price")) is not None:
        checks.append(f"现价可用：{_dsa_format_number(candidate.get('price'))}")
    else:
        missing.append("缺少现价")
    if boards:
        checks.append(f"板块可用：{'、'.join(boards[:3])}")
    else:
        missing.append("缺少板块概念")
    if news_titles:
        checks.append(f"资讯可用：{news_titles[0]}")
    else:
        missing.append("缺少近期资讯")
    if factor_entries:
        checks.append(f"因子可用：{_dsa_factor_summary(factor_entries)}")
    else:
        missing.append("缺少因子明细")
    checks.extend(missing)
    return checks, missing


def _dsa_research_profile(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
    factor_entries: List[Tuple[str, float]],
    warnings: List[str],
) -> Dict[str, Any]:
    price = _safe_float(candidate.get("price"))
    change_pct = _dsa_candidate_change_pct(candidate)
    amount = _safe_float(candidate.get("amount"))
    risk_flags = candidate.get("risk_flags") if isinstance(candidate.get("risk_flags"), list) else []
    risk_level = _env_text(candidate.get("risk_level")).lower()
    review = candidate.get("dsa_analyze_stock_review") if isinstance(candidate.get("dsa_analyze_stock_review"), dict) else {}
    supports = _dsa_text_list(review.get("supports"), limit=4)
    blockers = _dsa_text_list(review.get("blockers"), limit=4)
    report_score = _safe_float(review.get("report_score") or review.get("recommendation_score"))
    review_action = _env_text(review.get("action"))
    llm_catalysts = _dsa_text_list(candidate.get("llm_catalysts"), limit=4)
    analysis_summary = _env_text(candidate.get("dsa_analysis_summary"))
    us_market_close = _dsa_candidate_us_market_close(candidate)
    us_market_adjustment, us_market_risk_penalty, us_market_sensitive = _dsa_us_market_candidate_impact(
        candidate,
        boards=boards,
        us_market_close=us_market_close,
    )

    technical_factors = _dsa_filter_factors(
        factor_entries,
        "momentum",
        "trend",
        "technical",
        "strength",
        "quality",
        "趋势",
        "动量",
        "强度",
        "质量",
        "RSI",
        "MACD",
    )
    capital_factors = _dsa_filter_factors(
        factor_entries,
        "fund",
        "flow",
        "capital",
        "amount",
        "volume",
        "资金",
        "成交",
        "量",
    )

    technical_score = 35.0 if price is not None else 8.0
    if change_pct is not None:
        if change_pct > 7:
            technical_score += 10.0
        elif change_pct >= 2:
            technical_score += 18.0
        elif change_pct >= 0:
            technical_score += 10.0
        elif change_pct > -1:
            technical_score -= 4.0
        elif change_pct > -3:
            technical_score -= 10.0
        elif change_pct <= -5:
            technical_score -= 26.0
        else:
            technical_score -= 18.0
    technical_score += _dsa_factor_support_points(technical_factors, high=24.0, medium=14.0)

    capital_score = 20.0
    if amount is not None:
        if amount >= 1000000000:
            capital_score += 22.0
        elif amount >= 300000000:
            capital_score += 16.0
        elif amount >= 100000000:
            capital_score += 10.0
        else:
            capital_score += 4.0
    capital_score += _dsa_factor_support_points(capital_factors, high=26.0, medium=14.0)

    catalyst_score = 10.0
    if boards:
        catalyst_score += min(18.0, len(boards) * 5.0)
    if research_titles:
        catalyst_score += 22.0
    elif news_titles:
        catalyst_score += 14.0
    if llm_catalysts:
        catalyst_score += min(12.0, len(llm_catalysts) * 4.0)
    if supports:
        catalyst_score += min(10.0, len(supports) * 3.0)
    if report_score is not None and report_score >= 75:
        catalyst_score += 6.0
    if us_market_adjustment > 0:
        catalyst_score += min(10.0, us_market_adjustment * (1.5 if us_market_sensitive else 1.0))
    elif us_market_adjustment < 0:
        catalyst_score += max(-10.0, us_market_adjustment * (1.3 if us_market_sensitive else 0.8))
    if analysis_summary:
        catalyst_score += 8.0

    data_gaps: List[str] = []
    if price is None:
        data_gaps.append("现价")
    if not boards:
        data_gaps.append("板块概念")
    if not factor_entries:
        data_gaps.append("因子明细")
    if not news_titles and not research_titles:
        data_gaps.append("公开资讯/研报")
    if amount is None and not capital_factors:
        data_gaps.append("成交额/资金流")

    risk_penalty = 0.0
    if "high" in risk_level or "高" in risk_level:
        risk_penalty += 16.0
    elif "medium" in risk_level or "中" in risk_level:
        risk_penalty += 7.0
    risk_penalty += min(14.0, len(risk_flags) * 4.0)
    risk_penalty += min(14.0, len(blockers) * 4.0)
    risk_penalty += min(10.0, len(warnings) * 2.0)
    if report_score is not None and report_score < 60:
        risk_penalty += 8.0
    if review_action in {"sell", "reduce", "avoid", "alert"}:
        risk_penalty += 10.0
    risk_penalty += us_market_risk_penalty
    if change_pct is not None and change_pct < 0:
        risk_penalty += min(18.0, 5.0 + abs(change_pct) * 2.5)
    if change_pct is not None and change_pct > 9:
        risk_penalty += 5.0
    if price is not None and _safe_float(candidate.get("stop_loss")) is not None:
        stop_loss = _safe_float(candidate.get("stop_loss"))
        if stop_loss is not None and price > 0 and (stop_loss / price - 1) * 100 < -12:
            risk_penalty += 3.0

    technical_score = max(0.0, min(100.0, technical_score))
    capital_score = max(0.0, min(100.0, capital_score))
    catalyst_score = max(0.0, min(100.0, catalyst_score))
    support_score = technical_score * 0.35 + capital_score * 0.3 + catalyst_score * 0.35
    score_adjustment = (support_score - 55.0) / 4.8 - risk_penalty * 0.5 - len(data_gaps) * 1.8 + us_market_adjustment
    score_adjustment = max(-20.0, min(14.0, score_adjustment))
    if support_score >= 74 and risk_penalty <= 8 and len(data_gaps) <= 2:
        decision_support = "strong"
    elif support_score >= 60 and risk_penalty <= 12 and len(data_gaps) <= 3:
        decision_support = "positive"
    elif support_score < 48 or risk_penalty >= 18 or len(data_gaps) >= 4:
        decision_support = "weak"
    else:
        decision_support = "neutral"
    if change_pct is not None and change_pct < 0:
        if change_pct <= -3 or risk_penalty >= 18:
            decision_support = "weak"
        elif decision_support == "strong":
            decision_support = "positive"

    return _remove_non_finite_json_values(
        {
            "technical_score": round(technical_score, 2),
            "capital_score": round(capital_score, 2),
            "catalyst_score": round(catalyst_score, 2),
            "support_score": round(support_score, 2),
            "risk_penalty": round(risk_penalty, 2),
            "us_market_adjustment": round(us_market_adjustment, 2),
            "us_market_risk_penalty": round(us_market_risk_penalty, 2),
            "us_market_sensitive": us_market_sensitive,
            "score_adjustment": round(score_adjustment, 2),
            "decision_support": decision_support,
            "data_gaps": data_gaps,
            "technical_factors": [name for name, _ in technical_factors[:4]],
            "capital_factors": [name for name, _ in capital_factors[:4]],
            "summary": _dsa_research_profile_summary(
                technical_score=technical_score,
                capital_score=capital_score,
                catalyst_score=catalyst_score,
                risk_penalty=risk_penalty,
                us_market_adjustment=us_market_adjustment,
                us_market_label=_env_text(us_market_close.get("label")) if isinstance(us_market_close, dict) else "",
                decision_support=decision_support,
                data_gaps=data_gaps,
            ),
        }
    )


def _apply_baihehua_strategy_overlay(
    candidate: Dict[str, Any],
    *,
    research_profile: Dict[str, Any],
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
) -> Dict[str, Any]:
    profile = _baihehua_strategy_profile(
        candidate,
        boards=boards,
        news_titles=news_titles,
        research_titles=research_titles,
    )
    merged = dict(research_profile)
    base_adjustment = _safe_float(merged.get("score_adjustment")) or 0.0
    base_risk_penalty = _safe_float(merged.get("risk_penalty")) or 0.0
    strategy_adjustment = _safe_float(profile.get("score_adjustment")) or 0.0
    strategy_risk_penalty = _safe_float(profile.get("risk_penalty")) or 0.0
    support_score = _safe_float(merged.get("support_score")) or 0.0
    strategy_score = _safe_float(profile.get("score")) or 0.0

    merged["score_adjustment"] = round(max(-24.0, min(22.0, base_adjustment + strategy_adjustment)), 2)
    merged["risk_penalty"] = round(max(0.0, base_risk_penalty + strategy_risk_penalty), 2)
    merged["support_score"] = round(max(support_score, strategy_score), 2)
    merged["baihehua_strategy"] = profile

    current_support = _env_text(merged.get("decision_support"))
    matched_count = int(_safe_float(profile.get("matched_count")) or 0)
    if profile.get("blocked"):
        merged["decision_support"] = "weak"
    elif matched_count >= 7 and strategy_score >= 78:
        merged["decision_support"] = "strong"
    elif matched_count >= 5 and strategy_score >= 66 and current_support != "weak":
        merged["decision_support"] = "positive"

    summary = _env_text(merged.get("summary"))
    strategy_summary = _env_text(profile.get("summary"))
    if strategy_summary:
        merged["summary"] = f"{summary}；百合花策略：{strategy_summary}" if summary else f"百合花策略：{strategy_summary}"
    return _remove_non_finite_json_values(merged)


def _apply_etf_three_day_rebound_strategy_overlay(
    candidate: Dict[str, Any],
    *,
    research_profile: Dict[str, Any],
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
) -> Dict[str, Any]:
    profile = _etf_three_day_rebound_strategy_profile(
        candidate,
        boards=boards,
        news_titles=news_titles,
        research_titles=research_titles,
    )
    merged = dict(research_profile)
    base_adjustment = _safe_float(merged.get("score_adjustment")) or 0.0
    base_risk_penalty = _safe_float(merged.get("risk_penalty")) or 0.0
    strategy_adjustment = _safe_float(profile.get("score_adjustment")) or 0.0
    strategy_risk_penalty = _safe_float(profile.get("risk_penalty")) or 0.0
    support_score = _safe_float(merged.get("support_score")) or 0.0
    strategy_score = _safe_float(profile.get("score")) or 0.0

    merged["score_adjustment"] = round(max(-26.0, min(18.0, base_adjustment + strategy_adjustment)), 2)
    merged["risk_penalty"] = round(max(0.0, base_risk_penalty + strategy_risk_penalty), 2)
    merged["support_score"] = round(max(support_score, strategy_score), 2)
    merged["etf_three_day_rebound_strategy"] = profile

    current_support = _env_text(merged.get("decision_support"))
    down_days = _safe_float(profile.get("down_days")) or 0.0
    if profile.get("blocked"):
        merged["decision_support"] = "weak"
    elif down_days >= 3 and strategy_score >= 76:
        merged["decision_support"] = "strong"
    elif down_days >= 2 and strategy_score >= 64 and current_support != "weak":
        merged["decision_support"] = "positive"

    summary = _env_text(merged.get("summary"))
    strategy_summary = _env_text(profile.get("summary"))
    if strategy_summary:
        merged["summary"] = (
            f"{summary}；ETF三连跌策略：{strategy_summary}"
            if summary
            else f"ETF三连跌策略：{strategy_summary}"
        )
    return _remove_non_finite_json_values(merged)


def _etf_three_day_rebound_strategy_profile(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
) -> Dict[str, Any]:
    checks: List[str] = []
    missing: List[str] = []
    matched_count = 0
    score = 0.0
    risk_penalty = 0.0

    def add_check(label: str, passed: bool, points: float, detail: str = "") -> None:
        nonlocal matched_count, score
        if passed:
            matched_count += 1
            score += points
            checks.append(f"{label}通过{f'：{detail}' if detail else ''}")
        elif detail:
            checks.append(f"{label}未满足：{detail}")

    code = _dsa_candidate_etf_code(candidate)
    name = _env_text(candidate.get("name")) or code
    is_etf = _is_dsa_on_exchange_etf_candidate(candidate)
    add_check("场内ETF", is_etf, 20.0, code or "代码不符合场内ETF规则")

    down_days = _dsa_candidate_metric(candidate, "etf_down_days", "down_days", "consecutive_down_days")
    confirmed_down_days = _dsa_candidate_metric(candidate, "etf_confirmed_close_down_days", "confirmed_close_down_days")
    intraday_third_down = _dsa_candidate_flag(candidate, "etf_intraday_third_down", "intraday_third_down")
    if down_days is None:
        missing.append("连续下跌天数")
    else:
        if down_days >= 3:
            detail = f"{_dsa_format_number(down_days, 0)} 天"
            if intraday_third_down:
                detail += "（含当日盘中第三跌）"
            add_check("三连跌", True, 22.0, detail)
        elif down_days >= 2:
            matched_count += 1
            score += 8.0
            checks.append(f"三连跌未确认：已连续 {_dsa_format_number(down_days, 0)} 天下跌，等待尾盘确认")
        else:
            checks.append(f"三连跌未满足：连续下跌 {_dsa_format_number(down_days, 0)} 天")

    three_day_return = _dsa_candidate_metric(candidate, "etf_three_day_return_pct", "three_day_return_pct", "return_3d")
    if three_day_return is None:
        missing.append("3日累计跌幅")
    else:
        add_check("跌幅弹性", -8.0 <= three_day_return <= -2.0, 14.0, f"{_dsa_format_number(three_day_return)}%")
        if three_day_return < -12.0:
            risk_penalty += 12.0
            checks.append("3日跌幅过深，可能不是普通技术修复")
        elif three_day_return > -1.0:
            risk_penalty += 4.0
            checks.append("3日跌幅过浅，修复弹性不足")

    amount = _safe_float(candidate.get("amount")) or _dsa_candidate_metric(candidate, "etf_avg_amount_5d", "avg_amount_5d", "成交额")
    if amount is None:
        missing.append("成交额")
    else:
        add_check("流动性", amount >= DSA_ETF_REBOUND_MIN_AMOUNT, 18.0, _dsa_format_amount(amount))
        if amount < 50_000_000.0:
            risk_penalty += 10.0
            checks.append("成交额过低，买卖价差和滑点风险较高")

    mainstream = _is_dsa_mainstream_etf(name, boards)
    add_check("主流标的", mainstream, 10.0, _dsa_etf_theme_label(name, boards))

    change_pct = _dsa_candidate_change_pct(candidate)
    if change_pct is None:
        missing.append("当日涨跌幅")
    else:
        add_check("非恐慌下跌", change_pct > -4.5, 8.0, f"{_dsa_format_number(change_pct)}%")
        if change_pct <= -6.0:
            risk_penalty += 14.0
            checks.append("当日跌幅过大，优先视为系统性/行业风险")

    amplitude = _dsa_candidate_metric(candidate, "amplitude", "振幅")
    if amplitude is not None:
        add_check("波动可控", amplitude <= 5.5, 6.0, f"{_dsa_format_number(amplitude)}%")
        if amplitude > 8.0:
            risk_penalty += 6.0
            checks.append("日内振幅过大，尾盘试错质量下降")

    if news_titles or research_titles:
        add_check("信息面可查", True, 4.0, (research_titles or news_titles)[0])
    else:
        checks.append("信息面线索不足，按技术短线处理")

    blocked = False
    if not is_etf:
        blocked = True
        risk_penalty += 30.0
        checks.append("硬过滤：不是场内ETF")
    if down_days is not None and down_days < 2:
        blocked = True
        checks.append("硬过滤：未达到至少两天下跌的修复观察窗口")
    if amount is not None and amount < 50_000_000.0:
        blocked = True
        checks.append("硬过滤：流动性不足")
    if three_day_return is not None and three_day_return < -15.0:
        blocked = True
        checks.append("硬过滤：短期跌幅过深，不能用无限补仓思路处理")

    score = max(0.0, min(100.0, score - risk_penalty))
    score_adjustment = (score - 55.0) / 4.0
    if down_days is not None and down_days >= 3 and amount is not None and amount >= DSA_ETF_REBOUND_MIN_AMOUNT:
        score_adjustment += 4.0
    elif down_days is not None and down_days < 3:
        score_adjustment -= 5.0
    score_adjustment -= min(5.0, len(missing) * 0.8)
    score_adjustment = max(-22.0, min(16.0, score_adjustment))

    return _remove_non_finite_json_values(
        {
            "enabled": True,
            "name": DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME,
            "base_strategy": DSA_ETF_THREE_DAY_REBOUND_ADAPTER_STRATEGY,
            "is_on_exchange_etf": is_etf,
            "code": code,
            "theme": _dsa_etf_theme_label(name, boards),
            "score": round(score, 2),
            "score_adjustment": round(score_adjustment, 2),
            "risk_penalty": round(risk_penalty, 2),
            "matched_count": matched_count,
            "down_days": down_days,
            "confirmed_close_down_days": confirmed_down_days,
            "intraday_third_down": bool(intraday_third_down),
            "three_day_return_pct": three_day_return,
            "amount": amount,
            "missing": missing,
            "checks": _dedupe_strings(checks),
            "blocked": blocked,
            "discipline": "最多补仓一次；次日 1%-2% 优先止盈；日内高点回落约 1 个百分点或修复失败要退出。",
            "summary": (
                f"场内ETF {code or '-'}，连续下跌 {_dsa_format_number(down_days, 0) if down_days is not None else '-'} 天，"
                f"3日跌幅 {_dsa_format_number(three_day_return) if three_day_return is not None else '-'}%，"
                f"成交额 {_dsa_format_amount(amount) if amount is not None else '-'}；"
                f"{'满足尾盘修复观察' if not blocked and down_days is not None and down_days >= 3 else '未完全满足，优先等待确认'}。"
            ),
        }
    )


def _baihehua_strategy_profile(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
) -> Dict[str, Any]:
    checks: List[str] = []
    missing: List[str] = []
    matched_count = 0
    score = 0.0
    risk_penalty = 0.0

    def add_check(label: str, passed: bool, points: float, detail: str = "") -> None:
        nonlocal matched_count, score
        if passed:
            matched_count += 1
            score += points
            checks.append(f"{label}通过{f'：{detail}' if detail else ''}")
        elif detail:
            checks.append(f"{label}未满足：{detail}")

    ret_5d = _dsa_candidate_metric(
        candidate,
        "return_5d",
        "ret_5d",
        "pct_chg_5d",
        "change_pct_5d",
        "five_day_return",
        "return5d",
        "涨幅_5日",
        "5日涨幅",
    )
    if ret_5d is None:
        missing.append("5日涨幅")
    else:
        add_check("5日涨幅", ret_5d > 8.0, 10.0, f"{_dsa_format_number(ret_5d)}%")

    ret_20d = _dsa_candidate_metric(
        candidate,
        "return_20d",
        "ret_20d",
        "pct_chg_20d",
        "change_pct_20d",
        "twenty_day_return",
        "return20d",
        "涨幅_20日",
        "20日涨幅",
    )
    if ret_20d is None:
        missing.append("20日涨幅")
    else:
        add_check("20日涨幅", ret_20d > 30.0, 14.0, f"{_dsa_format_number(ret_20d)}%")
        if ret_20d > 120.0:
            risk_penalty += 4.0
            checks.append("20日涨幅过大，追高风险加扣分")

    is_new_high = _dsa_candidate_flag(
        candidate,
        "is_new_high",
        "new_high",
        "is_60d_high",
        "is_120d_high",
        "is_250d_high",
        "new_high_60d",
        "new_high_120d",
        "new_high_250d",
        "high_60d_breakout",
        "high_120d_breakout",
        "high_250d_breakout",
        "百日新高",
        "历史新高",
        "近期新高",
    )
    if is_new_high is None:
        is_new_high = _baihehua_text_has_any(boards, ("百日新高", "历史新高", "近期新高"))
    add_check("新高突破", bool(is_new_high), 14.0, "60/120/250日或题材新高标签")

    limit_up_count = _dsa_candidate_metric(
        candidate,
        "limit_up_count_10d",
        "limit_count_10d",
        "up_limit_count_10d",
        "zt_count_10d",
        "涨停次数_10日",
        "近10日涨停次数",
    )
    if limit_up_count is None:
        limit_up_count = 1.0 if _baihehua_text_has_any(boards, ("昨日涨停", "昨日首板", "涨停")) else None
    if limit_up_count is None:
        missing.append("近10日涨停次数")
    else:
        add_check("涨停反馈", limit_up_count >= 1.0, 12.0, f"近10日 {_dsa_format_number(limit_up_count, 0)} 次")

    amount = _safe_float(candidate.get("amount")) or _dsa_candidate_metric(candidate, "turnover_amount", "成交额", "amount")
    if amount is None:
        missing.append("成交额")
    else:
        add_check("成交额", amount >= 300000000.0, 10.0, _dsa_format_amount(amount))

    turnover_rate = _dsa_candidate_metric(
        candidate,
        "turnover_rate",
        "turnoverRate",
        "turnover",
        "换手率",
    )
    if turnover_rate is None:
        missing.append("换手率")
    else:
        add_check("换手承接", 3.0 <= turnover_rate <= 18.0, 9.0, f"{_dsa_format_number(turnover_rate)}%")
        if turnover_rate > 25.0:
            risk_penalty += 4.0
            checks.append("换手率过高，筹码松动风险加扣分")

    volume_ratio = _dsa_candidate_metric(candidate, "volume_ratio", "volumeRatio", "vol_ratio", "量比")
    if volume_ratio is None:
        missing.append("量比")
    else:
        add_check("量比", volume_ratio > 1.2, 7.0, _dsa_format_number(volume_ratio))

    ma_bullish = _dsa_candidate_flag(candidate, "ma_bullish", "ma5_ma10_ma20_bullish", "均线多头")
    if ma_bullish is None:
        ma5 = _dsa_candidate_metric(candidate, "ma5", "MA5", "ma_5")
        ma10 = _dsa_candidate_metric(candidate, "ma10", "MA10", "ma_10")
        ma20 = _dsa_candidate_metric(candidate, "ma20", "MA20", "ma_20")
        price = _safe_float(candidate.get("price"))
        if None not in (price, ma5, ma10, ma20):
            ma_bullish = bool(price and ma5 and ma10 and ma20 and price >= ma5 >= ma10 >= ma20)
    add_check("均线多头", bool(ma_bullish), 10.0, "价格/MA5/MA10/MA20 多头排列")
    if ma_bullish is None:
        missing.append("均线结构")

    haystack_values = (
        boards
        + news_titles
        + research_titles
        + _dsa_text_list(candidate.get("llm_tags"), limit=8)
        + _dsa_text_list(candidate.get("llm_theme"), limit=4)
        + [_env_text(candidate.get("dsa_analysis_summary")), _env_text(candidate.get("reason"))]
    )
    theme_hit = _baihehua_text_has_any(haystack_values, DSA_BAIHEHUA_THEME_KEYWORDS)
    add_check("题材共振", theme_hit, 12.0, "光刻胶/新材料/电池/半导体等")

    catalyst_hit = _baihehua_text_has_any(
        haystack_values,
        ("技术突破", "吨级销售", "新产品", "产能", "订单", "涨价", "国产替代", "光刻胶", "高性能颜料"),
    )
    add_check("公告/催化关键词", catalyst_hit, 8.0, "技术突破、吨级销售、新产品、产能、订单")

    today_change = _dsa_candidate_change_pct(candidate)
    if today_change is None:
        missing.append("当日涨跌幅")
    elif today_change < 0:
        risk_penalty += min(18.0, 8.0 + abs(today_change) * 2.0)
        checks.append(f"当日涨跌幅未满足：{_dsa_format_number(today_change)}%，不符合强趋势加速")
    else:
        checks.append(f"当日涨跌幅通过：{_dsa_format_number(today_change)}%")

    name = _env_text(candidate.get("name"))
    risk_flags = " ".join(_dsa_text_list(candidate.get("risk_flags"), limit=8)).lower()
    hard_risk_blocked = name.upper().startswith(("ST", "*ST")) or "退市" in risk_flags or "财务雷" in risk_flags
    price_action_blocked = today_change is not None and today_change < 0
    blocked = hard_risk_blocked or price_action_blocked
    if hard_risk_blocked:
        risk_penalty += 25.0
        checks.append("硬过滤：ST/退市/重大财务风险标签")
    if price_action_blocked:
        checks.append("硬过滤：当日负涨幅，不符合百合花强趋势加速")

    score = max(0.0, min(100.0, score - risk_penalty))
    score_adjustment = (score - 55.0) / 3.2
    if matched_count >= 7:
        score_adjustment += 4.0
    elif matched_count <= 3:
        score_adjustment -= 4.0
    score_adjustment -= min(5.0, len(missing) * 0.65)
    score_adjustment = max(-18.0, min(18.0, score_adjustment))

    return _remove_non_finite_json_values(
        {
            "enabled": True,
            "name": DSA_BAIHEHUA_STRATEGY_NAME,
            "base_strategy": DSA_BAIHEHUA_ADAPTER_STRATEGY,
            "score": round(score, 2),
            "score_adjustment": round(score_adjustment, 2),
            "risk_penalty": round(risk_penalty, 2),
            "matched_count": matched_count,
            "missing": missing,
            "checks": _dedupe_strings(checks),
            "blocked": blocked,
            "summary": (
                f"命中 {matched_count}/10 项，百合花分 {_dsa_format_number(score)}，"
                f"修正 {_dsa_format_number(score_adjustment)}；"
                f"{'缺口：' + '、'.join(missing[:4]) if missing else '关键强势信号完整'}"
            ),
        }
    )


def _dsa_candidate_metric(candidate: Dict[str, Any], *keys: str) -> Optional[float]:
    value = _dsa_candidate_value(candidate, *keys)
    return _safe_float(value)


def _dsa_candidate_flag(candidate: Dict[str, Any], *keys: str) -> Optional[bool]:
    value = _dsa_candidate_value(candidate, *keys)
    if isinstance(value, bool):
        return value
    text = _env_text(value).lower()
    if not text:
        return None
    if text in {"1", "true", "yes", "y", "是", "命中", "通过"}:
        return True
    if text in {"0", "false", "no", "n", "否", "未命中", "不通过"}:
        return False
    return None


def _dsa_candidate_value(candidate: Dict[str, Any], *keys: str) -> Any:
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else {}
    for key in keys:
        for source in (candidate, raw, quote):
            if key in source and source.get(key) not in (None, ""):
                return source.get(key)
    return None


def _baihehua_text_has_any(values: List[str], keywords: Tuple[str, ...]) -> bool:
    haystack = " ".join(_env_text(value) for value in values if _env_text(value)).lower()
    return any(keyword.lower() in haystack for keyword in keywords)


def _dsa_format_amount(value: Any) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    if abs(numeric) >= 100000000:
        return f"{_dsa_format_number(numeric / 100000000)}亿"
    if abs(numeric) >= 10000:
        return f"{_dsa_format_number(numeric / 10000)}万"
    return _dsa_format_number(numeric)


def _dsa_us_market_candidate_impact(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    us_market_close: Dict[str, Any],
) -> Tuple[float, float, bool]:
    if not isinstance(us_market_close, dict) or us_market_close.get("status") not in {"available", "partial"}:
        return 0.0, 0.0, False
    haystack = " ".join(
        boards
        + _dsa_text_list(candidate.get("industry"), limit=3)
        + _dsa_text_list(candidate.get("sector"), limit=3)
        + _dsa_text_list(candidate.get("concepts"), limit=6)
        + _dsa_text_list(candidate.get("llm_theme"), limit=3)
        + _dsa_text_list(candidate.get("llm_tags"), limit=5)
    ).lower()
    tech_keywords = (
        "半导体",
        "芯片",
        "ai",
        "人工智能",
        "算力",
        "机器人",
        "自动化",
        "软件",
        "电子",
        "通信",
        "光模块",
        "消费电子",
        "新能源车",
        "特斯拉",
    )
    defensive_keywords = ("银行", "煤炭", "电力", "公用", "高速", "水务", "白酒", "食品")
    is_tech_sensitive = any(keyword in haystack for keyword in tech_keywords)
    is_defensive = any(keyword in haystack for keyword in defensive_keywords)
    broad_adjustment = _safe_float(us_market_close.get("score_adjustment")) or 0.0
    tech_adjustment = _safe_float(us_market_close.get("technology_score_adjustment")) or 0.0
    risk_penalty = _safe_float(us_market_close.get("risk_penalty")) or 0.0
    if is_tech_sensitive:
        adjustment = broad_adjustment * 0.6 + tech_adjustment
        if tech_adjustment < 0:
            risk_penalty += min(4.0, abs(tech_adjustment) * 0.45)
    elif is_defensive:
        adjustment = broad_adjustment * 0.35
        risk_penalty *= 0.35
    else:
        adjustment = broad_adjustment * 0.8 + tech_adjustment * 0.25
    return max(-8.0, min(7.0, adjustment)), max(0.0, min(8.0, risk_penalty)), is_tech_sensitive


def _dsa_factor_support_points(factor_entries: List[Tuple[str, float]], *, high: float, medium: float) -> float:
    if not factor_entries:
        return 0.0
    average = sum(value for _, value in factor_entries[:3]) / min(3, len(factor_entries))
    if average >= 85:
        return high
    if average >= 70:
        return medium
    if average >= 55:
        return medium * 0.45
    return -4.0


def _dsa_research_profile_summary(
    *,
    technical_score: float,
    capital_score: float,
    catalyst_score: float,
    risk_penalty: float,
    us_market_adjustment: float,
    us_market_label: str,
    decision_support: str,
    data_gaps: List[str],
) -> str:
    support_label = {
        "strong": "证据强",
        "positive": "证据偏强",
        "neutral": "证据中性",
        "weak": "证据不足",
    }.get(decision_support, "证据中性")
    gap_text = f"；缺口：{'、'.join(data_gaps)}" if data_gaps else "；关键数据完整"
    us_text = ""
    if us_market_label or abs(us_market_adjustment) >= 0.01:
        us_text = f"；美股收盘{us_market_label or '参考'}修正 {_dsa_format_number(us_market_adjustment)}"
    return (
        f"{support_label}，技术 {_dsa_format_number(technical_score)}，资金 {_dsa_format_number(capital_score)}，"
        f"催化 {_dsa_format_number(catalyst_score)}，风险扣分 {_dsa_format_number(risk_penalty)}{us_text}{gap_text}"
    )


def _dsa_research_profile_checks(profile: Dict[str, Any]) -> List[str]:
    if not profile:
        return []
    checks = [
        f"研究证据：{profile.get('summary') or '-'}",
        f"证据修正：{_dsa_format_number(profile.get('score_adjustment'))} 分",
    ]
    return checks


def _dsa_adjusted_score(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
    factor_entries: List[Tuple[str, float]],
    warnings: List[str],
    research_profile: Dict[str, Any],
) -> float:
    score = _safe_float(candidate.get("score") if candidate.get("score") is not None else candidate.get("screen_score")) or 60.0
    adjusted = score
    adjusted += 1.0 if _safe_float(candidate.get("price")) is not None else -5.0
    change_pct = _dsa_candidate_change_pct(candidate)
    if change_pct is not None:
        if change_pct >= 2:
            adjusted += 2.0
        elif change_pct >= 0:
            adjusted += 0.5
        elif change_pct > -1:
            adjusted -= 4.0
        elif change_pct > -3:
            adjusted -= 8.0
        else:
            adjusted -= 14.0
    adjusted += 3.0 if boards else -4.0
    adjusted += 2.0 if news_titles else -2.0
    adjusted += 2.0 if research_titles else 0.0
    adjusted += 2.0 if factor_entries else -1.0
    adjusted -= min(8.0, len(warnings) * 2.0)

    risk_level = _env_text(candidate.get("risk_level")).lower()
    if "high" in risk_level or "高" in risk_level:
        adjusted -= 12.0
    elif "medium" in risk_level or "中" in risk_level:
        adjusted -= 5.0
    risk_flags = candidate.get("risk_flags") if isinstance(candidate.get("risk_flags"), list) else []
    adjusted -= min(12.0, len(risk_flags) * 3.0)

    llm_confidence = _safe_float(candidate.get("llm_confidence"))
    if llm_confidence is not None:
        if llm_confidence >= 0.75:
            adjusted += 2.0
        elif llm_confidence < 0.5:
            adjusted -= 3.0
    adjusted += _safe_float(research_profile.get("score_adjustment")) or 0.0
    return max(0.0, min(100.0, adjusted))


def _dsa_decision(
    candidate: Dict[str, Any],
    adjusted_score: float,
    boards: List[str],
    *,
    research_profile: Dict[str, Any],
) -> str:
    if _safe_float(candidate.get("price")) is None or adjusted_score < 60:
        return "过滤观察"
    data_gaps = research_profile.get("data_gaps") if isinstance(research_profile.get("data_gaps"), list) else []
    risk_penalty = _safe_float(research_profile.get("risk_penalty")) or 0.0
    support = _env_text(research_profile.get("decision_support"))
    change_pct = _dsa_candidate_change_pct(candidate)
    if len(data_gaps) >= 4 and adjusted_score < 78:
        return "过滤观察"
    if change_pct is not None and change_pct <= -3 and adjusted_score < 88:
        return "过滤观察"
    if change_pct is not None and change_pct < 0 and (adjusted_score < 82 or support != "strong"):
        return "观察等待"
    if risk_penalty >= 18 and adjusted_score < 88:
        return "观察等待"
    if support == "weak" and adjusted_score < 80:
        return "观察等待"
    risk_level = _env_text(candidate.get("risk_level")).lower()
    if "high" in risk_level or "高" in risk_level:
        return "观察等待"
    if adjusted_score >= 85 and boards and support in {"strong", "positive"}:
        return "重点观察"
    if adjusted_score >= 72 and support != "weak":
        return "小仓观察"
    return "观察等待"


def _dsa_decision_weight(decision: str) -> int:
    return {"重点观察": 3, "小仓观察": 2, "观察等待": 1, "过滤观察": 0}.get(decision, 0)


def _dsa_raw_position_pct(
    candidate: Dict[str, Any],
    *,
    adjusted_score: float,
    decision: str,
    boards: List[str],
    research_titles: List[str],
    factor_entries: List[Tuple[str, float]],
    research_profile: Dict[str, Any],
) -> float:
    if decision == "过滤观察" or _safe_float(candidate.get("price")) is None:
        return 0.0
    change_pct = _dsa_candidate_change_pct(candidate)
    if change_pct is not None and change_pct <= -3:
        return 0.0
    percent = 24.0 if adjusted_score >= 90 else 19.0 if adjusted_score >= 82 else 14.0 if adjusted_score >= 72 else 8.0
    if change_pct is not None and change_pct < 0:
        percent -= min(8.0, 3.0 + abs(change_pct) * 2.0)
    if len(boards) >= 2:
        percent += 1.0
    if research_titles:
        percent += 2.0
    factor_names = " ".join(name.lower() for name, _ in factor_entries)
    if any(keyword in factor_names for keyword in ("fund", "flow", "capital", "资金", "成交", "amount")):
        percent += 2.0
    support = _env_text(research_profile.get("decision_support"))
    if support == "strong":
        percent += 2.0
    elif support == "weak":
        percent -= 5.0
    data_gaps = research_profile.get("data_gaps") if isinstance(research_profile.get("data_gaps"), list) else []
    percent -= min(8.0, len(data_gaps) * 2.0)
    risk_penalty = _safe_float(research_profile.get("risk_penalty")) or 0.0
    percent -= min(8.0, risk_penalty * 0.35)
    if (_safe_float(research_profile.get("capital_score")) or 0.0) < 45.0:
        percent -= 2.0
    if (_safe_float(research_profile.get("technical_score")) or 0.0) < 45.0:
        percent -= 2.0
    risk_level = _env_text(candidate.get("risk_level")).lower()
    if "high" in risk_level or "高" in risk_level:
        percent -= 8.0
    elif "medium" in risk_level or "中" in risk_level:
        percent -= 4.0
    risk_flags = candidate.get("risk_flags") if isinstance(candidate.get("risk_flags"), list) else []
    percent -= min(6.0, len(risk_flags) * 2.0)
    cap = 25.0 if decision == "重点观察" else 16.0 if decision == "小仓观察" else 10.0
    return max(0.0, min(cap, percent))


def _dsa_portfolio_target_exposure_pct(candidates: List[Dict[str, Any]]) -> float:
    if not candidates:
        return 0.0
    scores = [
        _safe_float(candidate.get("dsa_strategy_score"))
        or _safe_float(candidate.get("score"))
        or _safe_float(candidate.get("screen_score"))
        or 60.0
        for candidate in candidates
    ]
    average_score = sum(scores) / len(scores)
    target = 75.0 if average_score >= 90 else 60.0 if average_score >= 80 else 45.0 if average_score >= 70 else 30.0

    high_risk_count = 0
    medium_risk_count = 0
    missing_data_count = 0
    rejected_count = 0
    for candidate in candidates:
        risk_level = _env_text(candidate.get("risk_level")).lower()
        if "high" in risk_level or "高" in risk_level:
            high_risk_count += 1
        elif "medium" in risk_level or "中" in risk_level:
            medium_risk_count += 1
        if _safe_float(candidate.get("price")) is None or not _dsa_candidate_board_names(candidate):
            missing_data_count += 1
        if _env_text(candidate.get("dsa_screen_decision")) == "过滤观察":
            rejected_count += 1

    target -= high_risk_count * 6.0
    target -= medium_risk_count * 3.0
    target -= missing_data_count * 3.0
    target -= rejected_count * 4.0
    return max(10.0, min(DSA_SCREEN_MAX_PORTFOLIO_EXPOSURE_PCT, target))


def _dsa_thesis_summary(
    candidate: Dict[str, Any],
    *,
    boards: List[str],
    news_titles: List[str],
    research_titles: List[str],
    factor_entries: List[Tuple[str, float]],
    research_profile: Dict[str, Any],
) -> str:
    parts: List[str] = []
    if boards:
        parts.append(f"板块：{'、'.join(boards[:3])}")
    if factor_entries:
        parts.append(f"强项因子：{_dsa_factor_summary(factor_entries)}")
    if research_titles:
        parts.append(f"研报线索：{'；'.join(research_titles[:2])}")
    elif news_titles:
        parts.append(f"公开资讯：{'；'.join(news_titles[:2])}")
    summary = _env_text(candidate.get("dsa_analysis_summary"))
    if summary:
        parts.append(summary)
    profile_summary = _env_text(research_profile.get("summary"))
    if profile_summary:
        parts.append(profile_summary)
    return "；".join(parts) or "没有足够题材、因子或资讯支撑，降为观察。"


def _dsa_factor_summary(factor_entries: List[Tuple[str, float]], limit: int = 3) -> str:
    if not factor_entries:
        return "无"
    return "、".join(f"{name} {_dsa_format_number(value)}" for name, value in factor_entries[:limit])


def _dsa_research_summary(*, news_titles: List[str], research_titles: List[str]) -> str:
    if research_titles:
        return "；".join(research_titles[:2])
    if news_titles:
        return f"未检索到明确研报标题，公开资讯线索：{'；'.join(news_titles[:2])}"
    return "未检索到明确研报或公开资讯标题。"


def _dsa_trade_plan(candidate: Dict[str, Any]) -> Dict[str, Optional[float]]:
    price = _safe_float(candidate.get("price"))
    stop_loss = _safe_float(
        _first_non_empty(candidate.get("stop_loss"), candidate.get("stopLoss"), candidate.get("stop_price"), candidate.get("stopPrice"))
    )
    take_profit = _safe_float(
        _first_non_empty(candidate.get("take_profit"), candidate.get("takeProfit"), candidate.get("target_price"), candidate.get("targetPrice"))
    )
    if stop_loss is None and price is not None:
        stop_loss = price * 0.93
    if take_profit is None and price is not None:
        take_profit = price * 1.15
    return {"stop_loss": stop_loss, "take_profit": take_profit}


def _dsa_buy_reason(
    candidate: Dict[str, Any],
    *,
    source_strategy: str,
    boards: List[str],
    factor_entries: List[Tuple[str, float]],
    adjusted_score: float,
    decision: str,
    research_summary: str,
    final_position_pct: float,
    trade_plan: Dict[str, Optional[float]],
) -> str:
    code = _env_text(candidate.get("code")) or "-"
    name = _env_text(candidate.get("name")) or code
    strategy_name = _dsa_strategy_display_name(source_strategy)
    board_text = "、".join(boards[:4]) if boards else "板块概念缺失"
    price_text = _dsa_format_number(candidate.get("price"))
    change_pct = _safe_float(candidate.get("change_pct"))
    change_text = f"，涨跌幅 {_dsa_format_number(change_pct)}%" if change_pct is not None else ""
    factor_text = _dsa_factor_summary(factor_entries) if factor_entries else "因子明细不足"
    risk_flags = candidate.get("risk_flags") if isinstance(candidate.get("risk_flags"), list) else []
    risk_text = "、".join(str(item) for item in risk_flags[:3]) if risk_flags else "未见显著风险标签"
    return (
        f"{name}（{code}）经 AlphaSift {strategy_name} 初筛后，peakzig 三轮复核结论为{decision}："
        f"所属板块 {board_text}；现价 {price_text}{change_text}；"
        f"复核分 {round(adjusted_score, 1)}，主要依据 {factor_text}；"
        f"研报/资讯线索：{research_summary}；风险：{risk_text}；"
        f"建议仓位 {round(final_position_pct, 1)}%，止盈 {_dsa_format_number(trade_plan.get('take_profit'))}，"
        f"止损 {_dsa_format_number(trade_plan.get('stop_loss'))}。"
    )


def _dsa_strategy_display_name(strategy: str) -> str:
    if _is_baihehua_strategy(strategy):
        return DSA_BAIHEHUA_STRATEGY_NAME
    if _is_etf_three_day_rebound_strategy(strategy):
        return DSA_ETF_THREE_DAY_REBOUND_STRATEGY_NAME
    return _env_text(strategy)


def _refresh_dsa_research_table(candidate: Dict[str, Any], *, source_strategy: str = "") -> None:
    candidate["dsa_research_table"] = _build_dsa_research_table(candidate, source_strategy=source_strategy)


def _refresh_dsa_research_profile(candidate: Dict[str, Any]) -> None:
    boards = _dsa_candidate_board_names(candidate)
    news_titles = _dsa_candidate_news_titles(candidate)
    research_titles = _dsa_candidate_research_titles(candidate)
    factor_entries = _dsa_factor_entries(candidate)
    warnings = _dsa_candidate_warnings(candidate)
    candidate["dsa_research_profile"] = _dsa_research_profile(
        candidate,
        boards=boards,
        news_titles=news_titles,
        research_titles=research_titles,
        factor_entries=factor_entries,
        warnings=warnings,
    )


def _build_dsa_research_table(candidate: Dict[str, Any], *, source_strategy: str = "") -> List[Dict[str, Any]]:
    boards = _dsa_candidate_board_names(candidate)
    news_titles = _dsa_candidate_news_titles(candidate, limit=4)
    research_titles = _dsa_candidate_research_titles(candidate, limit=4)
    factor_entries = _dsa_factor_entries(candidate)
    trade_plan = _dsa_trade_plan(candidate)
    review = candidate.get("dsa_analyze_stock_review") if isinstance(candidate.get("dsa_analyze_stock_review"), dict) else {}
    report = candidate.get("dsa_decision_report") if isinstance(candidate.get("dsa_decision_report"), dict) else {}
    report_summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    report_strategy = report.get("strategy") if isinstance(report.get("strategy"), dict) else {}
    report_details = report.get("details") if isinstance(report.get("details"), dict) else {}
    us_market_close = _dsa_candidate_us_market_close(candidate)
    us_market_impact = candidate.get("dsa_research_profile") if isinstance(candidate.get("dsa_research_profile"), dict) else {}

    price = _safe_float(candidate.get("price"))
    change_pct = _safe_float(candidate.get("change_pct"))
    amount = _safe_float(candidate.get("amount"))
    strategy_score = _safe_float(candidate.get("dsa_strategy_score"))
    score = (
        _safe_float(candidate.get("dsa_recommendation_score"))
        or strategy_score
        or _safe_float(candidate.get("score"))
        or _safe_float(candidate.get("screen_score"))
    )
    final_position_pct = _safe_float(candidate.get("dsa_final_position_pct"))
    if final_position_pct is None:
        parsed_position = _safe_float(candidate.get("recommended_position_pct") or candidate.get("recommended_position"))
        if parsed_position is not None:
            final_position_pct = parsed_position * 100 if abs(parsed_position) <= 1 else parsed_position

    board_text = " / ".join(boards[:4]) if boards else "板块概念缺口：公开源暂未返回所属行业/概念。"
    factor_text = _dsa_factor_summary(factor_entries) if factor_entries else "因子明细缺口：AlphaSift 未返回分项因子。"
    technical_report = _truncate_dsa_text(report_details.get("technical_analysis"), 180)
    fundamental_report = _truncate_dsa_text(report_details.get("fundamental_analysis"), 180)
    risk_report = _truncate_dsa_text(report_details.get("risk_warning"), 160)
    analysis_summary = _truncate_dsa_text(report_summary.get("analysis_summary") or candidate.get("dsa_analysis_summary"), 180)

    technical_parts: List[str] = []
    if price is not None:
        price_text = f"现价 {_dsa_format_number(price)} 元"
        if change_pct is not None:
            price_text += f"，涨跌幅 {_dsa_format_number(change_pct)}%"
        technical_parts.append(price_text)
    else:
        technical_parts.append("现价缺口：实时行情源未返回价格，需刷新公开行情。")
    if factor_entries:
        technical_parts.append(f"强项因子：{factor_text}")
    if technical_report:
        technical_parts.append(f"问股技术面：{technical_report}")
    else:
        technical_parts.append("MA/RSI/MACD 等细项未由当前公开源返回，当前以涨跌幅、策略因子和问股结论替代。")

    fund_factors = _dsa_filter_factors(
        factor_entries,
        "fund",
        "flow",
        "capital",
        "amount",
        "volume",
        "资金",
        "成交",
        "量",
    )
    capital_parts: List[str] = []
    if amount is not None:
        capital_parts.append(f"成交额 {_dsa_format_amount(amount)}")
    else:
        capital_parts.append("成交额缺口：实时行情源未返回成交额。")
    if fund_factors:
        capital_parts.append(f"资金/成交因子：{_dsa_factor_summary(fund_factors)}")
    else:
        capital_parts.append("近 5 日主力资金明细暂未返回，当前用成交额、资金类因子和问股复核替代。")
    if fundamental_report:
        capital_parts.append(f"问股基本面：{fundamental_report}")

    catalysts = _dsa_text_list(candidate.get("llm_catalysts"), limit=3)
    catalyst_parts: List[str] = [f"所属行业/概念：{board_text}"]
    if research_titles:
        catalyst_parts.append(f"研报线索：{'；'.join(research_titles[:2])}")
    elif news_titles:
        catalyst_parts.append(f"公开资讯：{'；'.join(news_titles[:2])}")
    else:
        catalyst_parts.append("公开搜索暂未返回明确研报/新闻标题。")
    if catalysts:
        catalyst_parts.append(f"LLM催化：{'、'.join(catalysts)}")
    if analysis_summary:
        catalyst_parts.append(f"问股/增强摘要：{analysis_summary}")

    buy_point = _dsa_buy_point_text(
        price=price,
        stop_loss=trade_plan.get("stop_loss"),
        report_strategy=report_strategy,
    )
    stop_text = _dsa_stop_loss_text(trade_plan.get("stop_loss"), price=price)
    target_text = _dsa_target_range_text(trade_plan.get("take_profit"), price=price)

    risk_flags = [str(item) for item in (candidate.get("risk_flags") or []) if item]
    llm_risks = _dsa_text_list(candidate.get("llm_risks"), limit=3)
    blockers = _dsa_text_list(review.get("blockers"), limit=3)
    warnings = _dsa_candidate_warnings(candidate)[:2]
    risk_parts = risk_flags[:3] + llm_risks[:3] + blockers[:3]
    if risk_report:
        risk_parts.append(f"问股风险：{risk_report}")
    if warnings:
        risk_parts.append(f"数据提示：{'、'.join(warnings)}")
    if not risk_parts:
        risk_parts.append("未见显著风险标签；仍需跟踪板块退潮、大盘情绪和成交萎缩。")

    label = _env_text(candidate.get("dsa_recommendation_value") or review.get("label") or candidate.get("dsa_screen_decision")) or "观察"
    review_status = _env_text(review.get("status"))
    score_parts = [f"综合评分 {_dsa_format_number(score)}/100", f"推荐价值：{label}"]
    if strategy_score is not None:
        score_parts.append(f"peakzig 三轮复核分 {_dsa_format_number(strategy_score)}/100")
    if review.get("report_score") is not None:
        score_parts.append(f"问股评分 {_dsa_format_number(review.get('report_score'))}/100")
    elif review_status and review_status != "completed":
        score_parts.append("问股报告未完成，当前评分未完整吸收问股结论。")
    if final_position_pct is not None:
        score_parts.append(f"推荐仓位 {_dsa_format_number(final_position_pct, 1)}%")
    source_text = "AlphaSift 初筛 + peakzig 三轮复核 + analyze-stock 问股 + 公开资讯搜索"
    if source_strategy:
        source_text = f"AlphaSift {source_strategy} 初筛 + peakzig 三轮复核 + analyze-stock 问股 + 公开资讯搜索"

    return [
        _dsa_research_row("技术面", "；".join(technical_parts), source_text),
        _dsa_research_row("资金面", "；".join(capital_parts), source_text),
        _dsa_research_row("美股收盘", _dsa_us_market_research_text(us_market_close, us_market_impact), "YFinance / Finnhub / AlphaVantage 美股日线"),
        _dsa_research_row("催化因素", "；".join(catalyst_parts), source_text),
        _dsa_research_row("明日观察买点", buy_point, source_text),
        _dsa_research_row("止损位", stop_text, source_text),
        _dsa_research_row("目标涨幅区间", target_text, source_text),
        _dsa_research_row("风险点", "；".join(_dedupe_strings(risk_parts)[:5]), source_text),
        _dsa_research_row("综合评分", "；".join(score_parts), source_text),
    ]


def _dsa_research_row(item: str, content: str, source: str) -> Dict[str, Any]:
    return {
        "item": item,
        "content": content or "待补充",
        "source": source,
    }


def _dsa_us_market_research_text(us_market_close: Dict[str, Any], profile: Dict[str, Any]) -> str:
    if not isinstance(us_market_close, dict) or not us_market_close:
        return "美股收盘数据缺口：本次未获取到外围市场上下文。"
    summary = _env_text(us_market_close.get("summary")) or "美股收盘数据暂不可用。"
    status = _env_text(us_market_close.get("status"))
    if status not in {"available", "partial"}:
        warnings = us_market_close.get("warnings") if isinstance(us_market_close.get("warnings"), list) else []
        warning_text = f"；提示：{'、'.join(str(item) for item in warnings[:2])}" if warnings else ""
        return f"{summary}{warning_text}"
    adjustment = _safe_float(profile.get("us_market_adjustment")) or 0.0
    risk_penalty = _safe_float(profile.get("us_market_risk_penalty")) or 0.0
    sensitive = bool(profile.get("us_market_sensitive"))
    impact = "正向" if adjustment > 0.5 else "负向" if adjustment < -0.5 else "中性"
    sensitive_text = "，该股题材对美股科技/费半更敏感" if sensitive else ""
    risk_text = f"，外围风险扣分 {_dsa_format_number(risk_penalty)}" if risk_penalty > 0 else ""
    return f"{summary}；对本候选为{impact}参考，证据修正 {_dsa_format_number(adjustment)}{risk_text}{sensitive_text}。"


def _dsa_text_list(value: Any, *, limit: int = 3) -> List[str]:
    values: List[str] = []
    _append_dsa_text_values(values, value)
    return _dedupe_strings(values)[:limit]


def _dsa_filter_factors(factor_entries: List[Tuple[str, float]], *keywords: str) -> List[Tuple[str, float]]:
    normalized_keywords = [keyword.lower() for keyword in keywords if keyword]
    filtered: List[Tuple[str, float]] = []
    for name, value in factor_entries:
        lower_name = name.lower()
        if any(keyword in lower_name for keyword in normalized_keywords):
            filtered.append((name, value))
    return filtered[:4]


def _dsa_format_amount(value: Any) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    if abs(numeric) >= 100000000:
        return f"{_dsa_format_number(numeric / 100000000)} 亿"
    if abs(numeric) >= 10000:
        return f"{_dsa_format_number(numeric / 10000)} 万"
    return _dsa_format_number(numeric)


def _dsa_buy_point_text(
    *,
    price: Optional[float],
    stop_loss: Optional[float],
    report_strategy: Dict[str, Any],
) -> str:
    ideal_buy = _env_text(report_strategy.get("ideal_buy"))
    secondary_buy = _env_text(report_strategy.get("secondary_buy"))
    parts: List[str] = []
    if ideal_buy:
        parts.append(f"问股理想买点：{ideal_buy}")
    if secondary_buy:
        parts.append(f"备选买点：{secondary_buy}")
    if parts:
        if stop_loss is not None:
            parts.append(f"跌破 {_dsa_format_number(stop_loss)} 元则放弃追买。")
        return "；".join(parts)
    if price is None:
        return "缺少现价，暂不设置追价买点；待行情源补齐后再观察回踩或突破。"
    pullback = price * 0.98
    breakout = price * 1.03
    stop_clause = f"，若跌破 {_dsa_format_number(stop_loss)} 元则买点失效" if stop_loss is not None else ""
    return (
        f"回踩 {_dsa_format_number(pullback)} 元附近承接不破可低吸，"
        f"或放量突破 {_dsa_format_number(breakout)} 元再跟随{stop_clause}。"
    )


def _dsa_stop_loss_text(stop_loss: Optional[float], *, price: Optional[float]) -> str:
    if stop_loss is None:
        return "止损价缺口：未获取现价或问股策略，暂不建议追买。"
    if price is not None:
        loss_pct = (stop_loss / price - 1) * 100
        return (
            f"止损价 {_dsa_format_number(stop_loss)} 元，对应 {_dsa_format_number(loss_pct)}%；"
            "若跌破且 30 分钟无法收回，或板块强度同步转弱，执行减仓/退出。"
        )
    return f"止损价 {_dsa_format_number(stop_loss)} 元；若跌破且无法快速收回，执行减仓/退出。"


def _dsa_target_range_text(take_profit: Optional[float], *, price: Optional[float]) -> str:
    if take_profit is None:
        return "止盈价缺口：未获取现价或问股策略，暂以 +5%~+12% 作为观察区间。"
    if price is not None and price > 0:
        target_pct = (take_profit / price - 1) * 100
        lower_pct = max(3.0, target_pct * 0.45) if target_pct > 0 else target_pct
        return (
            f"目标价 {_dsa_format_number(take_profit)} 元，对应约 +{_dsa_format_number(lower_pct)}%~+{_dsa_format_number(target_pct)}%；"
            "放量滞涨或跌破短线承接位时分批兑现。"
        )
    return f"目标价 {_dsa_format_number(take_profit)} 元；到价后分批止盈。"


def _dsa_format_number(value: Any, digits: int = 2) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    text = f"{numeric:.{digits}f}"
    return text.rstrip("0").rstrip(".")


def _candidate_has_dsa_news(candidate: Dict[str, Any]) -> bool:
    news_items = candidate.get("dsa_news")
    if isinstance(news_items, list) and any(isinstance(item, dict) for item in news_items):
        return True
    context = candidate.get("dsa_context")
    if not isinstance(context, dict):
        return False
    return _news_has_results(context.get("news"))


def _news_has_results(news: Any) -> bool:
    if isinstance(news, dict):
        results = news.get("results")
        return isinstance(results, list) and any(isinstance(item, dict) for item in results)
    if isinstance(news, list):
        return any(isinstance(item, dict) for item in news)
    return False


def _build_dsa_candidate_context(
    candidate: Dict[str, Any],
    *,
    include_news: bool = True,
    include_fundamentals: bool = True,
    profile: str = "post_rank_full",
) -> Dict[str, Any]:
    code = _env_text(candidate.get("code"))
    name = _env_text(candidate.get("name"))
    warnings: List[str] = []
    if not code:
        return {
            "dsa_context": {
                "enriched": False,
                "warnings": ["missing candidate code"],
            }
        }

    existing_context = candidate.get("dsa_context")
    if not isinstance(existing_context, dict):
        existing_context = {}

    quote = existing_context.get("quote") if isinstance(existing_context.get("quote"), dict) else {}
    fundamentals = (
        existing_context.get("fundamentals")
        if isinstance(existing_context.get("fundamentals"), dict)
        else {}
    )
    belong_boards = existing_context.get("belong_boards") if isinstance(existing_context.get("belong_boards"), list) else []
    existing_news = existing_context.get("news") if isinstance(existing_context.get("news"), dict) else {}
    news: Dict[str, Any] = dict(existing_news) if existing_news else {"success": False, "results": []}
    existing_warnings = existing_context.get("warnings") or []
    if isinstance(existing_warnings, list):
        warnings.extend(str(item) for item in existing_warnings if item)
    elif existing_warnings:
        warnings.append(str(existing_warnings))

    try:
        manager = _get_dsa_fetcher_manager()
        resolved_name = manager.get_stock_name(code, allow_realtime=False)
        if resolved_name and (not name or name == code):
            name = resolved_name
            candidate["name"] = resolved_name
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"stock_name_failed: {exc}")

    if not quote:
        try:
            quote = get_dsa_realtime_quote(code)
            if not quote:
                warnings.append("realtime_quote_missing")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"realtime_quote_failed: {exc}")
            quote = {}

    if quote:
        candidate["price"] = _first_non_empty(candidate.get("price"), quote.get("price"))
        candidate["change_pct"] = _first_non_empty(candidate.get("change_pct"), quote.get("change_pct"))
        candidate["amount"] = _first_non_empty(candidate.get("amount"), quote.get("amount"))
        if not candidate.get("name") and quote.get("name"):
            candidate["name"] = quote.get("name")

    if include_fundamentals and not fundamentals:
        try:
            fundamentals = get_dsa_fundamental_context(code)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"fundamental_context_failed: {exc}")
            fundamentals = {}

    if include_fundamentals and not belong_boards:
        try:
            belong_boards = get_dsa_belong_boards(code)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"belong_boards_failed: {exc}")
            belong_boards = []

    if belong_boards:
        board_names = [_env_text(item.get("name")) for item in belong_boards if isinstance(item, dict)]
        board_names = [item for item in board_names if item]
        if board_names and not candidate.get("concepts"):
            candidate["concepts"] = board_names[:8]
        if board_names and not candidate.get("sector"):
            candidate["sector"] = board_names[0]
        if not candidate.get("industry"):
            industry_board = next(
                (
                    _env_text(item.get("name"))
                    for item in belong_boards
                    if isinstance(item, dict) and "行业" in _env_text(item.get("type"))
                ),
                "",
            )
            if industry_board:
                candidate["industry"] = industry_board

    if include_news:
        if not _news_has_results(news):
            try:
                news = search_dsa_stock_news(code, _env_text(candidate.get("name")) or name or code, max_results=3)
                if not news.get("success"):
                    warnings.append(news.get("error") or "stock_news_unavailable")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"stock_news_failed: {exc}")
                news = {"success": False, "error": str(exc), "results": []}
    elif not _news_has_results(news):
        news = {
            "success": False,
            "skipped": True,
            "reason": "pre_rank_light_context",
            "results": [],
        }

    summary = _build_dsa_analysis_summary(candidate, quote, fundamentals, news)
    context = {
        "enriched": bool(quote or fundamentals or news.get("results")),
        "profile": profile,
        "news_included": bool(include_news),
        "quote": quote,
        "fundamentals": fundamentals,
        "belong_boards": belong_boards,
        "news": news,
        "warnings": _dedupe_strings(warnings),
    }
    return {
        "dsa_context": context,
        "dsa_news": news.get("results") or [],
        "dsa_analysis_summary": summary,
    }


def _first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def _compact_fundamental_context(context: Any) -> Dict[str, Any]:
    if not isinstance(context, dict):
        return {}
    compact: Dict[str, Any] = {
        "market": context.get("market"),
        "status": context.get("status"),
        "coverage": context.get("coverage") if isinstance(context.get("coverage"), dict) else {},
    }
    for block in _FUNDAMENTAL_BLOCKS:
        payload = context.get(block)
        if isinstance(payload, dict):
            compact[block] = {
                "status": payload.get("status"),
                "data": payload.get("data") if isinstance(payload.get("data"), dict) else {},
            }
    errors = context.get("errors")
    if isinstance(errors, list) and errors:
        compact["errors"] = [str(item) for item in errors[:3]]
    return compact


def _build_dsa_analysis_summary(
    candidate: Dict[str, Any],
    quote: Dict[str, Any],
    fundamentals: Dict[str, Any],
    news: Dict[str, Any],
) -> str:
    parts: List[str] = []
    price = _first_non_empty(quote.get("price"), candidate.get("price"))
    change_pct = _first_non_empty(quote.get("change_pct"), candidate.get("change_pct"))
    if price is not None:
        text = f"peakzig行情：现价 {price}"
        if change_pct is not None:
            text += f"，涨跌幅 {change_pct}%"
        parts.append(text)

    coverage = fundamentals.get("coverage") if isinstance(fundamentals, dict) else {}
    if isinstance(coverage, dict) and coverage:
        available_blocks = [key for key, value in coverage.items() if str(value).lower() in {"available", "partial"}]
        if available_blocks:
            parts.append(f"peakzig基本面覆盖：{', '.join(available_blocks[:4])}")

    news_results = news.get("results") if isinstance(news, dict) else []
    if isinstance(news_results, list) and news_results:
        titles = [str(item.get("title") or "").strip() for item in news_results if isinstance(item, dict)]
        titles = [title for title in titles if title]
        if titles:
            parts.append(f"peakzig新闻：{'；'.join(titles[:2])}")

    if not parts:
        return ""
    return "；".join(parts)


def _ensure_supported_market(market: str) -> None:
    status = _call_alphasift_status()
    supported_markets = status.get("supported_markets") or status.get("markets") or status.get("market")
    if not supported_markets:
        return

    normalized: List[Any]
    if isinstance(supported_markets, str):
        normalized = [supported_markets]
    elif isinstance(supported_markets, (list, tuple, set)):
        normalized = list(supported_markets)
    else:
        normalized = []

    if market not in normalized:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "alphasift_invalid_market",
                "message": (
                    f"市场 {market} 不在 AlphaSift 适配层支持范围内"
                    f"（支持市场：{', '.join(map(str, normalized)) or '未知'}）。"
                ),
            },
        )


def _normalize_candidates(raw: Any) -> List[Dict[str, Any]]:
    data = _to_plain(raw)
    items = data
    if isinstance(data, dict):
        for key in ("candidates", "picks", "items", "results", "stocks"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
    if not isinstance(items, list):
        return []
    return [_normalize_candidate(item, index + 1) for index, item in enumerate(items)]


def _normalize_candidate(raw: Any, rank: int) -> Dict[str, Any]:
    item = _remove_non_finite_json_values(_to_plain(raw))
    if not isinstance(item, dict):
        item = {"code": str(item)}
    source = item.get("raw") if isinstance(item.get("raw"), dict) else item
    dsa_context = item.get("dsa_context") or source.get("dsa_context") or {}
    dsa_news = item.get("dsa_news") or source.get("dsa_news") or _extract_dsa_news_from_context(dsa_context)
    dsa_analysis_summary = (
        item.get("dsa_analysis_summary")
        or source.get("dsa_analysis_summary")
        or _extract_dsa_analysis_summary_from_context(dsa_context)
    )
    dsa_research_table = (
        item.get("dsa_research_table")
        or item.get("dsaResearchTable")
        or source.get("dsa_research_table")
        or source.get("dsaResearchTable")
        or []
    )
    if not isinstance(dsa_research_table, list):
        dsa_research_table = []
    dsa_research_profile = (
        item.get("dsa_research_profile")
        or item.get("dsaResearchProfile")
        or source.get("dsa_research_profile")
        or source.get("dsaResearchProfile")
        or {}
    )
    if not isinstance(dsa_research_profile, dict):
        dsa_research_profile = {}
    return {
        "rank": item.get("rank") or source.get("rank") or rank,
        "code": item.get("code") or source.get("code") or item.get("symbol") or source.get("symbol") or item.get("stock_code") or source.get("stock_code") or "",
        "name": item.get("name") or source.get("name") or item.get("stock_name") or source.get("stock_name") or "",
        "score": _first_present(item, source, "score", "final_score"),
        "screen_score": _first_present(item, source, "screen_score"),
        "reason": item.get("reason") or source.get("reason") or source.get("ranking_reason") or source.get("risk_summary") or item.get("summary") or _build_candidate_reason(source),
        "risk_level": item.get("risk_level") or source.get("risk_level") or "",
        "risk_flags": item.get("risk_flags") or source.get("risk_flags") or [],
        "llm_score": _first_present(item, source, "llm_score"),
        "llm_confidence": _first_present(item, source, "llm_confidence"),
        "llm_sector": item.get("llm_sector") or source.get("llm_sector") or "",
        "llm_theme": item.get("llm_theme") or source.get("llm_theme") or "",
        "llm_tags": item.get("llm_tags") or source.get("llm_tags") or [],
        "llm_thesis": item.get("llm_thesis") or source.get("llm_thesis") or "",
        "llm_catalysts": item.get("llm_catalysts") or source.get("llm_catalysts") or [],
        "llm_risks": item.get("llm_risks") or source.get("llm_risks") or [],
        "llm_watch_items": item.get("llm_watch_items") or source.get("llm_watch_items") or [],
        "llm_invalidators": item.get("llm_invalidators") or source.get("llm_invalidators") or [],
        "llm_style_fit": item.get("llm_style_fit") or source.get("llm_style_fit") or "",
        "price": _first_present(item, source, "price"),
        "change_pct": _first_present(item, source, "change_pct"),
        "amount": _first_present(item, source, "amount"),
        "industry": item.get("industry") or source.get("industry") or "",
        "sector": item.get("sector") or source.get("sector") or "",
        "sectors": item.get("sectors") or source.get("sectors") or [],
        "concept": item.get("concept") or source.get("concept") or "",
        "concepts": item.get("concepts") or source.get("concepts") or [],
        "stop_loss": _first_present(item, source, "stop_loss", "stopLoss", "stop_price", "stopPrice"),
        "take_profit": _first_present(item, source, "take_profit", "takeProfit", "target_price", "targetPrice"),
        "recommended_position": _first_present(
            item,
            source,
            "recommended_position",
            "recommendedPosition",
            "recommended_position_pct",
            "recommendedPositionPct",
            "position_pct",
            "positionPct",
            "target_position",
            "targetPosition",
        ),
        "factor_scores": item.get("factor_scores") or source.get("factor_scores") or {},
        "dsa_context": dsa_context,
        "dsa_news": dsa_news,
        "dsa_analysis_summary": dsa_analysis_summary,
        "dsa_buy_reason": item.get("dsa_buy_reason") or source.get("dsa_buy_reason") or "",
        "dsa_research_summary": item.get("dsa_research_summary") or source.get("dsa_research_summary") or "",
        "dsa_research_table": dsa_research_table,
        "dsa_research_profile": dsa_research_profile,
        "dsa_strategy_name": item.get("dsa_strategy_name") or source.get("dsa_strategy_name") or "",
        "dsa_strategy_iterations": item.get("dsa_strategy_iterations") or source.get("dsa_strategy_iterations"),
        "dsa_strategy_rounds": item.get("dsa_strategy_rounds") or source.get("dsa_strategy_rounds") or [],
        "dsa_strategy_score": _first_present(item, source, "dsa_strategy_score"),
        "dsa_screen_decision": item.get("dsa_screen_decision") or source.get("dsa_screen_decision") or "",
        "dsa_raw_position_pct": _first_present(item, source, "dsa_raw_position_pct"),
        "dsa_final_position_pct": _first_present(item, source, "dsa_final_position_pct"),
        "dsa_portfolio_target_exposure_pct": _first_present(item, source, "dsa_portfolio_target_exposure_pct"),
        "dsa_analyze_stock_review": item.get("dsa_analyze_stock_review") or source.get("dsa_analyze_stock_review") or {},
        "dsa_decision_report": item.get("dsa_decision_report") or source.get("dsa_decision_report") or {},
        "dsa_recommendation_value": item.get("dsa_recommendation_value") or source.get("dsa_recommendation_value") or "",
        "dsa_recommendation_score": _first_present(item, source, "dsa_recommendation_score"),
        "dsa_has_recommendation_value": _first_present(item, source, "dsa_has_recommendation_value"),
        "dsa_recommendation_reason": item.get("dsa_recommendation_reason") or source.get("dsa_recommendation_reason") or "",
        "dsa_pre_question_position_pct": _first_present(item, source, "dsa_pre_question_position_pct"),
        "dsa_question_position_multiplier": _first_present(item, source, "dsa_question_position_multiplier"),
        "alphasift_rank": item.get("alphasift_rank") or source.get("alphasift_rank"),
        "alphasift_reason": item.get("alphasift_reason") or source.get("alphasift_reason") or "",
        "post_analysis_summaries": item.get("post_analysis_summaries") or source.get("post_analysis_summaries") or {},
        "post_analysis_tags": item.get("post_analysis_tags") or source.get("post_analysis_tags") or [],
        "raw": source,
    }


def _extract_dsa_news_from_context(context: Any) -> List[Dict[str, Any]]:
    if not isinstance(context, dict):
        return []
    news = context.get("news")
    if isinstance(news, dict):
        results = news.get("results")
    elif isinstance(news, list):
        results = news
    else:
        results = None
    if not isinstance(results, list):
        return []
    return [item for item in results if isinstance(item, dict)]


def _extract_dsa_analysis_summary_from_context(context: Any) -> str:
    if not isinstance(context, dict):
        return ""
    for key in ("dsa_analysis_summary", "analysis_summary", "summary"):
        value = context.get(key)
        if isinstance(value, str) and value.strip():
            return value
    news = context.get("news")
    if isinstance(news, dict):
        for key in ("analysis_summary", "summary"):
            value = news.get(key)
            if isinstance(value, str) and value.strip():
                return value
    news_items = _extract_dsa_news_from_context(context)
    if not news_items:
        return ""
    quote = context.get("quote") if isinstance(context.get("quote"), dict) else {}
    fundamentals = context.get("fundamentals") if isinstance(context.get("fundamentals"), dict) else {}
    return _build_dsa_analysis_summary({}, quote, fundamentals, {"results": news_items})


def _first_present(primary: Dict[str, Any], source: Dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if primary.get(key) is not None:
            return primary.get(key)
        if source.get(key) is not None:
            return source.get(key)
    return None


def _build_candidate_reason(item: Dict[str, Any]) -> str:
    summaries = item.get("post_analysis_summaries")
    if isinstance(summaries, dict):
        summary = next((str(value) for value in summaries.values() if value), "")
        if summary:
            return summary

    factors = item.get("factor_scores")
    parts: List[str] = []
    if isinstance(factors, dict) and factors:
        top_factors = sorted(
            ((key, value) for key, value in factors.items() if isinstance(value, (int, float))),
            key=lambda pair: pair[1],
            reverse=True,
        )[:3]
        if top_factors:
            factor_text = "、".join(f"{key} {value:.1f}" for key, value in top_factors)
            parts.append(f"主要因子：{factor_text}")
    if item.get("industry"):
        parts.append(f"行业：{item['industry']}")
    if item.get("risk_level"):
        parts.append(f"风险等级：{item['risk_level']}")
    return "；".join(parts)


def _to_plain(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict") and callable(value.dict):
        return value.dict()
    if isinstance(value, list):
        return [_to_plain(item) for item in value]
    return value


def _remove_non_finite_json_values(value: Any) -> Any:
    if isinstance(value, list):
        return [_remove_non_finite_json_values(item) for item in value]
    if isinstance(value, tuple):
        return [_remove_non_finite_json_values(item) for item in value]
    if isinstance(value, dict):
        return {key: _remove_non_finite_json_values(item) for key, item in value.items()}
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    return value


def _build_install_response(already_installed: bool, install_spec_is_default: bool) -> Dict[str, Any]:
    return {
        "installed": True,
        "already_installed": already_installed,
        "install_spec_is_default": install_spec_is_default,
    }


def _is_default_alphasift_install_spec(install_spec: str) -> bool:
    return (install_spec or "").strip() == DEFAULT_ALPHASIFT_INSTALL_SPEC
