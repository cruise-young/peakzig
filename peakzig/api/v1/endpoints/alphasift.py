# -*- coding: utf-8 -*-
"""AlphaSift stock screening API routes."""

from __future__ import annotations

import uuid
import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, desc, func, select

from peakzig.api.deps import get_config_dep
from peakzig.api.v1.errors import api_error
from peakzig.core.config import Config, get_config
from peakzig.core.core.backtest_engine import BacktestEngine, EvaluationConfig
from peakzig.core.notification_contracts import is_feishu_static_configured
from peakzig.core.notification_sender.feishu_sender import build_feishu_interactive_card_content
from peakzig.core.services.alphasift_service import AlphaSiftService, _enrich_candidates_with_dsa
from peakzig.core.services.backtest_service import BacktestService
from peakzig.core.services.task_queue import TaskStatus as QueueTaskStatus
from peakzig.core.services.task_queue import get_task_queue
from peakzig.core.storage import AnalysisHistory, DatabaseManager
from peakzig.core.utils.data_processing import parse_json_field

router = APIRouter()
logger = logging.getLogger(__name__)

ALPHASIFT_SCREEN_HISTORY_CODE = "ALPHASIFT"
ALPHASIFT_SCREEN_REPORT_TYPE = "alphasift_screen"
ALPHASIFT_STRATEGY_DISPLAY_NAMES = {
    "baihehua": "百合花",
    "百合花": "百合花",
    "etf_three_day_rebound": "ETF 三连跌尾盘修复",
    "ETF 三连跌尾盘修复": "ETF 三连跌尾盘修复",
    "balanced_alpha": "平衡选股",
    "capital_heat": "资金热度",
    "dual_low": "双低选股",
    "momentum_quality": "趋势质量",
    "oversold_reversal": "超跌反转",
    "shrink_pullback": "缩量回踩",
}


class AlphaSiftScreenRequest(BaseModel):
    market: str = Field("cn", min_length=1, max_length=16)
    strategy: str = Field("momentum_quality", min_length=1, max_length=64)
    max_results: int = Field(5, ge=1, le=100)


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


class AlphaSiftScreenAccepted(BaseModel):
    task_id: str
    trace_id: str
    status: str = "pending"
    message: str
    strategy: str
    market: str
    max_results: int


class AlphaSiftScreenTaskStatus(BaseModel):
    task_id: str
    trace_id: Optional[str] = None
    status: str
    progress: int = 0
    message: Optional[str] = None
    error: Optional[str] = None
    result: Optional[Dict[str, Any]] = None


class AlphaSiftScreenHistoryItem(BaseModel):
    id: int
    query_id: Optional[str] = None
    created_at: Optional[datetime] = None
    strategy: str = ""
    market: str = "cn"
    candidate_count: int = 0
    score: Optional[int] = None
    summary: str = ""
    top_candidates: List[Dict[str, Any]] = Field(default_factory=list)


class AlphaSiftScreenHistoryResponse(BaseModel):
    total: int
    page: int
    limit: int
    items: List[AlphaSiftScreenHistoryItem]


class AlphaSiftScreenBacktestRequest(BaseModel):
    eval_window_days: int = Field(10, ge=1, le=120)
    max_candidates: int = Field(20, ge=1, le=100)
    stop_loss_pct: float = Field(7.0, ge=0.1, le=50.0)
    take_profit_pct: float = Field(15.0, ge=0.1, le=100.0)


class AlphaSiftScreenNotificationResponse(BaseModel):
    history_id: int
    success: bool
    status: str
    message: str


class _AlphaSiftScreenHistoryResult:
    """Adapter object for storing screen results in the existing history table."""

    def __init__(self, *, payload: Dict[str, Any], strategy: str, market: str, max_results: int):
        self.payload = dict(payload)
        self.code = ALPHASIFT_SCREEN_HISTORY_CODE
        self.name = f"AlphaSift {strategy} / {market}"
        self.sentiment_score = _screen_sentiment_score(payload)
        self.operation_advice = "观察"
        self.trend_prediction = "候选池"
        self.analysis_summary = _screen_summary(payload)
        self.raw_response = self.payload
        self.data_sources = str(payload.get("snapshot_source") or "alphasift")
        self.strategy = strategy
        self.market = market
        self.max_results = max_results

    def to_dict(self) -> Dict[str, Any]:
        return {
            **self.payload,
            "code": self.code,
            "name": self.name,
            "sentiment_score": self.sentiment_score,
            "operation_advice": self.operation_advice,
            "trend_prediction": self.trend_prediction,
            "analysis_summary": self.analysis_summary,
            "strategy": self.strategy,
            "market": self.market,
            "max_results": self.max_results,
        }


def _service(config: Config) -> AlphaSiftService:
    return AlphaSiftService(config=config)


def _screening_task_not_found(task_id: str) -> HTTPException:
    return api_error(
        404,
        "alphasift_screen_task_not_found",
        f"选股任务 {task_id} 不存在或已过期",
    )


def _screen_sentiment_score(payload: Dict[str, Any]) -> int:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return 50

    values: List[float] = []
    for candidate in candidates[:5]:
        if not isinstance(candidate, dict):
            continue
        raw_value = candidate.get("score")
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if value == value:
            values.append(value)
    if not values:
        return 50

    average = sum(values) / len(values)
    if average <= 1:
        average *= 100
    return max(0, min(100, int(round(average))))


def _screen_summary(payload: Dict[str, Any]) -> str:
    candidates = payload.get("candidates")
    candidate_count = payload.get("candidate_count")
    if not isinstance(candidates, list):
        candidates = []
    leaders = []
    for candidate in candidates[:5]:
        if not isinstance(candidate, dict):
            continue
        name = str(candidate.get("name") or candidate.get("code") or "").strip()
        code = str(candidate.get("code") or "").strip()
        if name and code and code not in name:
            leaders.append(f"{name}({code})")
        elif name:
            leaders.append(name)
    prefix = f"AlphaSift 选股完成，候选 {candidate_count if candidate_count is not None else len(candidates)} 条"
    if leaders:
        return f"{prefix}；前排候选：{'、'.join(leaders)}。"
    return f"{prefix}。"


def _as_dict(value: Any) -> Dict[str, Any]:
    parsed = parse_json_field(value)
    return parsed if isinstance(parsed, dict) else {}


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            if text.endswith("%"):
                text = text[:-1].strip()
            return float(text)
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _format_number(value: Any, digits: int = 2) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    return f"{numeric:.{digits}f}"


def _format_pct(value: Any) -> str:
    numeric = _safe_float(value)
    if numeric is None:
        return "-"
    sign = "+" if numeric > 0 else ""
    return f"{sign}{numeric:.2f}%"


def _truncate_text(value: Any, limit: int = 80) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return f"{text[: max(0, limit - 1)]}…"


