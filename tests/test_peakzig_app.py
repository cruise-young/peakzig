from pathlib import Path

from fastapi.testclient import TestClient

from peakzig.app import create_app
from peakzig.core.config import Config
from peakzig.core.storage import DatabaseManager


def test_app_exposes_only_focused_feature_routes(tmp_path: Path) -> None:
    app = create_app(static_dir=tmp_path / "missing-static")
    route_paths = set(app.openapi()["paths"])

    assert "/api/v1/agent/chat" in route_paths
    assert "/api/v1/agent/chat/stream" in route_paths
    assert "/api/v1/alphasift/screen/tasks" in route_paths
    assert "/api/v1/alphasift/screen/history" in route_paths
    assert "/api/v1/opportunity-radar" in route_paths
    assert "/api/v1/system/config" in route_paths
    assert "/api/v1/system/scheduler/status" in route_paths
    assert "/api/v1/system/config/notification/test-channel" in route_paths
    assert "/api/v1/data-sources/status" in route_paths
    assert "/api/v1/data-sources/calls" in route_paths
    assert "/api/v1/discipline/analyze" in route_paths
    assert "/api/v1/discipline/risk-template" in route_paths
    assert "/api/v1/stocks/watchlist" in route_paths
    assert "/api/v1/portfolio" not in route_paths
    assert "/api/v1/backtest" not in route_paths
    assert "/api/v1/alerts" not in route_paths


def test_app_uses_peakzig_identity(tmp_path: Path) -> None:
    app = create_app(static_dir=tmp_path / "missing-static")

    assert app.title == "peakzig API"
    assert app.version == "0.1.0"


def test_app_lifespan_exposes_shared_scheduler_for_system_settings(tmp_path: Path) -> None:
    app = create_app(static_dir=tmp_path / "missing-static")

    try:
        with TestClient(app) as client:
            response = client.get("/api/v1/system/scheduler/status")

            assert response.status_code == 200
            assert app.state.system_config_service._runtime_scheduler is app.state.runtime_scheduler_service
            assert app.state.provider_call_history is not None

        assert not hasattr(app.state, "runtime_scheduler_service")
        assert not hasattr(app.state, "provider_call_history")
    finally:
        DatabaseManager.reset_instance()
        Config.reset_instance()
