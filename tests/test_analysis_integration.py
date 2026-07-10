# -*- coding: utf-8 -*-
"""
===================================
Analysis Integration Tests
===================================

Covers:
- API endpoint /analyze
- Name resolution to code
- Task queue submission
- Metadata persistence (original_query, selection_source)
"""

import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from peakzig.api.app import create_app
from peakzig.core.services.task_queue import AnalysisTaskQueue, TaskStatus
from peakzig.core.config import Config
import peakzig.core.auth as auth

@pytest.fixture
def client():
    app = create_app()
    return TestClient(app)


@pytest.fixture(autouse=True)
def disable_auth():
    """Keep analysis integration tests independent from local auth env state."""
    auth._auth_enabled = None
    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False), \
         patch("peakzig.core.auth.is_auth_enabled", return_value=False):
        yield
    auth._auth_enabled = None

@pytest.fixture
def mock_task_queue():
    with patch("peakzig.api.v1.endpoints.analysis.get_task_queue") as mock_get:
        queue = MagicMock(spec=AnalysisTaskQueue)
        mock_get.return_value = queue
        yield queue

class TestAnalysisIntegration:
    """End-to-end integration tests for the analysis flow."""

    def test_trigger_analysis_flow_manual_name(self, client, mock_task_queue):
        """Test flow: User enters stock name -> resolved to code -> task submitted."""
        # Setup mock behavior
        mock_task_queue.submit_tasks_batch.return_value = (
            [MagicMock(task_id="test_task_123", stock_code="600519", analysis_phase="auto")],
            []
        )

        # Trigger analysis with a stock name
        response = client.post(
            "/api/v1/analysis/analyze",
            json={
                "stock_code": "贵州茅台",
                "async_mode": True,
                "original_query": "贵州茅台",
                "selection_source": "manual"
            }
        )

        assert response.status_code == 202
        data = response.json()
        assert data["task_id"] == "test_task_123"
        assert data["status"] == "pending"

        # Verify task queue received the correct resolved code and metadata.
        # Use call_args so this integration test stays focused on analysis flow
        # semantics even if the queue API gains orthogonal optional flags.
        mock_task_queue.submit_tasks_batch.assert_called_once()
        _, kwargs = mock_task_queue.submit_tasks_batch.call_args
        assert kwargs["stock_codes"] == ["600519"]
        assert kwargs["stock_name"] is None
        assert kwargs["original_query"] == "贵州茅台"
        assert kwargs["selection_source"] == "manual"
        assert kwargs["report_type"] == "detailed"
        assert kwargs["analysis_phase"] == "auto"
        assert kwargs["force_refresh"] is False
        assert kwargs["notify"] is True

    def test_trigger_analysis_batch_deduplication(self, client, mock_task_queue):
        """Test de-duplication across different formats (600519 and 600519.SH)."""
        mock_task_queue.submit_tasks_batch.return_value = ([], [])

        client.post(
            "/api/v1/analysis/analyze",
            json={
                "stock_codes": ["600519", "600519.SH"],
                "async_mode": True
            }
        )

        # Should only submit once after de-duplication
        mock_task_queue.submit_tasks_batch.assert_called_once()
        args, kwargs = mock_task_queue.submit_tasks_batch.call_args
        assert len(kwargs["stock_codes"]) == 1
        assert kwargs["stock_codes"] == ["600519"]
        assert kwargs["analysis_phase"] == "auto"

    def test_trigger_analysis_dos_protection(self, client):
        """Test that excessive stock codes are rejected."""
        too_many_codes = [f"{i:06d}" for i in range(101)]
        response = client.post(
            "/api/v1/analysis/analyze",
            json={
                "stock_codes": too_many_codes,
                "async_mode": True
            }
        )

        assert response.status_code == 400
        assert "最多支持" in response.json()["message"]

    def test_trigger_analysis_metadata_isolation_in_batch(self, client, mock_task_queue):
        """Test that single-stock metadata isn't applied to batch tasks."""
        mock_task_queue.submit_tasks_batch.return_value = ([], [])

        client.post(
            "/api/v1/analysis/analyze",
            json={
                "stock_codes": ["600519", "000001"],
                "stock_name": "贵州茅台",
                "original_query": "茅台",
                "async_mode": True
            }
        )

        # Batch request: metadata should be None
        mock_task_queue.submit_tasks_batch.assert_called_once()
        args, kwargs = mock_task_queue.submit_tasks_batch.call_args
        assert kwargs["stock_name"] is None
        assert kwargs["original_query"] is None
        assert kwargs["selection_source"] is None
        assert kwargs["analysis_phase"] == "auto"

    def test_trigger_analysis_explicit_analysis_phase(self, client, mock_task_queue):
        """Explicit analysis_phase is passed through to the task queue."""
        mock_task_queue.submit_tasks_batch.return_value = (
            [MagicMock(task_id="test_task_phase", stock_code="600519", analysis_phase="intraday")],
            []
        )

        response = client.post(
            "/api/v1/analysis/analyze",
            json={
                "stock_code": "600519",
                "async_mode": True,
                "analysis_phase": "intraday",
            },
        )

        assert response.status_code == 202
        assert response.json()["analysis_phase"] == "intraday"
        mock_task_queue.submit_tasks_batch.assert_called_once()
        _, kwargs = mock_task_queue.submit_tasks_batch.call_args
        assert kwargs["analysis_phase"] == "intraday"

    def test_cancel_analysis_task_returns_updated_task(self, client, mock_task_queue):
        """Cancel endpoint returns the queue task snapshot."""
        mock_task_queue.cancel_task.return_value = MagicMock(
            task_id="task_cancel_123",
            trace_id="trace_cancel_123",
            stock_code="600519",
            stock_name="贵州茅台",
            status=TaskStatus.CANCEL_REQUESTED,
            progress=42,
            message="已请求终止，等待当前步骤退出",
            report_type="detailed",
            created_at=datetime(2026, 3, 18, 8, 0, 0),
            started_at=datetime(2026, 3, 18, 8, 0, 5),
            completed_at=None,
            error=None,
            original_query=None,
            selection_source=None,
            analysis_phase="auto",
            skills=[],
        )

        response = client.post("/api/v1/analysis/tasks/task_cancel_123/cancel")

        assert response.status_code == 200
        data = response.json()
        assert data["task_id"] == "task_cancel_123"
        assert data["status"] == "cancel_requested"
        assert data["message"] == "已请求终止，等待当前步骤退出"
        mock_task_queue.cancel_task.assert_called_once_with("task_cancel_123")