def _strategy_display_name(strategy: Any) -> str:
    strategy_id = str(strategy or "").strip()
    if not strategy_id:
        return "-"
    return ALPHASIFT_STRATEGY_DISPLAY_NAMES.get(strategy_id, strategy_id)


def _candidate_raw(candidate: Dict[str, Any]) -> Dict[str, Any]:
    raw = candidate.get("raw")
    return raw if isinstance(raw, dict) else {}


def _candidate_value(candidate: Dict[str, Any], *keys: str) -> Any:
    raw = _candidate_raw(candidate)
    for key in keys:
        value = candidate.get(key)
        if value not in (None, ""):
            return value
    for key in keys:
        value = raw.get(key)
        if value not in (None, ""):
            return value
    return None


def _append_candidate_text_values(target: List[str], value: Any) -> None:
    if isinstance(value, list):
        for item in value:
            _append_candidate_text_values(target, item)
        return
    if isinstance(value, dict):
        for key in ("name", "板块名称", "concept", "sector", "industry", "theme"):
            text = str(value.get(key) or "").strip()
            if text:
                target.append(text)
                return
        return
    if value is None:
        return
    text = str(value).strip()
    if not text:
        return
    for item in text.replace("/", "、").replace("|", "、").replace(",", "、").replace("，", "、").split("、"):
        item_text = item.strip()
        if item_text:
            target.append(item_text)


def _candidate_board_text(candidate: Dict[str, Any], *, max_items: int = 3) -> str:
    raw = _candidate_raw(candidate)
    context = candidate.get("dsa_context") if isinstance(candidate.get("dsa_context"), dict) else {}
    fundamentals = context.get("fundamentals") if isinstance(context.get("fundamentals"), dict) else {}
    values: List[str] = []
    for value in (
        candidate.get("sector"),
        candidate.get("sectors"),
        candidate.get("concept"),
        candidate.get("concepts"),
        candidate.get("llm_sector"),
        candidate.get("llm_theme"),
        candidate.get("industry"),
        raw.get("sector"),
        raw.get("sectors"),
        raw.get("concept"),
        raw.get("concepts"),
        raw.get("theme"),
        raw.get("themes"),
        raw.get("industry"),
        context.get("belong_boards"),
        fundamentals.get("belong_boards"),
    ):
        _append_candidate_text_values(values, value)
    deduped: List[str] = []
    for value in values:
        if value and value not in deduped:
            deduped.append(value)
    if not deduped:
        return "-"
    visible = deduped[:max(1, max_items)]
    suffix = f" 等{len(deduped)}个" if len(deduped) > max_items else ""
    return f"{' · '.join(visible)}{suffix}"


def _markdown_table_cell(value: Any, limit: int = 80) -> str:
    text = _truncate_text(value, limit)
    if not text:
        return "-"
    return text.replace("\n", " ").replace("|", "\\|")


def _feishu_card_cell(value: Any, limit: int = 80) -> str:
    text = _truncate_text(value, limit)
    if not text:
        return "-"
    return text.replace("\n", " ")


def _candidate_trade_plan(candidate: Dict[str, Any]) -> Dict[str, Any]:
    stop_loss = _safe_float(_candidate_value(candidate, "stop_loss", "stopLoss", "stop_price", "stopPrice"))
    take_profit = _safe_float(_candidate_value(candidate, "take_profit", "takeProfit", "target_price", "targetPrice"))
    price = _safe_float(_candidate_value(candidate, "price"))
    if stop_loss is None and price is not None:
        stop_loss = price * 0.93
    if take_profit is None and price is not None:
        take_profit = price * 1.15
    return {"stop_loss": stop_loss, "take_profit": take_profit}


