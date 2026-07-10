# -*- coding: utf-8 -*-
"""Restart-aware task queue persistence tests."""

from __future__ import annotations

import os
import tempfile
import unittest

from peakzig.core.services.task_queue import AnalysisTaskQueue, TaskInfo, TaskStatus
from peakzig.core.storage import DatabaseManager, TaskStateRecord


class TaskQueuePersistenceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._original_queue_instance = AnalysisTaskQueue._instance
        self._original_database_path = os.environ.get("DATABASE_PATH")
        self._temp_dir = tempfile.TemporaryDirectory()
        os.environ["DATABASE_PATH"] = os.path.join(self._temp_dir.name, "task_queue.db")
        DatabaseManager.reset_instance()
        AnalysisTaskQueue._instance = None

    def tearDown(self) -> None:
        queue = AnalysisTaskQueue._instance
        if queue is not None:
            queue.shutdown()
        AnalysisTaskQueue._instance = self._original_queue_instance
        DatabaseManager.reset_instance()
        if self._original_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._original_database_path
        self._temp_dir.cleanup()

    def test_persisted_inflight_task_is_marked_interrupted_after_restart(self) -> None:
        queue = AnalysisTaskQueue(max_workers=1, persistence_enabled=True)
        queue._persist_task_state(
            TaskInfo(
                task_id="screen-task-restart",
                trace_id="screen-task-restart",
                stock_code="alphasift_screen",
                status=TaskStatus.PROCESSING,
                progress=42,
                message="选股执行中",
                report_type="alphasift_screen",
            )
        )

        AnalysisTaskQueue._instance = None
        restarted_queue = AnalysisTaskQueue(max_workers=1, persistence_enabled=True)
        restored = restarted_queue.get_task("screen-task-restart")

        self.assertIsNotNone(restored)
        assert restored is not None
        self.assertEqual(restored.status, TaskStatus.INTERRUPTED)
        self.assertEqual(restored.report_type, "alphasift_screen")
        self.assertIn("服务重启", restored.error or "")

        with DatabaseManager.get_instance().get_session() as session:
            record = session.get(TaskStateRecord, "screen-task-restart")

        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.status, "interrupted")


if __name__ == "__main__":
    unittest.main()
