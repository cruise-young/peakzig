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
        technical = cls._mapping(payload.get("technical"))
        timing = cls._mapping(technical.get("timing"))
        news = cls._mapping(payload.get("market_news"))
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
            cls._bullet_block("决策依据", decision.get("reasons"), empty="暂无明确依据"),
            "",
            cls._bullet_block("风险标记", decision.get("risk_flags"), empty="未发现已确认风险"),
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
            "## 消息面",
            "",
            cls._text(news.get("summary"), "暂无有效消息摘要"),
            "",
            f"- 消息情绪：{cls._text(news.get('sentiment'))}",
            f"- 盈利展望：{cls._text(news.get('earnings_outlook'))}",
            "",
            cls._bullet_block("有效催化", news.get("catalysts"), empty="未发现明确催化"),
            "",
            cls._bullet_block("消息风险", news.get("risks"), empty="未发现已确认重大利空"),
            "",
            "## 技术结构",
            "",
            cls._text(technical.get("summary"), "技术数据不足"),
            "",
            f"- 当前价：{cls._number(technical.get('current_price'))}",
            f"- 趋势：{cls._text(technical.get('trend'))}",
            f"- 均线：{cls._text(technical.get('ma_analysis'))}",
            f"- 量价：{cls._text(technical.get('volume_analysis'))}",
            f"- 形态：{cls._text(technical.get('pattern_analysis'))}",
            f"- 交易时点：{cls._text(timing.get('label'))} · {cls._text(timing.get('action'))}",
            "",
            "## 多维研究矩阵",
            "",
            "| 维度 | 必答问题 | 回答 / 数值 | 判断标准 | 状态 | 推导逻辑 | 证据与来源 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for item in cls._items(research.get("dimensions")):
            dimension = cls._mapping(item)
            checks = cls._items(dimension.get("checks"))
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
                answer_value = answer if value == "-" else f"{answer}<br>数值：{value}"
                evidence = "；".join(cls._lines(check.get("evidence"), limit=3))
                sources_text = "；".join(cls._lines(check.get("sources"), limit=3))
                evidence_source = cls._cell("；".join(item for item in (evidence, sources_text) if item))
                lines.append(
                    "| {title} | {question} | {answer} | {benchmark} | {status} | {logic} | {evidence} |".format(
                        title=cls._cell(dimension.get("title")),
                        question=cls._cell(check.get("question")),
                        answer=answer_value,
                        benchmark=cls._cell(check.get("benchmark")),
                        status=cls._cell(check.get("status")),
                        logic=cls._cell(check.get("logic")),
                        evidence=evidence_source,
                    )
                )

        lines.extend([
            "",
            cls._bullet_block("多方论据", research.get("bull_arguments"), empty="没有足够数据"),
            "",
            cls._bullet_block("空方论据", research.get("bear_arguments"), empty="没有足够数据"),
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
            lines.append(
                f"| {cls._text(source.get('data_point'))} | {cls._text(source.get('value'))} | "
                f"{cls._text(source.get('source'))} | {cls._text(source.get('date'))} |"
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
                cls._text(cls._mapping(item).get("source"), "")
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
