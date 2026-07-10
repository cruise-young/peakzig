# -*- coding: utf-8 -*-
"""Task cancellation state-machine tests."""

from __future__ import annotations

import unittest

from peakzig.core.services.task_queue import (
    AnalysisTaskQueue,
    TaskInfo,
    TaskStatus,
    _dedupe_stock_code_key,
)


class _FakeFuture:
    def __init__(self, cancel_result: bool) -> None:
        self.cancel_result = cancel_result
        self.cancel_called = False

    def cancel(self) -> bool:
        self.cancel_called = True
        return self.cancel_result


class TaskQueueCancelTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._original_queue_instance = AnalysisTaskQueue._instance
        AnalysisTaskQueue._instance = None

    def tearDown(self) -> None:
        queue = AnalysisTaskQueue._instance
        if queue is not None:
            queue.shutdown()
        AnalysisTaskQueue._instance = self._original_queue_instance

    def test_cancel_pending_task_removes_it_from_inflight_guard(self) -> None:
        queue = AnalysisTaskQueue(max_workers=1)
        task = TaskInfo(
            task_id="task-pending",
            stock_code="600519",
            status=TaskStatus.PENDING,
            progress=0,
        )
        fake_future = _FakeFuture(cancel_result=True)

        with queue._data_lock:
            queue._tasks[task.task_id] = task
            queue._analyzing_stocks[_dedupe_stock_code_key(task.stock_code)] = task.task_id
            queue._futures[task.task_id] = fake_future  # type: ignore[assignment]

        cancelled = queue.cancel_task(task.task_id)

        self.assertIsNotNone(cancelled)
        assert cancelled is not None
        self.assertTrue(fake_future.cancel_called)
        self.assertEqual(cancelled.status, TaskStatus.CANCELLED)
        self.assertFalse(queue.is_analyzing(task.stock_code))

    def test_cancel_running_task_waits_for_cooperative_finish(self) -> None:
        queue = AnalysisTaskQueue(max_workers=1)
        task = TaskInfo(
            task_id="task-running",
            stock_code="600519",
            status=TaskStatus.PROCESSING,
            progress=48,
        )
        fake_future = _FakeFuture(cancel_result=False)

        with queue._data_lock:
            queue._tasks[task.task_id] = task
            queue._analyzing_stocks[_dedupe_stock_code_key(task.stock_code)] = task.task_id
            queue._futures[task.task_id] = fake_future  # type: ignore[assignment]

        requested = queue.cancel_task(task.task_id)

        self.assertIsNotNone(requested)
        assert requested is not None
        self.assertEqual(requested.status, TaskStatus.CANCEL_REQUESTED)
        self.assertTrue(queue.is_analyzing(task.stock_code))

        cancelled = queue._finish_cancelled_task_if_requested(task.task_id)

        self.assertIsNotNone(cancelled)
        assert cancelled is not None
        self.assertEqual(cancelled.status, TaskStatus.CANCELLED)
        self.assertFalse(queue.is_analyzing(task.stock_code))


if __name__ == "__main__":
    unittest.main()

