"""Render durable trading-risk results for downloads and concise notifications."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


NOTIFICATION_FIELD_KEYS = (
    "decision",
    "score",
    "conclusion",
    "position",
    "entry",
    "stop_loss",
    "take_profit",
    "timing",
    "risk_flags",
    "catalysts",
    "coverage",
    "data_sources",
)

DEFAULT_NOTIFICATION_FIELDS: list[dict[str, Any]] = [
    {"key": "decision", "title": "决策", "enabled": True},
    {"key": "score", "title": "评分", "enabled": True},
    {"key": "conclusion", "title": "核心结论", "enabled": True},
    {"key": "position", "title": "纪律仓位", "enabled": True},
    {"key": "entry", "title": "入场区间", "enabled": True},
    {"key": "stop_loss", "title": "止损", "enabled": True},
    {"key": "take_profit", "title": "止盈", "enabled": True},
    {"key": "timing", "title": "交易时点", "enabled": False},
    {"key": "risk_flags", "title": "主要风险", "enabled": True},
    {"key": "catalysts", "title": "有效催化", "enabled": False},
    {"key": "coverage", "title": "证据覆盖", "enabled": False},
    {"key": "data_sources", "title": "关键来源", "enabled": False},
]

_DIMENSION_ORDER = (
    "technical", "fundamental", "money_flow", "sentiment", "valuation",
    "moat", "business_model", "industry", "supply_chain",
)
_COLLAPSE_WITHOUT_EVIDENCE = {"valuation", "moat", "business_model", "industry", "supply_chain"}


class TradingRiskReportExportService:
    @staticmethod
    def _mapping(value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, Mapping) else {}

    @staticmethod
    def _items(value: Any) -> list[Any]:
        return list(value) if isinstance(value, (list, tuple)) else []

    @staticmethod
    def _text(value: Any, fallback: str = "-") -> str:
        text = " ".join(str(value or "").split()).strip()
        return text or fallback

    @classmethod
    def _number(cls, value: Any, *, suffix: str = "", digits: int = 2) -> str:
        try:
            return f"{float(value):.{digits}f}{suffix}"
        except (TypeError, ValueError):
            return "-"

    @classmethod
    def _cell(cls, value: Any) -> str:
        return cls._text(value).replace("|", "\\|").replace("\n", "<br>")

    @classmethod
    def _price_range(cls, plan: dict[str, Any]) -> str:
        low = plan.get("entry_low")
        high = plan.get("entry_high")
        if low is not None and high is not None:
            return f"{cls._number(low)} - {cls._number(high)}"
        return cls._number(plan.get("entry_price"))

    @classmethod
    def _lines(cls, values: Any, *, limit: int | None = None) -> list[str]:
        items = [cls._text(item, "") for item in cls._items(values)]
        items = [item for item in items if item]
        return items if limit is None else items[:limit]

    @classmethod
    def _bullet_block(cls, title: str, values: Any, *, empty: str = "无", limit: int | None = None) -> str:
        items = cls._lines(values, limit=limit)
        lines = [f"### {title}"]
        lines.extend(f"- {item}" for item in items)
        if not items:
            lines.append(f"- {empty}")
        return "\n".join(lines)

    @classmethod
    def build_document(cls, report: Mapping[str, Any]) -> str:
        payload = cls._mapping(report)
        decision = cls._mapping(payload.get("decision"))
        scoring = cls._mapping(payload.get("scoring"))
        plan = cls._mapping(payload.get("trade_plan"))
        research = cls._mapping(payload.get("research_fusion"))
        discipline = cls._mapping(payload.get("discipline"))
        sources = cls._mapping(payload.get("decision_sources"))
        stock_name = cls._text(payload.get("stock_name"), cls._text(payload.get("stock_code")))
        stock_code = cls._text(payload.get("stock_code"))

        lines = [
            f"# {stock_name}（{stock_code}）交易风控报告",
            "",
            f"> 生成时间：{cls._text(payload.get('generated_at'))}  ",
            f"> Query ID：{cls._text(payload.get('query_id'))}  ",
            f"> Trace ID：{cls._text(payload.get('trace_id'))}",
            "",
            "## 决策摘要",
            "",
            "| 字段 | 结果 |",
            "| --- | --- |",
            f"| 决策 | {cls._text(decision.get('operation_advice'))} |",
            f"| 综合评分 | {cls._number(decision.get('score'), digits=1)} / 100 |",
            f"| 核心结论 | {cls._text(decision.get('conclusion'))} |",
            f"| 置信度 | {cls._text(decision.get('confidence'))} |",
            f"| 研究覆盖率 | {cls._number(research.get('coverage'), suffix='%', digits=1)} |",
            f"| 九维问题证据覆盖率 | {cls._number(research.get('question_coverage'), suffix='%', digits=1)} |",
            f"| 未核验问题 | {cls._text(research.get('unknown_question_count'), '0')} |",
            f"| 研究闸门 | {'通过' if research.get('gate_passed') else '未通过'} |",
            "",
            "## 交易计划",
            "",
            "| 字段 | 结果 |",
            "| --- | --- |",
            f"| 入场区间 | {cls._price_range(plan)} |",
            f"| 止损 | {cls._number(plan.get('stop_loss'))} |",
            f"| 止盈 | {cls._number(plan.get('take_profit'))} |",
            f"| AI 建议仓位 | {cls._number(plan.get('ai_position_pct'), suffix='%')} |",
            f"| 纪律允许仓位 | {cls._number(plan.get('final_position_pct'), suffix='%')} |",
            f"| 持有周期 | {cls._text(plan.get('holding_period'))} |",
            f"| 失效条件 | {cls._text(plan.get('invalidation'))} |",
            "",
            cls._bullet_block("加仓条件", plan.get("add_conditions"), empty="当前不允许加仓"),
            "",
            cls._bullet_block("减仓 / 退出条件", plan.get("reduce_conditions"), empty="暂无退出条件"),
            "",
            "## 多维研究矩阵",
            "",
            "| 维度 | 关键问题 | 结论与依据 | 状态 |",
            "| --- | --- | --- | --- |",
        ]
        dimensions = sorted(
            cls._items(research.get("dimensions")),
            key=lambda item: _DIMENSION_ORDER.index(str(cls._mapping(item).get("key")))
            if str(cls._mapping(item).get("key")) in _DIMENSION_ORDER else len(_DIMENSION_ORDER),
        )
        for item in dimensions:
            dimension = cls._mapping(item)
            checks = cls._items(dimension.get("checks"))
            dimension_key = cls._text(dimension.get("key"), "")
            has_evidence = cls._text(dimension.get("data_status"), "") != "missing"
            if dimension_key in _COLLAPSE_WITHOUT_EVIDENCE and not has_evidence:
                lines.append(
                    f"| {cls._cell(dimension.get('title'))} | - | "
                    "暂无可验证数据，本次不展开子问题；该维度按中性处理，不参与买入依据。 | 未核验 |"
                )
                continue
            if not checks:
                checks = [{
                    "question": "历史报告未包含必答问题合同",
                    "answer": dimension.get("summary"),
                    "status": dimension.get("data_status"),
                    "logic": "需要重新发起风控请求以生成完整九维问题表。",
                    "evidence": dimension.get("evidence"),
                    "sources": dimension.get("sources"),
                }]
            for check_item in checks:
                check = cls._mapping(check_item)
                answer = cls._cell(check.get("answer"))
                value = cls._cell(check.get("value"))
                conclusion_parts = [answer]
                if value != "-":
                    conclusion_parts.append(f"数值：{value}")
                logic = cls._cell(check.get("logic"))
                if logic != "-" and logic != answer:
                    conclusion_parts.append(f"逻辑：{logic}")
                evidence = "；".join(item for item in cls._lines(check.get("evidence"), limit=3) if cls._cell(item) != answer)
                if evidence:
                    conclusion_parts.append(f"证据：{cls._cell(evidence)}")
                sources_text = "；".join(cls._lines(check.get("sources"), limit=3))
                if sources_text:
                    conclusion_parts.append(f"来源：{cls._cell(sources_text)}")
                benchmark = cls._cell(check.get("benchmark"))
                if benchmark != "-":
                    conclusion_parts.append(f"标准：{benchmark}")
                lines.append(
                    "| {title} | {question} | {conclusion} | {status} |".format(
                        title=cls._cell(dimension.get("title")),
                        question=cls._cell(check.get("question")),
                        conclusion="<br>".join(conclusion_parts),
                        status=cls._cell(check.get("status")),
                    )
                )

        lines.extend([
            "",
            "## 纪律责任链",
            "",
            "| 阶段 | 责任方 | 规则 | 状态 | 结论 |",
            "| --- | --- | --- | --- | --- |",
        ])
        for item in cls._items(discipline.get("rules")):
            rule = cls._mapping(item)
            rule_summary = cls._text(rule.get("summary")).replace("|", "\\|")
            lines.append(
                f"| {cls._text(rule.get('stage'))} | {cls._text(rule.get('owner'))} | "
                f"{cls._text(rule.get('label'))} | {cls._text(rule.get('status'))} | "
                f"{rule_summary} |"
            )

        data_sources = cls._items(research.get("data_sources")) or cls._items(sources.get("data_sources"))
        lines.extend([
            "",
            "## 数据来源",
            "",
            "| 数据点 | 值 | 来源 | 日期 |",
            "| --- | --- | --- | --- |",
        ])
        for item in data_sources:
            source = cls._mapping(item)
            source_name = cls._text(source.get('source'))
            source_url = cls._text(source.get('url'))
            source_cell = f"[{source_name}]({source_url})" if source_name and source_url else source_name
            lines.append(
                f"| {cls._text(source.get('data_point'))} | {cls._text(source.get('value'))} | "
                f"{source_cell} | {cls._text(source.get('date'))} |"
            )
        if not data_sources:
            lines.append("| - | - | 未记录结构化来源 | - |")

        lines.extend([
            "",
            "---",
            "",
            f"模板版本：v{cls._text(cls._mapping(payload.get('template')).get('version'))} · "
            f"模型：{cls._text(sources.get('model_used'))}",
            "",
            "> 本报告用于交易前决策支持，不构成收益承诺或自动交易指令。",
        ])
        return "\n".join(lines).strip() + "\n"

    @classmethod
    def build_notification(
        cls,
        report: Mapping[str, Any],
        template: Mapping[str, Any],
    ) -> str:
        payload = cls._mapping(report)
        decision = cls._mapping(payload.get("decision"))
        scoring = cls._mapping(payload.get("scoring"))
        plan = cls._mapping(payload.get("trade_plan"))
        technical = cls._mapping(payload.get("technical"))
        timing = cls._mapping(technical.get("timing"))
        news = cls._mapping(payload.get("market_news"))
        research = cls._mapping(payload.get("research_fusion"))
        sources = cls._mapping(payload.get("decision_sources"))
        fields = cls._items(cls._mapping(template).get("notification_fields")) or DEFAULT_NOTIFICATION_FIELDS
        title = f"{cls._text(payload.get('stock_name'), cls._text(payload.get('stock_code')))}（{cls._text(payload.get('stock_code'))}）"
        values = {
            "decision": cls._text(decision.get("operation_advice")),
            "score": f"{cls._number(scoring.get('total_score'), digits=1)} / 100",
            "conclusion": cls._text(decision.get("conclusion")),
            "position": cls._number(plan.get("final_position_pct"), suffix="%"),
            "entry": cls._price_range(plan),
            "stop_loss": cls._number(plan.get("stop_loss")),
            "take_profit": cls._number(plan.get("take_profit")),
            "timing": f"{cls._text(timing.get('label'))} · {cls._text(timing.get('action'))}",
            "risk_flags": "；".join(cls._lines(decision.get("risk_flags"), limit=3)) or "无已确认重大风险",
            "catalysts": "；".join(cls._lines(news.get("catalysts"), limit=3)) or "无明确催化",
            "coverage": cls._number(research.get("coverage"), suffix="%", digits=1),
            "data_sources": "；".join(
                (
                    f"[{cls._text(cls._mapping(item).get('source'), '')}]({cls._text(cls._mapping(item).get('url'), '')})"
                    if cls._text(cls._mapping(item).get("source"), "") and cls._text(cls._mapping(item).get("url"), "")
                    else cls._text(cls._mapping(item).get("source"), "")
                )
                for item in cls._items(research.get("data_sources"))[:4]
                if cls._text(cls._mapping(item).get("source"), "")
            ) or cls._text(sources.get("model_used")),
        }
        lines = [f"# 交易风控 · {title}", ""]
        for item in fields:
            field = cls._mapping(item)
            key = str(field.get("key") or "")
            if not field.get("enabled", True) or key not in values:
                continue
            lines.append(f"**{cls._text(field.get('title'), key)}**：{values[key]}")
        lines.extend([
            "",
            f"> 研究闸门：{'通过' if research.get('gate_passed') else '未通过'} · "
            f"模板 v{cls._text(cls._mapping(payload.get('template')).get('version'))}",
        ])
        return "\n\n".join(lines).strip() + "\n"
