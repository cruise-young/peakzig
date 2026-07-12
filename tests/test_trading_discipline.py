from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import peakzig.core.auth as auth
from peakzig.api.app import create_app
from peakzig.core.config import Config
from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository
from peakzig.core.storage import DatabaseManager


def _reset_auth_globals() -> None:
    auth._auth_enabled = None
    auth._session_secret = None
    auth._password_hash_salt = None
    auth._password_hash_stored = None
    auth._rate_limit = {}


@pytest.fixture()
def client(tmp_path):
    previous = {key: os.environ.get(key) for key in ("ENV_FILE", "DATABASE_PATH")}
    env_path = tmp_path / ".env"
    db_path = tmp_path / "discipline.db"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    env_path.write_text(
        "\n".join([
            "STOCK_LIST=600519",
            "GEMINI_API_KEY=test",
            "ADMIN_AUTH_ENABLED=false",
            f"DATABASE_PATH={db_path}",
        ]) + "\n",
        encoding="utf-8",
    )
    os.environ["ENV_FILE"] = str(env_path)
    os.environ["DATABASE_PATH"] = str(db_path)
    _reset_auth_globals()
    Config.reset_instance()
    DatabaseManager.reset_instance()
    test_client = TestClient(create_app(static_dir=Path(static_dir)))
    try:
        yield test_client
    finally:
        DatabaseManager.reset_instance()
        Config.reset_instance()
        _reset_auth_globals()
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _profile(**overrides):
    payload = {
        "name": "我的波段纪律",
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
    payload.update(overrides)
    return payload


def _candidate(**overrides):
    payload = {
        "stock_code": "600519",
        "stock_name": "贵州茅台",
        "market": "cn",
        "sector": "白酒",
        "action": "buy",
        "entry_price": 10,
        "stop_loss": 9,
        "target_price": 12,
        "invalidation": "跌破平台且基本面催化失效",
        "holding_period": "swing",
        "requested_position_pct": 8,
        "lot_size": 100,
        "data_quality_level": "good",
        "confidence": 0.8,
        "source_type": "manual",
        "client_key": "600519-1",
    }
    payload.update(overrides)
    return payload


def test_profile_is_versioned_and_second_update_observes_cooldown(client) -> None:
    initial = client.get("/api/v1/discipline/profile")
    assert initial.status_code == 200, initial.text
    assert initial.json()["active"]["version"] == 1
    assert initial.json()["active"]["settings"]["account_equity"] is None

    first = client.put("/api/v1/discipline/profile", json=_profile())
    assert first.status_code == 200, first.text
    assert first.json()["active"]["version"] == 2
    assert first.json()["pending"] is None

    second = client.put("/api/v1/discipline/profile", json=_profile(risk_per_trade_pct=0.4))
    assert second.status_code == 200, second.text
    assert second.json()["active"]["version"] == 2
    assert second.json()["pending"]["version"] == 3
    assert second.json()["pending"]["settings"]["risk_per_trade_pct"] == 0.4


def test_evaluation_builds_visual_responsibility_chain_and_position_size(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200
    response = client.post("/api/v1/discipline/evaluate", json=_candidate())
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["verdict"] == "pass"
    assert payload["risk_amount"] == 500
    assert payload["planned_quantity"] == 500
    assert payload["allowed_position_pct"] == 5
    assert payload["reward_risk_ratio"] == 2
    assert [rule["owner"] for rule in payload["rules"]] == [
        "数据责任",
        "用户责任",
        "研究责任",
        "风险责任",
        "风险责任",
        "风险责任",
        "组合责任",
        "执行责任",
        "审计责任",
    ]
    assert all(rule["status"] == "pass" for rule in payload["rules"])


def test_requested_quantity_caps_risk_quantity_by_complete_lots(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200
    response = client.post(
        "/api/v1/discipline/evaluate",
        json=_candidate(requested_position_pct=None, requested_quantity=300),
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["planned_quantity"] == 300
    assert payload["allowed_position_pct"] == 3
    sizing_rule = next(rule for rule in payload["rules"] if rule["id"] == "position-sizing")
    assert "申请 300 股" in sizing_rule["summary"]
    assert "允许 300 股" in sizing_rule["summary"]

    created = client.post(
        "/api/v1/discipline/plans",
        json=_candidate(requested_position_pct=None, requested_quantity=300),
    )
    assert created.status_code == 200, created.text
    assert created.json()["plan"]["metadata"]["requested_quantity"] == 300

    invalid = client.post(
        "/api/v1/discipline/evaluate",
        json=_candidate(requested_position_pct=None, requested_quantity=250),
    )
    assert invalid.status_code == 422


def test_created_plan_marks_linked_risk_request_executed(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200
    risk_request = TradingDisciplineRepository().create_risk_request({
        "task_id": "completed-risk-request",
        "query_id": "completed-risk-request",
        "trace_id": "completed-risk-request",
        "stock_code": "600519",
        "holding_period": "swing",
        "emotion_state": "neutral",
        "status": "completed",
        "progress": 100,
        "progress_message": "风控决策已完成",
        "request_json": "{}",
        "result_json": "{}",
    })

    created = client.post(
        "/api/v1/discipline/plans",
        json=_candidate(source_payload={"risk_request_id": risk_request.id}),
    )

    assert created.status_code == 200, created.text
    detail = client.get(f"/api/v1/discipline/risk-requests/{risk_request.id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "executed"
    assert detail.json()["progress_message"] == f"交易计划 #{created.json()['plan']['id']} 已执行"


def test_emotion_state_reduces_or_blocks_new_position(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200

    fomo = client.post(
        "/api/v1/discipline/evaluate",
        json=_candidate(emotion_state="fomo"),
    )
    assert fomo.status_code == 200, fomo.text
    assert fomo.json()["verdict"] == "warn"
    assert fomo.json()["allowed_position_pct"] == 2.5
    assert "emotion_position_reduced" in fomo.json()["warning_reasons"]

    revenge = client.post(
        "/api/v1/discipline/evaluate",
        json=_candidate(emotion_state="revenge"),
    )
    assert revenge.status_code == 200, revenge.text
    assert revenge.json()["verdict"] == "block"
    assert revenge.json()["allowed_position_pct"] == 0
    assert "emotion_revenge_trading" in revenge.json()["blocked_reasons"]


def test_risk_report_template_is_versioned_and_validated(client) -> None:
    initial = client.get("/api/v1/discipline/risk-template")
    assert initial.status_code == 200, initial.text
    template = initial.json()
    assert template["version"] == 1
    assert len(template["sections"]) == 6

    template["name"] = "我的短线风控模板"
    template["buy_score_threshold"] = 80
    template.pop("version")
    template.pop("source")
    template.pop("created_at")
    updated = client.put("/api/v1/discipline/risk-template", json=template)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["name"] == "我的短线风控模板"

    template["watch_score_threshold"] = 90
    invalid = client.put("/api/v1/discipline/risk-template", json=template)
    assert invalid.status_code == 422


def test_enforced_plan_blocks_missing_contract_and_prevents_stop_widening(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200

    blocked = client.post(
        "/api/v1/discipline/plans",
        json=_candidate(invalidation=None),
    )
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["plan"]["status"] == "blocked"
    assert blocked.json()["evaluation"]["verdict"] == "block"

    created = client.post("/api/v1/discipline/plans", json=_candidate())
    assert created.status_code == 200, created.text
    plan_id = created.json()["plan"]["id"]
    assert created.json()["plan"]["status"] == "validated"

    armed = client.patch(f"/api/v1/discipline/plans/{plan_id}", json={"status": "armed"})
    assert armed.status_code == 200, armed.text
    assert armed.json()["status"] == "armed"

    widened = client.patch(f"/api/v1/discipline/plans/{plan_id}", json={"new_stop_loss": 8.5})
    assert widened.status_code == 409, widened.text
    assert widened.json()["error"] == "discipline_blocked"
    assert "stop_widen_not_allowed" in widened.json()["codes"]


def test_batch_and_pre_trade_context_share_current_risk_state(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200
    batch = client.post(
        "/api/v1/discipline/evaluate/batch",
        json={"items": [_candidate(), _candidate(stock_code="000001", client_key="000001-2")]},
    )
    assert batch.status_code == 200, batch.text
    assert [item["client_key"] for item in batch.json()["items"]] == ["600519-1", "000001-2"]

    created = client.post("/api/v1/discipline/plans", json=_candidate()).json()["plan"]
    plan_id = created["id"]
    assert client.patch(f"/api/v1/discipline/plans/{plan_id}", json={"status": "armed"}).status_code == 200
    assert client.patch(
        f"/api/v1/discipline/plans/{plan_id}",
        json={"status": "open", "fill_price": 10},
    ).status_code == 200

    context = client.get("/api/v1/discipline/context", params={"stock_code": "600519"})
    assert context.status_code == 200, context.text
    payload = context.json()
    assert payload["active_plan"]["id"] == plan_id
    assert payload["risk_state"]["open_positions"] == 1
    assert payload["risk_state"]["daily_new_positions"] == 1


def test_trading_agent_source_snapshot_is_preserved_in_contract(client) -> None:
    assert client.put("/api/v1/discipline/profile", json=_profile()).status_code == 200
    created = client.post(
        "/api/v1/discipline/plans",
        json=_candidate(
            source_type="trading_agent",
            source_ref="agent-run-42",
            source_payload={
                "model": "trader-v1",
                "decision_type": "buy",
                "confidence": 0.86,
                "decision_matrix_snapshot": {"question_coverage": 100, "dimensions": [{"key": "technical"}]},
                "user_execution": {
                    "buy_time": "2026-07-13T09:35",
                    "position_pct": 4,
                    "final_reason": "九维证据通过且量价信号确认",
                    "take_profit": 11.2,
                    "stop_loss": 9.6,
                },
            },
        ),
    )
    assert created.status_code == 200, created.text
    metadata = created.json()["plan"]["metadata"]
    assert metadata["source_ref"] == "agent-run-42"
    assert metadata["source_payload"]["model"] == "trader-v1"
    assert metadata["source_payload"]["decision_matrix_snapshot"]["question_coverage"] == 100
    assert metadata["source_payload"]["user_execution"]["position_pct"] == 4
