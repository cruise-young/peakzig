# -*- coding: utf-8 -*-
"""Asynchronous persistence for sanitized data-provider call outcomes."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Mapping
from typing import Any, Optional

from peakzig.core.config import get_config
from peakzig.core.services.run_diagnostics import ProviderRun
from peakzig.core.storage import DatabaseManager

logger = logging.getLogger(__name__)

_STOP = object()


class ProviderCallHistoryRecorder:
    """Write provider outcomes off the request thread through a bounded queue."""

    def __init__(
        self,
        database: Optional[DatabaseManager] = None,
        *,
        max_queue_size: int = 1000,
    ) -> None:
        self._database = database or DatabaseManager.get_instance()
        self._queue: queue.Queue[object] = queue.Queue(maxsize=max(10, max_queue_size))
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._dropped_records = 0

    @property
    def dropped_records(self) -> int:
        return self._dropped_records

    def start(self) -> None:
        """Start the daemon writer once."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._run,
                name="provider-call-history",
                daemon=True,
            )
            self._thread.start()

    def record(self, provider_run: ProviderRun | Mapping[str, Any]) -> None:
        """Queue one result without blocking the caller."""
        try:
            if not get_config().data_source_call_log_enabled:
                return
            payload = provider_run.to_dict() if isinstance(provider_run, ProviderRun) else dict(provider_run)
            self._queue.put_nowait(payload)
        except queue.Full:
            self._dropped_records += 1
            if self._dropped_records == 1 or self._dropped_records % 100 == 0:
                logger.warning(
                    "Provider call history queue is full; dropped_records=%s",
                    self._dropped_records,
                )
        except Exception as exc:  # pragma: no cover - defensive fail-open guard
            logger.warning("Failed to queue provider call history: %s", exc)

    def stop(self, timeout: float = 3.0) -> None:
        """Drain queued writes and stop the worker."""
        with self._lock:
            thread = self._thread
            if thread is None:
                return
            try:
                self._queue.put(_STOP, timeout=max(0.1, timeout))
            except queue.Full:
                logger.warning("Provider call history queue did not accept shutdown marker")
                return
        thread.join(timeout=max(0.1, timeout))
        with self._lock:
            if not thread.is_alive():
                self._thread = None

    def _run(self) -> None:
        while True:
            payload = self._queue.get()
            try:
                if payload is _STOP:
                    return
                config = get_config()
                self._database.save_provider_call_record(
                    dict(payload),
                    retention_days=config.data_source_call_log_retention_days,
                    max_records=config.data_source_call_log_max_records,
                )
            except Exception as exc:  # pragma: no cover - persistence must stay fail-open
                logger.warning("Failed to persist provider call history: %s", exc)
            finally:
                self._queue.task_done()
