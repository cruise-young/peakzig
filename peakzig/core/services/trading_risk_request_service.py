"""Durable async request lifecycle for pre-trade risk decisions."""

from __future__ import annotations

import json
import math
import uuid
from datetime import datetime
from typing import Any, Callable, Optional

from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository
from peakzig.core.services.task_cancellation import TaskCancellationRequested
from peakzig.core.services.task_queue import AnalysisTaskQueue, TaskStatus, get_task_queue
from peakzig.core.services.trading_risk_analysis_service import TradingRiskAnalysisService
from peakzig.core.storage import TradingRiskRequestRecord, utc_naive_now


TERMINAL_STATUSES = frozenset({"completed", "executed", "failed", "cancelled", "interrupted"})


class TradingRiskRequestNotFoundError(LookupError):
    """Raised when a durable risk request cannot be found."""


class TradingRiskRequestService:
    def __init__(
        self,
        *,
        repository: Optional[TradingDisciplineRepository] = None,
        risk_service_factory: Optional[Callable[[], TradingRiskAnalysisService]] = None,
        task_queue: Optional[AnalysisTaskQueue] = None,
        now_provider: Optional[Callable[[], datetime]] = None,
        task_id_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        self.repo = repository or TradingDisciplineRepository()
        self.risk_service_factory = risk_service_factory or TradingRiskAnalysisService
        self.task_queue = task_queue or get_task_queue()
        self.now_provider = now_provider or utc_naive_now
        self.task_id_factory = task_id_factory or (lambda: uuid.uuid4().hex)

    def submit(
        self,
        *,
        stock_code: str,
        sector: Optional[str],
        holding_period: str,
        emotion_state: str,
    ) -> dict[str, Any]:
        task_id = self.task_id_factory()
        request_payload = {
            "stock_code": stock_code,
            "sector": sector,
            "holding_period": holding_period,
            "emotion_state": emotion_state,
        }
        created_at = self.now_provider()
        row = self.repo.create_risk_request({
            "record_id": self._next_record_id(stock_code, created_at),
            "task_id": task_id,
            "query_id": task_id,
            "trace_id": task_id,
            "stock_code": stock_code,
            "sector": sector,
            "holding_period": holding_period,
            "emotion_state": emotion_state,
            "status": "pending",
            "progress": 0,
            "progress_message": "风控请求已进入队列",
            "request_json": self._json_dump(request_payload),
            "created_at": created_at,
        })

        try:
            self.task_queue.submit_background_task(
                lambda: self._run_request(row.id, task_id, request_payload),
                stock_code=stock_code,
                report_type="trading_risk",
                message="风控请求已进入队列",
                task_id=task_id,
                trace_id=task_id,
            )
        except Exception as exc:
            self.repo.update_risk_request(row.id, {
                "status": "failed",
                "progress_message": "风控任务提交失败",
                "error_message": str(exc)[:1000],
                "completed_at": self.now_provider(),
            })
            raise RuntimeError(str(exc)) from exc

        current = self.repo.get_risk_request(row.id)
        return self._serialize(current or row, include_result=False)

    def execute_inline(
        self,
        *,
        stock_code: str,
        sector: Optional[str],
        holding_period: str,
        emotion_state: str,
    ) -> dict[str, Any]:
        """Run the legacy synchronous endpoint while preserving the same audit record."""
        task_id = self.task_id_factory()
        request_payload = {
            "stock_code": stock_code,
            "sector": sector,
            "holding_period": holding_period,
            "emotion_state": emotion_state,
        }
        created_at = self.now_provider()
        row = self.repo.create_risk_request({
            "record_id": self._next_record_id(stock_code, created_at),
            "task_id": task_id,
            "query_id": task_id,
            "trace_id": task_id,
            "stock_code": stock_code,
            "sector": sector,
            "holding_period": holding_period,
            "emotion_state": emotion_state,
            "status": "pending",
            "progress": 0,
            "progress_message": "同步风控请求已开始",
            "request_json": self._json_dump(request_payload),
            "created_at": created_at,
        })
        return self._run_request(row.id, task_id, request_payload)

    def _run_request(
        self,
        request_id: int,
        task_id: str,
        request_payload: dict[str, Any],
    ) -> dict[str, Any]:
        self.repo.update_risk_request(request_id, {
            "status": "processing",
            "progress": 2,
            "progress_message": "正在启动风控分析",
            "started_at": self.now_provider(),
        })

        def progress_callback(progress: int, message: str) -> None:
            self._raise_if_cancelled(task_id)
            next_progress = max(1, min(99, int(progress)))
            self.task_queue.update_task_progress(task_id, next_progress, message)
            self.repo.update_risk_request(request_id, {
                "status": "processing",
                "progress": next_progress,
                "progress_message": message,
            })
            self._raise_if_cancelled(task_id)

        try:
            result = self.risk_service_factory().analyze(
                stock_code=request_payload["stock_code"],
                sector=request_payload.get("sector"),
                holding_period=request_payload["holding_period"],
                emotion_state=request_payload["emotion_state"],
                query_id=task_id,
                trace_id=task_id,
                progress_callback=progress_callback,
            )
            self._raise_if_cancelled(task_id)
        except TaskCancellationRequested:
            self.repo.update_risk_request(request_id, {
                "status": "cancelled",
                "progress_message": "风控请求已中断",
                "completed_at": self.now_provider(),
                "error_message": None,
            })
            raise
        except Exception as exc:
            task = self.task_queue.get_task(task_id)
            cancelled = bool(task and task.status in {TaskStatus.CANCEL_REQUESTED, TaskStatus.CANCELLED})
            self.repo.update_risk_request(request_id, {
                "status": "cancelled" if cancelled else "failed",
                "progress_message": "风控请求已中断" if cancelled else "风控分析失败",
                "error_message": None if cancelled else str(exc)[:1000],
                "completed_at": self.now_provider(),
            })
            if cancelled:
                raise TaskCancellationRequested("用户请求终止风控分析") from exc
            raise

        decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
        research = result.get("research_fusion") if isinstance(result.get("research_fusion"), dict) else {}
        sources = result.get("decision_sources") if isinstance(result.get("decision_sources"), dict) else {}
        completed = self.repo.complete_risk_request_if_active(request_id, {
            "query_id": result.get("query_id") or task_id,
            "trace_id": result.get("trace_id") or task_id,
            "stock_name": result.get("stock_name"),
            "status": "completed",
            "progress": 100,
            "progress_message": "风控决策已完成",
            "decision_verdict": decision.get("verdict"),
            "decision_score": decision.get("score"),
            "can_buy": decision.get("can_buy"),
            "source_status": research.get("source_status"),
            "research_coverage": research.get("coverage"),
            "model_dimension_count": research.get("model_dimension_count"),
            "enabled_dimension_count": research.get("enabled_dimension_count"),
            "model_used": sources.get("model_used"),
            "result_json": self._json_dump(result),
            "source_json": self._json_dump(sources),
            "error_message": None,
            "completed_at": self.now_provider(),
        })
        if completed is None:
            raise RuntimeError(f"风控请求记录 {request_id} 丢失")
        if completed.status in {"cancel_requested", "cancelled", "interrupted"}:
            self.repo.update_risk_request(request_id, {
                "status": "cancelled" if completed.status != "interrupted" else "interrupted",
                "progress_message": "风控请求已中断" if completed.status != "interrupted" else "服务中断，任务未完成",
                "completed_at": self.now_provider(),
            })
            raise TaskCancellationRequested("用户请求终止风控分析")
        return result

    def get(self, request_id: int) -> dict[str, Any]:
        row = self.repo.get_risk_request(request_id)
        if row is None:
            raise TradingRiskRequestNotFoundError(f"风控请求 {request_id} 不存在")
        row = self._reconcile_runtime_status(row)
        return self._serialize(row, include_result=True)

    def list(self, *, page: int = 1, page_size: int = 10) -> dict[str, Any]:
        rows, total = self.repo.list_risk_requests(page=page, page_size=page_size)
        rows = [self._reconcile_runtime_status(row) for row in rows]
        safe_size = max(1, min(int(page_size), 50))
        return {
            "items": [self._serialize(row, include_result=False) for row in rows],
            "total": total,
            "page": max(1, int(page)),
            "page_size": safe_size,
            "pages": max(1, math.ceil(total / safe_size)) if total else 0,
        }

    def mark_executed(self, request_id: int, *, plan_id: int) -> dict[str, Any]:
        row = self.repo.get_risk_request(request_id)
        if row is None:
            raise TradingRiskRequestNotFoundError(f"风控请求 {request_id} 不存在")
        if row.status not in {"completed", "executed"}:
            raise ValueError(f"风控请求 {request_id} 尚未完成，不能标记为已执行")
        updated = self.repo.update_risk_request(request_id, {
            "status": "executed",
            "progress": 100,
            "progress_message": f"交易计划 #{plan_id} 已执行",
        })
        return self._serialize(updated or row, include_result=True)

    def _reconcile_runtime_status(self, row: TradingRiskRequestRecord) -> TradingRiskRequestRecord:
        if row.status not in {"pending", "processing", "cancel_requested"}:
            return row
        task = self.task_queue.get_task(row.task_id)
        if task is None:
            return self.repo.update_risk_request(row.id, {
                "status": "interrupted",
                "progress_message": "服务已重启，原风控任务未完成",
                "completed_at": self.now_provider(),
            }) or row
        status = task.status.value if isinstance(task.status, TaskStatus) else str(task.status)
        if status not in {"failed", "cancelled", "interrupted"}:
            return row
        messages = {
            "failed": task.error or "风控分析失败",
            "cancelled": "风控请求已中断",
            "interrupted": "服务已重启，原风控任务未完成",
        }
        return self.repo.update_risk_request(row.id, {
            "status": status,
            "progress_message": messages[status],
            "error_message": task.error if status == "failed" else None,
            "completed_at": self.now_provider(),
        }) or row

    def cancel(self, request_id: int) -> dict[str, Any]:
        row = self.repo.get_risk_request(request_id)
        if row is None:
            raise TradingRiskRequestNotFoundError(f"风控请求 {request_id} 不存在")
        if row.status in TERMINAL_STATUSES:
            return self._serialize(row, include_result=True)

        task = self.task_queue.cancel_task(row.task_id)
        next_status = "cancel_requested"
        message = "已请求中断，等待当前步骤退出"
        completed_at = None
        if task is None or task.status == TaskStatus.CANCELLED:
            next_status = "cancelled"
            message = "风控请求已中断"
            completed_at = self.now_provider()
        updated = self.repo.update_risk_request(request_id, {
            "status": next_status,
            "progress_message": message,
            "completed_at": completed_at,
        })
        return self._serialize(updated or row, include_result=True)

    def _raise_if_cancelled(self, task_id: str) -> None:
        task = self.task_queue.get_task(task_id)
        if task and task.status in {TaskStatus.CANCEL_REQUESTED, TaskStatus.CANCELLED}:
            raise TaskCancellationRequested("用户请求终止风控分析")

    @classmethod
    def _serialize(cls, row: TradingRiskRequestRecord, *, include_result: bool) -> dict[str, Any]:
        return {
            "id": int(row.id),
            "record_id": row.record_id or cls._fallback_record_id(row),
            "task_id": row.task_id,
            "query_id": row.query_id,
            "trace_id": row.trace_id,
            "stock_code": row.stock_code,
            "stock_name": row.stock_name,
            "sector": row.sector,
            "holding_period": row.holding_period,
            "emotion_state": row.emotion_state,
            "status": row.status,
            "progress": int(row.progress or 0),
            "progress_message": row.progress_message,
            "decision_verdict": row.decision_verdict,
            "decision_score": row.decision_score,
            "can_buy": row.can_buy,
            "source_status": row.source_status,
            "research_coverage": row.research_coverage,
            "model_dimension_count": row.model_dimension_count,
            "enabled_dimension_count": row.enabled_dimension_count,
            "model_used": row.model_used,
            "request": cls._json_load(row.request_json),
            "result": cls._json_load(row.result_json) if include_result else None,
            "decision_sources": cls._json_load(row.source_json),
            "error_message": row.error_message,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _next_record_id(self, stock_code: str, created_at: datetime) -> str:
        normalized_code = "".join(char for char in str(stock_code) if char.isalnum()) or "UNKNOWN"
        prefix = f"{normalized_code}{created_at.strftime('%Y%m%d%H%M%S')}"
        sequence = self.repo.next_risk_request_record_sequence(prefix)
        if sequence > 99:
            raise RuntimeError(f"同一秒内风控请求超过两位序号容量: {prefix}")
        return f"{prefix}{sequence:02d}"

    @staticmethod
    def _fallback_record_id(row: TradingRiskRequestRecord) -> str:
        created_at = row.created_at or utc_naive_now()
        stock_code = "".join(char for char in str(row.stock_code or "UNKNOWN") if char.isalnum()) or "UNKNOWN"
        return f"{stock_code}{created_at.strftime('%Y%m%d%H%M%S')}{int(row.id or 0) % 100:02d}"

    @staticmethod
    def _json_dump(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)

    @staticmethod
    def _json_load(value: Optional[str]) -> Any:
        if not value:
            return None
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return None
