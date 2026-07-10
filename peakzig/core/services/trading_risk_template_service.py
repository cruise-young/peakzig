"""Versioned configuration for AI-guided trading-risk reports."""

from __future__ import annotations

import json
from typing import Any, Optional

from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository


DEFAULT_RISK_REPORT_TEMPLATE: dict[str, Any] = {
    "name": "标准交易风控模板",
    "decision_instruction": (
        "先判断消息和行情数据是否足够，再判断技术面是否出现明确入场信号。"
        "没有确认信号、止损无效或纪律规则阻断时不得给出买入结论；所有价格、仓位和风险必须有证据。"
    ),
    "buy_score_threshold": 75.0,
    "watch_score_threshold": 55.0,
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
        row = self.repo.create_risk_template(
            version=(int(latest.version) + 1) if latest else 1,
            name=str(settings.get("name") or DEFAULT_RISK_REPORT_TEMPLATE["name"]),
            settings=settings,
            source="user",
        )
        return self._serialize(row)

    @staticmethod
    def _serialize(row: Any) -> dict[str, Any]:
        try:
            settings = json.loads(row.settings_json)
        except (TypeError, json.JSONDecodeError):
            settings = dict(DEFAULT_RISK_REPORT_TEMPLATE)
        return {
            **settings,
            "version": int(row.version),
            "source": row.source,
            "created_at": row.created_at.isoformat(),
        }
