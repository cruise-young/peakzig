"""HTTP routes exposed by the focused peakzig application."""

from fastapi import APIRouter

from peakzig.api.v1.endpoints import (
    agent,
    alphasift,
    auth,
    data_sources,
    health,
    history,
    opportunity_radar,
    stocks,
    system_config,
    trading_discipline,
)


def create_api_router() -> APIRouter:
    """Build the API surface required by screening and ask-stock workflows."""
    router = APIRouter()
    router.include_router(auth.router, prefix="/auth", tags=["Auth"])
    router.include_router(agent.router, prefix="/agent", tags=["AskStock"])
    router.include_router(alphasift.router, prefix="/alphasift", tags=["Screening"])
    router.include_router(opportunity_radar.router, prefix="/opportunity-radar", tags=["ScreeningContext"])
    router.include_router(history.router, prefix="/history", tags=["ResearchHistory"])
    router.include_router(stocks.router, prefix="/stocks", tags=["StockData"])
    router.include_router(data_sources.router, prefix="/data-sources", tags=["DataSources"])
    router.include_router(system_config.router, prefix="/system", tags=["RuntimeConfig"])
    router.include_router(trading_discipline.router, prefix="/discipline", tags=["TradingDiscipline"])
    router.include_router(health.router, tags=["Health"])
    return router


api_router = create_api_router()
