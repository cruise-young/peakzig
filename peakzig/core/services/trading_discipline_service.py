"""Deterministic trading-discipline policy, contracts, and audit workflow."""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import fields
from datetime import datetime, timedelta
from typing import Any, Optional

from peakzig.core.repositories.trading_discipline_repo import TradingDisciplineRepository
from peakzig.core.schemas.trading_discipline import (
    DisciplineEvaluation,
    DisciplineProfile,
    DisciplineRuleResult,
    RuntimeRiskState,
    TradeCandidate,
)
from peakzig.core.storage import DisciplineProfileRecord, TradePlanRecord, utc_naive_now


PROFILE_POLICY_VERSION = "trading-discipline-v1"
ACTIONABLE_ACTIONS = frozenset({"buy", "add"})
EMOTION_POSITION_MULTIPLIERS = {
    "neutral": 1.0,
    "calm": 1.0,
    "anxious": 0.75,
    "fomo": 0.5,
    "revenge": 0.0,
    "overconfident": 0.5,
    "fatigued": 0.75,
}
EMOTION_LABELS = {
    "neutral": "未选择",
    "calm": "平静",
    "anxious": "焦虑",
    "fomo": "怕错过/追涨冲动",
    "revenge": "报复性交易",
    "overconfident": "过度自信",
    "fatigued": "疲劳",
}
PLAN_STATUSES = frozenset({"validated", "blocked", "armed", "open", "reduced", "closed", "invalidated", "expired"})
VALID_TRANSITIONS = {
    "validated": frozenset({"armed", "invalidated", "expired"}),
    "armed": frozenset({"open", "invalidated", "expired"}),
    "open": frozenset({"reduced", "closed", "invalidated"}),
    "reduced": frozenset({"closed", "invalidated"}),
    "blocked": frozenset(),
    "closed": frozenset(),
    "invalidated": frozenset(),
    "expired": frozenset(),
}


class DisciplinePlanNotFoundError(ValueError):
    pass


class DisciplineViolationError(ValueError):
    def __init__(self, message: str, *, codes: Optional[list[str]] = None):
        super().__init__(message)
        self.codes = codes or []


