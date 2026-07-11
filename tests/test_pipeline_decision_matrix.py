from types import SimpleNamespace

from peakzig.core.core.pipeline import StockAnalysisPipeline
from peakzig.core.enums import ReportType


def test_agent_conversion_preserves_decision_matrix() -> None:
    pipeline = StockAnalysisPipeline.__new__(StockAnalysisPipeline)
    pipeline.config = SimpleNamespace(report_language="zh")
    matrix = {
        "market_regime": "neutral",
        "dimensions": [{"key": "technical", "score": 70}],
    }
    agent_result = SimpleNamespace(
        success=True,
        error=None,
        provider="codex_cli",
        model="codex_cli",
        dashboard={
            "sentiment_score": 60,
            "trend_prediction": "震荡",
            "operation_advice": "观望",
            "decision_type": "hold",
            "confidence_level": "medium",
            "analysis_summary": "等待信号",
            "decision_matrix": matrix,
            "dashboard": {},
        },
    )

    result = pipeline._agent_result_to_analysis_result(
        agent_result,
        "600519",
        "贵州茅台",
        ReportType.FULL,
        "query-1",
    )

    assert result.decision_matrix == matrix