def _parse_position_percent(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if "观察仓" in text:
            return 10.0
        if "轻仓" in text:
            return 20.0
        if "半仓" in text:
            return 50.0
        if "重仓" in text:
            return 60.0
        if text.endswith("%"):
            return _safe_float(text[:-1])
        if text.endswith("成"):
            value = _safe_float(text[:-1])
            return value * 10 if value is not None else None
    numeric = _safe_float(value)
    if numeric is None:
        return None
    return numeric * 100 if abs(numeric) <= 1 else numeric


def _candidate_position_pct(candidate: Dict[str, Any]) -> float:
    explicit = _candidate_value(
        candidate,
        "recommended_position",
        "recommendedPosition",
        "recommended_position_pct",
        "recommendedPositionPct",
        "position_pct",
        "positionPct",
        "buy_position",
        "buyPosition",
        "suggested_position",
        "suggestedPosition",
        "allocation_pct",
        "allocationPct",
        "target_position",
        "targetPosition",
        "position",
        "仓位",
        "推荐仓位",
    )
    parsed = _parse_position_percent(explicit)
    if parsed is not None:
        return max(0.0, min(100.0, parsed))

    score = _safe_float(candidate.get("score") if candidate.get("score") is not None else candidate.get("screen_score")) or 60.0
    percent = 30.0 if score >= 90 else 25.0 if score >= 80 else 20.0 if score >= 70 else 15.0 if score >= 60 else 10.0
    risk_level = str(candidate.get("risk_level") or candidate.get("riskLevel") or "").lower()
    if "high" in risk_level or "高" in risk_level:
        percent -= 10.0
    elif "medium" in risk_level or "中" in risk_level:
        percent -= 5.0
    risk_flags = candidate.get("risk_flags") or candidate.get("riskFlags") or []
    if isinstance(risk_flags, list) and len(risk_flags) >= 2:
        percent -= 5.0
    llm_confidence = _safe_float(candidate.get("llm_confidence") if candidate.get("llm_confidence") is not None else candidate.get("llmConfidence"))
    if llm_confidence is not None:
        percent += 5.0 if llm_confidence >= 0.75 else -5.0 if llm_confidence < 0.5 else 0.0
    return max(5.0, min(35.0, percent))


def _candidate_portfolio_position_pcts(candidates: List[Dict[str, Any]]) -> List[float]:
    raw_values = [_candidate_position_pct(candidate) for candidate in candidates]
    total = sum(raw_values)
    target = _candidate_portfolio_target_exposure_pct(candidates)
    if total > target > 0:
        scale = target / total
        return [value * scale for value in raw_values]
    return raw_values


def _candidate_portfolio_target_exposure_pct(candidates: List[Dict[str, Any]]) -> float:
    if not candidates:
        return 0.0
    scores = []
    high_risk_count = 0
    medium_risk_count = 0
    missing_data_count = 0
    rejected_count = 0
    for candidate in candidates:
        score = _safe_float(
            candidate.get("dsa_strategy_score")
            if candidate.get("dsa_strategy_score") is not None
            else candidate.get("score") if candidate.get("score") is not None else candidate.get("screen_score")
        )
        scores.append(score if score is not None else 60.0)
        risk_level = str(candidate.get("risk_level") or candidate.get("riskLevel") or "").lower()
        if "high" in risk_level or "高" in risk_level:
            high_risk_count += 1
        elif "medium" in risk_level or "中" in risk_level:
            medium_risk_count += 1
        if _safe_float(_candidate_value(candidate, "price")) is None or _candidate_board_text(candidate) == "-":
            missing_data_count += 1
        decision = str(candidate.get("dsa_screen_decision") or candidate.get("dsaScreenDecision") or "")
        if decision == "过滤观察":
            rejected_count += 1

    average_score = sum(scores) / len(scores)
    target = 75.0 if average_score >= 90 else 60.0 if average_score >= 80 else 45.0 if average_score >= 70 else 30.0
    target -= high_risk_count * 6.0
    target -= medium_risk_count * 3.0
    target -= missing_data_count * 3.0
    target -= rejected_count * 4.0
    return max(10.0, min(75.0, target))


def _candidate_buy_reason(candidate: Dict[str, Any]) -> str:
    for key in (
        "dsa_buy_reason",
        "dsaBuyReason",
        "alphasift_reason",
        "alphasiftReason",
        "reason",
        "llm_thesis",
        "llmThesis",
        "dsa_analysis_summary",
        "dsaAnalysisSummary",
    ):
        reason = _clean_candidate_buy_reason(_candidate_value(candidate, key))
        if reason:
            return _truncate_text(reason, 96)
    return "资金、趋势、板块与风险因子综合评分入选。"


QUESTION_STOCK_REVIEW_FAILURE_MARKERS = (
    "问股未完成",
    "问股报告未完成",
    "unsupported_tool_calling",
    "Agent generation backend configuration error",
)


def _clean_candidate_buy_reason(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not any(marker in text for marker in QUESTION_STOCK_REVIEW_FAILURE_MARKERS):
        return text
    review_marker = "；问股复核："
    if review_marker in text:
        return text.split(review_marker, 1)[0].strip("；; ")
    if text.startswith("问股复核"):
        return ""
    return ""


def _candidate_research_rows(candidate: Dict[str, Any], *, position_pct: Optional[float] = None) -> List[Dict[str, str]]:
    rows = candidate.get("dsa_research_table") or candidate.get("dsaResearchTable") or []
    normalized: List[Dict[str, str]] = []
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = str(row.get("item") or row.get("project") or row.get("label") or "").strip()
            content = str(row.get("content") or row.get("value") or "").strip()
            source = str(row.get("source") or "").strip()
            if item and content:
                normalized.append({"item": item, "content": content, "source": source})
    if normalized:
        return normalized[:9]

    trade_plan = _candidate_trade_plan(candidate)
    display_position_pct = position_pct if position_pct is not None else _candidate_position_pct(candidate)
    board = _candidate_board_text(candidate, max_items=4)
    us_market_text = _candidate_us_market_close_text(candidate)
    price = _format_number(_candidate_value(candidate, "price"))
    change_pct = _format_number(_candidate_value(candidate, "change_pct", "changePct"))
    score = _format_number(candidate.get("dsa_recommendation_score") or candidate.get("dsaRecommendationScore") or candidate.get("score"))
    return [
        {"item": "技术面", "content": f"现价 {price}，涨跌幅 {change_pct}%；技术因子明细待 Web 页面补充。", "source": "候选行情/策略因子"},
        {"item": "资金面", "content": "主力资金明细未返回时，暂用成交额、资金类因子和问股复核替代。", "source": "公开行情/策略因子"},
        {"item": "美股收盘", "content": us_market_text, "source": "外围市场上下文"},
        {"item": "催化因素", "content": f"所属行业/概念：{board}；公开资讯和研报线索待补充。", "source": "公开板块/资讯搜索"},
        {"item": "明日观察买点", "content": "等待回踩承接或放量突破后再确认，避免无量追高。", "source": "peakzig 风控模板"},
        {"item": "止损位", "content": f"止损 {_format_number(trade_plan.get('stop_loss'))}；跌破且无法收回时退出。", "source": "交易计划"},
        {"item": "目标涨幅区间", "content": f"目标价 {_format_number(trade_plan.get('take_profit'))}；到价或放量滞涨时分批兑现。", "source": "交易计划"},
        {"item": "风险点", "content": "跟踪板块退潮、成交萎缩、问股约束项和数据源缺口。", "source": "peakzig 风控模板"},
        {"item": "综合评分", "content": f"综合评分 {score}/100；推荐仓位 {_format_number(display_position_pct, 0)}%。", "source": "peakzig 复核"},
    ]


def _candidate_us_market_close_text(candidate: Dict[str, Any]) -> str:
    dsa_context = candidate.get("dsa_context") or candidate.get("dsaContext") or {}
    if not isinstance(dsa_context, dict):
        dsa_context = {}
    us_context = dsa_context.get("us_market_close") or dsa_context.get("usMarketClose") or {}
    if not isinstance(us_context, dict):
        return "美股收盘数据缺口：旧历史或本次结果未包含外围市场上下文。"
    summary = str(us_context.get("summary") or "美股收盘数据暂不可用。").strip()
    profile = candidate.get("dsa_research_profile") or candidate.get("dsaResearchProfile") or {}
    if not isinstance(profile, dict):
        profile = {}
    adjustment = _safe_float(profile.get("us_market_adjustment") or profile.get("usMarketAdjustment"))
    risk_penalty = _safe_float(profile.get("us_market_risk_penalty") or profile.get("usMarketRiskPenalty"))
    if adjustment is None and risk_penalty is None:
        return summary
    impact = "正向" if (adjustment or 0) > 0.5 else "负向" if (adjustment or 0) < -0.5 else "中性"
    risk_text = f"，外围风险扣分 {_format_number(risk_penalty)}" if risk_penalty and risk_penalty > 0 else ""
    return f"{summary}；对本候选为{impact}参考，证据修正 {_format_number(adjustment)}{risk_text}。"


def _prepare_screen_notification_result(result: Dict[str, Any]) -> Dict[str, Any]:
    prepared = dict(result)
    candidates = prepared.get("candidates")
    if not isinstance(candidates, list):
        prepared["candidates"] = []
        return prepared
    normalized = [dict(item) if isinstance(item, dict) else item for item in candidates]
    needs_enrichment = any(
        isinstance(item, dict)
        and (
            not _candidate_value(item, "name")
            or not _candidate_value(item, "price")
            or _candidate_board_text(item) == "-"
        )
        for item in normalized[:10]
    )
    if needs_enrichment:
        try:
            enriched, _ = _enrich_candidates_with_dsa([item for item in normalized if isinstance(item, dict)])
            prepared["candidates"] = enriched
            return prepared
        except Exception as exc:  # noqa: BLE001
            logger.warning("AlphaSift screen notification enrichment failed: %s", exc)
    prepared["candidates"] = normalized
    return prepared


def _build_screen_feishu_fallback_text(
    *,
    result: Dict[str, Any],
    request: AlphaSiftScreenRequest,
    history_id: int,
) -> str:
    candidates = result.get("candidates")
    if not isinstance(candidates, list):
        candidates = []

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    candidate_count = result.get("candidate_count")
    if candidate_count is None:
        candidate_count = len(candidates)

    lines = [
        "**AlphaSift 选股结果**",
        "",
        f"- 时间：{generated_at}",
        f"- 策略：{_strategy_display_name(request.strategy)}（{request.strategy}）",
        f"- 市场：{request.market}",
        f"- 历史：#{history_id or '-'}",
        f"- 候选：{candidate_count} 只",
    ]

    if result.get("llm_ranked") is False or result.get("llmRanked") is False:
        lines.append("- LLM：未重排，当前为本地因子评分结果")

    warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
    source_errors = result.get("source_errors") if isinstance(result.get("source_errors"), list) else []
    if warnings or source_errors:
        lines.append(f"- 提示：存在 {len(warnings) + len(source_errors)} 条数据源/模型降级信息，详情请在 Web 页面查看")

    lines.extend([
        "",
        "**前排候选**",
        "| 股票名称 | 所在板块 | 当前价格 | 评分 | 买入原因 | 推荐仓位 | 止盈止损线 |",
        "| --- | --- | ---: | ---: | --- | ---: | --- |",
    ])
    if not candidates:
        lines.append("- 暂无候选")
    else:
        display_candidates = [candidate for candidate in candidates[:10] if isinstance(candidate, dict)]
        position_pcts = _candidate_portfolio_position_pcts(display_candidates)
        for index, candidate in enumerate(display_candidates, start=1):
            if not isinstance(candidate, dict):
                continue
            code = str(candidate.get("code") or "-").strip()
            name = str(candidate.get("name") or code or "-").strip()
            stock_name = f"{name}（{code}）" if code and code != "-" and code not in name else name
            board = _candidate_board_text(candidate, max_items=3)
            price = _format_number(_candidate_value(candidate, "price"))
            score = _format_number(candidate.get("score"))
            reason = _candidate_buy_reason(candidate)
            position = f"{_format_number(position_pcts[index - 1] if index - 1 < len(position_pcts) else _candidate_position_pct(candidate), 0)}%"
            trade_plan = _candidate_trade_plan(candidate)
            trade_text = f"止盈 {_format_number(trade_plan.get('take_profit'))} / 止损 {_format_number(trade_plan.get('stop_loss'))}"
            line = (
                f"| {_markdown_table_cell(f'{index}. {stock_name}', 28)} "
                f"| {_markdown_table_cell(board, 28)} "
                f"| {_markdown_table_cell(price, 12)} "
                f"| {_markdown_table_cell(score, 12)} "
                f"| {_markdown_table_cell(reason, 72)} "
                f"| {_markdown_table_cell(position, 12)} "
                f"| {_markdown_table_cell(trade_text, 32)} |"
            )
            lines.append(line)

        lines.extend(["", "**研究明细（前 5 只）**"])
        for index, candidate in enumerate(display_candidates[:5], start=1):
            code = str(candidate.get("code") or "-").strip()
            name = str(candidate.get("name") or code or "-").strip()
            stock_name = f"{name}（{code}）" if code and code != "-" and code not in name else name
            lines.extend([
                "",
                f"**No.{index} {stock_name}**",
                "| 项目 | 内容 |",
                "| --- | --- |",
            ])
            detail_position = position_pcts[index - 1] if index - 1 < len(position_pcts) else _candidate_position_pct(candidate)
            for row in _candidate_research_rows(candidate, position_pct=detail_position):
                lines.append(
                    f"| {_markdown_table_cell(row.get('item'), 16)} | {_markdown_table_cell(row.get('content'), 120)} |"
                )

    if len(candidates) > 10:
        lines.append(f"- 其余 {len(candidates) - 10} 只请在 Web 选股结果中查看。")

    lines.extend(["", "仅用于投研辅助和交易计划复盘，不构成投资建议。"])
    return "\n".join(lines)


def _feishu_lark_md(content: str) -> Dict[str, Any]:
    return {
        "tag": "div",
        "text": {"tag": "lark_md", "content": content},
    }


def _build_feishu_table_row(
    cells: List[str],
    *,
    header: bool = False,
) -> Dict[str, Any]:
    weights = [2, 2, 1, 1, 4, 1, 2]
    columns = []
    for cell, weight in zip(cells, weights):
        content = f"**{cell}**" if header else cell
        columns.append(
            {
                "tag": "column",
                "width": "weighted",
                "weight": weight,
                "vertical_align": "top",
                "elements": [_feishu_lark_md(content)],
            }
        )
    row: Dict[str, Any] = {
        "tag": "column_set",
        "flex_mode": "none",
        "columns": columns,
    }
    if header:
        row["background_style"] = "grey"
    return row


def _build_feishu_research_row(item: str, content: str, *, header: bool = False) -> Dict[str, Any]:
    columns = []
    for cell, weight in ((item, 1), (content, 5)):
        cell_content = f"**{cell}**" if header else cell
        columns.append(
            {
                "tag": "column",
                "width": "weighted",
                "weight": weight,
                "vertical_align": "top",
                "elements": [_feishu_lark_md(cell_content)],
            }
        )
    row: Dict[str, Any] = {
        "tag": "column_set",
        "flex_mode": "none",
        "columns": columns,
    }
    if header:
        row["background_style"] = "grey"
    return row


def _build_screen_feishu_card(
    *,
    result: Dict[str, Any],
    request: AlphaSiftScreenRequest,
    history_id: int,
) -> Dict[str, Any]:
    candidates = result.get("candidates")
    if not isinstance(candidates, list):
        candidates = []

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    candidate_count = result.get("candidate_count")
    if candidate_count is None:
        candidate_count = len(candidates)

    summary_lines = [
        f"时间：{generated_at}",
        f"策略：{_strategy_display_name(request.strategy)}（{request.strategy}）",
        f"市场：{request.market}",
        f"历史：#{history_id or '-'}",
        f"候选：{candidate_count} 只",
    ]
    if result.get("llm_ranked") is False or result.get("llmRanked") is False:
        summary_lines.append("LLM：未重排，当前为本地因子评分结果")

    warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
    source_errors = result.get("source_errors") if isinstance(result.get("source_errors"), list) else []
    if warnings or source_errors:
        summary_lines.append(f"提示：存在 {len(warnings) + len(source_errors)} 条数据源/模型降级信息，详情请在 Web 页面查看")

    elements: List[Dict[str, Any]] = [
        _feishu_lark_md("\n".join(f"- {line}" for line in summary_lines)),
        {"tag": "hr"},
        _feishu_lark_md("**前排候选**"),
        _build_feishu_table_row(
            ["股票名称", "所在板块", "当前价格", "评分", "买入原因", "推荐仓位", "止盈止损线"],
            header=True,
        ),
    ]

    display_candidates = [candidate for candidate in candidates[:10] if isinstance(candidate, dict)]
    if not display_candidates:
        elements.append(_feishu_lark_md("暂无候选"))
    else:
        position_pcts = _candidate_portfolio_position_pcts(display_candidates)
        for index, candidate in enumerate(display_candidates, start=1):
            code = str(candidate.get("code") or "-").strip()
            name = str(candidate.get("name") or code or "-").strip()
            stock_name = f"{name}（{code}）" if code and code != "-" and code not in name else name
            board = _candidate_board_text(candidate, max_items=3)
            price = _format_number(_candidate_value(candidate, "price"))
            score = _format_number(candidate.get("score"))
            reason = _candidate_buy_reason(candidate)
            position = f"{_format_number(position_pcts[index - 1] if index - 1 < len(position_pcts) else _candidate_position_pct(candidate), 0)}%"
            trade_plan = _candidate_trade_plan(candidate)
            trade_text = f"止盈 {_format_number(trade_plan.get('take_profit'))}\n止损 {_format_number(trade_plan.get('stop_loss'))}"

            elements.append(
                _build_feishu_table_row(
                    [
                        _feishu_card_cell(f"{index}. {stock_name}", 32),
                        _feishu_card_cell(board, 24),
                        _feishu_card_cell(price, 12),
                        _feishu_card_cell(score, 12),
                        _feishu_card_cell(reason, 88),
                        _feishu_card_cell(position, 12),
                        _feishu_card_cell(trade_text, 32),
                    ],
                )
            )
            if index <= 5:
                elements.append(_feishu_lark_md(f"**No.{index} 研究明细**"))
                elements.append(_build_feishu_research_row("项目", "内容", header=True))
                detail_position = position_pcts[index - 1] if index - 1 < len(position_pcts) else _candidate_position_pct(candidate)
                for row in _candidate_research_rows(candidate, position_pct=detail_position):
                    elements.append(
                        _build_feishu_research_row(
                            _feishu_card_cell(row.get("item"), 16),
                            _feishu_card_cell(row.get("content"), 120),
                        )
                    )
            if index < len(display_candidates):
                elements.append({"tag": "hr"})

    if len(candidates) > 10:
        elements.append(_feishu_lark_md(f"其余 {len(candidates) - 10} 只请在 Web 选股结果中查看。"))

    elements.extend([
        {"tag": "hr"},
        _feishu_lark_md("仅用于投研辅助和交易计划复盘，不构成投资建议。"),
    ])

    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": "AlphaSift 选股结果"},
        },
        "elements": elements,
    }


