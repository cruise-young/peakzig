# -*- coding: utf-8 -*-
"""Opportunity radar for A-share sector rotation and trading-plan triage."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from peakzig.core.config import Config
from peakzig.core.market_analyzer import MarketAnalyzer, MarketOverview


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


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _score_from_change_pct(value: Optional[float]) -> int:
    if value is None:
        return 50
    return int(round(_clamp((value + 1.0) / 5.0 * 100.0)))


def score_turnover_amount(total_amount_100m: float) -> Tuple[int, str]:
    """Score A-share turnover in RMB 100m units."""
    amount = _safe_float(total_amount_100m) or 0.0
    if amount >= 15000:
        return 92, "极度活跃"
    if amount >= 12000:
        return 82, "放量活跃"
    if amount >= 10000:
        return 72, "成交充沛"
    if amount >= 8000:
        return 62, "温和活跃"
    if amount >= 6000:
        return 52, "常态成交"
    if amount >= 4000:
        return 42, "缩量轮动"
    return 32, "缩量谨慎"


def score_market_breadth(up_count: int, down_count: int, flat_count: int = 0) -> Tuple[int, float]:
    total = max(0, int(up_count or 0)) + max(0, int(down_count or 0)) + max(0, int(flat_count or 0))
    if total <= 0:
        return 50, 0.5
    ratio = max(0, int(up_count or 0)) / total
    return int(round(_clamp(ratio * 100.0))), round(ratio, 4)


def classify_market_combo(
    *,
    composite_score: int,
    sector_score: int,
    capital_score: int,
    breadth_score: int,
    turnover_score: int,
) -> Dict[str, str]:
    """Translate component scores into an actionable market regime."""
    if sector_score >= 60 and capital_score >= 60 and breadth_score >= 55 and turnover_score >= 60:
        return {
            "label": "强势共振",
            "regime": "risk_on",
            "action_bias": "进攻",
            "risk_level": "中",
            "summary": "资金、板块情绪、市场广度和成交额同时偏强，适合围绕主线做观察仓和分批计划。",
        }
    if sector_score >= 60 and capital_score < 45:
        return {
            "label": "热点强但资金未确认",
            "regime": "divergence",
            "action_bias": "精选观察",
            "risk_level": "中高",
            "summary": "板块涨幅有热度，但资金确认不足，优先看持续放量和回踩承接，不追高。",
        }
    if capital_score >= 60 and sector_score < 50:
        return {
            "label": "资金先行",
            "regime": "early_rotation",
            "action_bias": "观察试错",
            "risk_level": "中",
            "summary": "资金面先改善但价格扩散尚未充分，适合寻找刚启动且风险位清楚的方向。",
        }
    if breadth_score < 40 and capital_score < 45:
        return {
            "label": "弱势防守",
            "regime": "risk_off",
            "action_bias": "防守",
            "risk_level": "高",
            "summary": "上涨广度和资金均偏弱，仓位和止损优先级高于进攻。",
        }
    if sector_score >= 55 and breadth_score < 45:
        return {
            "label": "局部抱团",
            "regime": "crowded_rotation",
            "action_bias": "小仓观察",
            "risk_level": "中高",
            "summary": "少数方向较强但全市场扩散不足，适合低仓位跟踪龙头承接。",
        }
    if composite_score >= 65:
        return {
            "label": "可进攻",
            "regime": "constructive",
            "action_bias": "进攻",
            "risk_level": "中",
            "summary": "综合环境偏强，优先选择资金和强度同时靠前的方向。",
        }
    if composite_score >= 50:
        return {
            "label": "分化轮动",
            "regime": "rotation",
            "action_bias": "精选观察",
            "risk_level": "中",
            "summary": "市场没有全面共振，按方向强弱和资金验证做轮动观察。",
        }
    return {
        "label": "防守观察",
        "regime": "defensive",
        "action_bias": "防守",
        "risk_level": "中高",
        "summary": "综合环境偏弱，先等资金、广度或成交额出现改善信号。",
    }


class OpportunityRadarService:
    """Build a deterministic opportunity radar from market-review data."""

    def __init__(self, config: Config):
        self.config = config

    def build(self, *, market: str = "cn", max_directions: int = 8) -> Dict[str, Any]:
        analyzer = MarketAnalyzer(region=market, config=self.config)
        overview = analyzer.get_market_overview()
        return self.build_from_overview(overview, market=market, max_directions=max_directions)

    def build_from_overview(
        self,
        overview: MarketOverview,
        *,
        market: str = "cn",
        max_directions: int = 8,
    ) -> Dict[str, Any]:
        sector_sentiment = overview.sector_sentiment or {}
        capital_flow = overview.capital_flow or {}

        sector_score = self._score_from_payload(sector_sentiment, default=50)
        capital_score = self._score_from_payload(capital_flow, default=sector_score)
        breadth_score, breadth_ratio = score_market_breadth(
            overview.up_count,
            overview.down_count,
            overview.flat_count,
        )
        strength_score = self._build_strength_score(overview)
        turnover_score, turnover_label = score_turnover_amount(overview.total_amount)

        composite_score = int(round(
            capital_score * 0.25
            + sector_score * 0.25
            + breadth_score * 0.20
            + strength_score * 0.15
            + turnover_score * 0.15
        ))
        combo = classify_market_combo(
            composite_score=composite_score,
            sector_score=sector_score,
            capital_score=capital_score,
            breadth_score=breadth_score,
            turnover_score=turnover_score,
        )
        components = [
            self._component("资金流向", capital_score, capital_flow.get("label") or "待确认", 0.25),
            self._component("板块情绪", sector_score, sector_sentiment.get("label") or "待确认", 0.25),
            self._component("市场广度", breadth_score, f"上涨占比 {breadth_ratio:.0%}", 0.20),
            self._component("方向强度", strength_score, "领涨板块/题材强度", 0.15),
            self._component("成交额", turnover_score, turnover_label, 0.15),
        ]
        directions = self._build_directions(overview, max_directions=max_directions)
        notes = self._build_notes(capital_flow=capital_flow, overview=overview)

        return {
            "market": market,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "composite": {
                "score": composite_score,
                **combo,
            },
            "components": components,
            "directions": directions,
            "market_overview": {
                "date": overview.date,
                "up_count": overview.up_count,
                "down_count": overview.down_count,
                "flat_count": overview.flat_count,
                "limit_up_count": overview.limit_up_count,
                "limit_down_count": overview.limit_down_count,
                "total_amount": overview.total_amount,
                "indices": [index.to_dict() for index in overview.indices],
            },
            "sector_sentiment": sector_sentiment,
            "capital_flow": capital_flow,
            "next_steps": [
                "用 AlphaSift 全市场选股筛出方向内候选股",
                "候选股先进入观察仓，等待放量突破或回踩承接触发",
                "每个候选必须预设失效条件、止损位和分批止盈位",
            ],
            "notes": notes,
            "disclaimer": "仅用于投研辅助和交易计划生成，不构成投资建议。",
        }

    def _score_from_payload(self, payload: Dict[str, Any], *, default: int) -> int:
        score = _safe_float(payload.get("score")) if isinstance(payload, dict) else None
        return int(round(_clamp(score if score is not None else default)))

    def _component(self, name: str, score: int, label: str, weight: float) -> Dict[str, Any]:
        return {
            "name": name,
            "score": int(_clamp(score)),
            "label": label,
            "weight": weight,
        }

    def _build_strength_score(self, overview: MarketOverview) -> int:
        values: List[float] = []
        for row in [*(overview.top_sectors or []), *(overview.top_concepts or [])]:
            if not isinstance(row, dict):
                continue
            value = _safe_float(row.get("change_pct"))
            if value is not None:
                values.append(value)
        if not values:
            return 50
        top_avg = sum(sorted(values, reverse=True)[:5]) / min(5, len(values))
        return _score_from_change_pct(top_avg)

    def _build_directions(self, overview: MarketOverview, *, max_directions: int) -> List[Dict[str, Any]]:
        rows: Dict[str, Dict[str, Any]] = {}

        def add_price_rows(items: List[Dict[str, Any]], group: str) -> None:
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                change_pct = _safe_float(item.get("change_pct"))
                current = rows.setdefault(
                    name,
                    {
                        "name": name,
                        "group": group,
                        "change_pct": change_pct,
                        "flow_side": "unknown",
                        "flow_value_100m": None,
                        "data_quality": "price",
                    },
                )
                if change_pct is not None and (
                    current.get("change_pct") is None or change_pct > current.get("change_pct")
                ):
                    current["change_pct"] = change_pct
                    current["group"] = group

        add_price_rows(overview.top_sectors, "行业")
        add_price_rows(overview.top_concepts, "题材")

        capital_flow = overview.capital_flow or {}
        for side_key, side in (("top_inflow", "inflow"), ("top_outflow", "outflow")):
            for item in capital_flow.get(side_key, []) if isinstance(capital_flow, dict) else []:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                current = rows.setdefault(
                    name,
                    {
                        "name": name,
                        "group": "资金",
                        "change_pct": _safe_float(item.get("change_pct")),
                        "flow_side": side,
                        "flow_value_100m": _safe_float(item.get("net_inflow_100m")),
                        "data_quality": capital_flow.get("data_quality") or "flow",
                    },
                )
                current["flow_side"] = side
                current["flow_value_100m"] = _safe_float(item.get("net_inflow_100m"))
                current["data_quality"] = capital_flow.get("data_quality") or current.get("data_quality")
                if current.get("change_pct") is None:
                    current["change_pct"] = _safe_float(item.get("change_pct"))

        scored = [self._score_direction(row, overview) for row in rows.values()]
        scored.sort(key=lambda row: row["score"], reverse=True)
        return scored[: max(1, min(max_directions, 20))]

    def _score_direction(self, row: Dict[str, Any], overview: MarketOverview) -> Dict[str, Any]:
        change_pct = _safe_float(row.get("change_pct"))
        strength = _score_from_change_pct(change_pct)
        flow_side = row.get("flow_side") or "unknown"
        flow_bonus = 12 if flow_side == "inflow" else -14 if flow_side == "outflow" else 0
        sector_score = self._score_from_payload(overview.sector_sentiment or {}, default=50)
        market_bonus = (sector_score - 50) * 0.20
        score = int(round(_clamp(strength * 0.72 + 50 * 0.28 + flow_bonus + market_bonus)))
        stance = "主线观察" if score >= 75 else "轮动观察" if score >= 58 else "谨慎观察"
        return {
            **row,
            "change_pct": round(change_pct, 2) if change_pct is not None else None,
            "score": score,
            "stance": stance,
            "entry_hint": self._entry_hint(score),
            "stop_loss_hint": self._stop_loss_hint(score),
            "take_profit_hint": self._take_profit_hint(score),
        }

    def _entry_hint(self, score: int) -> str:
        if score >= 75:
            return "等龙头放量突破后回踩承接，或板块分歧转一致时小仓试错。"
        if score >= 58:
            return "先观察方向是否连续两日保持强度，再用 AlphaSift 过滤个股。"
        return "只记录不追入，等待资金或广度改善。"

    def _stop_loss_hint(self, score: int) -> str:
        if score >= 75:
            return "跌破启动日低点、5 日线失守且放量，或回撤 5%-7% 时退出观察。"
        if score >= 58:
            return "方向跌回弱势区或候选股跌破关键支撑时退出。"
        return "未触发前不建仓；若试错，单笔亏损控制在计划内。"

    def _take_profit_hint(self, score: int) -> str:
        if score >= 75:
            return "情绪过热、放量滞涨或达到 8%-15% 浮盈后分批止盈。"
        if score >= 58:
            return "冲高未放量或板块排名掉出前列时降低仓位。"
        return "没有明确进攻计划，不设置盈利目标。"

    def _build_notes(self, *, capital_flow: Dict[str, Any], overview: MarketOverview) -> List[str]:
        notes: List[str] = []
        if isinstance(capital_flow, dict) and capital_flow.get("data_quality") == "estimated":
            notes.append("资金流向当前使用板块涨跌强弱代理，不能等同真实主力净流入金额。")
        if not overview.total_amount:
            notes.append("成交额数据缺失，成交额分项按保守值处理。")
        notes.append("成交额变化率需要接入历史基准后进一步增强，当前先按当日成交额区间评分。")
        return notes
