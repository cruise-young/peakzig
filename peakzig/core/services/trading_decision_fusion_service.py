"""Deterministic fusion for the trading-risk research matrix.

The LLM supplies structured observations. This service owns normalization,
weights, coverage, conflict penalties, and risk confirmation so the model
cannot directly override the trading-discipline gate.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Optional

from peakzig.core.services.trading_decision_questionnaire import (
    MANDATORY_DIMENSION_KEYS,
    QUESTION_BANK,
)


RESEARCH_DIMENSION_KEYS = (
    "technical",
    "fundamental",
    "money_flow",
    "sentiment",
    "valuation",
    "moat",
    "business_model",
    "industry",
    "supply_chain",
)

MANDATORY_RESEARCH_DIMENSION_KEYS = MANDATORY_DIMENSION_KEYS

RESEARCH_DIMENSION_TITLES = {
    "technical": "技术面",
    "fundamental": "基本面",
    "valuation": "估值",
    "money_flow": "资金面",
    "sentiment": "市场情绪",
    "moat": "护城河",
    "business_model": "商业模式",
    "industry": "行业景气",
    "supply_chain": "产业链",
}

DEFAULT_REGIME_WEIGHTS = {
    "bull": {
        "technical": 16.0,
        "fundamental": 7.0,
        "valuation": 7.0,
        "money_flow": 16.0,
        "sentiment": 12.0,
        "moat": 8.0,
        "business_model": 8.0,
        "industry": 14.0,
        "supply_chain": 12.0,
    },
    "neutral": {
        "technical": 10.0,
        "fundamental": 14.0,
        "valuation": 14.0,
        "money_flow": 8.0,
        "sentiment": 7.0,
        "moat": 13.0,
        "business_model": 12.0,
        "industry": 11.0,
        "supply_chain": 11.0,
    },
    "bear": {
        "technical": 8.0,
        "fundamental": 14.0,
        "valuation": 16.0,
        "money_flow": 7.0,
        "sentiment": 4.0,
        "moat": 16.0,
        "business_model": 14.0,
        "industry": 11.0,
        "supply_chain": 10.0,
    },
}

_STATUS_FACTOR = {"available": 1.0, "partial": 0.6, "missing": 0.0}
_POSITIVE_MARKERS = (
    "改善",
    "增长",
    "回流",
    "流入",
    "突破",
    "多头",
    "低估",
    "领先",
    "景气",
    "利好",
    "积极",
    "bullish",
    "positive",
)
_NEGATIVE_MARKERS = (
    "恶化",
    "下降",
    "流出",
    "破位",
    "空头",
    "高估",
    "落后",
    "衰退",
    "利空",
    "消极",
    "bearish",
    "negative",
)


class TradingDecisionFusionService:
    """Normalize and fuse a model-produced multi-dimensional decision matrix."""

    def fuse(
        self,
        *,
        raw_matrix: Any,
        template: Mapping[str, Any],
        model_action: str,
        entry_signal: Mapping[str, Any],
        details: Mapping[str, Any],
        dashboard: Mapping[str, Any],
        catalysts: list[str],
        news_risks: list[str],
        current_price: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
        data_quality: str,
        change_pct: Optional[float] = None,
        entry_low: Optional[float] = None,
        entry_high: Optional[float] = None,
        technical_context: Optional[Mapping[str, Any]] = None,
        intelligence_evidence: Optional[list[Mapping[str, Any]]] = None,
    ) -> dict[str, Any]:
        matrix = self._mapping(raw_matrix)
        regime = self._regime(matrix.get("market_regime"))
        configurations = self._dimension_configurations(template)
        raw_dimensions = self._raw_dimension_map(matrix.get("dimensions"))
        fallback_dimensions = self._fallback_dimensions(
            model_action=model_action,
            entry_signal=entry_signal,
            details=details,
            dashboard=dashboard,
            catalysts=catalysts,
            news_risks=news_risks,
            technical_context=technical_context,
            intelligence_evidence=intelligence_evidence,
        )
        fallback_checks = self._fallback_checks(
            details=details,
            dashboard=dashboard,
            entry_signal=entry_signal,
            catalysts=catalysts,
            news_risks=news_risks,
            current_price=current_price,
            change_pct=change_pct,
            entry_low=entry_low,
            entry_high=entry_high,
            stop_loss=stop_loss,
            take_profit=take_profit,
            technical_context=technical_context,
            intelligence_evidence=intelligence_evidence,
        )

        dimensions: list[dict[str, Any]] = []
        total_weight = 0.0
        weighted_score = 0.0
        weighted_confidence = 0.0
        weighted_coverage = 0.0
        model_dimension_count = 0

        for configuration in configurations:
            if not configuration.get("enabled", True):
                continue
            key = str(configuration["key"])
            raw = raw_dimensions.get(key)
            source = "model"
            if raw is None:
                raw = fallback_dimensions.get(key, {})
                source = "legacy_fallback"
            else:
                model_dimension_count += 1

            normalized = self._normalize_dimension(
                key,
                raw,
                source=source,
                fallback_checks=fallback_checks.get(key, {}),
            )
            configured_weight = self._number(configuration.get(f"{regime}_weight"))
            if configured_weight is None:
                configured_weight = DEFAULT_REGIME_WEIGHTS[regime].get(key, 0.0)
            configured_weight = max(0.0, configured_weight)
            normalized["configured_weight"] = round(configured_weight, 2)
            dimensions.append(normalized)
            total_weight += configured_weight

        if total_weight <= 0 and dimensions:
            total_weight = float(len(dimensions))
            for item in dimensions:
                item["configured_weight"] = 1.0

        for item in dimensions:
            normalized_weight = (float(item["configured_weight"]) / total_weight * 100.0) if total_weight else 0.0
            status_factor = _STATUS_FACTOR[item["data_status"]]
            confidence_factor = float(item["confidence"]) / 100.0
            effective_score = 50.0 + (float(item["score"]) - 50.0) * confidence_factor * status_factor
            contribution = effective_score * normalized_weight / 100.0
            item["weight"] = round(normalized_weight, 2)
            item["effective_score"] = round(effective_score, 1)
            item["weighted_contribution"] = round(contribution, 2)
            weighted_score += contribution
            weighted_confidence += float(item["confidence"]) * status_factor * normalized_weight
            weighted_coverage += status_factor * normalized_weight

        detected_conflicts = self._detect_conflicts(dimensions)
        reported_conflicts = [
            {
                "summary": text,
                "severity": "reported",
                "left": None,
                "right": None,
                "spread": None,
            }
            for text in self._text_list(matrix.get("conflicts"))
        ]
        conflicts = self._dedupe_conflicts([*detected_conflicts, *reported_conflicts])
        severe_conflicts = [item for item in conflicts if item.get("severity") == "high"]
        confidence = weighted_confidence / 100.0 if total_weight else 0.0
        confidence = max(0.0, confidence - min(20.0, len(severe_conflicts) * 7.5))
        coverage = max(0.0, min(100.0, weighted_coverage))
        score = max(0.0, min(100.0, weighted_score))

        bull_arguments = self._arguments(matrix.get("bull_arguments"), dimensions, bullish=True)
        bear_arguments = self._arguments(matrix.get("bear_arguments"), dimensions, bullish=False)
        risk_cross_validation = self._risk_cross_validation(
            matrix.get("risk_cross_validation"),
            dimensions,
        )
        scenarios = self._scenarios(
            matrix.get("scenarios") or matrix.get("scenario_plan"),
            current_price=current_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        advisory_vetoes = self._advisory_vetoes(dimensions)
        conflict_resolution = self._text(matrix.get("conflict_resolution"))
        consistency = self._consistency(dimensions, severe_conflicts)
        minimum_coverage = self._number(template.get("minimum_research_coverage")) or 60.0
        source_status = "model" if model_dimension_count == len(dimensions) else "mixed" if model_dimension_count else "legacy_fallback"
        question_count = sum(int(item.get("question_count") or 0) for item in dimensions)
        answered_question_count = sum(int(item.get("answered_question_count") or 0) for item in dimensions)
        supported_question_count = sum(int(item.get("supported_question_count") or 0) for item in dimensions)
        critical_question_count = sum(int(item.get("critical_question_count") or 0) for item in dimensions)
        supported_critical_count = sum(int(item.get("supported_critical_count") or 0) for item in dimensions)
        answer_coverage = answered_question_count / question_count * 100.0 if question_count else 0.0
        question_coverage = supported_question_count / question_count * 100.0 if question_count else 0.0
        critical_question_coverage = (
            supported_critical_count / critical_question_count * 100.0 if critical_question_count else 0.0
        )
        unknown_question_count = sum(
            1
            for item in dimensions
            for check in item.get("checks") or []
            if check.get("status") == "unknown"
        )
        mandatory_dimensions = [
            item for item in dimensions if item.get("key") in MANDATORY_RESEARCH_DIMENSION_KEYS
        ]
        mandatory_question_count = sum(int(item.get("question_count") or 0) for item in mandatory_dimensions)
        mandatory_supported_count = sum(
            int(item.get("supported_question_count") or 0) for item in mandatory_dimensions
        )
        mandatory_question_coverage = (
            mandatory_supported_count / mandatory_question_count * 100.0 if mandatory_question_count else 0.0
        )
        mandatory_unknown_count = sum(
            1
            for item in mandatory_dimensions
            for check in item.get("checks") or []
            if check.get("status") == "unknown"
        )
        gate_reasons: list[str] = []
        if coverage < minimum_coverage:
            gate_reasons.append(f"证据覆盖率 {coverage:.1f}% 低于模板下限 {minimum_coverage:.1f}%")
        gate_reasons.extend(f"{item['title']}触发否决：{item['reason']}" for item in advisory_vetoes)
        if severe_conflicts and not (conflict_resolution and confidence >= 70.0):
            gate_reasons.append("存在未充分解决的严重多空冲突")
        if answer_coverage < 100.0:
            gate_reasons.append(f"九维必答问题结构完整率仅 {answer_coverage:.1f}%")
        if mandatory_question_coverage < 100.0:
            gate_reasons.append(
                "技术面、基本面、资金面和市场情绪必填证据覆盖率仅 "
                f"{mandatory_question_coverage:.1f}%，仍有 {mandatory_unknown_count} 项未核验"
            )
        gate_passed = not gate_reasons

        return {
            "market_regime": regime,
            "score": round(score, 1),
            "confidence": round(confidence, 1),
            "coverage": round(coverage, 1),
            "minimum_coverage": round(minimum_coverage, 1),
            "source_status": source_status,
            "model_dimension_count": model_dimension_count,
            "enabled_dimension_count": len(dimensions),
            "consistency": consistency,
            "gate_passed": gate_passed,
            "gate_reasons": gate_reasons,
            "question_count": question_count,
            "answered_question_count": answered_question_count,
            "supported_question_count": supported_question_count,
            "unknown_question_count": unknown_question_count,
            "answer_coverage": round(answer_coverage, 1),
            "question_coverage": round(question_coverage, 1),
            "critical_question_coverage": round(critical_question_coverage, 1),
            "mandatory_question_count": mandatory_question_count,
            "mandatory_supported_count": mandatory_supported_count,
            "mandatory_unknown_count": mandatory_unknown_count,
            "mandatory_question_coverage": round(mandatory_question_coverage, 1),
            "dimensions": dimensions,
            "bull_arguments": bull_arguments,
            "bear_arguments": bear_arguments,
            "conflicts": conflicts,
            "conflict_resolution": conflict_resolution,
            "risk_cross_validation": risk_cross_validation,
            "scenarios": scenarios,
            "data_sources": self._data_sources(
                matrix.get("data_sources"),
                details.get("data_sources"),
                intelligence_evidence=intelligence_evidence,
            ),
            "advisory_vetoes": advisory_vetoes,
            "data_quality": data_quality,
        }

    @staticmethod
    def _mapping(value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, Mapping) else {}

    @staticmethod
    def _text(value: Any) -> str:
        return " ".join(str(value or "").split()).strip()

    @classmethod
    def _text_list(cls, value: Any) -> list[str]:
        if isinstance(value, (list, tuple, set)):
            values = [cls._text(item) for item in value]
        else:
            text = cls._text(value)
            values = [text] if text else []
        return list(dict.fromkeys(item for item in values if item))

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        try:
            number = float(value)
            return number if number == number else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _regime(cls, value: Any) -> str:
        text = cls._text(value).lower()
        aliases = {
            "bullish": "bull",
            "牛市": "bull",
            "bearish": "bear",
            "熊市": "bear",
            "震荡": "neutral",
            "中性": "neutral",
            "unknown": "neutral",
        }
        normalized = aliases.get(text, text)
        return normalized if normalized in DEFAULT_REGIME_WEIGHTS else "neutral"

    @classmethod
    def _dimension_configurations(cls, template: Mapping[str, Any]) -> list[dict[str, Any]]:
        raw = template.get("research_dimensions")
        configurations = [dict(item) for item in raw if isinstance(item, Mapping)] if isinstance(raw, list) else []
        by_key = {str(item.get("key") or ""): item for item in configurations}
        result = []
        for key in RESEARCH_DIMENSION_KEYS:
            item = dict(by_key.get(key) or {})
            item.setdefault("key", key)
            item.setdefault("title", RESEARCH_DIMENSION_TITLES[key])
            item.setdefault("enabled", True)
            for regime, weights in DEFAULT_REGIME_WEIGHTS.items():
                item.setdefault(f"{regime}_weight", weights[key])
            result.append(item)
        return result

    @classmethod
    def _raw_dimension_map(cls, value: Any) -> dict[str, dict[str, Any]]:
        if isinstance(value, Mapping):
            candidates = []
            for key, item in value.items():
                payload = dict(item) if isinstance(item, Mapping) else {"summary": item}
                payload.setdefault("key", key)
                candidates.append(payload)
        elif isinstance(value, list):
            candidates = [dict(item) for item in value if isinstance(item, Mapping)]
        else:
            candidates = []
        result: dict[str, dict[str, Any]] = {}
        for item in candidates:
            key = cls._text(item.get("key") or item.get("name")).lower()
            if key in RESEARCH_DIMENSION_KEYS and key not in result:
                result[key] = item
        return result

    @classmethod
    def _normalize_dimension(
        cls,
        key: str,
        raw: Mapping[str, Any],
        *,
        source: str,
        fallback_checks: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        score = cls._number(raw.get("score"))
        confidence = cls._number(raw.get("confidence"))
        if confidence is not None and 0 <= confidence <= 1:
            confidence *= 100.0
        checks = cls._normalize_checks(key, raw, fallback_checks=fallback_checks)
        question_count = len(checks)
        answered_question_count = sum(bool(item.get("answer")) for item in checks)
        supported_question_count = sum(item.get("status") in {"supported", "risk"} for item in checks)
        critical_question_count = sum(bool(item.get("critical")) for item in checks)
        supported_critical_count = sum(
            bool(item.get("critical")) and item.get("status") in {"supported", "risk"}
            for item in checks
        )
        status = (
            "available"
            if question_count and supported_question_count == question_count
            else "partial"
            if supported_question_count
            else "missing"
        )
        if score is None:
            score = 50.0
        if confidence is None:
            confidence = 0.0 if status == "missing" else 50.0
        score = max(0.0, min(100.0, score))
        confidence = max(0.0, min(100.0, confidence))
        direction = cls._direction(raw.get("direction"), score=score, status=status)
        return {
            "key": key,
            "title": RESEARCH_DIMENSION_TITLES[key],
            "score": round(score, 1),
            "confidence": round(confidence, 1),
            "direction": direction,
            "data_status": status,
            "summary": cls._text(raw.get("summary") or raw.get("reasoning")) or "该维度数据不足，按中性处理。",
            "checks": checks,
            "question_count": question_count,
            "answered_question_count": answered_question_count,
            "supported_question_count": supported_question_count,
            "critical_question_count": critical_question_count,
            "supported_critical_count": supported_critical_count,
            "question_coverage": round(supported_question_count / question_count * 100.0, 1) if question_count else 0.0,
            "evidence": cls._text_list(raw.get("evidence") or raw.get("key_factors"))[:8],
            "risks": cls._text_list(raw.get("risks"))[:8],
            "sources": cls._text_list(raw.get("sources"))[:8],
            "veto_trigger": bool(raw.get("veto_trigger")),
            "veto_reason": cls._text(raw.get("veto_reason")),
            "source": source,
        }

    @classmethod
    def _normalize_checks(
        cls,
        key: str,
        raw: Mapping[str, Any],
        *,
        fallback_checks: Mapping[str, Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        raw_checks_value = raw.get("checks") or raw.get("answers")
        if isinstance(raw_checks_value, Mapping):
            raw_checks = []
            for check_key, value in raw_checks_value.items():
                payload = dict(value) if isinstance(value, Mapping) else {"answer": value}
                payload.setdefault("key", check_key)
                raw_checks.append(payload)
        elif isinstance(raw_checks_value, list):
            raw_checks = [dict(item) for item in raw_checks_value if isinstance(item, Mapping)]
        else:
            raw_checks = []
        by_key = {cls._text(item.get("key")): item for item in raw_checks if cls._text(item.get("key"))}

        result: list[dict[str, Any]] = []
        for contract in QUESTION_BANK.get(key, ()):
            check_key = str(contract["key"])
            supplied = by_key.get(check_key)
            payload = dict(supplied or fallback_checks.get(check_key) or {})
            answer = cls._text(payload.get("answer") or payload.get("conclusion"))
            value = cls._text(payload.get("value"))
            benchmark = cls._text(payload.get("benchmark")) or str(contract.get("benchmark") or "")
            logic = cls._text(payload.get("logic") or payload.get("reasoning"))
            evidence = cls._text_list(payload.get("evidence"))[:8]
            sources = cls._text_list(payload.get("sources") or payload.get("source"))[:8]
            unavailable_reason = cls._text(payload.get("unavailable_reason"))
            status = cls._text(payload.get("status")).lower()
            if status not in {"supported", "partial", "unknown", "risk"}:
                status = "supported" if answer and (value or evidence or sources) and logic else "unknown"
            if not answer:
                answer = "未核验：本次分析没有获得足以回答该问题的可验证数据。"
                status = "unknown"
            if status == "unknown" and not unavailable_reason:
                unavailable_reason = "本次数据源或Agent输出未提供该项证据。"
            result.append(
                {
                    "key": check_key,
                    "question": str(contract["question"]),
                    "critical": key in MANDATORY_RESEARCH_DIMENSION_KEYS or bool(contract.get("critical", True)),
                    "status": status,
                    "answer": answer,
                    "value": value,
                    "benchmark": benchmark,
                    "logic": logic or ("缺少可验证数据，当前不允许据此形成买入结论。" if status == "unknown" else answer),
                    "evidence": evidence,
                    "sources": sources,
                    "unavailable_reason": unavailable_reason,
                }
            )
        return result

    @classmethod
    def _direction(cls, value: Any, *, score: float, status: str) -> str:
        text = cls._text(value).lower()
        aliases = {
            "positive": "bullish",
            "bull": "bullish",
            "看多": "bullish",
            "negative": "bearish",
            "bear": "bearish",
            "看空": "bearish",
            "中性": "neutral",
            "unknown": "unknown",
        }
        normalized = aliases.get(text, text)
        if normalized in {"bullish", "bearish", "neutral", "unknown"}:
            return normalized
        if status == "missing":
            return "unknown"
        return "bullish" if score >= 60 else "bearish" if score <= 40 else "neutral"

    @classmethod
    def _fallback_dimensions(
        cls,
        *,
        model_action: str,
        entry_signal: Mapping[str, Any],
        details: Mapping[str, Any],
        dashboard: Mapping[str, Any],
        catalysts: list[str],
        news_risks: list[str],
        technical_context: Optional[Mapping[str, Any]],
        intelligence_evidence: Optional[list[Mapping[str, Any]]],
    ) -> dict[str, dict[str, Any]]:
        technical_text = " ".join(
            cls._text(details.get(key))
            for key in ("technical_analysis", "ma_analysis", "volume_analysis", "pattern_analysis")
        )
        context = cls._mapping(technical_context)
        price_position = cls._mapping(context.get("price_position"))
        indicators = cls._mapping(context.get("technical_indicators"))
        volume_context = cls._mapping(context.get("volume_analysis"))
        context_parts = [
            cls._text(price_position.get("bias_status")),
            cls._text(indicators.get("trend_status")),
            cls._text(indicators.get("ma_alignment")),
            cls._text(indicators.get("macd_signal")),
            cls._text(volume_context.get("volume_status")),
            cls._text(volume_context.get("volume_trend")),
        ]
        technical_text = " ".join(item for item in (technical_text, *context_parts) if item)
        technical_score = {"confirmed": 85.0, "pending": 50.0, "absent": 25.0}.get(
            str(entry_signal.get("status") or ""),
            50.0,
        )
        if model_action in {"buy", "add"}:
            technical_score += 5.0
        elif model_action in {"reduce", "sell", "avoid"}:
            technical_score -= 15.0

        fundamental_text = cls._text(details.get("fundamental_analysis"))
        valuation_text = " ".join(
            item for item in (fundamental_text, cls._text(details.get("company_highlights"))) if item
        )
        intelligence = cls._mapping(dashboard.get("intelligence"))
        sector_text = cls._text(details.get("sector_position"))
        sentiment_text = " ".join(
            item
            for item in (
                cls._text(details.get("market_sentiment")),
                cls._text(intelligence.get("sentiment_summary")),
            )
            if item
        )
        community_items = [
            cls._mapping(item)
            for item in (intelligence_evidence or [])
            if cls._text(cls._mapping(item).get("dimension")) == "community_sentiment"
        ]
        community_text = " ".join(
            cls._text(item.get("title") or item.get("snippet"))
            for item in community_items[:5]
            if cls._text(item.get("title") or item.get("snippet"))
        )
        sentiment_text = " ".join(item for item in (sentiment_text, community_text) if item)
        sentiment_score = 55.0 + min(20.0, len(catalysts) * 5.0) - min(30.0, len(news_risks) * 7.5)
        sentiment_score += cls._text_bias(sentiment_text)

        return {
            "technical": cls._fallback_payload(technical_text, technical_score, "技术与入场结构", "available" if technical_text else "partial"),
            "fundamental": cls._fallback_text_payload(fundamental_text, "基本面"),
            "valuation": cls._fallback_text_payload(
                valuation_text if re.search(r"估值|市盈率|市净率|\bPE\b|\bPB\b", valuation_text, re.IGNORECASE) else "",
                "估值",
            ),
            "money_flow": cls._fallback_text_payload(
                technical_text if re.search(r"资金|主力|流入|流出|量价|成交量", technical_text) else "",
                "资金面",
            ),
            "sentiment": cls._fallback_payload(
                sentiment_text,
                sentiment_score,
                "消息与市场情绪",
                "available" if sentiment_text else "partial",
                evidence=[*catalysts, *(cls._text(item.get("title")) for item in community_items[:5])],
                risks=news_risks,
            ),
            "moat": cls._fallback_text_payload("", "护城河"),
            "business_model": cls._fallback_text_payload(fundamental_text, "商业模式", partial=True),
            "industry": cls._fallback_text_payload(sector_text, "行业景气"),
            "supply_chain": cls._fallback_text_payload("", "产业链"),
        }

    @classmethod
    def _fallback_checks(
        cls,
        *,
        details: Mapping[str, Any],
        dashboard: Mapping[str, Any],
        entry_signal: Mapping[str, Any],
        catalysts: list[str],
        news_risks: list[str],
        current_price: Optional[float],
        change_pct: Optional[float],
        entry_low: Optional[float],
        entry_high: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
        technical_context: Optional[Mapping[str, Any]],
        intelligence_evidence: Optional[list[Mapping[str, Any]]],
    ) -> dict[str, dict[str, dict[str, Any]]]:
        result: dict[str, dict[str, dict[str, Any]]] = {key: {} for key in RESEARCH_DIMENSION_KEYS}
        technical = cls._text(details.get("technical_analysis"))
        ma_analysis = cls._text(details.get("ma_analysis"))
        volume = cls._text(details.get("volume_analysis"))
        pattern = cls._text(details.get("pattern_analysis"))
        fundamental = cls._text(details.get("fundamental_analysis"))
        highlights = cls._text(details.get("company_highlights"))
        sector = cls._text(details.get("sector_position"))
        market_sentiment = cls._text(details.get("market_sentiment"))
        news_summary = cls._text(details.get("news_summary"))
        intelligence = cls._mapping(dashboard.get("intelligence"))
        sentiment_summary = cls._text(intelligence.get("sentiment_summary")) or market_sentiment
        earnings_outlook = cls._text(intelligence.get("earnings_outlook"))
        source = ["本次Agent报告"]
        context = cls._mapping(technical_context)
        price_position = cls._mapping(context.get("price_position"))
        indicators = cls._mapping(context.get("technical_indicators"))
        volume_context = cls._mapping(context.get("volume_analysis"))
        computed_source = ["本次日线技术计算"]
        community_items = [
            cls._mapping(item)
            for item in (intelligence_evidence or [])
            if cls._text(cls._mapping(item).get("dimension")) == "community_sentiment"
        ]
        community_sources = [
            " · ".join(
                item for item in (
                    cls._text(payload.get("source")),
                    cls._text(payload.get("url")),
                ) if item
            )
            for payload in community_items[:5]
        ]
        community_answer = "；".join(
            f"[{cls._text(payload.get('source')) or '财经社区'}] {cls._text(payload.get('title') or payload.get('snippet'))}"
            for payload in community_items[:5]
            if cls._text(payload.get("title") or payload.get("snippet"))
        )

        if current_price:
            change_text = f"，涨跌幅 {change_pct:.2f}%" if change_pct is not None else ""
            result["technical"]["price_and_date"] = cls._known_check(
                f"当前价 {current_price:.2f}{change_text}。",
                value=f"{current_price:.2f}{change_text}",
                logic="当前价用于计算目标空间、止损距离和均线位置。",
                sources=["本次行情输入"],
            )
        ma_parts = []
        for label, key in (("MA5", "ma5"), ("MA10", "ma10"), ("MA20", "ma20"), ("MA60", "ma60")):
            value = cls._number(price_position.get(key))
            if value is not None and value > 0:
                ma_parts.append(f"{label}={value:.2f}")
        bias_status = cls._text(price_position.get("bias_status"))
        computed_ma = "，".join(ma_parts) + (f"；{bias_status}" if bias_status else "")
        if computed_ma:
            result["technical"]["moving_averages"] = cls._known_check(
                computed_ma,
                value=" / ".join(ma_parts),
                logic="均线由本次载入的日线序列直接计算，价格位置用于判断趋势与追高风险。",
                sources=computed_source,
            )
        elif ma_analysis:
            result["technical"]["moving_averages"] = cls._known_check(
                ma_analysis,
                logic="依据本次日线均线结构判断趋势和入场位置。",
                sources=source,
            )
        macd_parts = []
        for label, key in (("DIF", "macd_dif"), ("DEA", "macd_dea"), ("柱体", "macd_bar")):
            value = cls._number(indicators.get(key))
            if value is not None:
                macd_parts.append(f"{label}={value:.4f}")
        macd_status = cls._text(indicators.get("macd_status"))
        macd_signal = cls._text(indicators.get("macd_signal"))
        computed_macd = "，".join([*macd_parts, *[item for item in (macd_status, macd_signal) if item]])
        macd_text = computed_macd or cls._matching_text(" ".join((technical, pattern)), ("macd", "dif", "dea", "金叉", "死叉"))
        if macd_text:
            result["technical"]["macd"] = cls._known_check(macd_text, logic="MACD用于验证趋势动量和拐点。", sources=source)
            if computed_macd:
                result["technical"]["macd"]["sources"] = computed_source
        volume_parts = []
        for label, key in (("实时量比", "volume_ratio"), ("5日量比", "volume_ratio_5d"), ("换手率", "turnover_rate")):
            value = cls._number(volume_context.get(key))
            if value is not None:
                suffix = "%" if key == "turnover_rate" else ""
                volume_parts.append(f"{label}={value:.2f}{suffix}")
        volume_parts.extend(
            item for item in (
                cls._text(volume_context.get("volume_status")),
                cls._text(volume_context.get("volume_trend")),
            ) if item
        )
        computed_volume = "，".join(volume_parts)
        volume_text = computed_volume or volume
        if volume_text:
            volume_source = computed_source if computed_volume else source
            result["technical"]["volume_turnover"] = cls._known_check(volume_text, logic="量能与换手用于确认价格信号可靠性。", sources=volume_source)
            result["money_flow"]["turnover_structure"] = cls._known_check(volume_text, logic="成交结构用于判断资金参与强度。", sources=volume_source)
            result["money_flow"]["price_volume"] = cls._known_check(volume_text, logic="比较价格方向与成交变化以识别确认或背离。", sources=volume_source)
        support_parts = []
        computed_support = cls._number(price_position.get("support_level"))
        computed_resistance = cls._number(price_position.get("resistance_level"))
        support_level = computed_support if computed_support and computed_support > 0 else entry_low
        resistance_level = computed_resistance if computed_resistance and computed_resistance > 0 else entry_high
        if support_level:
            support_parts.append(f"关键支撑 {support_level:.2f}")
        if resistance_level:
            support_parts.append(f"关键压力 {resistance_level:.2f}")
        if stop_loss:
            support_parts.append(f"失效位 {stop_loss:.2f}")
        if take_profit:
            support_parts.append(f"目标压力 {take_profit:.2f}")
        if support_parts:
            result["technical"]["support_resistance"] = cls._known_check(
                "；".join(support_parts),
                value=" / ".join(support_parts),
                logic="优先使用本次日线计算的支撑压力，并结合Agent止盈止损交叉验证。",
                sources=computed_source if computed_support or computed_resistance else source,
            )
        trigger_reasons = cls._text_list(entry_signal.get("reasons"))
        trigger_label = cls._text(entry_signal.get("label"))
        if trigger_label or trigger_reasons:
            result["technical"]["entry_trigger"] = cls._known_check(
                "；".join([item for item in (trigger_label, *trigger_reasons) if item]),
                value=cls._text(entry_signal.get("status")),
                logic="只有可观察信号确认后才允许进入买入闸门。",
                sources=["本次风控信号归因"],
                status="risk" if entry_signal.get("status") != "confirmed" else "supported",
            )
        if current_price and (take_profit or stop_loss):
            upside = (take_profit / current_price - 1.0) * 100.0 if take_profit else None
            downside = (stop_loss / current_price - 1.0) * 100.0 if stop_loss else None
            answer_parts = [f"目标价 {take_profit:.2f}，预期涨幅 {upside:.1f}%" for _ in [0] if take_profit and upside is not None]
            answer_parts.extend(f"止损价 {stop_loss:.2f}，距当前价 {downside:.1f}%" for _ in [0] if stop_loss and downside is not None)
            result["technical"]["upside_stop"] = cls._known_check(
                "；".join(answer_parts),
                value="；".join(answer_parts),
                logic="目标空间和止损距离均以本次当前价计算。",
                sources=["本次行情输入", "本次Agent交易计划"],
            )

        if fundamental:
            result["fundamental"]["earnings_growth"] = cls._known_check(fundamental, logic="使用最新基本面摘要判断收入利润趋势。", sources=source)
        roe_text = cls._matching_text(" ".join((fundamental, highlights)), ("roe", "净资产收益率"))
        if roe_text:
            result["fundamental"]["roe_quality"] = cls._known_check(roe_text, logic="ROE与历史和行业比较用于判断资本回报质量。", sources=source)
        cash_text = cls._matching_text(fundamental, ("现金流", "自由现金", "经营现金"))
        if cash_text:
            result["fundamental"]["cash_flow"] = cls._known_check(cash_text, logic="现金流用于交叉验证利润质量。", sources=source)
        balance_text = cls._matching_text(fundamental, ("负债", "商誉", "存货", "应收", "资本开支"))
        if balance_text:
            result["fundamental"]["balance_sheet"] = cls._known_check(balance_text, logic="资产负债表风险会影响估值和止损容忍度。", sources=source)
        if earnings_outlook:
            result["fundamental"]["earnings_outlook"] = cls._known_check(earnings_outlook, logic="区分已披露业绩与未来预测。", sources=source)
        if news_risks:
            result["fundamental"]["fundamental_red_flags"] = cls._known_check(
                "；".join(news_risks[:5]),
                logic="重大风险由消息与基本面交叉验证。",
                sources=source,
                status="risk",
            )
        if community_answer:
            result["sentiment"]["market_divergence"] = cls._known_check(
                community_answer,
                logic="社区观点用于识别市场分歧，必须与价格、资金和公告交叉验证。",
                sources=community_sources,
                status="partial",
            )
            result["sentiment"]["crowding"] = cls._known_check(
                f"已检索 {len(community_items)} 条社区观点；热度仅作为拥挤度线索，不直接触发交易。",
                logic="社区讨论数量与观点集中度只能作为情绪拥挤的辅助证据。",
                sources=community_sources,
                status="partial",
            )

        valuation_text = cls._matching_text(" ".join((fundamental, highlights)), ("估值", "pe", "pb", "ps", "市盈", "市净", "市销"))
        if valuation_text:
            result["valuation"]["valuation_metrics"] = cls._known_check(valuation_text, logic="使用适用估值指标判断当前定价。", sources=source)
        if take_profit and current_price:
            result["valuation"]["margin_of_safety"] = cls._known_check(
                f"基准目标价 {take_profit:.2f}，相对当前价空间 {(take_profit / current_price - 1.0) * 100.0:.1f}%。",
                value=f"{(take_profit / current_price - 1.0) * 100.0:.1f}%",
                logic="目标价空间仅作为基准情景，仍需历史分位和可比估值验证。",
                sources=["本次Agent交易计划"],
                status="partial",
            )

        flow_text = cls._matching_text(" ".join((technical, volume)), ("主力", "资金", "流入", "流出", "大单"))
        if flow_text:
            result["money_flow"]["main_flow"] = cls._known_check(flow_text, logic="资金方向与价格趋势相互验证。", sources=source)
        if flow_text or volume:
            result["money_flow"]["flow_sustainability"] = cls._known_check(
                flow_text or volume,
                logic="需要比较当日与近5日数据以判断持续性。",
                sources=source,
                status="partial",
            )

        if sector:
            result["sentiment"]["sector_heat"] = cls._known_check(sector, logic="板块相对强度用于判断个股信号是否有共振。", sources=source)
            result["industry"]["relative_strength"] = cls._known_check(sector, logic="比较板块与大盘表现判断行业相对强弱。", sources=source)
        if sentiment_summary:
            result["sentiment"]["market_sentiment"] = cls._known_check(sentiment_summary, logic="市场风险偏好会调整信号置信度和仓位。", sources=source)
        if catalysts:
            result["sentiment"]["catalysts"] = cls._known_check(
                "；".join(catalysts[:6]),
                logic="催化必须通过发生时间、价格反应和持续性验证。",
                sources=source,
            )
        priced_text = cls._matching_text(" ".join((news_summary, *news_risks)), ("兑现", "见光死", "冲高回落", "分歧"))
        if priced_text:
            result["sentiment"]["priced_in"] = cls._known_check(priced_text, logic="比较消息发布前后价格反应判断利好是否兑现。", sources=source, status="risk")
            result["sentiment"]["market_divergence"] = cls._known_check(priced_text, logic="价格与消息不一致说明市场存在分歧。", sources=source, status="risk")

        if highlights:
            result["moat"]["competitive_advantage"] = cls._known_check(highlights, logic="公司亮点需继续用份额、成本或客户证据验证。", sources=source, status="partial")
        if fundamental:
            result["business_model"]["revenue_model"] = cls._known_check(fundamental, logic="从收入利润结构识别商业模式。", sources=source, status="partial")
            result["business_model"]["profit_driver"] = cls._known_check(fundamental, logic="区分销量、价格、成本和一次性因素。", sources=source, status="partial")
        industry_text = " ".join(item for item in (sector, market_sentiment) if item)
        if industry_text:
            result["industry"]["industry_cycle"] = cls._known_check(industry_text, logic="结合景气、供需和价格判断行业周期。", sources=source, status="partial")
        global_text = cls._matching_text(" ".join((sector, news_summary, fundamental)), ("海外", "美股", "港股", "全球", "纳斯达克", "汇率", "商品"))
        if global_text:
            result["industry"]["global_linkage"] = cls._known_check(global_text, logic="海外同板块和宏观变量可能通过估值或订单传导。", sources=source)
        chain_text = cls._matching_text(" ".join((fundamental, highlights, news_summary)), ("上游", "下游", "供应链", "产业链", "原料", "库存", "产能", "订单"))
        if chain_text:
            for check_key in ("upstream", "downstream", "inventory_capacity"):
                result["supply_chain"][check_key] = cls._known_check(chain_text, logic="产业链事实需按环节进一步核验。", sources=source, status="partial")

        # 资金面和市场情绪属于执行前强制回答项。检索没有取得可验证数据时，
        # 仍逐题给出明确的保守结论，但保持 partial，避免把“未取得数据”计为已核验。
        required_gap_answers = {
            "money_flow": {
                "main_flow": "本次未获得可验证的主力、超大单及近5日净流入序列，资金方向无法确认，不能作为买入依据。",
                "institutional_flow": "本次未获得北向、机构、ETF或融资资金的可比数据，暂不能确认机构资金共振。",
                "turnover_structure": "本次未获得可用于近5日和近20日比较的完整成交额与换手序列，异常放量状态无法确认。",
                "price_volume": "本次缺少完整量价对照数据，无法确认当前走势属于量价确认、背离还是衰竭。",
                "flow_sustainability": "本次未获得连续资金流序列，无法判断资金变化是持续流入还是单日事件驱动。",
                "holding_cost": "本次未获得筹码分布、成交密集区和获利盘数据，筹码成本结构无法确认。",
            },
            "sentiment": {
                "sector_heat": "本次未获得板块近5日相对强度、涨停扩散和上涨广度数据，板块热度无法确认。",
                "market_sentiment": "本次未获得指数成交、涨跌家数和赚钱效应的完整数据，整体风险偏好无法确认。",
                "catalysts": "本次检索未发现带日期和来源、且可验证的新增催化，当前按无明确催化处理。",
                "priced_in": "本次缺少消息发布前后的价格与成交对照，无法判断利好是否兑现，按追高风险未排除处理。",
                "market_divergence": "本次缺少价格、资金、消息与社区观点的完整交叉证据，无法确认多空分歧来源。",
                "crowding": "本次缺少连涨、换手、板块拥挤度和社区热度的可比数据，无法排除交易拥挤与情绪退潮风险。",
            },
        }
        for dimension_key, answers in required_gap_answers.items():
            for check_key, answer in answers.items():
                result[dimension_key].setdefault(
                    check_key,
                    cls._known_check(
                        answer,
                        logic="该项已完成检索，但证据不足；执行决策必须保守处理并等待可验证数据补齐。",
                        sources=["本次数据源与联网检索状态"],
                        status="partial",
                    ),
                )
        return result

    @classmethod
    def _known_check(
        cls,
        answer: str,
        *,
        logic: str,
        sources: list[str],
        value: str = "",
        status: str = "supported",
    ) -> dict[str, Any]:
        return {
            "status": status,
            "answer": cls._text(answer),
            "value": cls._text(value),
            "logic": cls._text(logic),
            "evidence": [cls._text(answer)] if cls._text(answer) else [],
            "sources": sources,
        }

    @classmethod
    def _matching_text(cls, text: str, markers: tuple[str, ...]) -> str:
        normalized = cls._text(text)
        lowered = normalized.lower()
        return normalized if normalized and any(marker.lower() in lowered for marker in markers) else ""

    @classmethod
    def _fallback_text_payload(cls, text: str, label: str, *, partial: bool = False) -> dict[str, Any]:
        if not text:
            return cls._fallback_payload("", 50.0, label, "missing")
        return cls._fallback_payload(
            text,
            50.0 + cls._text_bias(text),
            label,
            "partial" if partial else "available",
        )

    @classmethod
    def _fallback_payload(
        cls,
        text: str,
        score: float,
        label: str,
        status: str,
        *,
        evidence: Optional[list[str]] = None,
        risks: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        return {
            "score": max(0.0, min(100.0, score)),
            "confidence": 60.0 if status == "available" else 35.0 if status == "partial" else 0.0,
            "data_status": status,
            "summary": text or f"{label}数据不足。",
            "evidence": evidence or [],
            "risks": risks or [],
        }

    @staticmethod
    def _text_bias(text: str) -> float:
        lowered = text.lower()
        positive = sum(marker.lower() in lowered for marker in _POSITIVE_MARKERS)
        negative = sum(marker.lower() in lowered for marker in _NEGATIVE_MARKERS)
        return max(-30.0, min(30.0, (positive - negative) * 7.5))

    @classmethod
    def _detect_conflicts(cls, dimensions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        reliable = [
            item
            for item in dimensions
            if item["data_status"] != "missing" and float(item["confidence"]) >= 50.0
        ]
        conflicts: list[dict[str, Any]] = []
        for index, left in enumerate(reliable):
            for right in reliable[index + 1 :]:
                left_score = float(left["score"])
                right_score = float(right["score"])
                opposite = (left_score >= 65 and right_score <= 35) or (right_score >= 65 and left_score <= 35)
                if not opposite:
                    continue
                spread = abs(left_score - right_score)
                conflicts.append(
                    {
                        "left": left["key"],
                        "right": right["key"],
                        "spread": round(spread, 1),
                        "severity": "high" if spread >= 60 else "medium",
                        "summary": (
                            f"{left['title']}（{left_score:.0f}）与"
                            f"{right['title']}（{right_score:.0f}）方向冲突"
                        ),
                    }
                )
        return conflicts

    @classmethod
    def _dedupe_conflicts(cls, conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = []
        seen = set()
        for item in conflicts:
            summary = cls._text(item.get("summary"))
            if not summary or summary in seen:
                continue
            seen.add(summary)
            result.append(item)
        return result[:12]

    @classmethod
    def _arguments(cls, raw: Any, dimensions: list[dict[str, Any]], *, bullish: bool) -> list[str]:
        supplied = cls._text_list(raw)
        if supplied:
            return supplied[:8]
        selected = [
            item
            for item in dimensions
            if item["direction"] == ("bullish" if bullish else "bearish") and item["data_status"] != "missing"
        ]
        selected.sort(key=lambda item: float(item["score"]), reverse=bullish)
        return [f"[{item['title']}] {item['summary']}" for item in selected[:8]]

    @classmethod
    def _risk_cross_validation(cls, raw: Any, dimensions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        valid_keys = {item["key"] for item in dimensions}
        title_to_key = {item["title"]: item["key"] for item in dimensions}
        candidates = [dict(item) for item in raw if isinstance(item, Mapping)] if isinstance(raw, list) else []
        if not candidates:
            for dimension in dimensions:
                for risk in dimension["risks"]:
                    candidates.append({"risk": risk, "identified_by": [dimension["key"]]})

        result = []
        seen = set()
        for item in candidates:
            risk = cls._text(item.get("risk") or item.get("name"))
            if not risk or risk in seen:
                continue
            identified_by = []
            raw_identifiers = item.get("identified_by")
            if not isinstance(raw_identifiers, (list, tuple, set)):
                raw_identifiers = [raw_identifiers] if raw_identifiers else []
            for identifier in raw_identifiers:
                text = cls._text(identifier)
                key = title_to_key.get(text, text.lower())
                if key in valid_keys and key not in identified_by:
                    identified_by.append(key)
            count = len(identified_by)
            status = "confirmed" if count >= 3 else "high_probability" if count == 2 else "unverified"
            result.append(
                {
                    "risk": risk,
                    "identified_by": identified_by,
                    "agent_count": count,
                    "status": status,
                    "impact": cls._text(item.get("impact")),
                    "mitigation": cls._text(item.get("mitigation")),
                }
            )
            seen.add(risk)
        return result[:12]

    @classmethod
    def _scenarios(
        cls,
        raw: Any,
        *,
        current_price: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
    ) -> list[dict[str, Any]]:
        labels = {"conservative": "保守", "base": "基准", "neutral": "基准", "optimistic": "乐观"}
        candidates: list[dict[str, Any]] = []
        if isinstance(raw, Mapping):
            for key, value in raw.items():
                payload = dict(value) if isinstance(value, Mapping) else {}
                payload.setdefault("key", key)
                candidates.append(payload)
        elif isinstance(raw, list):
            candidates = [dict(item) for item in raw if isinstance(item, Mapping)]

        by_key: dict[str, dict[str, Any]] = {}
        for item in candidates:
            key = cls._text(item.get("key") or item.get("scenario")).lower()
            key = "base" if key in {"neutral", "中性", "基准"} else "conservative" if key in {"保守"} else "optimistic" if key in {"乐观"} else key
            if key in {"conservative", "base", "optimistic"}:
                by_key[key] = item

        result = []
        for key in ("conservative", "base", "optimistic"):
            item = by_key.get(key, {})
            target = cls._number(item.get("target_price"))
            if target is not None and target <= 0:
                target = None
            if not item and key == "conservative" and stop_loss:
                item = {"thesis": "防守情景：交易逻辑失效", "invalidation": f"跌破 {stop_loss:.2f}"}
            elif not item and key == "base" and take_profit:
                item = {"thesis": "基准情景：当前交易逻辑按计划兑现", "target_price": take_profit}
                target = take_profit
            if not item:
                continue
            probability = cls._number(item.get("probability"))
            result.append(
                {
                    "key": key,
                    "label": labels[key],
                    "probability": max(0.0, min(100.0, probability)) if probability is not None else None,
                    "thesis": cls._text(item.get("thesis") or item.get("assumptions")),
                    "trigger": cls._text(item.get("trigger") or item.get("trigger_conditions")),
                    "target_price": target,
                    "upside_pct": round((target / current_price - 1.0) * 100.0, 1) if target and current_price else None,
                    "invalidation": cls._text(item.get("invalidation")),
                }
            )
        return result

    @classmethod
    def _data_sources(
        cls,
        raw: Any,
        report_sources: Any,
        *,
        intelligence_evidence: Optional[list[Mapping[str, Any]]] = None,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, Mapping):
                    source = cls._text(item.get("source"))
                    data_point = cls._text(item.get("data_point") or item.get("name"))
                    if source or data_point:
                        result.append(
                            {
                                "data_point": data_point,
                                "source": source,
                                "date": cls._text(item.get("date")),
                                "value": cls._text(item.get("value")),
                            }
                        )
                else:
                    text = cls._text(item)
                    if text:
                        result.append({"data_point": "", "source": text, "date": "", "value": ""})
        report_text = cls._text(report_sources)
        if report_text and all(item.get("source") != report_text for item in result):
            result.append({"data_point": "报告数据源", "source": report_text, "date": "", "value": ""})
        for item in intelligence_evidence or []:
            payload = cls._mapping(item)
            if cls._text(payload.get("dimension")) != "community_sentiment":
                continue
            result.append({
                "data_point": "社区观点",
                "source": cls._text(payload.get("source") or payload.get("provider")),
                "date": cls._text(payload.get("published_date")),
                "value": cls._text(payload.get("title")),
                "url": cls._text(payload.get("url")),
            })
        return result[:20]

    @classmethod
    def _advisory_vetoes(cls, dimensions: list[dict[str, Any]]) -> list[dict[str, str]]:
        result = []
        for item in dimensions:
            if not item.get("veto_trigger"):
                continue
            result.append(
                {
                    "dimension": item["key"],
                    "title": item["title"],
                    "reason": item.get("veto_reason") or item["summary"],
                }
            )
        return result

    @staticmethod
    def _consistency(dimensions: list[dict[str, Any]], severe_conflicts: list[dict[str, Any]]) -> str:
        if severe_conflicts:
            return "严重矛盾"
        directional = [item["direction"] for item in dimensions if item["direction"] in {"bullish", "bearish"}]
        if not directional:
            return "信息不足"
        if len(set(directional)) == 1:
            return "高度一致" if len(directional) >= 4 else "基本一致"
        return "存在分歧"
