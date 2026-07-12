from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from peakzig.core.services.trading_risk_analysis_service import TradingRiskAnalysisService
from peakzig.core.services.trading_decision_questionnaire import QUESTION_BANK
from peakzig.core.services.trading_risk_template_service import DEFAULT_RISK_REPORT_TEMPLATE


def _decision_matrix():
    dimensions = []
    for item in DEFAULT_RISK_REPORT_TEMPLATE["research_dimensions"]:
        dimensions.append({
            "key": item["key"],
            "score": 90,
            "confidence": 90,
            "direction": "bullish",
            "data_status": "available",
            "summary": f"{item['title']}证据偏多。",
            "checks": [{
                "key": question["key"],
                "status": "supported",
                "answer": f"{question['key']}已核验",
                "value": "测试值",
                "benchmark": question["benchmark"],
                "logic": "测试数据支持该结论",
                "evidence": [f"[{item['title']}|2026-07-11] 测试证据"],
                "sources": ["test-provider"],
            } for question in QUESTION_BANK[item["key"]]],
            "evidence": [f"[{item['title']}|2026-07-11] 测试证据"],
            "risks": ["需求恢复不及预期"] if item["key"] in {"fundamental", "industry"} else [],
            "sources": ["test-provider"],
            "veto_trigger": False,
        })
    return {
        "market_regime": "bull",
        "dimensions": dimensions,
        "bull_arguments": ["[技术面] 平台放量突破", "[行业景气] 需求改善"],
        "bear_arguments": ["[估值] 估值仍需跟踪"],
        "conflicts": [],
        "conflict_resolution": "当前各维度方向一致。",
        "risk_cross_validation": [{
            "risk": "需求恢复不及预期",
            "identified_by": ["fundamental", "industry"],
            "impact": "盈利兑现延后",
            "mitigation": "跌破止损位退出",
        }],
        "scenarios": [{
            "key": "base",
            "probability": 60,
            "thesis": "需求改善延续",
            "trigger": "量价继续确认",
            "target_price": 1.32,
            "invalidation": "跌破1.14",
        }],
        "data_sources": [{
            "data_point": "收盘价",
            "value": "1.19",
            "source": "test-provider",
            "date": "2026-07-11",
        }],
    }


class FakeAnalysisService:
    last_error = None

    def __init__(self) -> None:
        self.kwargs = None

    def analyze_stock(self, stock_code, **kwargs):
        self.kwargs = kwargs
        return {
            "query_id": "risk-query-1",
            "trace_id": "risk-trace-1",
            "stock_name": "半导体ETF",
            "diagnostic_summary": {
                "status": "normal",
                "reason": "正常",
                "components": {
                    "daily_data": {
                        "key": "daily_data",
                        "label": "日线数据",
                        "status": "ok",
                        "message": "日线数据测试源成功",
                        "details": {"provider": "test", "record_count": 30},
                    }
                },
            },
            "report": {
                "meta": {"current_price": 1.19, "change_pct": 0.8},
                "summary": {
                    "action": "buy",
                    "operation_advice": "小仓买入",
                    "analysis_summary": "趋势转强，等待量价确认。",
                    "trend_prediction": "震荡上行",
                    "sentiment_score": 82,
                    "confidence_level": "高",
                },
                "strategy": {
                    "ideal_buy": "1.18-1.20元",
                    "stop_loss": "1.14元",
                    "take_profit": "1.32元",
                },
                "details": {
                    "news_summary": "行业需求改善，未发现重大监管利空。",
                    "technical_analysis": "均线多头，放量突破后回踩确认。",
                    "ma_analysis": "MA5 上穿 MA10。",
                    "volume_analysis": "成交量温和放大。",
                    "pattern_analysis": "平台突破。",
                    "market_sentiment": "积极",
                    "buy_reason": "量价与行业催化共振。",
                    "risk_warning": "跌破平台则逻辑失效。",
                },
                "dashboard": {
                    "core_conclusion": {"one_sentence": "有信号，可小仓试错"},
                    "intelligence": {
                        "sentiment_summary": "积极",
                        "positive_catalysts": ["行业需求改善", "资金回流"],
                        "risk_alerts": [],
                    },
                    "battle_plan": {
                        "position_strategy": {
                            "suggested_position": "5%",
                            "risk_control": "跌破 1.14 元退出",
                        },
                        "action_checklist": ["量价确认", "止损有效"],
                    },
                    "phase_decision": {
                        "phase_context": {"phase": "intraday", "market": "cn"},
                        "immediate_action": "回踩确认后执行",
                        "watch_conditions": ["成交量维持温和放大"],
                    },
                    "signal_attribution": {"strongest_bullish_signal": "平台放量突破"},
                    "data_perspective": {"price_position": {"label": "突破区"}},
                },
                "decision_matrix": _decision_matrix(),
            },
        }


