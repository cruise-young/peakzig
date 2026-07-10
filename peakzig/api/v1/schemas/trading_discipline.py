"""HTTP contracts for trading-discipline settings and trade plans."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class DisciplineProfileSettingsRequest(BaseModel):
    name: str = Field("A 股波段纪律", min_length=1, max_length=64)
    enforcement_mode: Literal["observe", "enforce"] = "enforce"
    account_equity: Optional[float] = Field(None, gt=0)
    risk_per_trade_pct: float = Field(0.5, gt=0, le=100)
    max_single_position_pct: float = Field(10.0, gt=0, le=100)
    max_sector_exposure_pct: float = Field(20.0, gt=0, le=100)
    max_total_exposure_pct: float = Field(50.0, gt=0, le=100)
    min_reward_risk_ratio: float = Field(2.0, gt=0, le=20)
    max_open_positions: int = Field(5, ge=1, le=100)
    max_daily_new_positions: int = Field(2, ge=1, le=100)
    daily_loss_limit_r: float = Field(1.5, gt=0, le=100)
    weekly_loss_limit_r: float = Field(3.0, gt=0, le=100)
    drawdown_lock_r: float = Field(6.0, gt=0, le=100)
    allow_averaging_down: bool = False
    stop_can_widen: bool = False
    config_cooldown_hours: int = Field(24, ge=0, le=168)

    @model_validator(mode="after")
    def validate_exposure_order(self):
        if self.max_single_position_pct > self.max_sector_exposure_pct:
            raise ValueError("single-position cap cannot exceed sector cap")
        if self.max_sector_exposure_pct > self.max_total_exposure_pct:
            raise ValueError("sector cap cannot exceed total exposure cap")
        return self


class DisciplineProfileVersion(BaseModel):
    version: int
    source: str
    effective_at: datetime
    created_at: Optional[datetime] = None
    settings: DisciplineProfileSettingsRequest


class DisciplineProfileResponse(BaseModel):
    policy_version: str
    active: DisciplineProfileVersion
    pending: Optional[DisciplineProfileVersion] = None


class TradeCandidateRequest(BaseModel):
    stock_code: str = Field(..., min_length=1, max_length=16)
    stock_name: Optional[str] = Field(None, max_length=64)
    market: str = Field("cn", min_length=1, max_length=8)
    sector: Optional[str] = Field(None, max_length=128)
    action: str = Field("buy", min_length=1, max_length=16)
    entry_price: Optional[float] = Field(None, gt=0)
    entry_low: Optional[float] = Field(None, gt=0)
    entry_high: Optional[float] = Field(None, gt=0)
    stop_loss: Optional[float] = Field(None, gt=0)
    target_price: Optional[float] = Field(None, gt=0)
    invalidation: Optional[str] = Field(None, max_length=2000)
    holding_period: Optional[str] = Field(None, max_length=32)
    requested_position_pct: Optional[float] = Field(None, ge=0, le=100)
    lot_size: int = Field(100, ge=1, le=1_000_000)
    data_quality_level: str = Field("medium", min_length=1, max_length=16)
    confidence: Optional[float] = Field(None, ge=0, le=1)
    emotion_state: Literal[
        "neutral",
        "calm",
        "anxious",
        "fomo",
        "revenge",
        "overconfident",
        "fatigued",
    ] = "neutral"
    emotion_note: Optional[str] = Field(None, max_length=500)
    is_averaging_down: bool = False
    source_type: str = Field("manual", min_length=1, max_length=32)
    source_signal_id: Optional[int] = Field(None, gt=0)
    source_ref: Optional[str] = Field(None, max_length=128)
    source_payload: Optional[dict[str, Any]] = None
    client_key: Optional[str] = Field(None, max_length=128)


class DisciplineBatchEvaluateRequest(BaseModel):
    items: list[TradeCandidateRequest] = Field(..., min_length=1, max_length=100)


class DisciplineRuleResponse(BaseModel):
    id: str
    stage: str
    owner: str
    label: str
    status: Literal["pass", "warn", "block", "skipped"]
    summary: str
    blocking: bool
    reason_code: Optional[str] = None
    input: Optional[str] = None
    output: Optional[str] = None


class DisciplineEvaluationResponse(BaseModel):
    verdict: Literal["pass", "warn", "block"]
    enforced: bool
    profile_version: int
    profile: DisciplineProfileSettingsRequest
    rules: list[DisciplineRuleResponse]
    allowed_position_pct: Optional[float] = None
    risk_amount: Optional[float] = None
    reward_risk_ratio: Optional[float] = None
    planned_quantity: Optional[int] = None
    unit_risk: Optional[float] = None
    blocked_reasons: list[str] = Field(default_factory=list)
    warning_reasons: list[str] = Field(default_factory=list)
    client_key: Optional[str] = None


class DisciplineBatchEvaluateResponse(BaseModel):
    items: list[DisciplineEvaluationResponse]


class TradePlanCreateRequest(TradeCandidateRequest):
    expires_at: Optional[datetime] = None


class TradePlanItem(BaseModel):
    id: int
    plan_uid: str
    profile_version: int
    source_signal_id: Optional[int] = None
    source_type: str
    stock_code: str
    stock_name: Optional[str] = None
    market: str
    sector: Optional[str] = None
    action: str
    status: str
    verdict: str
    entry_price: Optional[float] = None
    entry_low: Optional[float] = None
    entry_high: Optional[float] = None
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    invalidation: Optional[str] = None
    holding_period: Optional[str] = None
    requested_position_pct: Optional[float] = None
    allowed_position_pct: Optional[float] = None
    risk_amount: Optional[float] = None
    reward_risk_ratio: Optional[float] = None
    planned_quantity: Optional[int] = None
    lot_size: int
    profile_snapshot: dict[str, Any]
    rules: list[dict[str, Any]]
    metadata: Optional[dict[str, Any]] = None
    expires_at: Optional[datetime] = None
    confirmed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class TradePlanCreateResponse(BaseModel):
    plan: TradePlanItem
    evaluation: DisciplineEvaluationResponse


class TradePlanListResponse(BaseModel):
    items: list[TradePlanItem]
    total: int


class TradePlanUpdateRequest(BaseModel):
    status: Optional[str] = Field(None, max_length=16)
    new_stop_loss: Optional[float] = Field(None, gt=0)
    note: Optional[str] = Field(None, max_length=1000)
    fill_price: Optional[float] = Field(None, gt=0)
    realized_r: Optional[float] = Field(None, ge=-100, le=100)


class DisciplineContextResponse(BaseModel):
    policy_version: str
    profile: DisciplineProfileVersion
    pending_profile: Optional[DisciplineProfileVersion] = None
    active_plan: Optional[TradePlanItem] = None
    risk_state: dict[str, Any]
    lock: dict[str, Any]
    summary: dict[str, int]


class TradingRiskAnalysisRequest(BaseModel):
    stock_code: str = Field(..., min_length=1, max_length=16)
    sector: Optional[str] = Field(None, max_length=128)
    holding_period: Literal["3d", "5d", "10d", "swing"] = "swing"
    emotion_state: Literal[
        "neutral",
        "calm",
        "anxious",
        "fomo",
        "revenge",
        "overconfident",
        "fatigued",
    ] = "neutral"


class TradingRiskReportSection(BaseModel):
    key: Literal[
        "market_news",
        "technical",
        "entry_timing",
        "position_risk",
        "discipline",
        "emotion",
    ]
    title: str = Field(..., min_length=1, max_length=64)
    enabled: bool = True
    instruction: str = Field(..., min_length=1, max_length=2000)
    weight: float = Field(..., ge=0, le=100)


class TradingRiskReportTemplateRequest(BaseModel):
    name: str = Field("标准交易风控模板", min_length=1, max_length=64)
    decision_instruction: str = Field(..., min_length=1, max_length=4000)
    buy_score_threshold: float = Field(75, ge=0, le=100)
    watch_score_threshold: float = Field(55, ge=0, le=100)
    sections: list[TradingRiskReportSection] = Field(..., min_length=6, max_length=6)

    @model_validator(mode="after")
    def validate_template(self):
        expected = {
            "market_news",
            "technical",
            "entry_timing",
            "position_risk",
            "discipline",
            "emotion",
        }
        keys = [section.key for section in self.sections]
        if len(set(keys)) != len(keys) or set(keys) != expected:
            raise ValueError("risk report template must contain each supported section exactly once")
        if self.watch_score_threshold >= self.buy_score_threshold:
            raise ValueError("watch score threshold must be lower than buy score threshold")
        if sum(section.weight for section in self.sections if section.enabled) <= 0:
            raise ValueError("enabled report sections must have a positive total weight")
        return self


class TradingRiskReportTemplateResponse(TradingRiskReportTemplateRequest):
    version: int
    source: str
    created_at: datetime


class TradingRiskAnalysisResponse(BaseModel):
    report_title: str = "交易纪律风险报告"
    query_id: Optional[str] = None
    trace_id: Optional[str] = None
    generated_at: datetime
    stock_code: str
    stock_name: str
    instrument_type: Literal["stock", "etf"]
    decision: dict[str, Any]
    market_news: dict[str, Any]
    technical: dict[str, Any]
    trade_plan: dict[str, Any]
    emotion: dict[str, Any]
    scoring: dict[str, Any]
    template: TradingRiskReportTemplateResponse
    candidate: TradeCandidateRequest
    discipline: DisciplineEvaluationResponse
    phase_decision: dict[str, Any] = Field(default_factory=dict)
    checklist: list[str] = Field(default_factory=list)