def _build_screen_feishu_notification(
    *,
    result: Dict[str, Any],
    request: AlphaSiftScreenRequest,
    history_id: int,
) -> str:
    fallback_text = _build_screen_feishu_fallback_text(
        result=result,
        request=request,
        history_id=history_id,
    )
    card = _build_screen_feishu_card(
        result=result,
        request=request,
        history_id=history_id,
    )
    return build_feishu_interactive_card_content(card, fallback_text=fallback_text)


def _push_screen_result_to_feishu(
    *,
    result: Dict[str, Any],
    request: AlphaSiftScreenRequest,
    history_id: int,
    config: Config,
) -> AlphaSiftScreenNotificationResponse:
    if not history_id:
        logger.info("AlphaSift screen Feishu push skipped: history was not saved")
        return AlphaSiftScreenNotificationResponse(
            history_id=0,
            success=False,
            status="history_not_saved",
            message="选股历史未保存，无法发送飞书通知",
        )
    if not is_feishu_static_configured(config):
        logger.info("AlphaSift screen Feishu push skipped: Feishu is not configured")
        return AlphaSiftScreenNotificationResponse(
            history_id=int(history_id),
            success=False,
            status="feishu_not_configured",
            message="飞书通知未配置，请先配置 FEISHU_WEBHOOK_URL 或飞书 App Bot",
        )

    try:
        from peakzig.core.notification import NotificationService

        result = _prepare_screen_notification_result(result)
        content = _build_screen_feishu_notification(
            result=result,
            request=request,
            history_id=history_id,
        )
        sent = NotificationService().send_to_feishu(content)
        if sent:
            logger.info("AlphaSift screen result pushed to Feishu: history=%s", history_id)
            return AlphaSiftScreenNotificationResponse(
                history_id=int(history_id),
                success=True,
                status="sent",
                message="选股结果已重新发送到飞书",
            )
        else:
            logger.warning("AlphaSift screen result Feishu push failed: history=%s", history_id)
            return AlphaSiftScreenNotificationResponse(
                history_id=int(history_id),
                success=False,
                status="send_failed",
                message="飞书通知发送失败，请检查机器人配置和网络",
            )
    except Exception as exc:
        logger.warning("AlphaSift screen result Feishu push failed: history=%s err=%s", history_id, exc)
        return AlphaSiftScreenNotificationResponse(
            history_id=int(history_id),
            success=False,
            status="exception",
            message="飞书通知发送异常，请查看服务日志",
        )