class TradingDisciplineService:
    def __init__(self, repo: Optional[TradingDisciplineRepository] = None):
        self.repo = repo or TradingDisciplineRepository()

    def get_profile(self) -> dict[str, Any]:
        active = self._ensure_profile()
        pending = self.repo.get_pending_profile()
        return {
            "policy_version": PROFILE_POLICY_VERSION,
            "active": self._serialize_profile(active),
            "pending": self._serialize_profile(pending) if pending else None,
        }

    def update_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        current = self._ensure_profile()
        profile = self._profile_from_mapping(payload)
        latest = self.repo.get_latest_profile() or current
        first_user_profile = not self.repo.has_user_profile()
        effective_at = utc_naive_now()
        if not first_user_profile:
            current_profile = self._profile_from_record(current)
            effective_at += timedelta(hours=current_profile.config_cooldown_hours)
        row = self.repo.create_profile(
            version=int(latest.version) + 1,
            name=profile.name,
            settings=profile.as_dict(),
            source="user",
            effective_at=effective_at,
        )
        event_type = "profile_activated" if effective_at <= utc_naive_now() else "profile_scheduled"
        self.repo.add_event(
            plan_id=None,
            event_type=event_type,
            payload={"profile_version": row.version, "effective_at": row.effective_at.isoformat()},
        )
        return self.get_profile()

    def evaluate(
        self,
        candidate: TradeCandidate,
        *,
        runtime: Optional[RuntimeRiskState] = None,
        profile_record: Optional[DisciplineProfileRecord] = None,
        profile_override: Optional[DisciplineProfile] = None,
        profile_version_override: Optional[int] = None,
    ) -> DisciplineEvaluation:
        profile_row = profile_record or self._ensure_profile()
        profile = profile_override or self._profile_from_record(profile_row)
        profile_version = profile_version_override or int(profile_row.version)
        risk_state = runtime or self._runtime_state(candidate.sector)
        rules: list[DisciplineRuleResult] = []
        actionable = candidate.action.strip().lower() in ACTIONABLE_ACTIONS

        data_status = "pass"
        data_summary = "数据质量满足交易计划校验。"
        data_reason = None
        if candidate.data_quality_level in {"poor", "unknown"} and actionable:
            data_status = "block"
            data_summary = "数据质量不足，不能形成可执行买入计划。"
            data_reason = "insufficient_data_quality"
        elif candidate.confidence is None:
            data_status = "warn"
            data_summary = "缺少置信度，保留为需要人工确认的弱证据。"
            data_reason = "missing_confidence"
        rules.append(self._rule(
            "data-quality", "输入核验", "数据责任", "数据与证据", data_status, data_summary,
            reason_code=data_reason,
            input=f"质量 {candidate.data_quality_level} · 置信度 {self._fmt(candidate.confidence)}",
            output="允许进入研究计划" if data_status == "pass" else "降级或阻断",
        ))

        emotion_state = str(candidate.emotion_state or "neutral").strip().lower()
        emotion_multiplier = EMOTION_POSITION_MULTIPLIERS.get(emotion_state, 0.75)
        emotion_label = EMOTION_LABELS.get(emotion_state, emotion_state or "未选择")
        emotion_status = "pass"
        emotion_reason = None
        emotion_summary = f"当前情绪为{emotion_label}，未触发额外仓位约束。"
        if actionable and emotion_state == "revenge":
            emotion_status = "block"
            emotion_reason = "emotion_revenge_trading"
            emotion_summary = "当前属于报复性交易状态，禁止新增仓位，先结束本次决策。"
        elif actionable and emotion_multiplier < 1.0:
            emotion_status = "warn"
            emotion_reason = "emotion_position_reduced"
            emotion_summary = f"当前情绪为{emotion_label}，允许仓位按 {emotion_multiplier:.0%} 缩减。"
        rules.append(self._rule(
            "emotion-state", "行为风控", "用户责任", "情绪状态", emotion_status, emotion_summary,
            reason_code=emotion_reason,
            input=f"{emotion_label}{f' · {candidate.emotion_note}' if candidate.emotion_note else ''}",
            output="禁止开仓" if emotion_status == "block" else f"仓位系数 {emotion_multiplier:.0%}",
        ))

        missing: list[str] = []
        if actionable:
            if self._entry_price(candidate) is None:
                missing.append("入场价")
            if candidate.stop_loss is None:
                missing.append("止损")
            if candidate.target_price is None:
                missing.append("目标价")
            if not str(candidate.invalidation or "").strip():
                missing.append("失效条件")
            if not str(candidate.holding_period or "").strip():
                missing.append("持有周期")
        completeness_status = "block" if missing else ("warn" if not actionable else "pass")
        completeness_summary = (
            f"交易合同缺少：{'、'.join(missing)}。" if missing else
            "交易合同字段完整。" if actionable else "当前动作不是买入或加仓，只保留观察条件。"
        )
        rules.append(self._rule(
            "plan-completeness", "研究合同", "研究责任", "计划完整性", completeness_status, completeness_summary,
            reason_code="missing_trade_contract_fields" if missing else None,
            input=f"动作 {candidate.action}", output="形成可审计交易合同",
        ))

        entry_price = self._entry_price(candidate)
        price_errors: list[str] = []
        if actionable and entry_price is not None and candidate.stop_loss is not None and candidate.stop_loss >= entry_price:
            price_errors.append("止损必须低于入场价")
        if actionable and entry_price is not None and candidate.target_price is not None and candidate.target_price <= entry_price:
            price_errors.append("目标价必须高于入场价")
        if candidate.entry_low is not None and candidate.entry_high is not None and candidate.entry_low > candidate.entry_high:
            price_errors.append("入场区间上下界错误")
        price_status = "block" if price_errors else ("skipped" if not actionable else "pass")
        rules.append(self._rule(
            "price-structure", "价格结构", "风险责任", "点位关系", price_status,
            "；".join(price_errors) if price_errors else "止损、入场与目标价关系有效。" if actionable else "非开仓动作，无需计算价格结构。",
            reason_code="invalid_price_structure" if price_errors else None,
            input=f"止损 {self._fmt(candidate.stop_loss)} < 入场 {self._fmt(entry_price)} < 目标 {self._fmt(candidate.target_price)}",
            output="确定单位风险",
        ))

        unit_risk: Optional[float] = None
        reward_risk: Optional[float] = None
        if entry_price is not None and candidate.stop_loss is not None and candidate.stop_loss < entry_price:
            unit_risk = entry_price - candidate.stop_loss
            if candidate.target_price is not None and candidate.target_price > entry_price:
                reward_risk = (candidate.target_price - entry_price) / unit_risk
        rr_status = "skipped"
        rr_summary = "非开仓动作，无需计算盈亏比。"
        rr_reason = None
        if actionable:
            if reward_risk is None:
                rr_status = "block"
                rr_summary = "无法计算有效盈亏比。"
                rr_reason = "reward_risk_unavailable"
            elif reward_risk < profile.min_reward_risk_ratio:
                rr_status = "block"
                rr_summary = f"盈亏比 {reward_risk:.2f}:1，低于纪律下限 {profile.min_reward_risk_ratio:.2f}:1。"
                rr_reason = "reward_risk_below_minimum"
            else:
                rr_status = "pass"
                rr_summary = f"盈亏比 {reward_risk:.2f}:1，满足纪律下限。"
        rules.append(self._rule(
            "reward-risk", "收益风险", "风险责任", "盈亏比", rr_status, rr_summary,
            reason_code=rr_reason,
            input=f"最低 {profile.min_reward_risk_ratio:.2f}:1", output=self._fmt_ratio(reward_risk),
        ))

        risk_amount: Optional[float] = None
        planned_quantity: Optional[int] = None
        risk_position_pct: Optional[float] = None
        sizing_status = "skipped"
        sizing_summary = "非开仓动作，不分配风险预算。"
        sizing_reason = None
        if actionable:
            if profile.account_equity is None or profile.account_equity <= 0:
                sizing_status = "block"
                sizing_summary = "未配置账户权益，无法计算 1R 和允许数量。"
                sizing_reason = "account_equity_required"
            elif unit_risk is None or unit_risk <= 0 or entry_price is None:
                sizing_status = "block"
                sizing_summary = "单位风险无效，无法计算仓位。"
                sizing_reason = "unit_risk_invalid"
            else:
                risk_amount = profile.account_equity * profile.risk_per_trade_pct / 100.0
                lot_size = max(1, int(candidate.lot_size))
                raw_quantity = math.floor(risk_amount / unit_risk / lot_size) * lot_size
                risk_limited_quantity = max(0, int(raw_quantity))
                requested_quantity = candidate.requested_quantity
                planned_quantity = min(risk_limited_quantity, requested_quantity) if requested_quantity is not None else risk_limited_quantity
                risk_position_pct = planned_quantity * entry_price / profile.account_equity * 100.0
                if planned_quantity <= 0:
                    sizing_status = "block"
                    sizing_summary = "风险预算不足以买入一个最小交易单位。"
                    sizing_reason = "quantity_below_lot_size"
                else:
                    sizing_status = "pass"
                    request_text = f"申请 {requested_quantity} 股，" if requested_quantity is not None else ""
                    sizing_summary = f"{request_text}1R 为 {risk_amount:.2f}，允许 {planned_quantity} 股（{risk_position_pct:.2f}%）。"
        rules.append(self._rule(
            "position-sizing", "风险预算", "风险责任", "仓位计算", sizing_status, sizing_summary,
            reason_code=sizing_reason,
            input=f"单笔风险 {profile.risk_per_trade_pct:.2f}% · 每手 {max(1, int(candidate.lot_size))}",
            output=f"{planned_quantity or 0} 股" if actionable else "不分配",
        ))

        single_room = profile.max_single_position_pct
        total_room = max(0.0, profile.max_total_exposure_pct - risk_state.total_exposure_pct)
        sector_room = max(0.0, profile.max_sector_exposure_pct - risk_state.sector_exposure_pct)
        available_caps = [single_room, total_room, sector_room]
        if risk_position_pct is not None:
            available_caps.append(risk_position_pct)
        allowed_position = min(available_caps) if actionable else 0.0
        exposure_errors: list[str] = []
        if actionable and risk_state.open_positions >= profile.max_open_positions:
            exposure_errors.append("持仓数量已达上限")
        if actionable and total_room <= 0:
            exposure_errors.append("总仓位额度已用尽")
        if actionable and sector_room <= 0:
            exposure_errors.append("同题材额度已用尽")
        if actionable and candidate.is_averaging_down and not profile.allow_averaging_down:
            exposure_errors.append("纪律禁止亏损加仓")
        exposure_status = "block" if exposure_errors else ("skipped" if not actionable else "pass")
        exposure_summary = "；".join(exposure_errors) if exposure_errors else (
            f"单票、题材与总仓位约束后最多 {allowed_position:.2f}%。" if actionable else "非开仓动作，不占用组合额度。"
        )
        rules.append(self._rule(
            "portfolio-exposure", "组合约束", "组合责任", "暴露限额", exposure_status, exposure_summary,
            reason_code="portfolio_limit_reached" if exposure_errors else None,
            input=f"总仓 {risk_state.total_exposure_pct:.2f}% · 题材 {risk_state.sector_exposure_pct:.2f}% · 持仓 {risk_state.open_positions}",
            output=f"允许 {allowed_position:.2f}%",
        ))

        throttle_errors: list[str] = []
        if actionable and risk_state.daily_new_positions >= profile.max_daily_new_positions:
            throttle_errors.append("今日新开仓次数已达上限")
        if actionable and risk_state.daily_realized_r <= -profile.daily_loss_limit_r:
            throttle_errors.append("已触发单日停止线")
        if actionable and risk_state.weekly_realized_r <= -profile.weekly_loss_limit_r:
            throttle_errors.append("已触发单周停止线")
        if actionable and risk_state.drawdown_r >= profile.drawdown_lock_r:
            throttle_errors.append("已触发连续回撤锁定")
        throttle_status = "block" if throttle_errors else ("skipped" if not actionable else "pass")
        rules.append(self._rule(
            "execution-lock", "执行闸门", "执行责任", "频率与熔断", throttle_status,
            "；".join(throttle_errors) if throttle_errors else "未触发交易频率或回撤熔断。" if actionable else "观察动作不触发执行熔断。",
            reason_code="execution_lock_triggered" if throttle_errors else None,
            input=f"今日 {risk_state.daily_new_positions} 笔 · 日 {risk_state.daily_realized_r:.2f}R · 周 {risk_state.weekly_realized_r:.2f}R · 回撤 {risk_state.drawdown_r:.2f}R",
            output="允许确认" if not throttle_errors else "禁止确认",
        ))

        rules.append(self._rule(
            "audit-commitment", "审计留痕", "审计责任", "版本与责任链", "pass",
            f"使用纪律版本 v{profile_version}；生成合同后固化规则快照。",
            input=f"策略 {PROFILE_POLICY_VERSION}", output="可追溯责任链",
        ))

        blocked = [rule.reason_code for rule in rules if rule.status == "block" and rule.reason_code]
        warnings = [rule.reason_code for rule in rules if rule.status == "warn" and rule.reason_code]
        verdict = "block" if blocked else "warn" if warnings or not actionable else "pass"
        requested = candidate.requested_position_pct
        if requested is not None and actionable:
            allowed_position = min(allowed_position, max(0.0, float(requested)))
        if actionable:
            allowed_position *= emotion_multiplier
        return DisciplineEvaluation(
            verdict=verdict,
            enforced=profile.enforcement_mode == "enforce",
            profile_version=profile_version,
            profile=profile,
            rules=rules,
            allowed_position_pct=round(allowed_position, 4) if actionable else 0.0,
            risk_amount=round(risk_amount, 4) if risk_amount is not None else None,
            reward_risk_ratio=round(reward_risk, 4) if reward_risk is not None else None,
            planned_quantity=planned_quantity,
            unit_risk=round(unit_risk, 4) if unit_risk is not None else None,
            blocked_reasons=list(blocked),
            warning_reasons=list(warnings),
            client_key=candidate.client_key,
        )

    def create_plan(self, candidate: TradeCandidate, *, expires_at: Optional[datetime] = None) -> dict[str, Any]:
        profile_row = self._ensure_profile()
        evaluation = self.evaluate(candidate, profile_record=profile_row)
        status = "blocked" if evaluation.verdict == "block" and evaluation.enforced else "validated"
        metadata = {
            "policy_version": PROFILE_POLICY_VERSION,
            "client_key": candidate.client_key,
            "source_ref": candidate.source_ref,
            "source_payload": candidate.source_payload,
            "emotion_state": candidate.emotion_state,
            "emotion_note": candidate.emotion_note,
            "requested_quantity": candidate.requested_quantity,
        }
        row = self.repo.create_plan({
            "plan_uid": str(uuid.uuid4()),
            "profile_version": evaluation.profile_version,
            "source_signal_id": candidate.source_signal_id,
            "source_type": candidate.source_type,
            "stock_code": candidate.stock_code,
            "stock_name": candidate.stock_name,
            "market": candidate.market,
            "sector": candidate.sector,
            "action": candidate.action,
            "status": status,
            "verdict": evaluation.verdict,
            "entry_price": self._entry_price(candidate),
            "entry_low": candidate.entry_low,
            "entry_high": candidate.entry_high,
            "stop_loss": candidate.stop_loss,
            "target_price": candidate.target_price,
            "invalidation": candidate.invalidation,
            "holding_period": candidate.holding_period,
            "requested_position_pct": candidate.requested_position_pct,
            "allowed_position_pct": evaluation.allowed_position_pct,
            "risk_amount": evaluation.risk_amount,
            "reward_risk_ratio": evaluation.reward_risk_ratio,
            "planned_quantity": evaluation.planned_quantity,
            "lot_size": max(1, int(candidate.lot_size)),
            "profile_snapshot_json": json.dumps(evaluation.profile.as_dict(), ensure_ascii=False, sort_keys=True),
            "rules_json": json.dumps([rule.as_dict() for rule in evaluation.rules], ensure_ascii=False, sort_keys=True),
            "metadata_json": json.dumps(metadata, ensure_ascii=False, sort_keys=True),
            "expires_at": expires_at,
        })
        self.repo.add_event(
            plan_id=row.id,
            event_type="plan_blocked" if status == "blocked" else "plan_created",
            violation_code=evaluation.blocked_reasons[0] if status == "blocked" and evaluation.blocked_reasons else None,
            payload={"verdict": evaluation.verdict, "profile_version": evaluation.profile_version},
        )
        return {"plan": self._serialize_plan(row), "evaluation": evaluation.as_dict()}

    def list_plans(self, *, status: Optional[str] = None, stock_code: Optional[str] = None, limit: int = 50) -> dict[str, Any]:
        if status and status not in PLAN_STATUSES:
            raise ValueError(f"invalid plan status: {status}")
        rows = self.repo.list_plans(status=status, stock_code=stock_code, limit=limit)
        return {"items": [self._serialize_plan(row) for row in rows], "total": len(rows)}

    def update_plan(
        self,
        plan_id: int,
        *,
        status: Optional[str] = None,
        new_stop_loss: Optional[float] = None,
        note: Optional[str] = None,
        fill_price: Optional[float] = None,
        realized_r: Optional[float] = None,
    ) -> dict[str, Any]:
        row = self.repo.get_plan(plan_id)
        if row is None:
            raise DisciplinePlanNotFoundError(f"trade plan not found: {plan_id}")
        profile = self._profile_from_json(row.profile_snapshot_json)
        updates: dict[str, Any] = {}
        event_payload: dict[str, Any] = {"note": note} if note else {}

        if new_stop_loss is not None:
            if row.stop_loss is not None and new_stop_loss < row.stop_loss and not profile.stop_can_widen:
                self.repo.add_event(
                    plan_id=row.id,
                    event_type="violation",
                    violation_code="stop_widen_not_allowed",
                    payload={"old_stop_loss": row.stop_loss, "requested_stop_loss": new_stop_loss},
                )
                raise DisciplineViolationError("确认后的止损只能收紧，不能下移。", codes=["stop_widen_not_allowed"])
            if row.entry_price is not None and new_stop_loss >= row.entry_price:
                raise DisciplineViolationError("止损必须低于计划入场价。", codes=["invalid_stop_loss"])
            updates["stop_loss"] = float(new_stop_loss)
            event_payload.update({"old_stop_loss": row.stop_loss, "new_stop_loss": new_stop_loss})

        if status:
            if status not in PLAN_STATUSES:
                raise ValueError(f"invalid plan status: {status}")
            allowed = VALID_TRANSITIONS.get(row.status, frozenset())
            if status not in allowed:
                raise DisciplineViolationError(
                    f"trade plan cannot transition from {row.status} to {status}",
                    codes=["invalid_plan_transition"],
                )
            if status == "armed":
                candidate = self._candidate_from_plan(row)
                evaluation = self.evaluate(
                    candidate,
                    profile_override=profile,
                    profile_version_override=int(row.profile_version),
                )
                if evaluation.verdict == "block" and evaluation.enforced:
                    self.repo.add_event(
                        plan_id=row.id,
                        event_type="activation_blocked",
                        violation_code=evaluation.blocked_reasons[0] if evaluation.blocked_reasons else None,
                        payload={"blocked_reasons": evaluation.blocked_reasons},
                    )
                    raise DisciplineViolationError("当前责任链未通过，不能确认交易合同。", codes=evaluation.blocked_reasons)
                updates["confirmed_at"] = utc_naive_now()
            updates["status"] = status
            event_payload["status"] = status
            if fill_price is not None:
                event_payload["fill_price"] = float(fill_price)
            if realized_r is not None:
                event_payload["realized_r"] = float(realized_r)

        updated = self.repo.update_plan(row.id, updates) if updates else row
        event_type = self._event_type_for_update(status=status, stop_changed=new_stop_loss is not None)
        if event_type:
            self.repo.add_event(plan_id=row.id, event_type=event_type, payload=event_payload or None)
        return self._serialize_plan(updated or row)

    def get_context(self, *, stock_code: Optional[str] = None) -> dict[str, Any]:
        profile_payload = self.get_profile()
        metrics = self.repo.execution_metrics()
        total_exposure, _sector_exposure, open_positions = self.repo.active_exposure()
        active_plan = None
        if stock_code:
            plans = self.repo.list_plans(stock_code=stock_code, limit=20)
            active_plan = next((row for row in plans if row.status in {"validated", "armed", "open", "reduced"}), None)
        active_profile = self._profile_from_record(self._ensure_profile())
        lock_reasons = self._lock_reasons(active_profile, metrics)
        return {
            "policy_version": PROFILE_POLICY_VERSION,
            "profile": profile_payload["active"],
            "pending_profile": profile_payload["pending"],
            "active_plan": self._serialize_plan(active_plan) if active_plan else None,
            "risk_state": {
                **metrics,
                "total_exposure_pct": round(total_exposure, 4),
                "open_positions": open_positions,
            },
            "lock": {"locked": bool(lock_reasons), "reasons": lock_reasons},
            "summary": self.repo.summary_counts(),
        }

    def _runtime_state(self, sector: Optional[str]) -> RuntimeRiskState:
        total, sector_total, open_positions = self.repo.active_exposure(sector=sector)
        metrics = self.repo.execution_metrics()
        return RuntimeRiskState(
            total_exposure_pct=total,
            sector_exposure_pct=sector_total,
            open_positions=open_positions,
            daily_new_positions=int(metrics["daily_new_positions"]),
            daily_realized_r=float(metrics["daily_realized_r"]),
            weekly_realized_r=float(metrics["weekly_realized_r"]),
            drawdown_r=float(metrics["drawdown_r"]),
        )

    def _ensure_profile(self) -> DisciplineProfileRecord:
        active = self.repo.get_active_profile()
        if active is not None:
            return active
        latest = self.repo.get_latest_profile()
        if latest is not None and latest.effective_at <= utc_naive_now():
            return latest
        profile = DisciplineProfile()
        return self.repo.create_profile(
            version=1,
            name=profile.name,
            settings=profile.as_dict(),
            source="default",
            effective_at=utc_naive_now(),
        )

    @staticmethod
    def _profile_from_mapping(payload: dict[str, Any]) -> DisciplineProfile:
        allowed = {item.name for item in fields(DisciplineProfile)}
        values = {key: value for key, value in payload.items() if key in allowed}
        profile = DisciplineProfile(**values)
        TradingDisciplineService._validate_profile(profile)
        return profile

    @staticmethod
    def _profile_from_record(row: DisciplineProfileRecord) -> DisciplineProfile:
        return TradingDisciplineService._profile_from_json(row.settings_json)

    @staticmethod
    def _profile_from_json(raw: str) -> DisciplineProfile:
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            payload = {}
        return TradingDisciplineService._profile_from_mapping(payload if isinstance(payload, dict) else {})

    @staticmethod
    def _validate_profile(profile: DisciplineProfile) -> None:
        percentage_values = {
            "risk_per_trade_pct": profile.risk_per_trade_pct,
            "max_single_position_pct": profile.max_single_position_pct,
            "max_sector_exposure_pct": profile.max_sector_exposure_pct,
            "max_total_exposure_pct": profile.max_total_exposure_pct,
        }
        for name, value in percentage_values.items():
            if not math.isfinite(float(value)) or float(value) <= 0 or float(value) > 100:
                raise ValueError(f"{name} must be within (0, 100]")
        if profile.account_equity is not None and profile.account_equity <= 0:
            raise ValueError("account_equity must be positive")
        if profile.max_single_position_pct > profile.max_sector_exposure_pct:
            raise ValueError("single-position cap cannot exceed sector cap")
        if profile.max_sector_exposure_pct > profile.max_total_exposure_pct:
            raise ValueError("sector cap cannot exceed total exposure cap")
        if profile.min_reward_risk_ratio <= 0:
            raise ValueError("min_reward_risk_ratio must be positive")
        if profile.max_open_positions < 1 or profile.max_daily_new_positions < 1:
            raise ValueError("position limits must be positive")
        if profile.config_cooldown_hours < 0 or profile.config_cooldown_hours > 168:
            raise ValueError("config_cooldown_hours must be within [0, 168]")

    @staticmethod
    def _entry_price(candidate: TradeCandidate) -> Optional[float]:
        if candidate.entry_price is not None:
            return float(candidate.entry_price)
        values = [value for value in (candidate.entry_low, candidate.entry_high) if value is not None]
        return sum(float(value) for value in values) / len(values) if values else None

    @staticmethod
    def _rule(
        rule_id: str,
        stage: str,
        owner: str,
        label: str,
        status: str,
        summary: str,
        *,
        reason_code: Optional[str] = None,
        input: Optional[str] = None,
        output: Optional[str] = None,
    ) -> DisciplineRuleResult:
        return DisciplineRuleResult(
            id=rule_id,
            stage=stage,
            owner=owner,
            label=label,
            status=status,  # type: ignore[arg-type]
            summary=summary,
            blocking=status == "block",
            reason_code=reason_code,
            input=input,
            output=output,
        )

    @staticmethod
    def _serialize_profile(row: DisciplineProfileRecord) -> dict[str, Any]:
        profile = TradingDisciplineService._profile_from_record(row)
        return {
            "version": int(row.version),
            "source": row.source,
            "effective_at": row.effective_at.isoformat(),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "settings": profile.as_dict(),
        }

    @staticmethod
    def _serialize_plan(row: Optional[TradePlanRecord]) -> Optional[dict[str, Any]]:
        if row is None:
            return None
        def load_object(raw: Optional[str]) -> Any:
            if not raw:
                return None
            try:
                return json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                return None
        return {
            "id": int(row.id),
            "plan_uid": row.plan_uid,
            "profile_version": int(row.profile_version),
            "source_signal_id": row.source_signal_id,
            "source_type": row.source_type,
            "stock_code": row.stock_code,
            "stock_name": row.stock_name,
            "market": row.market,
            "sector": row.sector,
            "action": row.action,
            "status": row.status,
            "verdict": row.verdict,
            "entry_price": row.entry_price,
            "entry_low": row.entry_low,
            "entry_high": row.entry_high,
            "stop_loss": row.stop_loss,
            "target_price": row.target_price,
            "invalidation": row.invalidation,
            "holding_period": row.holding_period,
            "requested_position_pct": row.requested_position_pct,
            "allowed_position_pct": row.allowed_position_pct,
            "risk_amount": row.risk_amount,
            "reward_risk_ratio": row.reward_risk_ratio,
            "planned_quantity": row.planned_quantity,
            "lot_size": row.lot_size,
            "profile_snapshot": load_object(row.profile_snapshot_json),
            "rules": load_object(row.rules_json) or [],
            "metadata": load_object(row.metadata_json),
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @staticmethod
    def _candidate_from_plan(row: TradePlanRecord) -> TradeCandidate:
        try:
            metadata = json.loads(row.metadata_json) if row.metadata_json else {}
        except (TypeError, json.JSONDecodeError):
            metadata = {}
        return TradeCandidate(
            stock_code=row.stock_code,
            stock_name=row.stock_name,
            market=row.market,
            sector=row.sector,
            action=row.action,
            entry_price=row.entry_price,
            entry_low=row.entry_low,
            entry_high=row.entry_high,
            stop_loss=row.stop_loss,
            target_price=row.target_price,
            invalidation=row.invalidation,
            holding_period=row.holding_period,
            requested_position_pct=row.requested_position_pct,
            requested_quantity=metadata.get("requested_quantity"),
            lot_size=row.lot_size,
            data_quality_level="medium",
            confidence=1.0,
            emotion_state=str(metadata.get("emotion_state") or "neutral"),
            emotion_note=metadata.get("emotion_note"),
            source_type=row.source_type,
            source_signal_id=row.source_signal_id,
            source_ref=metadata.get("source_ref"),
            source_payload=metadata.get("source_payload"),
        )

    @staticmethod
    def _event_type_for_update(*, status: Optional[str], stop_changed: bool) -> Optional[str]:
        if status == "armed":
            return "confirmed"
        if status == "open":
            return "opened"
        if status == "reduced":
            return "reduced"
        if status == "closed":
            return "closed"
        if status in {"invalidated", "expired"}:
            return status
        if stop_changed:
            return "stop_tightened"
        return None

    @staticmethod
    def _lock_reasons(profile: DisciplineProfile, metrics: dict[str, float | int]) -> list[str]:
        reasons: list[str] = []
        if int(metrics["daily_new_positions"]) >= profile.max_daily_new_positions:
            reasons.append("daily_new_position_limit")
        if float(metrics["daily_realized_r"]) <= -profile.daily_loss_limit_r:
            reasons.append("daily_loss_limit")
        if float(metrics["weekly_realized_r"]) <= -profile.weekly_loss_limit_r:
            reasons.append("weekly_loss_limit")
        if float(metrics["drawdown_r"]) >= profile.drawdown_lock_r:
            reasons.append("drawdown_lock")
        return reasons

    @staticmethod
    def _fmt(value: Optional[float]) -> str:
        return "-" if value is None else f"{float(value):.2f}"

    @staticmethod
    def _fmt_ratio(value: Optional[float]) -> str:
        return "不可计算" if value is None else f"{float(value):.2f}:1"
