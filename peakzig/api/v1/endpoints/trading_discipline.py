"""Focused API for personal discipline rules and trade contracts."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from peakzig.api.v1.schemas.trading_discipline import (
    DisciplineBatchEvaluateRequest,
    DisciplineBatchEvaluateResponse,
    DisciplineContextResponse,
    DisciplineEvaluationResponse,
    DisciplineProfileResponse,
    DisciplineProfileSettingsRequest,
    TradeCandidateRequest,
    TradePlanCreateRequest,
    TradePlanCreateResponse,
    TradePlanItem,
    TradePlanListResponse,
    TradePlanUpdateRequest,
    TradingRiskAnalysisRequest,
    TradingRiskAnalysisResponse,
    TradingRiskReportTemplateRequest,
    TradingRiskReportTemplateResponse,
)
from peakzig.core.schemas.trading_discipline import TradeCandidate
from peakzig.core.services.trading_discipline_service import (
    DisciplinePlanNotFoundError,
    DisciplineViolationError,
    TradingDisciplineService,
)
from peakzig.core.services.trading_risk_analysis_service import (
    TradingRiskAnalysisError,
    TradingRiskAnalysisService,
)
from peakzig.core.services.trading_risk_template_service import TradingRiskTemplateService


logger = logging.getLogger(__name__)
router = APIRouter()


def _service() -> TradingDisciplineService:
    return TradingDisciplineService()


def _risk_service() -> TradingRiskAnalysisService:
    return TradingRiskAnalysisService()


def _template_service() -> TradingRiskTemplateService:
    return TradingRiskTemplateService()


def _candidate(request: TradeCandidateRequest) -> TradeCandidate:
    return TradeCandidate(**request.model_dump(exclude={"expires_at"}, exclude_unset=False))


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail={"error": "validation_error", "message": str(exc)})


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail={"error": "not_found", "message": str(exc)})


def _conflict(exc: DisciplineViolationError) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"error": "discipline_blocked", "message": str(exc), "codes": exc.codes},
    )


@router.get("/profile", response_model=DisciplineProfileResponse, summary="Get active discipline profile")
def get_profile() -> DisciplineProfileResponse:
    return DisciplineProfileResponse.model_validate(_service().get_profile())


@router.put("/profile", response_model=DisciplineProfileResponse, summary="Create a versioned discipline profile")
def update_profile(request: DisciplineProfileSettingsRequest) -> DisciplineProfileResponse:
    try:
        payload = _service().update_profile(request.model_dump())
        return DisciplineProfileResponse.model_validate(payload)
    except ValueError as exc:
        raise _bad_request(exc)


@router.post("/evaluate", response_model=DisciplineEvaluationResponse, summary="Evaluate one trade candidate")
def evaluate_candidate(request: TradeCandidateRequest) -> DisciplineEvaluationResponse:
    try:
        payload = _service().evaluate(_candidate(request)).as_dict()
        return DisciplineEvaluationResponse.model_validate(payload)
    except ValueError as exc:
        raise _bad_request(exc)


@router.post(
    "/analyze",
    response_model=TradingRiskAnalysisResponse,
    summary="Generate an AI-assisted trading discipline risk report",
)
async def analyze_trading_risk(request: TradingRiskAnalysisRequest) -> TradingRiskAnalysisResponse:
    """Run market/news/technical analysis and apply deterministic discipline rules."""
    try:
        payload = await asyncio.to_thread(
            _risk_service().analyze,
            stock_code=request.stock_code,
            sector=request.sector,
            holding_period=request.holding_period,
            emotion_state=request.emotion_state,
        )
        return TradingRiskAnalysisResponse.model_validate(payload)
    except TradingRiskAnalysisError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": "risk_analysis_failed", "message": str(exc)},
        )
    except ValueError as exc:
        raise _bad_request(exc)
    except Exception as exc:
        logger.error("Trading risk analysis failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={"error": "internal_error", "message": "交易纪律风险报告生成失败"},
        )


@router.get(
    "/risk-template",
    response_model=TradingRiskReportTemplateResponse,
    summary="Get the active trading-risk report template",
)
def get_risk_template() -> TradingRiskReportTemplateResponse:
    return TradingRiskReportTemplateResponse.model_validate(_template_service().get_template())


@router.put(
    "/risk-template",
    response_model=TradingRiskReportTemplateResponse,
    summary="Create a new trading-risk report template version",
)
def update_risk_template(
    request: TradingRiskReportTemplateRequest,
) -> TradingRiskReportTemplateResponse:
    payload = _template_service().update_template(request.model_dump())
    return TradingRiskReportTemplateResponse.model_validate(payload)


@router.post("/evaluate/batch", response_model=DisciplineBatchEvaluateResponse, summary="Evaluate multiple trade intents")
def evaluate_candidates(request: DisciplineBatchEvaluateRequest) -> DisciplineBatchEvaluateResponse:
    try:
        service = _service()
        items = [service.evaluate(_candidate(item)).as_dict() for item in request.items]
        return DisciplineBatchEvaluateResponse.model_validate({"items": items})
    except ValueError as exc:
        raise _bad_request(exc)


@router.post("/plans", response_model=TradePlanCreateResponse, summary="Create a versioned trade contract")
def create_plan(request: TradePlanCreateRequest) -> TradePlanCreateResponse:
    try:
        payload = _service().create_plan(_candidate(request), expires_at=request.expires_at)
        return TradePlanCreateResponse.model_validate(payload)
    except ValueError as exc:
        raise _bad_request(exc)


@router.get("/plans", response_model=TradePlanListResponse, summary="List trade contracts")
def list_plans(
    status: Optional[str] = Query(None, max_length=16),
    stock_code: Optional[str] = Query(None, max_length=16),
    limit: int = Query(50, ge=1, le=200),
) -> TradePlanListResponse:
    try:
        return TradePlanListResponse.model_validate(
            _service().list_plans(status=status, stock_code=stock_code, limit=limit)
        )
    except ValueError as exc:
        raise _bad_request(exc)


@router.patch("/plans/{plan_id}", response_model=TradePlanItem, summary="Advance or tighten a trade contract")
def update_plan(plan_id: int, request: TradePlanUpdateRequest) -> TradePlanItem:
    try:
        payload = _service().update_plan(plan_id, **request.model_dump(exclude_unset=True))
        return TradePlanItem.model_validate(payload)
    except DisciplinePlanNotFoundError as exc:
        raise _not_found(exc)
    except DisciplineViolationError as exc:
        raise _conflict(exc)
    except ValueError as exc:
        raise _bad_request(exc)


@router.get("/context", response_model=DisciplineContextResponse, summary="Get pre-trade discipline context")
def get_context(stock_code: Optional[str] = Query(None, max_length=16)) -> DisciplineContextResponse:
    try:
        return DisciplineContextResponse.model_validate(_service().get_context(stock_code=stock_code))
    except ValueError as exc:
        raise _bad_request(exc)
    except Exception as exc:
        logger.error("Failed to build trading discipline context: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={"error": "internal_error", "message": "Failed to build discipline context"},
        )
