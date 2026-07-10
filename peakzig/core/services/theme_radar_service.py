# -*- coding: utf-8 -*-
"""Focused theme radar built from public A-share data sources."""

from __future__ import annotations

import json
import math
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


DEFAULT_WATCH_THEMES = [
    "创新药",
    "半导体",
    "AI算力",
    "机器人",
    "固态电池",
    "低空经济",
    "军工",
    "有色金属",
    "煤炭",
    "消费电子",
    "猪肉概念",
    "光伏",
]

THEME_ALIASES: Dict[str, List[str]] = {
    "AI算力": ["AI算力", "算力", "算力概念", "液冷服务器", "CPO概念", "东数西算", "数据中心", "云计算"],
    "创新药": ["创新药", "化学制药", "生物制品", "CRO", "医药"],
    "半导体": ["半导体", "半导体概念", "芯片", "第三代半导体", "半导体设备", "半导体材料"],
    "机器人": ["机器人", "机器人概念", "人形机器人", "机器人执行器"],
    "军工": ["军工", "国防军工", "军工电子"],
    "有色金属": ["有色金属", "小金属", "工业金属"],
    "消费电子": ["消费电子", "消费电子概念", "品牌消费电子"],
    "光伏": ["光伏", "光伏概念", "光伏设备", "光伏电池组件"],
}

CACHE_PATH = Path("data/theme_radar/public_theme_radar_snapshot.json")
CACHE_TTL_SECONDS = 180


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


def _safe_int(value: Any) -> int:
    number = _safe_float(value)
    if number is None:
        return 0
    return int(number)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _records_from_dataframe(df: Any) -> List[Dict[str, Any]]:
    if df is None or getattr(df, "empty", True):
        return []
    records = df.to_dict(orient="records")
    return [item for item in records if isinstance(item, dict)]


