# -*- coding: utf-8 -*-
"""Opportunity radar API routes."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from peakzig.api.deps import get_config_dep
from peakzig.core.config import Config
from peakzig.core.services.opportunity_radar_service import OpportunityRadarService
from peakzig.core.services.theme_radar_service import ThemeRadarService

router = APIRouter()


@router.get("")
def get_opportunity_radar(
    market: str = Query("cn", min_length=1, max_length=16),
    max_directions: int = Query(8, ge=1, le=20),
    config: Config = Depends(get_config_dep),
) -> Dict[str, Any]:
    return OpportunityRadarService(config=config).build(
        market=market,
        max_directions=max_directions,
    )


@router.get("/themes")
def get_theme_radar(
    topics: str = Query("", max_length=512),
    max_topics: int = Query(12, ge=1, le=20),
    refresh: bool = Query(False),
) -> Dict[str, Any]:
    topic_list = [item.strip() for item in topics.split(",") if item.strip()] if topics else None
    return ThemeRadarService().build(
        topics=topic_list,
        max_topics=max_topics,
        refresh=refresh,
    )