def _extract_screen_payload(record: AnalysisHistory) -> Dict[str, Any]:
    raw = _as_dict(getattr(record, "raw_result", None))
    raw_response = _as_dict(raw.get("raw_response"))
    payload = raw_response if raw_response else raw
    if isinstance(payload.get("raw_response"), dict):
        nested = payload.get("raw_response")
        if isinstance(nested.get("candidates"), list):
            payload = nested
    return payload


def _extract_screen_candidates(record: AnalysisHistory) -> List[Dict[str, Any]]:
    payload = _extract_screen_payload(record)
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        candidates = _as_dict(payload.get("raw_response")).get("candidates")
    normalized: List[Dict[str, Any]] = []
    for index, item in enumerate(_as_list(candidates)):
        if not isinstance(item, dict):
            continue
        candidate = dict(item)
        candidate.setdefault("rank", index + 1)
        if str(candidate.get("code") or "").strip():
            normalized.append(candidate)
    return normalized


def _history_item(record: AnalysisHistory) -> AlphaSiftScreenHistoryItem:
    payload = _extract_screen_payload(record)
    snapshot = _as_dict(getattr(record, "context_snapshot", None))
    candidates = _extract_screen_candidates(record)
    top_candidates = []
    for candidate in candidates[:5]:
        top_candidates.append({
            "rank": candidate.get("rank"),
            "code": candidate.get("code"),
            "name": candidate.get("name"),
            "score": candidate.get("score"),
            "industry": candidate.get("industry"),
        })
    return AlphaSiftScreenHistoryItem(
        id=int(record.id),
        query_id=record.query_id,
        created_at=record.created_at,
        strategy=str(payload.get("strategy") or snapshot.get("strategy") or ""),
        market=str(payload.get("market") or snapshot.get("market") or "cn"),
        candidate_count=_safe_int(payload.get("candidate_count"), len(candidates)),
        score=record.sentiment_score,
        summary=record.analysis_summary or _screen_summary(payload),
        top_candidates=top_candidates,
    )