class FakeTemplateService:
    def get_template(self):
        return {
            **DEFAULT_RISK_REPORT_TEMPLATE,
            "version": 3,
            "source": "user",
            "created_at": "2026-07-11T10:00:00",
        }


class FakeDisciplineService:
    def __init__(self) -> None:
        self.candidate = None

    def evaluate(self, candidate):
        self.candidate = candidate
        profile = {
            "name": "test",
            "enforcement_mode": "enforce",
            "account_equity": 100000,
            "risk_per_trade_pct": 0.5,
            "max_single_position_pct": 10,
            "max_sector_exposure_pct": 20,
            "max_total_exposure_pct": 50,
            "min_reward_risk_ratio": 2,
            "max_open_positions": 5,
            "max_daily_new_positions": 2,
            "daily_loss_limit_r": 1.5,
            "weekly_loss_limit_r": 3,
            "drawdown_lock_r": 6,
            "allow_averaging_down": False,
            "stop_can_widen": False,
            "config_cooldown_hours": 24,
        }
        rule = SimpleNamespace(id="emotion-state", status="pass", summary="情绪稳定。")
        payload = {
            "verdict": "pass",
            "enforced": True,
            "profile_version": 2,
            "profile": profile,
            "rules": [{
                "id": "emotion-state", "stage": "行为风控", "owner": "用户责任",
                "label": "情绪状态", "status": "pass", "summary": "情绪稳定。",
                "blocking": False, "reason_code": None, "input": "平静", "output": "仓位系数 100%",
            }],
            "allowed_position_pct": 5,
            "risk_amount": 500,
            "reward_risk_ratio": 2.8,
            "planned_quantity": 400,
            "unit_risk": 0.05,
            "blocked_reasons": [],
            "warning_reasons": [],
            "client_key": None,
        }
        return SimpleNamespace(
            verdict="pass",
            allowed_position_pct=5,
            reward_risk_ratio=2.8,
            rules=[rule],
            as_dict=lambda: payload,
        )


def test_agent_data_and_template_produce_scored_etf_risk_report() -> None:
    analysis = FakeAnalysisService()
    discipline = FakeDisciplineService()
    service = TradingRiskAnalysisService(
        analysis_service=analysis,
        discipline_service=discipline,
        template_service=FakeTemplateService(),
        now_provider=lambda: datetime(2026, 7, 11, 10, 30),
    )

    report = service.analyze(
        stock_code="512480",
        sector="半导体",
        holding_period="5d",
        emotion_state="calm",
    )

    assert analysis.kwargs["send_notification"] is False
    assert analysis.kwargs["force_agent"] is True
    assert analysis.kwargs["query_source"] == "trading_risk"
    assert analysis.kwargs["portfolio_context"]["risk_report_template"]["name"] == "标准交易风控模板"
    assert len(analysis.kwargs["portfolio_context"]["risk_report_template"]["research_dimensions"]) == 9
    assert report["report_title"] == "交易纪律风险报告"
    assert report["instrument_type"] == "etf"
    assert report["decision"]["can_buy"] is True
    assert report["scoring"]["total_score"] >= report["scoring"]["buy_score_threshold"]
    assert report["research_fusion"]["source_status"] == "model"
    assert report["research_fusion"]["coverage"] == 100
    assert report["research_fusion"]["question_coverage"] == 100
    assert report["research_fusion"]["risk_cross_validation"][0]["status"] == "high_probability"
    assert report["trade_plan"]["final_position_pct"] == 5
    assert report["template"]["version"] == 3
    assert report["technical"]["timing"]["label"] == "早盘"
    assert report["technical"]["timing"]["allows_new_position"] is True
    assert report["technical"]["daily_data_ready"] is True
    assert report["decision_sources"]["daily_data_ready"] is True
    assert report["performance"]["total_ms"] >= 0
    assert any(item["key"] == "primary_analysis" for item in report["performance"]["stages"])
    assert discipline.candidate.source_payload["risk_report_score"] == report["scoring"]["total_score"]
    assert any("只允许盈利加仓" in item for item in report["trade_plan"]["add_conditions"])


def test_missing_daily_data_is_a_hard_buy_gate() -> None:
    analysis = FakeAnalysisService()
    original_analyze = analysis.analyze_stock

    def analyze_without_daily(*args, **kwargs):
        payload = original_analyze(*args, **kwargs)
        payload["diagnostic_summary"]["components"]["daily_data"] = {
            "key": "daily_data",
            "label": "日线数据",
            "status": "unknown",
            "message": "日线数据未记录诊断信息",
        }
        return payload

    analysis.analyze_stock = analyze_without_daily
    service = TradingRiskAnalysisService(
        analysis_service=analysis,
        discipline_service=FakeDisciplineService(),
        template_service=FakeTemplateService(),
        now_provider=lambda: datetime(2026, 7, 11, 10, 30),
    )

    report = service.analyze(
        stock_code="512480",
        sector="半导体",
        holding_period="5d",
        emotion_state="calm",
    )

    assert report["decision"]["can_buy"] is False
    assert report["decision_sources"]["daily_data_ready"] is False
    assert "daily_data_required" in report["research_fusion"]["gate_reasons"]
    assert any("日线数据未进入" in item for item in report["decision"]["risk_flags"])


