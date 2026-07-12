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
    requested_quantity: Optional[int] = Field(None, gt=0)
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

    @model_validator(mode="after")
    def validate_requested_quantity(self):
        if self.requested_quantity is not None and self.requested_quantity % self.lot_size != 0:
            raise ValueError("requested quantity must be a multiple of lot size")
        return self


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


class TradingRiskResearchDimension(BaseModel):
    key: Literal[
        "technical",
        "fundamental",
        "valuation",
        "money_flow",
        "sentiment",
        "moat",
        "business_model",
        "industry",
        "supply_chain",
    ]
    title: str = Field(..., min_length=1, max_length=64)
    enabled: bool = True
    instruction: str = Field(..., min_length=1, max_length=2000)
    bull_weight: float = Field(..., ge=0, le=100)
    neutral_weight: float = Field(..., ge=0, le=100)
    bear_weight: float = Field(..., ge=0, le=100)


class TradingRiskNotificationField(BaseModel):
    key: Literal[
        "decision",
        "score",
        "conclusion",
        "position",
        "entry",
        "stop_loss",
        "take_profit",
        "timing",
        "risk_flags",
        "catalysts",
        "coverage",
        "data_sources",
    ]
    title: str = Field(..., min_length=1, max_length=32)
    enabled: bool = True


class TradingRiskReportTemplateRequest(BaseModel):
    name: str = Field("标准交易风控模板", min_length=1, max_length=64)
    decision_instruction: str = Field(..., min_length=1, max_length=4000)
    buy_score_threshold: float = Field(75, ge=0, le=100)
    watch_score_threshold: float = Field(55, ge=0, le=100)
    minimum_research_coverage: float = Field(60, ge=0, le=100)
    notification_fields: list[TradingRiskNotificationField] = Field(default_factory=list, max_length=12)
    sections: list[TradingRiskReportSection] = Field(..., min_length=6, max_length=6)
    research_dimensions: list[TradingRiskResearchDimension] = Field(..., min_length=9, max_length=9)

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
        expected_dimensions = {
            "technical",
            "fundamental",
            "valuation",
            "money_flow",
            "sentiment",
            "moat",
            "business_model",
            "industry",
            "supply_chain",
        }
        dimension_keys = [dimension.key for dimension in self.research_dimensions]
        if len(set(dimension_keys)) != len(dimension_keys) or set(dimension_keys) != expected_dimensions:
            raise ValueError("risk report template must contain each supported research dimension exactly once")
        if self.watch_score_threshold >= self.buy_score_threshold:
            raise ValueError("watch score threshold must be lower than buy score threshold")
        if sum(section.weight for section in self.sections if section.enabled) <= 0:
            raise ValueError("enabled report sections must have a positive total weight")
        enabled_dimensions = [dimension for dimension in self.research_dimensions if dimension.enabled]
        if not enabled_dimensions:
            raise ValueError("at least one research dimension must be enabled")
        notification_keys = [field.key for field in self.notification_fields]
        if len(set(notification_keys)) != len(notification_keys):
            raise ValueError("notification fields must not contain duplicate keys")
        for field in ("bull_weight", "neutral_weight", "bear_weight"):
            if sum(float(getattr(dimension, field)) for dimension in enabled_dimensions) <= 0:
                raise ValueError(f"enabled research dimensions must have a positive {field} total")
        return self


class TradingRiskReportTemplateResponse(TradingRiskReportTemplateRequest):
    version: int
    source: str
    created_at: datetime


class TradingRiskNotificationResponse(BaseModel):
    success: bool
    message: str
    request_id: int
    channel: Literal["feishu"] = "feishu"
    template_version: int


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
    research_fusion: dict[str, Any]
    decision_sources: dict[str, Any] = Field(default_factory=dict)
    template: TradingRiskReportTemplateResponse
    candidate: TradeCandidateRequest
    discipline: DisciplineEvaluationResponse
    phase_decision: dict[str, Any] = Field(default_factory=dict)
    checklist: list[str] = Field(default_factory=list)


class TradingRiskRequestRecordResponse(BaseModel):
    id: int
    record_id: str
    task_id: str
    query_id: Optional[str] = None
    trace_id: Optional[str] = None
    stock_code: str
    stock_name: Optional[str] = None
    sector: Optional[str] = None
    holding_period: str
    emotion_state: str
    status: Literal[
        "pending",
        "processing",
        "cancel_requested",
        "completed",
        "executed",
        "failed",
        "cancelled",
        "interrupted",
    ]
    progress: int = Field(0, ge=0, le=100)
    progress_message: Optional[str] = None
    decision_verdict: Optional[str] = None
    decision_score: Optional[float] = None
    can_buy: Optional[bool] = None
    source_status: Optional[str] = None
    research_coverage: Optional[float] = None
    model_dimension_count: Optional[int] = None
    enabled_dimension_count: Optional[int] = None
    model_used: Optional[str] = None
    request: dict[str, Any] = Field(default_factory=dict)
    result: Optional[dict[str, Any]] = None
    decision_sources: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    updated_at: datetime


class TradingRiskRequestListResponse(BaseModel):
    items: list[TradingRiskRequestRecordResponse]
    total: int
    page: int
    page_size: int
    pages: int