def _get_screen_history_record(history_id: int) -> AnalysisHistory:
    with DatabaseManager.get_instance().get_session() as session:
        record = session.execute(
            select(AnalysisHistory).where(
                and_(
                    AnalysisHistory.id == history_id,
                    AnalysisHistory.code == ALPHASIFT_SCREEN_HISTORY_CODE,
                    AnalysisHistory.report_type == ALPHASIFT_SCREEN_REPORT_TYPE,
                )
            )
        ).scalar_one_or_none()
    if record is None:
        raise api_error(404, "alphasift_screen_history_not_found", f"选股历史 #{history_id} 不存在")
    return record


def _candidate_stop_target(candidate: Dict[str, Any], start_price: float, request: AlphaSiftScreenBacktestRequest) -> tuple[float, float]:
    raw = candidate.get("raw") if isinstance(candidate.get("raw"), dict) else {}
    stop_loss = None
    take_profit = None
    for key in ("stop_loss", "stopLoss", "stop_price", "stopPrice"):
        stop_loss = _safe_float(candidate.get(key) if candidate.get(key) is not None else raw.get(key))
        if stop_loss is not None:
            break
    for key in ("take_profit", "takeProfit", "target_price", "targetPrice"):
        take_profit = _safe_float(candidate.get(key) if candidate.get(key) is not None else raw.get(key))
        if take_profit is not None:
            break
    if stop_loss is None:
        stop_loss = start_price * (1 - request.stop_loss_pct / 100)
    if take_profit is None:
        take_profit = start_price * (1 + request.take_profit_pct / 100)
    return round(float(stop_loss), 4), round(float(take_profit), 4)


def _mean(values: List[float]) -> Optional[float]:
    clean = [float(value) for value in values if value == value]
    return sum(clean) / len(clean) if clean else None


def _build_factor_adjustments(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[str, Dict[str, List[float]]] = {}
    for item in items:
        if item.get("eval_status") != "completed":
            continue
        result = _safe_float(item.get("simulated_return_pct"))
        factor_scores = item.get("factor_scores")
        if result is None or not isinstance(factor_scores, dict):
            continue
        group = "winner" if result > 0 else "loser"
        for key, value in factor_scores.items():
            score = _safe_float(value)
            if score is None:
                continue
            buckets.setdefault(str(key), {"winner": [], "loser": []})[group].append(score)

    adjustments: List[Dict[str, Any]] = []
    for key, groups in buckets.items():
        winner_avg = _mean(groups["winner"])
        loser_avg = _mean(groups["loser"])
        if winner_avg is None or loser_avg is None:
            continue
        diff = winner_avg - loser_avg
        if abs(diff) < 5:
            continue
        adjustments.append({
            "factor": key,
            "suggestion": "increase_weight" if diff > 0 else "decrease_weight",
            "winner_avg": round(winner_avg, 2),
            "loser_avg": round(loser_avg, 2),
            "reason": (
                f"盈利候选的 {key} 均值高于亏损候选 {diff:.1f} 分"
                if diff > 0
                else f"亏损候选的 {key} 均值高于盈利候选 {abs(diff):.1f} 分"
            ),
        })
    adjustments.sort(key=lambda item: abs(float(item["winner_avg"]) - float(item["loser_avg"])), reverse=True)
    return adjustments[:5]


def _build_strategy_fix(items: List[Dict[str, Any]], *, completed: int, insufficient: int) -> Dict[str, Any]:
    completed_items = [item for item in items if item.get("eval_status") == "completed"]
    returns = [
        float(item["simulated_return_pct"])
        for item in completed_items
        if _safe_float(item.get("simulated_return_pct")) is not None
    ]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]
    stop_hits = sum(1 for item in completed_items if item.get("hit_stop_loss"))
    take_hits = sum(1 for item in completed_items if item.get("hit_take_profit"))
    avg_return = _mean(returns)
    win_rate = (len(wins) / len(returns) * 100) if returns else None

    actions: List[str] = []
    if completed == 0:
        actions.append("当前历史样本向后交易日不足，先继续沉淀选股记录，再做策略修正。")
    else:
        if win_rate is not None and win_rate < 45:
            actions.append("胜率低于 45%，下一轮先收窄候选池，只保留综合分和 LLM 分同时靠前的股票。")
        elif win_rate is not None and win_rate >= 60:
            actions.append("胜率达到 60% 以上，保留当前选股主逻辑，优先微调风控和题材过滤。")
        if avg_return is not None and avg_return < 0:
            actions.append("平均模拟收益为负，降低追高权重，增加回踩承接或成交额放大后的二次确认。")
        if completed and stop_hits / completed > 0.35:
            actions.append("止损触发偏多，提高风险标签过滤强度，并避开高波动但无资金持续流入的候选。")
        if completed and take_hits / completed > 0.25:
            actions.append("止盈触发率较好，可保留默认止盈线，并在强势题材中采用分批止盈。")
        if insufficient:
            actions.append(f"{insufficient} 只候选样本不足，近期新选股需等待更多交易日后再纳入修正。")

    factor_adjustments = _build_factor_adjustments(completed_items)
    for adjustment in factor_adjustments[:3]:
        verb = "提高权重" if adjustment["suggestion"] == "increase_weight" else "降低权重"
        actions.append(f"{verb}：{adjustment['factor']}。{adjustment['reason']}。")

    if not actions:
        actions.append("当前样本没有明显偏差，先保持策略参数，并继续积累至少 20 次历史选股样本。")

    return {
        "summary": (
            f"已完成 {completed} 只候选复盘，"
            f"胜率 {win_rate:.1f}%，平均模拟收益 {avg_return:.2f}%"
            if completed and win_rate is not None and avg_return is not None
            else "可用回测样本不足，暂不做强修正。"
        ),
        "actions": actions[:8],
        "factor_adjustments": factor_adjustments,
        "next_screening_hint": {
            "max_candidates": 10 if win_rate is not None and win_rate < 45 else 20,
            "score_filter": "优先保留综合分、LLM 分、资金强度同时靠前的候选",
            "risk_filter": "过滤 risk_flags 较多或止损频繁触发的风格",
        },
    }


