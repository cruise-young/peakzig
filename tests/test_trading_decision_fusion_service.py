from __future__ import annotations

import pytest

from peakzig.core.analyzer import _format_trade_risk_prompt_section
from peakzig.core.services.trading_decision_fusion_service import TradingDecisionFusionService
from peakzig.core.services.trading_decision_questionnaire import QUESTION_BANK
from peakzig.core.services.trading_risk_template_service import DEFAULT_RISK_REPORT_TEMPLATE


def _dimension(key: str, score: float, *, confidence: float = 80, status: str = "available"):
    return {
        "key": key,
        "score": score,
        "confidence": confidence,
        "data_status": status,
        "summary": f"{key} summary",
        "checks": [
            {
                "key": item["key"],
                "status": "supported",
                "answer": f"{item['key']} answer",
                "value": "fixture value",
                "benchmark": item["benchmark"],
                "logic": "fixture evidence supports the conclusion",
                "evidence": [f"{item['key']} evidence"],
                "sources": ["fixture"],
            }
            for item in QUESTION_BANK[key]
        ],
        "evidence": [f"{key} evidence"],
        "risks": [],
        "sources": ["fixture"],
    }


def _fuse(matrix):
    return TradingDecisionFusionService().fuse(
        raw_matrix=matrix,
        template=DEFAULT_RISK_REPORT_TEMPLATE,
        model_action="buy",
        entry_signal={"status": "confirmed"},
        details={},
        dashboard={},
        catalysts=[],
        news_risks=[],
        current_price=10.0,
        stop_loss=9.0,
        take_profit=12.0,
        data_quality="high",
    )


def test_regime_weights_are_normalized_and_risk_status_is_recomputed() -> None:
    dimensions = [_dimension(item["key"], 82) for item in DEFAULT_RISK_REPORT_TEMPLATE["research_dimensions"]]
    result = _fuse({
        "market_regime": "bull",
        "dimensions": dimensions,
        "risk_cross_validation": [{
            "risk": "需求不及预期",
            "identified_by": ["fundamental", "industry", "unknown-agent"],
            "status": "confirmed",
        }],
    })

    assert result["market_regime"] == "bull"
    assert sum(item["weight"] for item in result["dimensions"]) == pytest.approx(100)
    assert result["coverage"] == 100
    assert result["gate_passed"] is True
    assert result["question_coverage"] == 100
    assert result["unknown_question_count"] == 0
    assert result["risk_cross_validation"][0]["agent_count"] == 2
    assert result["risk_cross_validation"][0]["status"] == "high_probability"


def test_severe_bull_bear_conflict_blocks_gate_without_resolution() -> None:
    dimensions = [_dimension(item["key"], 50) for item in DEFAULT_RISK_REPORT_TEMPLATE["research_dimensions"]]
    dimensions[0] = _dimension("technical", 90, confidence=90)
    dimensions[1] = _dimension("fundamental", 20, confidence=90)

    result = _fuse({"market_regime": "neutral", "dimensions": dimensions})

    assert result["consistency"] == "严重矛盾"
    assert any(item["severity"] == "high" for item in result["conflicts"])
    assert result["gate_passed"] is False
    assert result["confidence"] < 80


def test_missing_dimensions_stay_neutral_and_reduce_coverage() -> None:
    result = _fuse({
        "market_regime": "neutral",
        "dimensions": [_dimension("technical", 95, confidence=95)],
    })

    missing = [item for item in result["dimensions"] if item["data_status"] == "missing"]
    assert missing
    assert all(item["effective_score"] == 50 for item in missing)
    assert result["coverage"] < result["minimum_coverage"]
    assert result["gate_passed"] is False
    assert any("证据覆盖率" in reason for reason in result["gate_reasons"])


def test_trade_risk_template_is_rendered_into_agent_prompt_contract() -> None:
    assert sum(len(items) for items in QUESTION_BANK.values()) == 54
    prompt = _format_trade_risk_prompt_section({
        "risk_report_template": DEFAULT_RISK_REPORT_TEMPLATE,
        "trade_risk_context": {
            "sector": "半导体",
            "holding_period": "5d",
            "emotion_state": "calm",
        },
        "account_id": "must-not-leak",
    })

    assert "decision_matrix" in prompt
    assert "technical" in prompt
    assert "supply_chain" in prompt
    assert "required_questions" in prompt
    assert "price_and_date" in prompt
    assert "global_linkage" in prompt
    assert "数据缺失时必须输出 `score=50`" in prompt
    assert "must-not-leak" not in prompt
