from __future__ import annotations

from peakzig.core.services.trading_risk_report_export_service import (
    TradingRiskReportExportService,
)


def _report() -> dict:
    return {
        "report_title": "交易纪律风险报告",
        "query_id": "query-1",
        "trace_id": "trace-1",
        "generated_at": "2026-07-11T10:00:00",
        "stock_code": "600519",
        "stock_name": "贵州茅台",
        "decision": {
            "operation_advice": "观望",
            "conclusion": "等待量价确认",
            "confidence": "中",
            "score": 61.2,
            "reasons": ["趋势尚未确认"],
            "risk_flags": ["估值偏高", "消息催化不足", "成交量不足", "第四条不应进入精简通知"],
        },
        "scoring": {"total_score": 61.2},
        "trade_plan": {
            "entry_low": 1400,
            "entry_high": 1450,
            "stop_loss": 1360,
            "take_profit": 1580,
            "final_position_pct": 5,
            "ai_position_pct": 5,
            "holding_period": "swing",
            "invalidation": "跌破止损",
            "add_conditions": [],
            "reduce_conditions": ["跌破止损退出"],
        },
        "technical": {
            "current_price": 1460,
            "trend": "震荡",
            "summary": "均线纠缠",
            "timing": {"label": "盘后", "action": "等待开盘"},
        },
        "market_news": {
            "summary": "暂无重大新增消息",
            "sentiment": "中性",
            "catalysts": ["渠道改革"],
            "risks": [],
        },
        "research_fusion": {
            "coverage": 72,
            "question_coverage": 88,
            "unknown_question_count": 3,
            "gate_passed": False,
            "dimensions": [{
                "title": "技术面",
                "direction": "bullish",
                "score": 70,
                "effective_score": 65,
                "confidence": 80,
                "data_status": "partial",
                "summary": "趋势偏强但量能待确认",
                "checks": [{
                    "question": "MACD走势怎么样？",
                    "answer": "DIF位于DEA上方，红柱扩大。",
                    "value": "DIF 1.2 / DEA 0.9",
                    "benchmark": "当前方向及最近变化",
                    "status": "supported",
                    "logic": "动量继续增强，但仍需成交量确认。",
                    "evidence": ["2026-07-10 日线MACD"],
                    "sources": ["TencentFetcher"],
                }],
            }],
            "data_sources": [{"data_point": "日线", "value": "43", "source": "TencentFetcher", "date": "2026-07-10"}],
        },
        "discipline": {"rules": []},
        "decision_sources": {"model_used": "codex_cli"},
        "template": {"version": 4},
    }


def test_full_markdown_contains_auditable_report_sections() -> None:
    content = TradingRiskReportExportService.build_document(_report())

    assert "# 贵州茅台（600519）交易风控报告" in content
    assert "## 多维研究矩阵" in content
    assert "## 纪律责任链" in content
    assert "TencentFetcher" in content
    assert "Trace ID：trace-1" in content
    assert "九维问题证据覆盖率 | 88.0%" in content
    assert "MACD走势怎么样" in content
    assert "DIF 1.2 / DEA 0.9" in content
    assert "| 维度 | 关键问题 | 结论与依据 | 状态 |" in content
    assert "## 消息面" not in content
    assert "## 技术结构" not in content


def test_document_collapses_optional_dimension_without_evidence() -> None:
    report = _report()
    report["research_fusion"]["dimensions"].append({
        "key": "valuation",
        "title": "估值",
        "data_status": "missing",
        "checks": [{
            "question": "当前PE是多少？",
            "answer": "未核验",
            "status": "unknown",
            "value": "",
            "evidence": [],
            "sources": [],
        }],
    })

    content = TradingRiskReportExportService.build_document(report)

    assert "暂无可验证数据，本次不展开子问题" in content
    assert "当前PE是多少" not in content


def test_document_collapses_supply_chain_without_evidence() -> None:
    report = _report()
    report["research_fusion"]["dimensions"].append({
        "key": "supply_chain",
        "title": "产业链",
        "data_status": "missing",
        "checks": [{
            "question": "上游供应约束如何？",
            "answer": "未核验",
            "status": "unknown",
            "value": "",
            "evidence": [],
            "sources": [],
        }],
    })

    content = TradingRiskReportExportService.build_document(report)

    assert "| 产业链 | - | 暂无可验证数据，本次不展开子问题" in content
    assert "上游供应约束如何" not in content


def test_notification_uses_only_enabled_template_fields() -> None:
    content = TradingRiskReportExportService.build_notification(
        _report(),
        {
            "notification_fields": [
                {"key": "decision", "title": "动作", "enabled": True},
                {"key": "position", "title": "仓位", "enabled": True},
                {"key": "risk_flags", "title": "风险", "enabled": True},
                {"key": "data_sources", "title": "来源", "enabled": False},
            ]
        },
    )

    assert "**动作**：观望" in content
    assert "**仓位**：5.00%" in content
    assert "估值偏高；消息催化不足；成交量不足" in content
    assert "第四条不应进入精简通知" not in content
    assert "TencentFetcher" not in content
