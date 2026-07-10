"""Focused FastAPI application for peakzig."""

from __future__ import annotations

import logging
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from peakzig.core.config import setup_env
from peakzig.paths import PROJECT_ROOT

setup_env()

from peakzig.api.middlewares.auth import add_auth_middleware  # noqa: E402
from peakzig.api.middlewares.error_handler import add_error_handlers  # noqa: E402
from peakzig.core.services.system_config_service import SystemConfigService  # noqa: E402
from peakzig.core.services.provider_call_history import ProviderCallHistoryRecorder  # noqa: E402
from peakzig.core.services.run_diagnostics import set_provider_call_sink  # noqa: E402
from peakzig.core.services.runtime_scheduler import RuntimeSchedulerService  # noqa: E402
from peakzig.core.services.task_queue import get_task_queue  # noqa: E402
from peakzig.routes import api_router  # noqa: E402

logger = logging.getLogger(__name__)


@asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Own only services used by ask-stock and screening."""
    app.state.runtime_scheduler_service = RuntimeSchedulerService(
        owns_schedule=True,
        run_immediately_in_background=True,
    )
    app.state.system_config_service = SystemConfigService(
        runtime_scheduler=app.state.runtime_scheduler_service,
    )
    app.state.task_queue = get_task_queue()
    app.state.provider_call_history = ProviderCallHistoryRecorder()
    app.state.provider_call_history.start()
    set_provider_call_sink(app.state.provider_call_history.record)
    app.state.runtime_scheduler_service.reconcile_from_config(run_immediately=False)
    try:
        yield
    finally:
        app.state.runtime_scheduler_service.stop()
        app.state.task_queue.shutdown()
        set_provider_call_sink(None)
        app.state.provider_call_history.stop()
        del app.state.task_queue
        del app.state.provider_call_history
        del app.state.system_config_service
        del app.state.runtime_scheduler_service


def _cors_origins() -> list[str]:
    defaults = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8001",
        "http://127.0.0.1:8001",
    ]
    configured = [item.strip() for item in os.getenv("CORS_ORIGINS", "").split(",") if item.strip()]
    return list(dict.fromkeys([*defaults, *configured]))


def _safe_static_file(static_dir: Path, request_path: str) -> Path | None:
    candidate = (static_dir / request_path).resolve()
    static_root = static_dir.resolve()
    if candidate.is_relative_to(static_root) and candidate.is_file():
        return candidate
    return None


def create_app(static_dir: Path | None = None) -> FastAPI:
    """Create the standalone peakzig web application."""
    resolved_static_dir = (static_dir or PROJECT_ROOT / "static").resolve()
    app = FastAPI(
        title="peakzig API",
        description="Focused local research assistant for stock screening and ask-stock analysis.",
        version="0.1.0",
        lifespan=app_lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    add_auth_middleware(app)
    app.include_router(api_router, prefix="/api/v1")
    add_error_handlers(app)

    assets_dir = resolved_static_dir / "assets"
    if assets_dir.is_dir():
        mimetypes.add_type("text/javascript", ".js")
        mimetypes.add_type("text/css", ".css")
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{request_path:path}", include_in_schema=False)
    async def frontend(request_path: str):
        if request_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        static_file = _safe_static_file(resolved_static_dir, request_path) if request_path else None
        if static_file is not None:
            return FileResponse(static_file)
        index_file = resolved_static_dir / "index.html"
        if index_file.is_file():
            return FileResponse(index_file, headers={"Cache-Control": "no-store"})
        return JSONResponse(
            status_code=503,
            content={
                "status": "frontend_not_built",
                "message": "Run `npm --prefix web ci && npm --prefix web run build`.",
            },
        )

    return app


app = create_app()
