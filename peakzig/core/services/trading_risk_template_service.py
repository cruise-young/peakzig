"""Versioned configuration for AI-guided trading-risk reports."""

from __future__ import annotations

import json
from typing import Any, Optional

from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository
from peakzig.core.services.trading_decision_fusion_service import (
    DEFAULT_REGIME_WEIGHTS,
    RESEARCH_DIMENSION_KEYS,
    RESEARCH_DIMENSION_TITLES,
)
from peakzig.core.services.trading_risk_report_export_service import (
    DEFAULT_NOTIFICATION_FIELDS,
)


def _default_research_dimensions() -> list[dict[str, Any]]:
    instructions = {
        "technical": "判断趋势、均线、量价、筹码、支撑阻力和明确入场信号。",
        "fundamental": "检查收入利润、现金流、ROE、财务质量及重大经营红旗。",
        "valuation": "结合 PE/PB、历史分位、行业可比和盈利假设判断估值安全边际。",
        "money_flow": "检查主力资金、成交额、量能持续性和板块资金共振。",
        "sentiment": "评估近期消息、市场情绪、拥挤度和事件催化的方向与时效。",
        "moat": "评估品牌、成本、渠道、技术、牌照和客户粘性等竞争壁垒。",
        "business_model": "评估盈利模式、收入质量、资本开支、周期性和可扩展性。",
        "industry": "评估板块景气、政策、供需、竞争格局和相对强弱。",
        "supply_chain": "评估上下游依赖、关键原料、客户集中度和产业链传导风险。",
    }
    return [
        {
            "key": key,
            "title": RESEARCH_DIMENSION_TITLES[key],
            "enabled": True,
            "instruction": instructions[key],
            "bull_weight": DEFAULT_REGIME_WEIGHTS["bull"][key],
            "neutral_weight": DEFAULT_REGIME_WEIGHTS["neutral"][key],
            "bear_weight": DEFAULT_REGIME_WEIGHTS["bear"][key],
        }
        for key in RESEARCH_DIMENSION_KEYS
    ]


DEFAULT_RISK_REPORT_TEMPLATE: dict[str, Any] = {
    "name": "标准交易风控模板",
    "decision_instruction": (
        "先判断消息和行情数据是否足够，再判断技术面是否出现明确入场信号。"
        "没有确认信号、止损无效或纪律规则阻断时不得给出买入结论；所有价格、仓位和风险必须有证据。"
    ),
    "buy_score_threshold": 75.0,
    "watch_score_threshold": 55.0,
    "minimum_research_coverage": 60.0,
    "notification_fields": DEFAULT_NOTIFICATION_FIELDS,
    "sections": [
        {
            "key": "market_news",
            "title": "消息面与市场环境",
            "enabled": True,
            "instruction": "汇总最新催化、利空、行业环境和信息时效，明确消息对当前交易的方向影响。",
            "weight": 20.0,
        },
        {
            "key": "technical",
            "title": "技术结构",
            "enabled": True,
            "instruction": "检查趋势、均线、量价、形态、支撑阻力和资金信号，不用单一指标代替结论。",
            "weight": 20.0,
        },
        {
            "key": "entry_timing",
            "title": "品种与入场时机",
            "enabled": True,
            "instruction": (
                "识别股票或场内 ETF，并结合 A 股交易时点判断：早盘大涨优先减仓且不追高；"
                "早盘大跌仅在支撑和入场信号确认后分批买入或加仓；午后大涨优先减仓；"
                "午后大跌不接飞刀，等待下一交易日确认。"
            ),
            "weight": 20.0,
        },
        {
            "key": "position_risk",
            "title": "仓位与退出",
            "enabled": True,
            "instruction": "给出建议仓位、止盈止损、失效条件以及加仓减仓条件，禁止亏损摊平。",
            "weight": 15.0,
        },
        {
            "key": "discipline",
            "title": "交易纪律",
            "enabled": True,
            "instruction": "逐项服从账户风险、盈亏比、组合暴露、交易频率和回撤熔断规则。",
            "weight": 15.0,
        },
        {
            "key": "emotion",
            "title": "情绪风险",
            "enabled": True,
            "instruction": "识别用户情绪对追涨、报复性交易和仓位冲动的影响，并给出降仓或冷静期。",
            "weight": 10.0,
        },
    ],
    "research_dimensions": _default_research_dimensions(),
}


class TradingRiskTemplateService:
    def __init__(self, repo: Optional[TradingDisciplineRepository] = None) -> None:
        self.repo = repo or TradingDisciplineRepository()

    def get_template(self) -> dict[str, Any]:
        row = self.repo.get_latest_risk_template()
        if row is None:
            row = self.repo.create_risk_template(
                version=1,
                name=DEFAULT_RISK_REPORT_TEMPLATE["name"],
                settings=DEFAULT_RISK_REPORT_TEMPLATE,
                source="system",
            )
        return self._serialize(row)

    def update_template(self, settings: dict[str, Any]) -> dict[str, Any]:
        latest = self.repo.get_latest_risk_template()
        normalized = self._normalize_settings(settings)
        row = self.repo.create_risk_template(
            version=(int(latest.version) + 1) if latest else 1,
            name=str(normalized.get("name") or DEFAULT_RISK_REPORT_TEMPLATE["name"]),
            settings=normalized,
            source="user",
        )
        return self._serialize(row)

    @classmethod
    def _serialize(cls, row: Any) -> dict[str, Any]:
        try:
            settings = json.loads(row.settings_json)
        except (TypeError, json.JSONDecodeError):
            settings = dict(DEFAULT_RISK_REPORT_TEMPLATE)
        return {
            **cls._normalize_settings(settings),
            "version": int(row.version),
            "source": row.source,
            "created_at": row.created_at.isoformat(),
        }

    @staticmethod
    def _merge_configured_list(
        configured: Any,
        defaults: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        configured_items = [dict(item) for item in configured if isinstance(item, dict)] if isinstance(configured, list) else []
        configured_by_key = {str(item.get("key") or ""): item for item in configured_items}
        return [
            {**default, **configured_by_key.get(str(default["key"]), {})}
            for default in defaults
        ]

    @classmethod
    def _normalize_settings(cls, settings: Any) -> dict[str, Any]:
        configured = dict(settings) if isinstance(settings, dict) else {}
        normalized = {
            **DEFAULT_RISK_REPORT_TEMPLATE,
            **configured,
        }
        normalized["sections"] = cls._merge_configured_list(
            configured.get("sections"),
            DEFAULT_RISK_REPORT_TEMPLATE["sections"],
        )
        normalized["research_dimensions"] = cls._merge_configured_list(
            configured.get("research_dimensions"),
            DEFAULT_RISK_REPORT_TEMPLATE["research_dimensions"],
        )
        normalized["notification_fields"] = cls._merge_configured_list(
            configured.get("notification_fields"),
            DEFAULT_RISK_REPORT_TEMPLATE["notification_fields"],
        )
        return normalized