def test_mandatory_dimension_gaps_trigger_lightweight_structured_enrichment() -> None:
    class EnrichmentAnalysisService(FakeAnalysisService):
        def __init__(self) -> None:
            super().__init__()
            self.calls = []
            self.generation_calls = []

        def analyze_stock(self, stock_code, **kwargs):
            payload = super().analyze_stock(stock_code, **kwargs)
            self.calls.append(kwargs)
            matrix = payload["report"]["decision_matrix"]
            for dimension in matrix["dimensions"]:
                if dimension["key"] in {"technical", "fundamental", "money_flow", "sentiment"}:
                    dimension["checks"] = []
            return payload

        def generate_structured_text(self, prompt, **kwargs):
            self.generation_calls.append({"prompt": prompt, **kwargs})
            dimensions = [
                dimension
                for dimension in _decision_matrix()["dimensions"]
                if dimension["key"] in {"technical", "fundamental", "money_flow", "sentiment"}
            ]
            return json.dumps({"decision_matrix": {"dimensions": dimensions}}, ensure_ascii=False)

    analysis = EnrichmentAnalysisService()
    service = TradingRiskAnalysisService(
        analysis_service=analysis,
        discipline_service=FakeDisciplineService(),
        template_service=FakeTemplateService(),
        now_provider=lambda: datetime(2026, 7, 11, 10, 30),
    )

    report = service.analyze(
        stock_code="512480",
        sector="半导体",
        holding_period="5d",
        emotion_state="calm",
    )

    assert len(analysis.calls) == 1
    assert len(analysis.generation_calls) == 1
    assert "缺失问题" in analysis.generation_calls[0]["prompt"]
    assert analysis.generation_calls[0]["timeout_seconds"] == 60
    assert report["research_fusion"]["mandatory_enrichment"]["attempted"] is True
    assert report["research_fusion"]["mandatory_enrichment"]["mode"] == "lightweight_structured_retry"
    assert report["research_fusion"]["mandatory_enrichment"]["resolved_count"] > 0
    assert report["research_fusion"]["mandatory_question_coverage"] == 100


def test_lightweight_enrichment_cannot_replace_non_missing_checks() -> None:
    parsed = TradingRiskAnalysisService._parse_lightweight_enrichment(
        json.dumps({
            "decision_matrix": {
                "dimensions": [{
                    "key": "technical",
                    "checks": [
                        {"key": "macd", "status": "supported", "answer": "不得覆盖"},
                        {"key": "price_and_date", "status": "supported", "answer": "允许补充"},
                    ],
                }],
            },
        }),
        [{"dimension": "technical", "key": "price_and_date", "question": "当前价"}],
    )

    assert parsed is not None
    checks = parsed["dimensions"][0]["checks"]
    assert [item["key"] for item in checks] == ["price_and_date"]


def test_trading_time_rules_gate_morning_and_afternoon_moves() -> None:
    confirmed = {"status": "confirmed", "label": "明确入场信号"}

    morning_surge = TradingRiskAnalysisService._timing_decision(
        now=datetime(2026, 7, 11, 10, 0),
        phase_context={"phase": "intraday"},
        change_pct=3.2,
        entry_signal=confirmed,
        model_action="buy",
    )
    assert morning_surge["allows_new_position"] is False
    assert "减仓" in morning_surge["action"]

    morning_drop = TradingRiskAnalysisService._timing_decision(
        now=datetime(2026, 7, 11, 10, 0),
        phase_context={"phase": "intraday"},
        change_pct=-3.0,
        entry_signal=confirmed,
        model_action="buy",
    )
    assert morning_drop["allows_new_position"] is True
    assert "分批买入" in morning_drop["action"]
    assert "浮亏仓位不得摊平" in morning_drop["rationale"]

    afternoon_drop = TradingRiskAnalysisService._timing_decision(
        now=datetime(2026, 7, 11, 14, 0),
        phase_context={"phase": "intraday"},
        change_pct=-3.0,
        entry_signal=confirmed,
        model_action="buy",
    )
    assert afternoon_drop["allows_new_position"] is False
    assert "下一交易日" in afternoon_drop["action"]


def test_price_range_ignores_moving_average_period_labels() -> None:
    assert TradingRiskAnalysisService._price_range("5日线 53.79 元附近") == (53.79, 53.79)
    assert TradingRiskAnalysisService._price_range("MA5 53.79 至 MA10 57.11") == (53.79, 57.11)
