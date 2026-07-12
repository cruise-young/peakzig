from __future__ import annotations

from datetime import datetime

import pytest

from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository
from peakzig.core.services.task_queue import TaskInfo, TaskStatus
from peakzig.core.services.trading_risk_request_service import TradingRiskRequestService
from peakzig.core.storage import DatabaseManager


class FakeTaskQueue:
    def __init__(self):
        self.tasks = {}
        self.runners = {}

    def submit_background_task(self, run_task, **kwargs):
        task = TaskInfo(
            task_id=kwargs["task_id"],
            trace_id=kwargs["trace_id"],
            stock_code=kwargs["stock_code"],
            report_type=kwargs["report_type"],
            message=kwargs["message"],
        )
        self.tasks[task.task_id] = task
        self.runners[task.task_id] = run_task
        return task

    def run(self, task_id):
        self.tasks[task_id].status = TaskStatus.PROCESSING
        return self.runners[task_id]()

    def update_task_progress(self, task_id, progress, message):
        task = self.tasks.get(task_id)
        if task:
            task.progress = progress
            task.message = message
        return task

    def get_task(self, task_id):
        return self.tasks.get(task_id)

    def cancel_task(self, task_id):
        task = self.tasks.get(task_id)
        if task:
            task.status = TaskStatus.CANCEL_REQUESTED
            task.message = "已请求终止"
        return task


class FakeRiskService:
    def analyze(self, **kwargs):
        kwargs["progress_callback"](30, "正在获取行情")
        kwargs["progress_callback"](90, "正在生成风控结论")
        return {
            "query_id": kwargs["query_id"],
            "trace_id": kwargs["trace_id"],
            "stock_code": kwargs["stock_code"],
            "stock_name": "测试标的",
            "decision": {"verdict": "wait", "score": 47.8, "can_buy": False},
            "research_fusion": {
                "source_status": "legacy_fallback",
                "coverage": 17.0,
                "model_dimension_count": 0,
                "enabled_dimension_count": 9,
            },
            "decision_sources": {
                "query_id": kwargs["query_id"],
                "trace_id": kwargs["trace_id"],
                "model_used": "codex_cli",
                "source_status": "legacy_fallback",
                "data_sources": [{"data_point": "收盘价", "value": "1", "source": "test", "date": "2026-07-11"}],
            },
        }


@pytest.fixture()
def request_service(tmp_path):
    DatabaseManager.reset_instance()
    db = DatabaseManager(db_url=f"sqlite:///{tmp_path / 'risk-requests.db'}")
    queue = FakeTaskQueue()
    ids = iter(f"task-{index}" for index in range(1, 100))
    service = TradingRiskRequestService(
        repository=TradingDisciplineRepository(db),
        risk_service_factory=FakeRiskService,
        task_queue=queue,
        task_id_factory=lambda: next(ids),
        now_provider=lambda: datetime(2026, 7, 11, 10, 0, 0),
    )
    try:
        yield service, queue
    finally:
        DatabaseManager.reset_instance()


def test_request_lifecycle_persists_progress_result_and_sources(request_service):
    service, queue = request_service
    submitted = service.submit(
        stock_code="512480",
        sector="半导体",
        holding_period="swing",
        emotion_state="neutral",
    )
    assert submitted["status"] == "pending"
    assert submitted["progress"] == 0

    queue.run(submitted["task_id"])
    detail = service.get(submitted["id"])
    assert detail["status"] == "completed"
    assert detail["progress"] == 100
    assert detail["decision_verdict"] == "wait"
    assert detail["decision_score"] == 47.8
    assert detail["source_status"] == "legacy_fallback"
    assert detail["decision_sources"]["model_used"] == "codex_cli"
    assert detail["result"]["research_fusion"]["model_dimension_count"] == 0


def test_completed_request_can_be_marked_executed(request_service):
    service, queue = request_service
    submitted = service.submit(
        stock_code="512480",
        sector="半导体",
        holding_period="swing",
        emotion_state="neutral",
    )
    queue.run(submitted["task_id"])

    executed = service.mark_executed(submitted["id"], plan_id=42)

    assert executed["status"] == "executed"
    assert executed["progress"] == 100
    assert executed["progress_message"] == "交易计划 #42 已执行"
    assert service.cancel(submitted["id"])["status"] == "executed"


def test_request_list_is_paginated_at_ten_items(request_service):
    service, _queue = request_service
    for index in range(12):
        service.submit(
            stock_code=f"{index:06d}",
            sector=None,
            holding_period="5d",
            emotion_state="calm",
        )

    first = service.list(page=1, page_size=10)
    second = service.list(page=2, page_size=10)
    assert first["total"] == 12
    assert first["pages"] == 2
    assert len(first["items"]) == 10
    assert len(second["items"]) == 2


def test_record_id_uses_stock_timestamp_and_two_digit_sequence(request_service):
    service, _queue = request_service
    first = service.submit(
        stock_code="600519",
        sector="白酒",
        holding_period="swing",
        emotion_state="neutral",
    )
    second = service.submit(
        stock_code="600519",
        sector="白酒",
        holding_period="swing",
        emotion_state="neutral",
    )

    assert first["record_id"] == "6005192026071110000001"
    assert second["record_id"] == "6005192026071110000002"


def test_running_request_can_be_cancelled(request_service):
    service, queue = request_service
    submitted = service.submit(
        stock_code="600519",
        sector="白酒",
        holding_period="10d",
        emotion_state="anxious",
    )
    queue.tasks[submitted["task_id"]].status = TaskStatus.PROCESSING

    cancelled = service.cancel(submitted["id"])
    assert cancelled["status"] == "cancel_requested"
    assert "等待当前步骤退出" in cancelled["progress_message"]


def test_orphaned_processing_request_is_reconciled_after_restart(request_service):
    service, _queue = request_service
    row = service.repo.create_risk_request({
        "task_id": "missing-after-restart",
        "query_id": "missing-after-restart",
        "trace_id": "missing-after-restart",
        "stock_code": "600519",
        "holding_period": "swing",
        "emotion_state": "neutral",
        "status": "processing",
        "progress": 48,
        "progress_message": "正在分析",
        "request_json": "{}",
    })

    detail = service.get(row.id)

    assert detail["status"] == "interrupted"
    assert "服务已重启" in detail["progress_message"]


def test_completion_does_not_overwrite_cancel_requested_status(request_service):
    service, _queue = request_service
    submitted = service.submit(
        stock_code="600519",
        sector="白酒",
        holding_period="swing",
        emotion_state="neutral",
    )
    service.repo.update_risk_request(submitted["id"], {"status": "cancel_requested"})

    row = service.repo.complete_risk_request_if_active(
        submitted["id"],
        {"status": "completed", "progress": 100, "progress_message": "完成"},
    )

    assert row is not None
    assert row.status == "cancel_requested"