def _run_screen_history_backtest(record: AnalysisHistory, request: AlphaSiftScreenBacktestRequest) -> Dict[str, Any]:
    candidates = _extract_screen_candidates(record)[: request.max_candidates]
    service = BacktestService(DatabaseManager.get_instance())
    config = EvaluationConfig(
        eval_window_days=request.eval_window_days,
        neutral_band_pct=float(getattr(get_config(), "backtest_neutral_band_pct", 2.0)),
        engine_version="alphasift_screen_v1",
    )
    analysis_date = record.created_at.date() if record.created_at else date.today()

    items: List[Dict[str, Any]] = []
    completed = 0
    insufficient = 0
    errors = 0

    for candidate in candidates:
        code = str(candidate.get("code") or "").strip()
        name = str(candidate.get("name") or "").strip()
        item: Dict[str, Any] = {
            "rank": candidate.get("rank"),
            "code": code,
            "name": name,
            "score": candidate.get("score"),
            "llm_score": candidate.get("llm_score"),
            "industry": candidate.get("industry"),
            "risk_level": candidate.get("risk_level"),
            "factor_scores": candidate.get("factor_scores") if isinstance(candidate.get("factor_scores"), dict) else {},
        }
        if not code:
            item.update({"eval_status": "error", "error": "missing_code"})
            errors += 1
            items.append(item)
            continue

        try:
            code_candidates = service._build_daily_code_candidates(code)
            start_daily = service._get_start_daily_for_candidates(
                code_candidates=code_candidates,
                analysis_date=analysis_date,
            )
            if start_daily is None or start_daily.close is None:
                for fill_code in service._ordered_daily_refill_codes(code_candidates=code_candidates):
                    service._try_fill_daily_data(
                        code=fill_code,
                        analysis_date=analysis_date,
                        eval_window_days=request.eval_window_days,
                    )
                    start_daily = service._get_start_daily_for_candidates(
                        code_candidates=code_candidates,
                        analysis_date=analysis_date,
                    )
                    if start_daily is not None and start_daily.close is not None:
                        break

            if start_daily is None or start_daily.close is None:
                item.update({"eval_status": "insufficient_data", "reason": "no_start_daily"})
                insufficient += 1
                items.append(item)
                continue

            matched_code = start_daily.code or code_candidates[0]
            forward_bars = service._get_forward_bars_by_candidates(
                code_candidates=code_candidates,
                analysis_date=start_daily.date,
                eval_window_days=request.eval_window_days,
                preferred_code=matched_code,
            )
            if len(forward_bars) < request.eval_window_days:
                for fill_code in service._ordered_daily_refill_codes(
                    code_candidates=code_candidates,
                    preferred_code=matched_code,
                ):
                    service._try_fill_daily_data(
                        code=fill_code,
                        analysis_date=start_daily.date,
                        eval_window_days=request.eval_window_days,
                    )
                    forward_bars = service._get_forward_bars_by_candidates(
                        code_candidates=code_candidates,
                        analysis_date=start_daily.date,
                        eval_window_days=request.eval_window_days,
                        preferred_code=matched_code,
                    )
                    if len(forward_bars) >= request.eval_window_days:
                        break

            stop_loss, take_profit = _candidate_stop_target(candidate, float(start_daily.close), request)
            evaluation = BacktestEngine.evaluate_single(
                operation_advice="买入",
                analysis_date=start_daily.date,
                start_price=float(start_daily.close),
                forward_bars=forward_bars,
                stop_loss=stop_loss,
                take_profit=take_profit,
                config=config,
            )
            status = str(evaluation.get("eval_status") or "error")
            if status == "completed":
                completed += 1
            elif status == "insufficient_data":
                insufficient += 1
            else:
                errors += 1
            item.update(evaluation)
            item["matched_daily_code"] = matched_code
            items.append(item)
        except Exception as exc:
            logger.warning("AlphaSift screen backtest failed: history=%s code=%s err=%s", record.id, code, exc)
            item.update({"eval_status": "error", "error": str(exc)})
            errors += 1
            items.append(item)

    returns = [
        float(item["simulated_return_pct"])
        for item in items
        if item.get("eval_status") == "completed" and _safe_float(item.get("simulated_return_pct")) is not None
    ]
    avg_return = _mean(returns)
    win_rate = (len([value for value in returns if value > 0]) / len(returns) * 100) if returns else None
    best = max((item for item in items if _safe_float(item.get("simulated_return_pct")) is not None), key=lambda item: float(item.get("simulated_return_pct")), default=None)
    worst = min((item for item in items if _safe_float(item.get("simulated_return_pct")) is not None), key=lambda item: float(item.get("simulated_return_pct")), default=None)

    return {
        "history_id": record.id,
        "analysis_date": analysis_date.isoformat(),
        "eval_window_days": request.eval_window_days,
        "candidate_count": len(candidates),
        "completed": completed,
        "insufficient": insufficient,
        "errors": errors,
        "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
        "avg_simulated_return_pct": round(avg_return, 2) if avg_return is not None else None,
        "best": best,
        "worst": worst,
        "items": items,
        "strategy_fix": _build_strategy_fix(items, completed=completed, insufficient=insufficient),
        "assumptions": {
            "entry": "选股日收盘价；若选股日非交易日则取最近前一交易日收盘价",
            "stop_loss_pct": request.stop_loss_pct,
            "take_profit_pct": request.take_profit_pct,
            "position": "等权买入候选股，仅用于投研复盘，不构成交易建议",
        },
    }


def _persist_screen_history(
    *,
    task_id: str,
    result: Dict[str, Any],
    request: AlphaSiftScreenRequest,
) -> int:
    if not isinstance(result, dict):
        return 0

    try:
        history_result = _AlphaSiftScreenHistoryResult(
            payload=result,
            strategy=request.strategy,
            market=request.market,
            max_results=request.max_results,
        )
        history_id = DatabaseManager.get_instance().save_analysis_history(
            history_result,
            query_id=task_id,
            report_type=ALPHASIFT_SCREEN_REPORT_TYPE,
            news_content=None,
            context_snapshot={
                "source": "alphasift_screen_task",
                "task_id": task_id,
                "strategy": request.strategy,
                "market": request.market,
                "max_results": request.max_results,
                "candidate_count": result.get("candidate_count"),
                "run_id": result.get("run_id"),
                "snapshot_source": result.get("snapshot_source"),
            },
            save_snapshot=True,
        )
        if history_id:
            result["history_id"] = history_id
        return history_id
    except Exception as exc:
        logger.warning("AlphaSift screen history save failed: task_id=%s err=%s", task_id, exc)
        return 0


@router.get("/status")
def alphasift_status(config: Config = Depends(get_config_dep)) -> Dict[str, Any]:
    return _service(config).status()


