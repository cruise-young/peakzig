# -*- coding: utf-8 -*-

from peakzig.core.market_analyzer import MarketOverview
from peakzig.core.services.opportunity_radar_service import (
    OpportunityRadarService,
    classify_market_combo,
    score_market_breadth,
    score_turnover_amount,
)


def test_classify_market_combo_detects_strong_resonance():
    combo = classify_market_combo(
        composite_score=72,
        sector_score=68,
        capital_score=66,
        breadth_score=58,
        turnover_score=72,
    )

    assert combo["label"] == "强势共振"
    assert combo["action_bias"] == "进攻"


def test_basic_component_scores():
    breadth_score, breadth_ratio = score_market_breadth(3200, 1800, 100)
    turnover_score, turnover_label = score_turnover_amount(10500)

    assert breadth_score == 63
    assert breadth_ratio == 0.6275
    assert turnover_score == 72
    assert turnover_label == "成交充沛"


def test_build_from_overview_returns_ranked_directions_and_plan_hints():
    overview = MarketOverview(
        date="2026-07-06",
        up_count=3200,
        down_count=1700,
        flat_count=100,
        limit_up_count=66,
        limit_down_count=8,
        total_amount=10800,
        top_sectors=[
            {"name": "半导体", "change_pct": 4.2},
            {"name": "券商", "change_pct": 2.6},
        ],
        bottom_sectors=[{"name": "白酒", "change_pct": -1.4}],
        top_concepts=[
            {"name": "先进封装", "change_pct": 5.1},
            {"name": "机器人", "change_pct": 3.2},
        ],
        bottom_concepts=[{"name": "免税", "change_pct": -1.8}],
        sector_sentiment={
            "score": 68,
            "label": "偏热",
            "direction": "risk_on",
        },
        capital_flow={
            "score": 64,
            "label": "流入占优",
            "direction": "inflow",
            "top_inflow": [
                {"name": "半导体", "net_inflow_100m": 8.2, "side": "inflow"},
                {"name": "机器人", "net_inflow_100m": 3.1, "side": "inflow"},
            ],
            "top_outflow": [{"name": "白酒", "net_inflow_100m": -4.8, "side": "outflow"}],
            "data_quality": "ok",
        },
    )
    service = OpportunityRadarService(config=None)

    payload = service.build_from_overview(overview, max_directions=5)

    assert payload["composite"]["score"] >= 60
    assert payload["components"][0]["name"] == "资金流向"
    assert payload["directions"][0]["name"] in {"半导体", "先进封装"}
    assert payload["directions"][0]["entry_hint"]
    assert payload["directions"][0]["stop_loss_hint"]
    assert payload["directions"][0]["take_profit_hint"]
    assert payload["disclaimer"] == "仅用于投研辅助和交易计划生成，不构成投资建议。"
