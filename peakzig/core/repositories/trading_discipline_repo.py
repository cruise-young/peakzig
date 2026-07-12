"""Persistence for discipline profiles, trade contracts, and audit events."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import desc, func, select

from peakzig.core.storage import (
    DatabaseManager,
    DisciplineEventRecord,
    DisciplineProfileRecord,
    TradingRiskTemplateRecord,
    TradingRiskRequestRecord,
    TradePlanRecord,
    utc_naive_now,
)


ACTIVE_PLAN_STATUSES = frozenset({"armed", "open", "reduced"})


class TradingDisciplineRepository:
    def __init__(self, db_manager: Optional[DatabaseManager] = None):
        self.db = db_manager or DatabaseManager.get_instance()

    def get_latest_profile(self) -> Optional[DisciplineProfileRecord]:
        with self.db.get_session() as session:
            return session.execute(
                select(DisciplineProfileRecord)
                .order_by(desc(DisciplineProfileRecord.version))
                .limit(1)
            ).scalar_one_or_none()

    def get_active_profile(self, at: Optional[datetime] = None) -> Optional[DisciplineProfileRecord]:
        reference = at or utc_naive_now()
        with self.db.get_session() as session:
            return session.execute(
                select(DisciplineProfileRecord)
                .where(DisciplineProfileRecord.effective_at <= reference)
                .order_by(desc(DisciplineProfileRecord.version))
                .limit(1)
            ).scalar_one_or_none()

    def get_pending_profile(self, at: Optional[datetime] = None) -> Optional[DisciplineProfileRecord]:
        reference = at or utc_naive_now()
        with self.db.get_session() as session:
            return session.execute(
                select(DisciplineProfileRecord)
                .where(DisciplineProfileRecord.effective_at > reference)
                .order_by(DisciplineProfileRecord.effective_at.asc())
                .limit(1)
            ).scalar_one_or_none()

    def create_profile(
        self,
        *,
        version: int,
        name: str,
        settings: dict[str, Any],
        source: str,
        effective_at: datetime,
    ) -> DisciplineProfileRecord:
        with self.db.get_session() as session:
            row = DisciplineProfileRecord(
                version=version,
                name=name,
                settings_json=json.dumps(settings, ensure_ascii=False, sort_keys=True),
                source=source,
                effective_at=effective_at,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def has_user_profile(self) -> bool:
        with self.db.get_session() as session:
            count = session.execute(
                select(func.count(DisciplineProfileRecord.id)).where(DisciplineProfileRecord.source == "user")
            ).scalar() or 0
            return int(count) > 0

    def get_latest_risk_template(self) -> Optional[TradingRiskTemplateRecord]:
        with self.db.get_session() as session:
            return session.execute(
                select(TradingRiskTemplateRecord)
                .order_by(desc(TradingRiskTemplateRecord.version))
                .limit(1)
            ).scalar_one_or_none()

    def create_risk_template(
        self,
        *,
        version: int,
        name: str,
        settings: dict[str, Any],
        source: str,
    ) -> TradingRiskTemplateRecord:
        with self.db.get_session() as session:
            row = TradingRiskTemplateRecord(
                version=version,
                name=name,
                settings_json=json.dumps(settings, ensure_ascii=False, sort_keys=True),
                source=source,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def create_risk_request(self, fields: dict[str, Any]) -> TradingRiskRequestRecord:
        with self.db.get_session() as session:
            row = TradingRiskRequestRecord(**fields)
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def next_risk_request_record_sequence(self, prefix: str) -> int:
        with self.db.get_session() as session:
            record_ids = session.execute(
                select(TradingRiskRequestRecord.record_id)
                .where(TradingRiskRequestRecord.record_id.like(f"{prefix}%"))
            ).scalars().all()
        sequences = []
        for record_id in record_ids:
            suffix = str(record_id or "")[len(prefix):]
            if len(suffix) == 2 and suffix.isdigit():
                sequences.append(int(suffix))
        return max(sequences, default=0) + 1

    def get_risk_request(self, request_id: int) -> Optional[TradingRiskRequestRecord]:
        with self.db.get_session() as session:
            return session.get(TradingRiskRequestRecord, request_id)

    def get_risk_request_by_task_id(self, task_id: str) -> Optional[TradingRiskRequestRecord]:
        with self.db.get_session() as session:
            return session.execute(
                select(TradingRiskRequestRecord)
                .where(TradingRiskRequestRecord.task_id == task_id)
                .limit(1)
            ).scalar_one_or_none()

    def list_risk_requests(
        self,
        *,
        page: int = 1,
        page_size: int = 10,
    ) -> tuple[list[TradingRiskRequestRecord], int]:
        safe_page = max(1, int(page))
        safe_size = max(1, min(int(page_size), 50))
        with self.db.get_session() as session:
            total = int(session.execute(select(func.count(TradingRiskRequestRecord.id))).scalar() or 0)
            rows = list(
                session.execute(
                    select(TradingRiskRequestRecord)
                    .order_by(desc(TradingRiskRequestRecord.created_at), desc(TradingRiskRequestRecord.id))
                    .offset((safe_page - 1) * safe_size)
                    .limit(safe_size)
                ).scalars().all()
            )
        return rows, total

    def update_risk_request(
        self,
        request_id: int,
        fields: dict[str, Any],
    ) -> Optional[TradingRiskRequestRecord]:
        with self.db.get_session() as session:
            row = session.get(TradingRiskRequestRecord, request_id)
            if row is None:
                return None
            for key, value in fields.items():
                setattr(row, key, value)
            row.updated_at = utc_naive_now()
            session.commit()
            session.refresh(row)
            return row

    def complete_risk_request_if_active(
        self,
        request_id: int,
        fields: dict[str, Any],
    ) -> Optional[TradingRiskRequestRecord]:
        """Persist completion unless cancellation won the lifecycle race."""
        with self.db.get_session() as session:
            row = session.get(TradingRiskRequestRecord, request_id)
            if row is None:
                return None
            if row.status in {"cancel_requested", "cancelled", "interrupted"}:
                return row
            for key, value in fields.items():
                setattr(row, key, value)
            row.updated_at = utc_naive_now()
            session.commit()
            session.refresh(row)
            return row

    def create_plan(self, fields: dict[str, Any]) -> TradePlanRecord:
        with self.db.get_session() as session:
            row = TradePlanRecord(**fields)
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def get_plan(self, plan_id: int) -> Optional[TradePlanRecord]:
        with self.db.get_session() as session:
            return session.get(TradePlanRecord, plan_id)

    def list_plans(
        self,
        *,
        status: Optional[str] = None,
        stock_code: Optional[str] = None,
        limit: int = 50,
    ) -> list[TradePlanRecord]:
        query = select(TradePlanRecord)
        if status:
            query = query.where(TradePlanRecord.status == status)
        if stock_code:
            query = query.where(TradePlanRecord.stock_code == stock_code)
        query = query.order_by(desc(TradePlanRecord.created_at)).limit(max(1, min(int(limit), 200)))
        with self.db.get_session() as session:
            return list(session.execute(query).scalars().all())

    def update_plan(self, plan_id: int, fields: dict[str, Any]) -> Optional[TradePlanRecord]:
        with self.db.get_session() as session:
            row = session.get(TradePlanRecord, plan_id)
            if row is None:
                return None
            for key, value in fields.items():
                setattr(row, key, value)
            row.updated_at = utc_naive_now()
            session.commit()
            session.refresh(row)
            return row

    def add_event(
        self,
        *,
        plan_id: Optional[int],
        event_type: str,
        payload: Optional[dict[str, Any]] = None,
        violation_code: Optional[str] = None,
    ) -> DisciplineEventRecord:
        with self.db.get_session() as session:
            row = DisciplineEventRecord(
                plan_id=plan_id,
                event_type=event_type,
                violation_code=violation_code,
                payload_json=json.dumps(payload, ensure_ascii=False, sort_keys=True) if payload else None,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def active_exposure(self, *, sector: Optional[str] = None) -> tuple[float, float, int]:
        with self.db.get_session() as session:
            rows = list(
                session.execute(
                    select(TradePlanRecord).where(TradePlanRecord.status.in_(ACTIVE_PLAN_STATUSES))
                ).scalars().all()
            )
        total = sum(float(row.allowed_position_pct or 0.0) for row in rows)
        sector_total = sum(
            float(row.allowed_position_pct or 0.0)
            for row in rows
            if sector and row.sector == sector
        )
        return total, sector_total, len(rows)

    def execution_metrics(self, now: Optional[datetime] = None) -> dict[str, float | int]:
        reference = now or utc_naive_now()
        day_start = reference.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = day_start - timedelta(days=day_start.weekday())
        with self.db.get_session() as session:
            rows = list(
                session.execute(
                    select(DisciplineEventRecord)
                    .where(DisciplineEventRecord.created_at >= week_start)
                    .order_by(DisciplineEventRecord.created_at.asc())
                ).scalars().all()
            )

        daily_new = 0
        daily_r = 0.0
        weekly_r = 0.0
        cumulative_r = 0.0
        peak_r = 0.0
        max_drawdown_r = 0.0
        for row in rows:
            payload = self._json_object(row.payload_json)
            if row.event_type == "opened" and row.created_at >= day_start:
                daily_new += 1
            if row.event_type != "closed":
                continue
            realized_r = self._float_or_zero(payload.get("realized_r"))
            weekly_r += realized_r
            if row.created_at >= day_start:
                daily_r += realized_r
            cumulative_r += realized_r
            peak_r = max(peak_r, cumulative_r)
            max_drawdown_r = max(max_drawdown_r, peak_r - cumulative_r)
        return {
            "daily_new_positions": daily_new,
            "daily_realized_r": round(daily_r, 4),
            "weekly_realized_r": round(weekly_r, 4),
            "drawdown_r": round(max_drawdown_r, 4),
        }

    def summary_counts(self) -> dict[str, int]:
        with self.db.get_session() as session:
            plan_rows = session.execute(
                select(TradePlanRecord.status, func.count(TradePlanRecord.id)).group_by(TradePlanRecord.status)
            ).all()
            violation_count = session.execute(
                select(func.count(DisciplineEventRecord.id)).where(DisciplineEventRecord.violation_code.is_not(None))
            ).scalar() or 0
        result = {str(status): int(count) for status, count in plan_rows}
        result["violations"] = int(violation_count)
        return result

    @staticmethod
    def _json_object(value: Optional[str]) -> dict[str, Any]:
        if not value:
            return {}
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _float_or_zero(value: Any) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return 0.0
        return parsed if parsed == parsed else 0.0