@router.get("/strategies")
def alphasift_strategies(
    request: Request,
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    return _service(config).strategies()


@router.get("/hotspots")
def alphasift_hotspots(
    provider: str = Query("", max_length=32),
    top: int = Query(12, ge=1, le=50),
    refresh: bool = Query(False),
    include_details: bool = Query(False),
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    refresh_value = refresh if isinstance(refresh, bool) else bool(getattr(refresh, "default", False))
    include_details_value = (
        include_details
        if isinstance(include_details, bool)
        else bool(getattr(include_details, "default", False))
    )
    return _service(config).hotspots(
        provider=provider,
        top=top,
        refresh=refresh_value,
        include_details=include_details_value,
    )


@router.get("/hotspots/{topic:path}")
def alphasift_hotspot_detail(
    topic: str,
    provider: str = Query("", max_length=32),
    refresh: bool = Query(False),
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    refresh_value = refresh if isinstance(refresh, bool) else bool(getattr(refresh, "default", False))
    return _service(config).hotspot_detail(topic=topic, provider=provider, refresh=refresh_value)


@router.post("/install")
def alphasift_install(
    request: Request,
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    return _service(config).install(request=request)


@router.post("/screen/tasks", status_code=202, response_model=AlphaSiftScreenAccepted)
def alphasift_start_screen_task(
    request: AlphaSiftScreenRequest,
    http_request: Request,
    config: Config = Depends(get_config_dep),
) -> AlphaSiftScreenAccepted:
    task_id = uuid.uuid4().hex
    task_queue = get_task_queue()

    def run_screen() -> Dict[str, Any]:
        def _on_screen_progress(progress: int, message: str) -> None:
            task_queue.update_task_progress(task_id, progress, message)

        task_queue.update_task_progress(
            task_id,
            20,
            "正在执行 AlphaSift 选股，外部数据源较慢时会持续后台运行",
        )
        result = _service(config).screen(
            strategy=request.strategy,
            market=request.market,
            max_results=request.max_results,
            progress_callback=_on_screen_progress,
        )
        task_queue.update_task_progress(task_id, 89, "选股结果已生成，正在保存历史")
        history_id = _persist_screen_history(task_id=task_id, result=result, request=request)
        task_queue.update_task_progress(
            task_id,
            90,
            "选股历史已保存，正在推送飞书通知"
            + (f" #{history_id}" if history_id else ""),
        )
        _push_screen_result_to_feishu(
            result=result,
            request=request,
            history_id=history_id,
            config=config,
        )
        task_queue.update_task_progress(
            task_id,
            90,
            f"选股已完成，正在整理 {result.get('candidate_count', 0)} 条候选"
            + (f"，已保存历史 #{history_id}" if history_id else ""),
        )
        return result

    task = task_queue.submit_background_task(
        run_screen,
        stock_code="alphasift_screen",
        stock_name=f"{request.strategy} / {request.market}",
        report_type=ALPHASIFT_SCREEN_REPORT_TYPE,
        message="AlphaSift 选股任务已提交",
        task_id=task_id,
        trace_id=task_id,
    )
    return AlphaSiftScreenAccepted(
        task_id=task.task_id,
        trace_id=task.trace_id or task.task_id,
        status=task.status.value if isinstance(task.status, QueueTaskStatus) else str(task.status),
        message=task.message or "AlphaSift 选股任务已提交",
        strategy=request.strategy,
        market=request.market,
        max_results=request.max_results,
    )


@router.get("/screen/history", response_model=AlphaSiftScreenHistoryResponse)
def alphasift_screen_history(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
) -> AlphaSiftScreenHistoryResponse:
    offset = (page - 1) * limit
    db = DatabaseManager.get_instance()
    with db.get_session() as session:
        conditions = and_(
            AnalysisHistory.code == ALPHASIFT_SCREEN_HISTORY_CODE,
            AnalysisHistory.report_type == ALPHASIFT_SCREEN_REPORT_TYPE,
        )
        total = session.execute(select(func.count(AnalysisHistory.id)).where(conditions)).scalar_one()
        rows = session.execute(
            select(AnalysisHistory)
            .where(conditions)
            .order_by(desc(AnalysisHistory.created_at), desc(AnalysisHistory.id))
            .offset(offset)
            .limit(limit)
        ).scalars().all()
    return AlphaSiftScreenHistoryResponse(
        total=int(total or 0),
        page=page,
        limit=limit,
        items=[_history_item(record) for record in rows],
    )


@router.get("/screen/history/{history_id}")
def alphasift_screen_history_detail(history_id: int) -> Dict[str, Any]:
    record = _get_screen_history_record(history_id)
    payload = _extract_screen_payload(record)
    item = _history_item(record).dict()
    item["candidates"] = _extract_screen_candidates(record)
    item["raw"] = payload
    return item


@router.post("/screen/history/{history_id}/backtest")
def alphasift_screen_history_backtest(
    history_id: int,
    request: AlphaSiftScreenBacktestRequest,
) -> Dict[str, Any]:
    record = _get_screen_history_record(history_id)
    return _run_screen_history_backtest(record, request)


@router.post("/screen/history/{history_id}/notify", response_model=AlphaSiftScreenNotificationResponse)
def alphasift_screen_history_notify(
    history_id: int,
    config: Config = Depends(get_config_dep),
) -> AlphaSiftScreenNotificationResponse:
    record = _get_screen_history_record(history_id)
    payload = _extract_screen_payload(record)
    item = _history_item(record)
    max_results = max(1, min(100, _safe_int(payload.get("max_results"), item.candidate_count or 5)))
    request = AlphaSiftScreenRequest(
        market=item.market or "cn",
        strategy=item.strategy or str(payload.get("strategy") or "momentum_quality"),
        max_results=max_results,
    )
    result = dict(payload)
    result["candidates"] = _extract_screen_candidates(record)
    result["candidate_count"] = item.candidate_count
    return _push_screen_result_to_feishu(
        result=result,
        request=request,
        history_id=history_id,
        config=config,
    )


@router.get("/screen/tasks/{task_id}", response_model=AlphaSiftScreenTaskStatus)
def alphasift_screen_task_status(task_id: str) -> AlphaSiftScreenTaskStatus:
    task = get_task_queue().get_task(task_id)
    if task is None or task.report_type != "alphasift_screen":
        raise _screening_task_not_found(task_id)

    result = task.result if task.status == QueueTaskStatus.COMPLETED and isinstance(task.result, dict) else None
    return AlphaSiftScreenTaskStatus(
        task_id=task.task_id,
        trace_id=task.trace_id or task.task_id,
        status=task.status.value if isinstance(task.status, QueueTaskStatus) else str(task.status),
        progress=task.progress,
        message=task.message,
        error=task.error,
        result=result,
    )


@router.post("/screen")
def alphasift_screen(
    request: AlphaSiftScreenRequest,
    http_request: Request,
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    return _service(config).screen(
        strategy=request.strategy,
        market=request.market,
        max_results=request.max_results,
    )
