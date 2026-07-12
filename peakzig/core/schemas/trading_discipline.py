"""Domain contracts for deterministic trading-discipline evaluation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional


RuleStatus = Literal["pass", "warn", "block", "skipped"]
DisciplineVerdict = Literal["pass", "warn", "block"]


@dataclass(frozen=True)
class DisciplineProfile:
    name: str = "A 股波段纪律"
    enforcement_mode: Literal["observe", "enforce"] = "enforce"
    account_equity: Optional[float] = None
    risk_per_trade_pct: float = 0.5
    max_single_position_pct: float = 10.0
    max_sector_exposure_pct: float = 20.0
    max_total_exposure_pct: float = 50.0
    min_reward_risk_ratio: float = 2.0
    max_open_positions: int = 5
    max_daily_new_positions: int = 2
    daily_loss_limit_r: float = 1.5
    weekly_loss_limit_r: float = 3.0
    drawdown_lock_r: float = 6.0
    allow_averaging_down: bool = False
    stop_can_widen: bool = False
    config_cooldown_hours: int = 24

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TradeCandidate:
    stock_code: str
    stock_name: Optional[str] = None
    market: str = "cn"
    sector: Optional[str] = None
    action: str = "buy"
    entry_price: Optional[float] = None
    entry_low: Optional[float] = None
    entry_high: Optional[float] = None
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    invalidation: Optional[str] = None
    holding_period: Optional[str] = None
    requested_position_pct: Optional[float] = None
    requested_quantity: Optional[int] = None
    lot_size: int = 100
    data_quality_level: str = "medium"
    confidence: Optional[float] = None
    emotion_state: str = "neutral"
    emotion_note: Optional[str] = None
    is_averaging_down: bool = False
    source_type: str = "manual"
    source_signal_id: Optional[int] = None
    source_ref: Optional[str] = None
    source_payload: Optional[dict[str, Any]] = None
    client_key: Optional[str] = None


@dataclass(frozen=True)
class RuntimeRiskState:
    total_exposure_pct: float = 0.0
    sector_exposure_pct: float = 0.0
    open_positions: int = 0
    daily_new_positions: int = 0
    daily_realized_r: float = 0.0
    weekly_realized_r: float = 0.0
    drawdown_r: float = 0.0


@dataclass(frozen=True)
class DisciplineRuleResult:
    id: str
    stage: str
    owner: str
    label: str
    status: RuleStatus
    summary: str
    blocking: bool = False
    reason_code: Optional[str] = None
    input: Optional[str] = None
    output: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DisciplineEvaluation:
    verdict: DisciplineVerdict
    enforced: bool
    profile_version: int
    profile: DisciplineProfile
    rules: list[DisciplineRuleResult] = field(default_factory=list)
    allowed_position_pct: Optional[float] = None
    risk_amount: Optional[float] = None
    reward_risk_ratio: Optional[float] = None
    planned_quantity: Optional[int] = None
    unit_risk: Optional[float] = None
    blocked_reasons: list[str] = field(default_factory=list)
    warning_reasons: list[str] = field(default_factory=list)
    client_key: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["profile"] = self.profile.as_dict()
        payload["rules"] = [rule.as_dict() for rule in self.rules]
        return payload