class ThemeRadarService:
    """Score watched themes without relying on paid hot-list APIs."""

    def build(
        self,
        *,
        topics: Optional[List[str]] = None,
        max_topics: int = 12,
        refresh: bool = False,
    ) -> Dict[str, Any]:
        selected_topics = self._normalize_topics(topics)[: max(1, min(max_topics, 20))]
        if not selected_topics:
            selected_topics = DEFAULT_WATCH_THEMES[: max(1, min(max_topics, 20))]

        snapshot = self._load_public_snapshot(refresh=refresh)
        themes = [self._build_one(topic, snapshot) for topic in selected_topics]
        themes.sort(key=lambda item: item.get("score") or 0, reverse=True)
        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "topics": selected_topics,
            "themes": themes,
            "theme_count": len(themes),
            "source": {
                "type": "public_composite",
                "providers": snapshot.get("providers") or ["EastMoney public board changes", "THS public concept summary"],
                "paid_hot_list_used": False,
                "cache_used": bool(snapshot.get("cache_used")),
                "snapshot_at": snapshot.get("snapshot_at"),
            },
            "notes": [
                "当前为公开数据自建题材热度，不等同同花顺 App 官方热板排名。",
                "分数综合板块涨跌、异动次数、主力净流入、代表股和公开题材摘要。",
            ],
            "source_errors": snapshot.get("source_errors") or [],
            "disclaimer": "仅用于投研辅助和交易计划生成，不构成投资建议。",
        }

    def _load_public_snapshot(self, *, refresh: bool) -> Dict[str, Any]:
        if not refresh:
            cached = self._read_cache()
            if cached:
                cached["cache_used"] = True
                return cached

        source_errors: List[str] = []
        providers: List[str] = []
        board_change_rows: List[Dict[str, Any]] = []
        concept_rank_rows: List[Dict[str, Any]] = []
        ths_summary_rows: List[Dict[str, Any]] = []

        try:
            import akshare as ak  # type: ignore

            try:
                board_change_rows = _records_from_dataframe(ak.stock_board_change_em())
                if board_change_rows:
                    providers.append("EastMoney public board changes")
            except Exception as exc:  # pragma: no cover - depends on public upstream
                source_errors.append(f"eastmoney_board_change: {exc}")

            try:
                concept_rank_rows = _records_from_dataframe(ak.stock_board_concept_name_em())
                if concept_rank_rows:
                    providers.append("EastMoney public concept ranking")
            except Exception as exc:  # pragma: no cover - depends on public upstream
                source_errors.append(f"eastmoney_concept_rank: {exc}")

            try:
                ths_summary_rows = _records_from_dataframe(ak.stock_board_concept_summary_ths())
                if ths_summary_rows:
                    providers.append("THS public concept summary")
            except Exception as exc:  # pragma: no cover - depends on public upstream
                source_errors.append(f"ths_concept_summary: {exc}")
        except Exception as exc:  # pragma: no cover - dependency may be absent
            source_errors.append(f"akshare: {exc}")

        snapshot = {
            "snapshot_at": datetime.now().isoformat(timespec="seconds"),
            "providers": providers,
            "board_change_rows": board_change_rows,
            "concept_rank_rows": concept_rank_rows,
            "ths_summary_rows": ths_summary_rows,
            "source_errors": source_errors,
            "cache_used": False,
        }
        self._write_cache(snapshot)
        return snapshot

    def _read_cache(self) -> Optional[Dict[str, Any]]:
        try:
            if not CACHE_PATH.exists():
                return None
            if time.time() - CACHE_PATH.stat().st_mtime > CACHE_TTL_SECONDS:
                return None
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_cache(self, payload: Dict[str, Any]) -> None:
        try:
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _build_one(self, topic: str, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        aliases = self._aliases_for(topic)
        board_row = self._match_best_board_row(snapshot.get("board_change_rows") or [], aliases)
        concept_row = self._match_best_concept_row(snapshot.get("concept_rank_rows") or [], aliases)
        summary_row = self._match_best_summary_row(snapshot.get("ths_summary_rows") or [], aliases)

        metrics = self._metrics(board_row, concept_row, summary_row)
        components = self._score_components(metrics)
        score = int(round(
            components["price_strength"] * 0.35
            + components["breadth"] * 0.20
            + components["leadership"] * 0.25
            + components["activity"] * 0.20
        ))
        score = int(_clamp(score))

        matched_name = (
            _clean_text((board_row or {}).get("板块名称"))
            or _clean_text((concept_row or {}).get("板块名称"))
            or _clean_text((concept_row or {}).get("概念名称"))
            or _clean_text((summary_row or {}).get("概念名称"))
            or topic
        )
        leaders = self._leader_rows(board_row, summary_row)
        return {
            "topic": topic,
            "name": matched_name,
            "score": score,
            "label": self._label(score, metrics),
            "stance": self._stance(score),
            "components": components,
            "metrics": metrics,
            "leaders": leaders,
            "stock_count": metrics.get("stock_count") or 0,
            "summary": self._summary(topic, board_row, summary_row),
            "latest_route": self._latest_route(summary_row),
            "entry_hint": self._entry_hint(score),
            "stop_loss_hint": self._stop_loss_hint(score),
            "take_profit_hint": self._take_profit_hint(score),
            "data_quality": self._data_quality(board_row, concept_row, summary_row),
            "source_errors": [],
        }

    def _normalize_topics(self, topics: Optional[List[str]]) -> List[str]:
        values = topics or DEFAULT_WATCH_THEMES
        seen = set()
        normalized: List[str] = []
        for value in values:
            topic = _clean_text(value)
            if not topic or topic in seen:
                continue
            seen.add(topic)
            normalized.append(topic)
        return normalized

    def _aliases_for(self, topic: str) -> List[str]:
        aliases = [topic, *THEME_ALIASES.get(topic, [])]
        seen = set()
        result: List[str] = []
        for value in aliases:
            cleaned = _clean_text(value)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    def _match_best_board_row(self, rows: Iterable[Dict[str, Any]], aliases: List[str]) -> Optional[Dict[str, Any]]:
        candidates = []
        for row in rows:
            name = _clean_text(row.get("板块名称"))
            if not name:
                continue
            match_rank = self._match_rank(name, aliases)
            if match_rank is None:
                continue
            event_count = _safe_int(row.get("板块异动总次数"))
            change_pct = _safe_float(row.get("涨跌幅")) or 0.0
            candidates.append((match_rank, -event_count, -change_pct, row))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        return candidates[0][3]

    def _match_best_concept_row(self, rows: Iterable[Dict[str, Any]], aliases: List[str]) -> Optional[Dict[str, Any]]:
        candidates = []
        for index, row in enumerate(rows):
            name = _clean_text(row.get("板块名称") or row.get("概念名称") or row.get("名称"))
            if not name:
                continue
            match_rank = self._match_rank(name, aliases)
            if match_rank is None:
                continue
            change_pct = _safe_float(row.get("涨跌幅")) or 0.0
            candidates.append((match_rank, index, -change_pct, row))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        return candidates[0][3]

    def _match_best_summary_row(self, rows: Iterable[Dict[str, Any]], aliases: List[str]) -> Optional[Dict[str, Any]]:
        candidates = []
        for index, row in enumerate(rows):
            name = _clean_text(row.get("概念名称") or row.get("板块名称") or row.get("名称"))
            if not name:
                continue
            match_rank = self._match_rank(name, aliases)
            if match_rank is None:
                continue
            candidates.append((match_rank, index, row))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][2]

    def _match_rank(self, name: str, aliases: List[str]) -> Optional[int]:
        if name in aliases:
            return 0
        for alias in aliases:
            if alias and alias in name:
                return 1
        for alias in aliases:
            if alias and name in alias:
                return 2
        return None

    def _metrics(
        self,
        board_row: Optional[Dict[str, Any]],
        concept_row: Optional[Dict[str, Any]],
        summary_row: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        change_pct = _safe_float((board_row or {}).get("涨跌幅"))
        if change_pct is None:
            change_pct = _safe_float((concept_row or {}).get("涨跌幅"))

        flow_value = _safe_float((board_row or {}).get("主力净流入"))
        event_count = _safe_int((board_row or {}).get("板块异动总次数"))
        stock_count = _safe_int((summary_row or {}).get("成分股数量"))
        leader_name = _clean_text((board_row or {}).get("板块异动最频繁个股及所属类型-股票名称"))

        return {
            "sample_count": 1 if board_row else 0,
            "priced_count": 1 if change_pct is not None else 0,
            "positive_count": 1 if change_pct is not None and change_pct > 0 else 0,
            "positive_ratio": 1.0 if change_pct is not None and change_pct > 0 else (0.0 if change_pct is not None else None),
            "big_up_count": 1 if change_pct is not None and change_pct >= 5 else 0,
            "limit_up_like_count": 0,
            "avg_change_pct": round(change_pct, 2) if change_pct is not None else None,
            "max_change_pct": round(change_pct, 2) if change_pct is not None else None,
            "avg_hot_stock_score": None,
            "total_amount_100m": None,
            "main_net_inflow": flow_value,
            "main_net_inflow_100m": round(flow_value / 1e8, 4) if flow_value is not None else None,
            "event_count": event_count,
            "stock_count": stock_count,
            "leader_name": leader_name,
        }

    def _score_components(self, metrics: Dict[str, Any]) -> Dict[str, int]:
        change_pct = _safe_float(metrics.get("avg_change_pct"))
        flow_value = _safe_float(metrics.get("main_net_inflow"))
        event_count = _safe_int(metrics.get("event_count"))
        stock_count = _safe_int(metrics.get("stock_count"))
        leader_name = _clean_text(metrics.get("leader_name"))

        price_strength = 40.0 if change_pct is None else 50.0 + change_pct * 10.0
        breadth = 45.0 if change_pct is None else (55.0 + max(change_pct, 0.0) * 8.0 if change_pct > 0 else 45.0 + change_pct * 7.0)
        leadership = 35.0 + (15.0 if leader_name else 0.0) + max(change_pct or 0.0, 0.0) * 5.0
        activity = 28.0 + min(math.log10(event_count + 1) * 18.0 if event_count > 0 else 0.0, 45.0)

        if flow_value is not None:
            flow_boost = min(math.log10(abs(flow_value) + 10.0) * 4.0, 25.0)
            activity += flow_boost
            if flow_value > 0:
                price_strength += 8.0
                leadership += 6.0
            elif flow_value < 0:
                price_strength -= 6.0

        if stock_count > 0:
            activity += min(stock_count, 120) * 0.08

        return {
            "price_strength": int(round(_clamp(price_strength))),
            "breadth": int(round(_clamp(breadth))),
            "leadership": int(round(_clamp(leadership))),
            "activity": int(round(_clamp(activity))),
        }

    def _leader_rows(
        self,
        board_row: Optional[Dict[str, Any]],
        summary_row: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        if board_row:
            leader_name = _clean_text(board_row.get("板块异动最频繁个股及所属类型-股票名称"))
            if leader_name:
                rows.append({
                    "code": _clean_text(board_row.get("板块异动最频繁个股及所属类型-股票代码")),
                    "name": leader_name,
                    "change_pct": None,
                    "amount": None,
                    "turnover_rate": None,
                    "volume_ratio": None,
                    "hot_stock_score": None,
                    "role": _clean_text(board_row.get("板块异动最频繁个股及所属类型-买卖方向")) or "异动代表股",
                })
        if summary_row:
            leader_names = [
                value.strip()
                for value in _clean_text(summary_row.get("龙头股")).replace("，", ",").replace("、", ",").split(",")
                if value.strip() and value.strip() != "--"
            ]
            for name in leader_names:
                if any(item.get("name") == name for item in rows):
                    continue
                rows.append({
                    "code": "",
                    "name": name,
                    "change_pct": None,
                    "amount": None,
                    "turnover_rate": None,
                    "volume_ratio": None,
                    "hot_stock_score": None,
                    "role": "公开摘要龙头",
                })
        return rows[:5]

    def _summary(
        self,
        topic: str,
        board_row: Optional[Dict[str, Any]],
        summary_row: Optional[Dict[str, Any]],
    ) -> str:
        change_pct = _safe_float((board_row or {}).get("涨跌幅"))
        event_count = _safe_int((board_row or {}).get("板块异动总次数"))
        event = _clean_text((summary_row or {}).get("驱动事件"))
        parts = []
        if change_pct is not None:
            parts.append(f"{topic}公开板块涨跌幅 {change_pct:.2f}%")
        if event_count:
            parts.append(f"盘中异动 {event_count} 次")
        if event:
            parts.append(event)
        return "；".join(parts) or "公开源暂未返回该题材的实时板块异动。"

    def _latest_route(self, summary_row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not summary_row:
            return {}
        return {
            "title": _clean_text(summary_row.get("概念名称")),
            "description": _clean_text(summary_row.get("驱动事件")),
            "source": "THS public concept summary",
            "date": _clean_text(summary_row.get("日期")),
        }

    def _label(self, score: int, metrics: Dict[str, Any]) -> str:
        if score >= 75:
            return "强势发酵"
        if score >= 60:
            return "升温观察"
        if score >= 45:
            return "低位观察"
        if metrics.get("priced_count") in (None, 0):
            return "数据待确认"
        return "暂未走强"

    def _stance(self, score: int) -> str:
        if score >= 75:
            return "主线候选"
        if score >= 60:
            return "观察仓候选"
        if score >= 45:
            return "跟踪等待"
        return "仅记录"

    def _entry_hint(self, score: int) -> str:
        if score >= 75:
            return "优先等板块分歧回流、龙头回踩承接或放量突破后再做计划。"
        if score >= 60:
            return "先观察代表股是否连续强于板块，次日仍有扩散再纳入观察仓。"
        return "暂不追高，等待上涨家数、成交额或核心股强度改善。"

    def _stop_loss_hint(self, score: int) -> str:
        if score >= 75:
            return "以龙头启动日低点、5日线或板块热度跌回 60 以下作为失效线。"
        if score >= 60:
            return "若代表股冲高回落且板块异动次数明显减少，退出观察。"
        return "未触发入场前不设仓位；试错时单笔风险必须固定。"

    def _take_profit_hint(self, score: int) -> str:
        if score >= 75:
            return "放量滞涨、热度过高或浮盈 8%-15% 后分批兑现。"
        if score >= 60:
            return "若只有单一代表股强、跟风不扩散，冲高降低仓位。"
        return "暂无明确盈利目标，先跟踪。"

    def _data_quality(
        self,
        board_row: Optional[Dict[str, Any]],
        concept_row: Optional[Dict[str, Any]],
        summary_row: Optional[Dict[str, Any]],
    ) -> str:
        if board_row and summary_row:
            return "ok"
        if board_row or concept_row:
            return "partial"
        if summary_row:
            return "thin"
        return "empty"
