"""Focused API for personal discipline rules and trade contracts."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response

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
    TradingRiskNotificationResponse,
    TradingRiskRequestListResponse,
    TradingRiskRequestRecordResponse,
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
)
from peakzig.core.services.trading_risk_request_service import (
    TradingRiskRequestNotFoundError,
    TradingRiskRequestService,
)
from peakzig.core.services.trading_risk_report_export_service import (
    TradingRiskReportExportService,
)
from peakzig.core.services.trading_risk_template_service import TradingRiskTemplateService


logger = logging.getLogger(__name__)
router = APIRouter()


def _service() -> TradingDisciplineService:
    return TradingDisciplineService()


def _risk_request_service() -> TradingRiskRequestService:
    return TradingRiskRequestService()


def _template_service() -> TradingRiskTemplateService:
    return TradingRiskTemplateService()


def _completed_risk_result(request_id: int) -> tuple[dict, dict]:
    try:
        record = _risk_request_service().get(request_id)
    except TradingRiskRequestNotFoundError as exc:
        raise _not_found(exc)
    result = record.get("result")
    if record.get("status") not in {"completed", "executed"} or not isinstance(result, dict):
        raise HTTPException(
            status_code=409,
            detail={"error": "report_not_ready", "message": "风控报告尚未完成，暂不能导出或发送"},
        )
    return record, result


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
    """Compatibility endpoint; execution is also persisted as a durable request."""
    try:
        payload = await asyncio.to_thread(
            _risk_request_service().execute_inline,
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


@router.post(
    "/risk-requests",
    response_model=TradingRiskRequestRecordResponse,
    status_code=202,
    summary="Submit an asynchronous trading-risk decision request",
)
def submit_trading_risk_request(
    request: TradingRiskAnalysisRequest,
) -> TradingRiskRequestRecordResponse:
    try:
        payload = _risk_request_service().submit(
            stock_code=request.stock_code.strip().upper(),
            sector=request.sector,
            holding_period=request.holding_period,
            emotion_state=request.emotion_state,
        )
        return TradingRiskRequestRecordResponse.model_validate(payload)
    except ValueError as exc:
        raise _bad_request(exc)
    except Exception as exc:
        logger.error("Trading risk request submission failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={"error": "internal_error", "message": "风控请求提交失败"},
        )


@router.get(
    "/risk-requests",
    response_model=TradingRiskRequestListResponse,
    summary="List durable trading-risk decision requests",
)
def list_trading_risk_requests(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
) -> TradingRiskRequestListResponse:
    return TradingRiskRequestListResponse.model_validate(
        _risk_request_service().list(page=page, page_size=page_size)
    )


@router.get(
    "/risk-requests/{request_id}",
    response_model=TradingRiskRequestRecordResponse,
    summary="Get one trading-risk decision request with sources",
)
def get_trading_risk_request(request_id: int) -> TradingRiskRequestRecordResponse:
    try:
        return TradingRiskRequestRecordResponse.model_validate(
            _risk_request_service().get(request_id)
        )
    except TradingRiskRequestNotFoundError as exc:
        raise _not_found(exc)


@router.post(
    "/risk-requests/{request_id}/cancel",
    response_model=TradingRiskRequestRecordResponse,
    summary="Cancel a running trading-risk decision request",
)
def cancel_trading_risk_request(request_id: int) -> TradingRiskRequestRecordResponse:
    try:
        return TradingRiskRequestRecordResponse.model_validate(
            _risk_request_service().cancel(request_id)
        )
    except TradingRiskRequestNotFoundError as exc:
        raise _not_found(exc)


@router.get(
    "/risk-requests/{request_id}/export/markdown",
    summary="Export one durable trading-risk report as Markdown",
)
def export_trading_risk_markdown(request_id: int) -> Response:
    _record, result = _completed_risk_result(request_id)
    content = TradingRiskReportExportService.build_document(result)
    stock_code = str(result.get("stock_code") or request_id)
    filename = quote(f"交易风控-{stock_code}-{request_id}.md")
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post(
    "/risk-requests/{request_id}/notify/feishu",
    response_model=TradingRiskNotificationResponse,
    summary="Send a concise template-driven trading-risk report to Feishu",
)
async def notify_trading_risk_to_feishu(request_id: int) -> TradingRiskNotificationResponse:
    _record, result = _completed_risk_result(request_id)
    template = _template_service().get_template()
    content = TradingRiskReportExportService.build_notification(result, template)
    try:
        from peakzig.core.notification import NotificationService

        success = await asyncio.to_thread(NotificationService().send_to_feishu, content)
    except Exception as exc:
        logger.error("Trading risk Feishu notification failed: %s", exc, exc_info=True)
        success = False
    message = "风控报告已发送到飞书" if success else "飞书发送失败，请检查通知渠道配置"
    return TradingRiskNotificationResponse(
        success=success,
        message=message,
        request_id=request_id,
        template_version=int(template["version"]),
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
        plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
        source_payload = request.source_payload if isinstance(request.source_payload, dict) else {}
        risk_request_id = source_payload.get("risk_request_id")
        if plan.get("status") != "blocked" and isinstance(risk_request_id, int):
            try:
                _risk_request_service().mark_executed(risk_request_id, plan_id=int(plan["id"]))
            except (TradingRiskRequestNotFoundError, ValueError, TypeError, KeyError) as exc:
                logger.warning("交易计划已创建，但风控请求状态更新失败: %s", exc)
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
