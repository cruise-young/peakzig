"""AI-first pre-trade risk analysis normalized into the discipline contract."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Callable, Optional

from peakzig.core.schemas.trading_discipline import TradeCandidate
from peakzig.core.services.analysis_service import AnalysisService
from peakzig.core.services.trading_decision_fusion_service import (
    MANDATORY_RESEARCH_DIMENSION_KEYS,
    RESEARCH_DIMENSION_KEYS,
    TradingDecisionFusionService,
)
from peakzig.core.services.trading_discipline_service import TradingDisciplineService
from peakzig.core.services.trading_risk_template_service import TradingRiskTemplateService
from peakzig.core.utils.sniper_points import parse_sniper_value


ETF_PREFIXES = ("51", "52", "56", "58", "15", "16", "18")
BUY_ACTIONS = {"buy", "add"}
SELL_ACTIONS = {"reduce", "sell", "avoid"}
EMOTION_LABELS = {
    "neutral": "未选择",
    "calm": "平静",
    "anxious": "焦虑",
    "fomo": "怕错过/追涨冲动",
    "revenge": "报复性交易",
    "overconfident": "过度自信",
    "fatigued": "疲劳",
}


class TradingRiskAnalysisError(RuntimeError):
    """Raised when the upstream stock analysis cannot produce a result."""


class TradingRiskAnalysisService:
    def __init__(
        self,
        *,
        analysis_service: Optional[AnalysisService] = None,
        discipline_service: Optional[TradingDisciplineService] = None,
        template_service: Optional[TradingRiskTemplateService] = None,
        fusion_service: Optional[TradingDecisionFusionService] = None,
        now_provider: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self.analysis_service = analysis_service or AnalysisService()
        self.discipline_service = discipline_service or TradingDisciplineService()
        self.template_service = template_service or TradingRiskTemplateService()
        self.fusion_service = fusion_service or TradingDecisionFusionService()
        self.now_provider = now_provider or datetime.now

    def analyze(
        self,
        *,
        stock_code: str,
        sector: Optional[str],
        holding_period: str,
        emotion_state: str,
        query_id: Optional[str] = None,
        trace_id: Optional[str] = None,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> dict[str, Any]:
        overall_started = time.perf_counter()
        stage_started = overall_started
        stage_timings: list[dict[str, Any]] = []

        def finish_stage(key: str, label: str, *, status: str = "completed") -> None:
            nonlocal stage_started
            now = time.perf_counter()
            stage_timings.append({
                "key": key,
                "label": label,
                "duration_ms": max(0, round((now - stage_started) * 1000)),
                "status": status,
            })
            stage_started = now

        normalized_code = str(stock_code or "").strip().upper()
        if progress_callback:
            progress_callback(3, "正在准备风控模板与交易上下文")
        template = self.template_service.get_template()
        template_prompt = {
            "name": template["name"],
            "decision_instruction": template["decision_instruction"],
            "buy_score_threshold": template["buy_score_threshold"],
            "watch_score_threshold": template["watch_score_threshold"],
            "minimum_research_coverage": template["minimum_research_coverage"],
            "sections": [
                {
                    "key": section["key"],
                    "title": section["title"],
                    "instruction": section["instruction"],
                    "weight": section["weight"],
                }
                for section in template["sections"]
                if section.get("enabled")
            ],
            "research_dimensions": [
                {
                    "key": dimension["key"],
                    "title": dimension["title"],
                    "instruction": dimension["instruction"],
                    "bull_weight": dimension["bull_weight"],
                    "neutral_weight": dimension["neutral_weight"],
                    "bear_weight": dimension["bear_weight"],
                    "enabled": dimension.get("enabled", True),
                }
                for dimension in template["research_dimensions"]
                if dimension.get("enabled", True)
            ],
        }
        finish_stage("prepare", "准备模板与交易上下文")
        def analysis_progress(progress: int, message: str) -> None:
            if progress_callback:
                mapped = 8 + round(max(0, min(100, int(progress))) * 0.72)
                progress_callback(min(80, mapped), message)

        analysis = self.analysis_service.analyze_stock(
            normalized_code,
            report_type="detailed",
            force_refresh=True,
            send_notification=False,
            query_id=query_id,
            trace_id=trace_id,
            progress_callback=analysis_progress,
            analysis_phase="auto",
            query_source="trading_risk",
            portfolio_context={
                "risk_report_template": template_prompt,
                "trade_risk_context": {
                    "sector": self._text(sector),
                    "holding_period": holding_period,
                    "emotion_state": emotion_state,
                },
            },
            force_agent=True,
        )
        if not analysis:
            reason = getattr(self.analysis_service, "last_error", None) or "智能体未返回可用分析结果"
            raise TradingRiskAnalysisError(reason)
        finish_stage("primary_analysis", "行情、情报与首轮 Agent")
        if progress_callback:
            progress_callback(82, "Agent 分析完成，正在执行九维研究融合")

        report = self._mapping(analysis.get("report"))
        meta = self._mapping(report.get("meta"))
        summary = self._mapping(report.get("summary"))
        strategy = self._mapping(report.get("strategy"))
        details = self._mapping(report.get("details"))
        dashboard = self._mapping(report.get("dashboard"))
        core = self._mapping(dashboard.get("core_conclusion"))
        intelligence = self._mapping(dashboard.get("intelligence"))
        battle_plan = self._mapping(dashboard.get("battle_plan"))
        position_strategy = self._mapping(battle_plan.get("position_strategy"))
        phase_decision = self._mapping(dashboard.get("phase_decision"))
        phase_context = self._mapping(phase_decision.get("phase_context")) or self._mapping(meta.get("market_phase_summary"))
        signal_attribution = self._mapping(dashboard.get("signal_attribution"))
        data_perspective = self._mapping(dashboard.get("data_perspective"))

        raw_action = self._text(summary.get("action")) or self._text(summary.get("operation_advice"))
        model_action = self._normalize_action(raw_action)
        current_price = self._positive_number(meta.get("current_price"))
        entry_raw = strategy.get("ideal_buy")
        entry_low, entry_high = self._price_range(entry_raw)
        entry_price = entry_low or parse_sniper_value(entry_raw) or current_price
        stop_loss = parse_sniper_value(strategy.get("stop_loss"))
        take_profit = parse_sniper_value(strategy.get("take_profit"))

        immediate_action = self._text(phase_decision.get("immediate_action"))
        risk_alerts = self._text_list(intelligence.get("risk_alerts"))
        catalysts = self._text_list(intelligence.get("positive_catalysts"))
        watch_conditions = self._text_list(phase_decision.get("watch_conditions"))
        checklist = self._text_list(battle_plan.get("action_checklist"))
        entry_signal = self._entry_signal(
            model_action=model_action,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            immediate_action=immediate_action,
            technical_text=" ".join(
                self._text(value)
                for value in (
                    details.get("technical_analysis"),
                    details.get("ma_analysis"),
                    details.get("volume_analysis"),
                )
                if self._text(value)
            ),
        )
        timing = self._timing_decision(
            now=self.now_provider(),
            phase_context=phase_context,
            change_pct=self._number(meta.get("change_pct")),
            entry_signal=entry_signal,
            model_action=model_action,
        )

        score = self._number(summary.get("sentiment_score")) or 50.0
        ai_position_pct, ai_position_text = self._position_pct(
            position_strategy.get("suggested_position"),
            model_action=model_action,
            score=score,
        )
        confidence_text = self._text(summary.get("confidence_level")) or self._text(core.get("confidence_level")) or "中"
        confidence = self._confidence(confidence_text)
        data_quality = self._data_quality(
            current_price=current_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            technical=details.get("technical_analysis"),
            news=details.get("news_summary"),
        )
        candidate_action = model_action if model_action in BUY_ACTIONS else "watch"
        invalidation = (
            self._text(position_strategy.get("risk_control"))
            or self._text(details.get("risk_warning"))
            or (f"有效跌破止损价 {stop_loss:.2f}" if stop_loss else "入场逻辑或消息催化失效")
        )
        stock_name = self._text(analysis.get("stock_name")) or normalized_code
        source_payload = {
            "query_id": analysis.get("query_id"),
            "model_action": model_action,
            "entry_signal": entry_signal,
            "ai_position_pct": ai_position_pct,
            "news_risks": risk_alerts[:8],
            "emotion_state": emotion_state,
            "risk_report_template_version": template["version"],
        }
        candidate = TradeCandidate(
            stock_code=normalized_code,
            stock_name=stock_name,
            market="cn",
            sector=self._text(sector),
            action=candidate_action,
            entry_price=entry_price,
            entry_low=entry_low,
            entry_high=entry_high,
            stop_loss=stop_loss,
            target_price=take_profit,
            invalidation=invalidation,
            holding_period=holding_period,
            requested_position_pct=ai_position_pct,
            lot_size=100,
            data_quality_level=data_quality,
            confidence=confidence,
            emotion_state=emotion_state,
            source_type="trading_agent",
            source_ref=self._text(analysis.get("query_id")),
            source_payload=source_payload,
        )
        evaluation = self.discipline_service.evaluate(candidate)
        final_position_pct = float(evaluation.allowed_position_pct or 0.0)
        risk_flags = self._unique_texts([
            *risk_alerts,
            self._text(details.get("risk_warning")),
            *(rule.summary for rule in evaluation.rules if rule.status in {"warn", "block"}),
        ])
        fusion_kwargs = {
            "template": template,
            "model_action": model_action,
            "entry_signal": entry_signal,
            "details": details,
            "dashboard": dashboard,
            "catalysts": catalysts,
            "news_risks": risk_alerts,
            "current_price": current_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "data_quality": data_quality,
            "change_pct": self._number(meta.get("change_pct")),
            "entry_low": entry_low,
            "entry_high": entry_high,
            "technical_context": data_perspective,
        }
        raw_decision_matrix = report.get("decision_matrix")
        intelligence_evidence = [
            dict(item)
            for item in report.get("intelligence_evidence") or []
            if isinstance(item, Mapping)
        ]
        fusion_kwargs["intelligence_evidence"] = intelligence_evidence
        research_fusion = self.fusion_service.fuse(
            raw_matrix=raw_decision_matrix,
            **fusion_kwargs,
        )
        finish_stage("initial_fusion", "九维初次融合")
        mandatory_missing = self._mandatory_missing_questions(research_fusion)
        enrichment_meta: dict[str, Any] = {
            "attempted": False,
            "triggered_by": "mandatory_dimension_gap",
            "missing_before": len(mandatory_missing),
            "resolved_count": 0,
            "remaining_count": len(mandatory_missing),
        }
        if mandatory_missing:
            enrichment_meta["attempted"] = True
            if progress_callback:
                progress_callback(84, f"前四维存在 {len(mandatory_missing)} 项证据缺口，正在轻量补充")

            enrichment_text = None
            generator = getattr(self.analysis_service, "generate_structured_text", None)
            if callable(generator):
                enrichment_text = generator(
                    self._build_lightweight_enrichment_prompt(
                        stock_code=normalized_code,
                        stock_name=stock_name,
                        missing_questions=mandatory_missing,
                        report=report,
                        research_fusion=research_fusion,
                    ),
                    max_tokens=4096,
                    timeout_seconds=60,
                )
            enrichment_matrix = self._parse_lightweight_enrichment(enrichment_text, mandatory_missing)
            if isinstance(enrichment_matrix, Mapping):
                raw_decision_matrix = self._merge_decision_matrices(
                    raw_decision_matrix,
                    enrichment_matrix,
                )
                research_fusion = self.fusion_service.fuse(
                    raw_matrix=raw_decision_matrix,
                    **fusion_kwargs,
                )
                remaining = self._mandatory_missing_questions(research_fusion)
                enrichment_meta.update({
                    "result_received": True,
                    "resolved_count": max(0, len(mandatory_missing) - len(remaining)),
                    "remaining_count": len(remaining),
                    "query_id": f"{analysis.get('query_id') or normalized_code}-matrix-enrichment",
                    "model_used": meta.get("model_used"),
                    "mode": "lightweight_structured_retry",
                })
            else:
                enrichment_meta.update({
                    "result_received": False,
                    "mode": "lightweight_structured_retry",
                    "error": getattr(self.analysis_service, "last_error", None) or "轻量补充未返回decision_matrix",
                })
        finish_stage(
            "matrix_enrichment",
            "缺失问题轻量补充",
            status="completed" if enrichment_meta.get("result_received") else "skipped" if not mandatory_missing else "degraded",
        )
        research_fusion["mandatory_enrichment"] = enrichment_meta
        diagnostic_summary = self._mapping(analysis.get("diagnostic_summary"))
        diagnostic_components = self._mapping(diagnostic_summary.get("components"))
        daily_diagnostic = self._mapping(diagnostic_components.get("daily_data"))
        daily_data_ready = self._daily_data_ready(daily_diagnostic)
        if not daily_data_ready:
            research_fusion["gate_passed"] = False
            gate_reasons = list(research_fusion.get("gate_reasons") or [])
            if "daily_data_required" not in gate_reasons:
                gate_reasons.append("daily_data_required")
            research_fusion["gate_reasons"] = gate_reasons
            advisory_vetoes = list(research_fusion.get("advisory_vetoes") or [])
            advisory_vetoes.append({
                "code": "daily_data_required",
                "reason": "日线数据未进入本次分析输入，禁止形成可执行买入结论。",
            })
            research_fusion["advisory_vetoes"] = advisory_vetoes
        if progress_callback:
            progress_callback(90, "研究融合完成，正在交叉验证风险与纪律闸门")
        risk_flags = self._unique_texts([
            *risk_flags,
            None if daily_data_ready else "日线数据未进入本次分析输入，当前结论不可执行。",
            *(item.get("reason") for item in research_fusion.get("advisory_vetoes", [])),
            *(item.get("summary") for item in research_fusion.get("conflicts", []) if item.get("severity") == "high"),
        ])
        scoring = self._score_report(
            template=template,
            model_action=model_action,
            entry_signal=entry_signal,
            current_price=current_price,
            entry_low=entry_low,
            entry_high=entry_high,
            stop_loss=stop_loss,
            take_profit=take_profit,
            catalysts=catalysts,
            news_risks=risk_alerts,
            news_sentiment=self._text(intelligence.get("sentiment_summary")) or self._text(details.get("market_sentiment")),
            evaluation=evaluation,
            emotion_state=emotion_state,
            timing=timing,
        )
        gate_score = float(scoring["total_score"])
        research_score = float(research_fusion["score"])
        final_score = round(min(gate_score, research_score), 1)
        scoring.update({
            "gate_score": gate_score,
            "research_score": research_score,
            "research_confidence": research_fusion["confidence"],
            "research_coverage": research_fusion["coverage"],
            "total_score": final_score,
            "label": self._score_label(
                final_score,
                buy_threshold=float(scoring["buy_score_threshold"]),
                watch_threshold=float(scoring["watch_score_threshold"]),
            ),
        })
        source_payload["risk_report_score"] = scoring["total_score"]
        source_payload["research_fusion"] = {
            "score": research_score,
            "coverage": research_fusion["coverage"],
            "confidence": research_fusion["confidence"],
            "market_regime": research_fusion["market_regime"],
            "gate_passed": research_fusion["gate_passed"],
            "question_coverage": research_fusion.get("question_coverage"),
            "unknown_question_count": research_fusion.get("unknown_question_count"),
            "mandatory_question_coverage": research_fusion.get("mandatory_question_coverage"),
            "mandatory_enrichment": research_fusion.get("mandatory_enrichment"),
        }
        can_buy = (
            model_action in BUY_ACTIONS
            and entry_signal["status"] == "confirmed"
            and evaluation.verdict != "block"
            and final_position_pct > 0
            and scoring["total_score"] >= scoring["buy_score_threshold"]
            and research_fusion["gate_passed"]
            and daily_data_ready
            and timing["allows_new_position"]
        )
        verdict = self._verdict(
            model_action=model_action,
            can_buy=can_buy,
            evaluation_verdict=evaluation.verdict,
        )
        reasons = self._unique_texts([
            self._text(core.get("one_sentence")),
            self._text(details.get("buy_reason")),
            self._text(signal_attribution.get("strongest_bullish_signal")),
            *(research_fusion.get("bull_arguments") or [])[:2],
            *entry_signal["reasons"],
        ])
        add_conditions = self._add_conditions(
            can_buy=can_buy,
            entry_high=entry_high or entry_price,
            final_position_pct=final_position_pct,
            watch_conditions=watch_conditions,
        )
        reduce_conditions = self._reduce_conditions(
            stop_loss=stop_loss,
            take_profit=take_profit,
            risk_flags=risk_flags,
        )
        emotion_label = EMOTION_LABELS.get(emotion_state, emotion_state)
        emotion_rule = next((rule for rule in evaluation.rules if rule.id == "emotion-state"), None)
        decision_sources = {
            "query_id": analysis.get("query_id"),
            "trace_id": analysis.get("trace_id"),
            "query_source": "trading_risk",
            "model_used": meta.get("model_used"),
            "source_status": research_fusion["source_status"],
            "data_quality": data_quality,
            "research_coverage": research_fusion["coverage"],
            "model_dimension_count": research_fusion["model_dimension_count"],
            "enabled_dimension_count": research_fusion["enabled_dimension_count"],
            "question_coverage": research_fusion.get("question_coverage"),
            "unknown_question_count": research_fusion.get("unknown_question_count"),
            "mandatory_question_coverage": research_fusion.get("mandatory_question_coverage"),
            "mandatory_enrichment": research_fusion.get("mandatory_enrichment"),
            "diagnostic_status": diagnostic_summary.get("status"),
            "diagnostic_reason": diagnostic_summary.get("reason"),
            "diagnostic_components": diagnostic_components,
            "daily_data_ready": daily_data_ready,
            "data_sources": research_fusion.get("data_sources") or [],
            "dimensions": [
                {
                    "key": item.get("key"),
                    "title": item.get("title"),
                    "source": item.get("source"),
                    "data_status": item.get("data_status"),
                    "sources": item.get("sources") or [],
                    "evidence": item.get("evidence") or [],
                }
                for item in research_fusion.get("dimensions") or []
            ],
        }
        source_payload.update({
            "trace_id": analysis.get("trace_id"),
            "model_used": meta.get("model_used"),
            "source_status": research_fusion["source_status"],
            "diagnostic_status": diagnostic_summary.get("status"),
        })
        response = {
            "report_title": "交易纪律风险报告",
            "query_id": analysis.get("query_id"),
            "trace_id": analysis.get("trace_id"),
            "generated_at": self.now_provider().isoformat(),
            "stock_code": normalized_code,
            "stock_name": stock_name,
            "instrument_type": "etf" if self._is_etf(normalized_code, stock_name) else "stock",
            "decision": {
                "verdict": verdict,
                "can_buy": can_buy,
                "model_action": model_action,
                "operation_advice": self._text(summary.get("operation_advice")) or raw_action or "观望",
                "conclusion": self._text(core.get("one_sentence")) or self._text(summary.get("analysis_summary")) or "暂无明确结论",
                "confidence": confidence_text,
                "score": scoring["total_score"],
                "score_label": scoring["label"],
                "reasons": reasons,
                "risk_flags": risk_flags,
            },
            "market_news": {
                "summary": self._text(details.get("news_summary")) or self._text(intelligence.get("latest_news")) or "暂无有效消息摘要",
                "sentiment": self._text(intelligence.get("sentiment_summary")) or self._text(details.get("market_sentiment")) or "中性",
                "catalysts": catalysts,
                "risks": risk_alerts,
                "earnings_outlook": self._text(intelligence.get("earnings_outlook")),
            },
            "technical": {
                "current_price": current_price,
                "change_pct": self._number(meta.get("change_pct")),
                "trend": self._text(summary.get("trend_prediction")) or "未知",
                "summary": self._technical_summary(
                    self._text(details.get("technical_analysis")),
                    self._mapping(data_perspective.get("price_position")),
                ),
                "ma_analysis": (
                    self._text(details.get("ma_analysis"))
                    or self._moving_average_summary(self._mapping(data_perspective.get("price_position")))
                ),
                "volume_analysis": (
                    self._text(details.get("volume_analysis"))
                    or self._volume_summary(self._mapping(data_perspective.get("volume_analysis")))
                ),
                "pattern_analysis": self._text(details.get("pattern_analysis")),
                "price_position": self._mapping(data_perspective.get("price_position")),
                "signal_attribution": signal_attribution,
                "entry_signal": entry_signal,
                "timing": timing,
                "data_quality": data_quality,
                "daily_data_ready": daily_data_ready,
            },
            "trade_plan": {
                "entry_price": entry_price,
                "entry_low": entry_low,
                "entry_high": entry_high,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "ai_position_pct": ai_position_pct,
                "ai_position_text": ai_position_text,
                "final_position_pct": final_position_pct,
                "add_conditions": add_conditions,
                "reduce_conditions": reduce_conditions,
                "invalidation": invalidation,
                "holding_period": holding_period,
            },
            "emotion": {
                "state": emotion_state,
                "label": emotion_label,
                "impact": emotion_rule.summary if emotion_rule else "未触发额外情绪约束。",
                "requires_cooldown": emotion_state in {"revenge", "fomo", "overconfident", "fatigued"},
            },
            "scoring": scoring,
            "research_fusion": research_fusion,
            "decision_sources": decision_sources,
            "template": template,
            "candidate": candidate.__dict__,
            "discipline": evaluation.as_dict(),
            "phase_decision": phase_decision,
            "checklist": checklist,
        }
        finish_stage("discipline_report", "纪律闸门与报告生成")
        diagnostic_llm = self._mapping(self._mapping(diagnostic_components.get("llm")).get("details"))
        performance = {
            "total_ms": max(0, round((time.perf_counter() - overall_started) * 1000)),
            "primary_llm_ms": self._number(diagnostic_llm.get("duration_ms")),
            "stages": stage_timings,
        }
        response["performance"] = performance
        decision_sources["performance"] = performance
        if progress_callback:
            progress_callback(96, "风控结论已生成，正在保存请求记录")
        return response

    @staticmethod
    def _mapping(value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, Mapping) else {}

    @staticmethod
    def _text(value: Any) -> str:
        return " ".join(str(value or "").split()).strip()

    @classmethod
    def _text_list(cls, value: Any) -> list[str]:
        if isinstance(value, (list, tuple)):
            return cls._unique_texts([cls._text(item) for item in value])
        text = cls._text(value)
        return [text] if text else []

    @classmethod
    def _mandatory_missing_questions(cls, fusion: Mapping[str, Any]) -> list[dict[str, str]]:
        missing: list[dict[str, str]] = []
        dimensions = fusion.get("dimensions") if isinstance(fusion, Mapping) else None
        if not isinstance(dimensions, list):
            return missing
        for item in dimensions:
            dimension = cls._mapping(item)
            key = cls._text(dimension.get("key"))
            if key not in MANDATORY_RESEARCH_DIMENSION_KEYS:
                continue
            checks = dimension.get("checks")
            if not isinstance(checks, list):
                continue
            for raw_check in checks:
                check = cls._mapping(raw_check)
                unavailable_reason = cls._text(check.get("unavailable_reason"))
                if check.get("status") in {"supported", "risk"} and "未提供该项证据" not in unavailable_reason:
                    continue
                missing.append({
                    "dimension": key,
                    "key": cls._text(check.get("key")),
                    "question": cls._text(check.get("question")),
                })
        return missing

    @classmethod
    def _build_lightweight_enrichment_prompt(
        cls,
        *,
        stock_code: str,
        stock_name: str,
        missing_questions: list[dict[str, str]],
        report: Mapping[str, Any],
        research_fusion: Mapping[str, Any],
    ) -> str:
        details = cls._mapping(report.get("details"))
        dashboard = cls._mapping(report.get("dashboard"))
        compact_dimensions = []
        for raw_dimension in research_fusion.get("dimensions") or []:
            dimension = cls._mapping(raw_dimension)
            if cls._text(dimension.get("key")) not in MANDATORY_RESEARCH_DIMENSION_KEYS:
                continue
            compact_dimensions.append({
                "key": dimension.get("key"),
                "summary": dimension.get("summary"),
                "checks": [
                    {
                        "key": check.get("key"),
                        "status": check.get("status"),
                        "answer": check.get("answer"),
                        "value": check.get("value"),
                        "evidence": check.get("evidence"),
                        "sources": check.get("sources"),
                    }
                    for check in dimension.get("checks") or []
                    if isinstance(check, Mapping)
                ],
            })
        evidence_context = {
            "stock_code": stock_code,
            "stock_name": stock_name,
            "market": cls._mapping(report.get("meta")),
            "details": {
                key: details.get(key)
                for key in (
                    "news_summary", "technical_analysis", "ma_analysis", "volume_analysis",
                    "fundamental_analysis", "company_highlights", "sector_position", "market_sentiment",
                )
                if details.get(key)
            },
            "intelligence": cls._mapping(dashboard.get("intelligence")),
            "data_perspective": cls._mapping(dashboard.get("data_perspective")),
            "existing_dimensions": compact_dimensions,
            "data_sources": list(research_fusion.get("data_sources") or [])[:20],
        }
        return "\n".join([
            "你是交易风控矩阵的结构化补充器。只使用下方已取得的证据回答缺失问题，不重新分析整份报告，不调用外部工具，不补写未要求的问题。",
            "只输出一个 JSON 对象，不要 Markdown、解释或代码围栏。格式必须是：",
            '{"decision_matrix":{"dimensions":[{"key":"money_flow","summary":"...","checks":[{"key":"main_flow","status":"supported|risk|unknown","answer":"...","value":"...","logic":"...","evidence":["..."],"sources":["..."]}]}]}}',
            "只有存在可验证证据时才能使用 supported 或 risk；证据不足必须使用 unknown，禁止虚构数值、日期和来源。",
            f"缺失问题：{json.dumps(missing_questions, ensure_ascii=False, separators=(',', ':'))}",
            f"已有证据：{json.dumps(evidence_context, ensure_ascii=False, separators=(',', ':'), default=str)}",
        ])

    @classmethod
    def _parse_lightweight_enrichment(
        cls,
        text: Any,
        missing_questions: list[dict[str, str]],
    ) -> Optional[dict[str, Any]]:
        raw = str(text or "").strip()
        if not raw:
            return None
        fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, flags=re.DOTALL | re.IGNORECASE)
        if fence:
            raw = fence.group(1).strip()
        try:
            payload = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None
        if not isinstance(payload, Mapping):
            return None
        matrix = cls._mapping(payload.get("decision_matrix")) or dict(payload)
        dimensions = matrix.get("dimensions")
        if not isinstance(dimensions, list):
            return None
        allowed = {
            (cls._text(item.get("dimension")), cls._text(item.get("key")))
            for item in missing_questions
        }
        filtered_dimensions = []
        for raw_dimension in dimensions:
            dimension = cls._mapping(raw_dimension)
            dimension_key = cls._text(dimension.get("key"))
            if dimension_key not in MANDATORY_RESEARCH_DIMENSION_KEYS:
                continue
            checks = [
                dict(check)
                for check in dimension.get("checks") or []
                if isinstance(check, Mapping)
                and (dimension_key, cls._text(check.get("key"))) in allowed
            ]
            if checks:
                filtered_dimensions.append({**dimension, "key": dimension_key, "checks": checks})
        return {"dimensions": filtered_dimensions} if filtered_dimensions else None

    @classmethod
    def _merge_decision_matrices(cls, primary: Any, enrichment: Any) -> dict[str, Any]:
        base = cls._mapping(primary)
        supplemental = cls._mapping(enrichment)

        def dimension_map(matrix: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
            raw = matrix.get("dimensions")
            candidates = raw if isinstance(raw, list) else []
            return {
                cls._text(item.get("key")): dict(item)
                for item in candidates
                if isinstance(item, Mapping) and cls._text(item.get("key")) in RESEARCH_DIMENSION_KEYS
            }

        primary_dimensions = dimension_map(base)
        enrichment_dimensions = dimension_map(supplemental)
        merged_dimensions: list[dict[str, Any]] = []
        for key in RESEARCH_DIMENSION_KEYS:
            original = dict(primary_dimensions.get(key) or {})
            extra = dict(enrichment_dimensions.get(key) or {})
            if not original and not extra:
                continue
            if key not in MANDATORY_RESEARCH_DIMENSION_KEYS:
                merged_dimensions.append(original or extra)
                continue
            merged = {**original, **extra}
            original_checks = {
                cls._text(item.get("key")): dict(item)
                for item in original.get("checks", [])
                if isinstance(item, Mapping) and cls._text(item.get("key"))
            }
            extra_checks = {
                cls._text(item.get("key")): dict(item)
                for item in extra.get("checks", [])
                if isinstance(item, Mapping) and cls._text(item.get("key"))
            }
            merged_checks = []
            for check_key in dict.fromkeys([*original_checks, *extra_checks]):
                original_check = original_checks.get(check_key)
                extra_check = extra_checks.get(check_key)
                if extra_check and extra_check.get("status") in {"supported", "risk"}:
                    merged_checks.append(extra_check)
                else:
                    merged_checks.append(original_check or extra_check)
            if merged_checks:
                merged["checks"] = merged_checks
            for list_key in ("evidence", "risks", "sources"):
                merged[list_key] = cls._unique_texts([
                    *cls._text_list(original.get(list_key)),
                    *cls._text_list(extra.get(list_key)),
                ])
            merged_dimensions.append(merged)

        merged_matrix = dict(base)
        for key in ("market_regime", "conflict_resolution"):
            if supplemental.get(key):
                merged_matrix[key] = supplemental[key]
        for key in ("bull_arguments", "bear_arguments", "conflicts", "risk_cross_validation", "scenarios"):
            if not merged_matrix.get(key) and supplemental.get(key):
                merged_matrix[key] = supplemental[key]
        merged_matrix["dimensions"] = merged_dimensions
        data_sources = []
        seen_sources = set()
        for item in [*(base.get("data_sources") or []), *(supplemental.get("data_sources") or [])]:
            if not isinstance(item, Mapping):
                continue
            marker = (
                cls._text(item.get("data_point")),
                cls._text(item.get("source")),
                cls._text(item.get("date")),
                cls._text(item.get("value")),
            )
            if marker in seen_sources:
                continue
            seen_sources.add(marker)
            data_sources.append(dict(item))
        merged_matrix["data_sources"] = data_sources
        return merged_matrix

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        try:
            number = float(value)
            return number if number == number else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _positive_number(cls, value: Any) -> Optional[float]:
        number = cls._number(value)
        return number if number is not None and number > 0 else None

    @staticmethod
    def _daily_data_ready(component: dict[str, Any]) -> bool:
        status = str(component.get("status") or "").strip().lower()
        details = component.get("details") if isinstance(component.get("details"), dict) else {}
        input_status = str(details.get("analysis_input_status") or "").strip().lower()
        if input_status in {"missing", "fetch_failed", "not_supported"}:
            return False
        if status == "ok":
            return True
        if status == "degraded":
            return input_status in {"available", "fallback", "stale", "estimated", "partial", ""}
        return False

    @classmethod
    def _technical_summary(
        cls,
        technical_analysis: str,
        price_position: dict[str, Any],
    ) -> str:
        if technical_analysis:
            return technical_analysis
        values = []
        for label, key in (("MA5", "ma5"), ("MA10", "ma10"), ("MA20", "ma20"), ("MA60", "ma60")):
            number = cls._number(price_position.get(key))
            if number is not None:
                values.append(f"{label}={number:.2f}")
        status = cls._text(price_position.get("bias_status"))
        if values:
            suffix = f"；{status}" if status else ""
            return f"日线均线数据已载入：{', '.join(values)}{suffix}"
        return "技术数据不足"

    @classmethod
    def _moving_average_summary(cls, price_position: Mapping[str, Any]) -> str:
        values = []
        for label, key in (("MA5", "ma5"), ("MA10", "ma10"), ("MA20", "ma20"), ("MA60", "ma60")):
            number = cls._number(price_position.get(key))
            if number is not None and number > 0:
                values.append(f"{label}={number:.2f}")
        status = cls._text(price_position.get("bias_status"))
        if not values:
            return ""
        return "，".join(values) + (f"；{status}" if status else "")

    @classmethod
    def _volume_summary(cls, volume_context: Mapping[str, Any]) -> str:
        values = []
        for label, key in (("实时量比", "volume_ratio"), ("5日量比", "volume_ratio_5d"), ("换手率", "turnover_rate")):
            number = cls._number(volume_context.get(key))
            if number is not None:
                suffix = "%" if key == "turnover_rate" else ""
                values.append(f"{label}={number:.2f}{suffix}")
        values.extend(
            item for item in (
                cls._text(volume_context.get("volume_status")),
                cls._text(volume_context.get("volume_trend")),
            ) if item
        )
        return "，".join(values)

    @classmethod
    def _price_range(cls, value: Any) -> tuple[Optional[float], Optional[float]]:
        text = cls._text(value).replace(",", "")
        text = re.sub(r"(?i)MA\s*\d+", "", text)
        text = re.sub(r"\d+\s*日线", "", text)
        numbers = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", text)]
        prices = [item for item in numbers if item > 0]
        if len(prices) >= 2:
            return min(prices[:2]), max(prices[:2])
        if len(prices) == 1:
            return prices[0], prices[0]
        return None, None

    @classmethod
    def _position_pct(cls, value: Any, *, model_action: str, score: float) -> tuple[float, str]:
        text = cls._text(value)
        percent = re.findall(r"(\d+(?:\.\d+)?)\s*%", text)
        if percent:
            return min(100.0, max(0.0, float(percent[0]))), text
        ratios = re.findall(r"(\d+(?:\.\d+)?)\s*成", text)
        if ratios:
            return min(100.0, max(0.0, float(ratios[0]) * 10.0)), text
        if "半仓" in text:
            return 50.0, text
        if model_action not in BUY_ACTIONS:
            return 0.0, text or "不新增仓位"
        fallback = 10.0 if score >= 75 else 5.0
        return fallback, text or f"试仓 {fallback:.0f}%"

    @staticmethod
    def _normalize_action(value: str) -> str:
        text = value.lower()
        if any(token in text for token in ("加仓", "add")):
            return "add"
        if any(token in text for token in ("买入", "buy")):
            return "buy"
        if any(token in text for token in ("减仓", "reduce")):
            return "reduce"
        if any(token in text for token in ("卖出", "sell")):
            return "sell"
        if any(token in text for token in ("回避", "avoid")):
            return "avoid"
        return "watch"

    @classmethod
    def _entry_signal(
        cls,
        *,
        model_action: str,
        entry_price: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
        immediate_action: str,
        technical_text: str,
    ) -> dict[str, Any]:
        reasons: list[str] = []
        if model_action not in BUY_ACTIONS:
            return {"status": "absent", "label": "无买入信号", "reasons": ["智能体当前未给出买入或加仓动作。"]}
        if entry_price and stop_loss and take_profit:
            reasons.append("入场、止损和目标价已形成完整价格结构。")
        else:
            reasons.append("入场、止损或目标价缺失，暂不能执行。")
        wait_markers = ("等待", "观察", "禁止", "不追", "无盘中动作")
        bearish_markers = ("空头", "破位", "死叉", "放量下跌", "趋势转弱")
        waiting = any(marker in immediate_action for marker in wait_markers)
        bearish = any(marker in technical_text for marker in bearish_markers)
        if immediate_action:
            reasons.append(f"市场阶段动作：{immediate_action}")
        if bearish:
            reasons.append("技术面仍含空头或破位信号。")
        confirmed = bool(entry_price and stop_loss and take_profit and not waiting and not bearish)
        return {
            "status": "confirmed" if confirmed else "pending",
            "label": "明确入场信号" if confirmed else "等待入场确认",
            "reasons": reasons,
        }

    @staticmethod
    def _confidence(value: str) -> float:
        if "高" in value or value.lower() == "high":
            return 0.85
        if "低" in value or value.lower() == "low":
            return 0.4
        return 0.65

    @staticmethod
    def _data_quality(*, current_price: Any, stop_loss: Any, take_profit: Any, technical: Any, news: Any) -> str:
        available = sum(bool(item) for item in (current_price, stop_loss, take_profit, technical, news))
        return "high" if available >= 5 else "medium" if available >= 3 else "poor"

    @classmethod
    def _timing_decision(
        cls,
        *,
        now: datetime,
        phase_context: dict[str, Any],
        change_pct: Optional[float],
        entry_signal: dict[str, Any],
        model_action: str,
    ) -> dict[str, Any]:
        phase = str(phase_context.get("phase") or "unknown").strip().lower()
        market_time = str(phase_context.get("market_local_time") or "")
        time_match = re.search(r"(?:T|\s|^)(\d{1,2}):(\d{2})", market_time)
        market_hour = int(time_match.group(1)) if time_match else now.hour
        if phase == "premarket":
            bucket, label = "premarket", "盘前"
        elif phase in {"postmarket", "non_trading"}:
            bucket, label = "postmarket", "盘后 / 非交易时段"
        elif phase == "lunch_break":
            bucket, label = "lunch", "午间休市"
        elif phase == "closing_auction":
            bucket, label = "afternoon", "尾盘"
        elif phase == "intraday":
            bucket, label = ("morning", "早盘") if market_hour < 12 else ("afternoon", "午后")
        else:
            bucket, label = "unknown", "时点未知"

        move = change_pct if change_pct is not None else 0.0
        confirmed = entry_signal.get("status") == "confirmed" and model_action in BUY_ACTIONS
        action = "按入场信号执行" if confirmed else "等待明确入场信号"
        rationale = "当前涨跌幅未触发时点反向规则。"
        next_check = "下一次价格或量能确认"
        allows_new_position = confirmed
        timing_score = 85.0 if confirmed else 45.0

        if bucket in {"premarket", "postmarket"}:
            action = "只制定计划，不执行即时买卖"
            rationale = "当前不在连续交易时段，不能把盘前或盘后信息当成已成交信号。"
            next_check = "下一交易时段开盘后"
            allows_new_position = False
            timing_score = 45.0
        elif bucket == "lunch":
            action = "等待午后开盘确认"
            rationale = "午间价格和量能尚未完成，午后再确认方向。"
            next_check = "午后开盘后 15-30 分钟"
            allows_new_position = False
            timing_score = 50.0
        elif bucket == "morning" and move >= 2.0:
            action = "早盘大涨优先减仓，不追高"
            rationale = "早盘快速拉升容易透支当日空间，已有仓位分批锁定利润，空仓等待回踩。"
            next_check = "午间或首次回踩后"
            allows_new_position = False
            timing_score = 35.0
        elif bucket == "morning" and move <= -2.0:
            action = "支撑确认后分批买入 / 加仓" if confirmed else "早盘大跌先等止跌信号"
            rationale = "大跌本身不是买点；只有支撑、量价和入场信号同时确认才允许分批操作，浮亏仓位不得摊平。"
            next_check = "早盘止跌并重新站稳入场区间后"
            allows_new_position = confirmed
            timing_score = 80.0 if confirmed else 35.0
        elif bucket == "afternoon" and move >= 2.0:
            action = "午后大涨优先减仓"
            rationale = "午后拉升留给回撤处理的时间更少，已有仓位分批兑现，不新增追高仓位。"
            next_check = "尾盘量价确认"
            allows_new_position = False
            timing_score = 30.0
        elif bucket == "afternoon" and move <= -2.0:
            action = "今日不接飞刀，下一交易日再买"
            rationale = "午后大跌缺少当日修复窗口，等待次日开盘和支撑确认后再评估。"
            next_check = "下一交易日开盘后 15-30 分钟"
            allows_new_position = False
            timing_score = 25.0

        return {
            "phase": phase,
            "bucket": bucket,
            "label": label,
            "change_pct": change_pct,
            "action": action,
            "rationale": rationale,
            "next_check": next_check,
            "allows_new_position": allows_new_position,
            "score": timing_score,
        }

    @classmethod
    def _score_report(
        cls,
        *,
        template: dict[str, Any],
        model_action: str,
        entry_signal: dict[str, Any],
        current_price: Optional[float],
        entry_low: Optional[float],
        entry_high: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
        catalysts: list[str],
        news_risks: list[str],
        news_sentiment: str,
        evaluation: Any,
        emotion_state: str,
        timing: dict[str, Any],
    ) -> dict[str, Any]:
        sentiment = news_sentiment.lower()
        market_score = 60.0 + min(20.0, len(catalysts) * 5.0) - min(40.0, len(news_risks) * 10.0)
        if any(token in sentiment for token in ("积极", "正面", "利好", "positive")):
            market_score += 10.0
        if any(token in sentiment for token in ("消极", "负面", "利空", "negative")):
            market_score -= 15.0

        signal_status = entry_signal.get("status")
        technical_score = {"confirmed": 85.0, "pending": 50.0, "absent": 20.0}.get(signal_status, 30.0)
        if model_action in BUY_ACTIONS:
            technical_score += 10.0
        elif model_action in SELL_ACTIONS:
            technical_score -= 20.0

        timing_score = float(timing.get("score") or 0.0)
        if current_price and entry_low and entry_high and entry_low <= current_price <= entry_high:
            timing_score += 5.0

        reward_risk = cls._number(getattr(evaluation, "reward_risk_ratio", None))
        position_score = 20.0
        if stop_loss and take_profit:
            position_score += 25.0
        if reward_risk is not None:
            if reward_risk >= 2.0:
                position_score += 45.0
            elif reward_risk >= 1.5:
                position_score += 30.0
            elif reward_risk >= 1.0:
                position_score += 15.0

        discipline_score = {"pass": 95.0, "warn": 60.0, "block": 0.0}.get(
            str(getattr(evaluation, "verdict", "block")),
            0.0,
        )
        emotion_scores = {
            "neutral": 90.0,
            "calm": 95.0,
            "anxious": 70.0,
            "fomo": 45.0,
            "revenge": 0.0,
            "overconfident": 45.0,
            "fatigued": 65.0,
        }
        raw_scores = {
            "market_news": (market_score, "催化、利空与消息情绪综合评分"),
            "technical": (technical_score, f"技术与模型动作：{model_action}"),
            "entry_timing": (timing_score, f"{timing.get('label')}：{timing.get('action')}"),
            "position_risk": (position_score, f"预期盈亏比 {reward_risk:.2f}:1" if reward_risk is not None else "盈亏比数据不足"),
            "discipline": (discipline_score, f"纪律裁决：{getattr(evaluation, 'verdict', 'block')}"),
            "emotion": (emotion_scores.get(emotion_state, 60.0), f"情绪状态：{EMOTION_LABELS.get(emotion_state, emotion_state)}"),
        }

        section_scores: list[dict[str, Any]] = []
        weighted_total = 0.0
        total_weight = 0.0
        for section in template.get("sections") or []:
            if not section.get("enabled"):
                continue
            key = str(section.get("key") or "")
            raw_score, reason = raw_scores.get(key, (0.0, "未找到对应评分器"))
            score = round(max(0.0, min(100.0, raw_score)), 1)
            weight = max(0.0, float(section.get("weight") or 0.0))
            weighted_total += score * weight
            total_weight += weight
            section_scores.append({
                "key": key,
                "title": section.get("title") or key,
                "score": score,
                "weight": weight,
                "weighted_score": round(score * weight / 100.0, 1),
                "reason": reason,
            })

        total_score = round(weighted_total / total_weight, 1) if total_weight > 0 else 0.0
        buy_threshold = float(template.get("buy_score_threshold") or 75.0)
        watch_threshold = float(template.get("watch_score_threshold") or 55.0)
        label = "高分候选" if total_score >= buy_threshold else "观察候选" if total_score >= watch_threshold else "风险回避"
        return {
            "total_score": total_score,
            "label": label,
            "buy_score_threshold": buy_threshold,
            "watch_score_threshold": watch_threshold,
            "sections": section_scores,
        }

    @staticmethod
    def _score_label(score: float, *, buy_threshold: float, watch_threshold: float) -> str:
        if score >= buy_threshold:
            return "高分候选"
        if score >= watch_threshold:
            return "观察候选"
        return "风险回避"

    @staticmethod
    def _verdict(*, model_action: str, can_buy: bool, evaluation_verdict: str) -> str:
        if model_action in SELL_ACTIONS:
            return "reduce" if model_action in {"reduce", "sell"} else "avoid"
        if evaluation_verdict == "block":
            return "avoid"
        if can_buy:
            return "buy"
        return "wait"

    @classmethod
    def _add_conditions(
        cls,
        *,
        can_buy: bool,
        entry_high: Optional[float],
        final_position_pct: float,
        watch_conditions: list[str],
    ) -> list[str]:
        conditions = list(watch_conditions[:2])
        if entry_high:
            conditions.append(f"价格有效站稳 {entry_high:.2f}，且量价配合后再考虑加仓。")
        conditions.append(f"加仓后单标的总仓位不得超过 {final_position_pct:.2f}%。")
        conditions.append("只允许盈利加仓，不因浮亏摊低成本。")
        if not can_buy:
            conditions.insert(0, "当前尚未通过买入闸门，不执行加仓。")
        return cls._unique_texts(conditions)

    @classmethod
    def _reduce_conditions(
        cls,
        *,
        stop_loss: Optional[float],
        take_profit: Optional[float],
        risk_flags: list[str],
    ) -> list[str]:
        conditions: list[str] = []
        if take_profit:
            conditions.append(f"价格接近 {take_profit:.2f} 时分批止盈，冲高回落则优先减仓。")
        if stop_loss:
            conditions.append(f"有效跌破 {stop_loss:.2f} 立即止损，不补仓等待回本。")
        if risk_flags:
            conditions.append("出现新增重大利空、监管或业绩风险时主动降低仓位。")
        conditions.append("入场逻辑失效或技术趋势转弱时减仓，不等待目标价。")
        return cls._unique_texts(conditions)

    @classmethod
    def _unique_texts(cls, values: list[Any]) -> list[str]:
        result: list[str] = []
        for value in values:
            text = cls._text(value)
            if text and text not in result:
                result.append(text)
        return result

    @staticmethod
    def _is_etf(stock_code: str, stock_name: str) -> bool:
        digits = re.sub(r"\D", "", stock_code)
        return (
            "ETF" in stock_name.upper()
            or (len(digits) == 6 and digits.startswith(ETF_PREFIXES))
        )
