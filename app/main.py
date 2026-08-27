"""
FastAPI application entrypoint.

Lifecycle:
  - startup  → configure logging, verify DB connectivity
  - shutdown → close DB connection pool
"""
import sys
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db.session import DatabaseConnectionError, close_db, init_db
from app.utils.logging_config import get_logger, setup_logging

settings = get_settings()

# ── Logging must be configured before importing anything that logs ────────────
setup_logging(level=settings.log_level)
logger = get_logger(__name__)


# ── Lifespan (replaces deprecated @app.on_event) ─────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info(
        "Starting %s v%s [%s]",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )
    try:
        await init_db()
    except DatabaseConnectionError:
        # The detailed diagnostic block has already been printed by init_db().
        # Exit cleanly so Render's last lines in the logs are the friendly
        # checklist, not a 100-line uvicorn / asyncpg traceback.
        logger.critical("Database connection failed — exiting immediately.")
        sys.exit(4)
    except Exception as exc:  # pragma: no cover - defensive catch-all
        logger.exception("Unexpected startup error: %s", exc)
        sys.exit(5)
    yield
    logger.info("Shutting down — closing DB pool")
    await close_db()


# ── App factory ───────────────────────────────────────────────────────────────
def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Production AI voice receptionist powered by Vapi, LangGraph, and Groq.",
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        lifespan=lifespan,
    )

    # CORS — tighten origins in production
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if settings.is_development else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Request latency logging middleware ────────────────────────────────────
    @app.middleware("http")
    async def log_request(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "HTTP %s %s → %d (%.1f ms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            extra={
                "http_method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "latency_ms": round(elapsed_ms, 1),
            },
        )
        return response

    # ── Global exception handler — never expose raw 500s ─────────────────────
    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception(
            "Unhandled exception on %s %s",
            request.method,
            request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_server_error",
                "message": "An unexpected error occurred. Please try again.",
            },
        )

    # ── Routers ───────────────────────────────────────────────────────────────
    from app.api.health import router as health_router
    from app.api.bookings import router as bookings_router
    from app.api.webhook import router as webhook_router
    from app.api.dashboard import router as dashboard_router
    from app.api.call_logs import router as call_logs_router

    app.include_router(health_router, tags=["Health"])
    app.include_router(bookings_router, prefix="/bookings", tags=["Bookings"])
    app.include_router(webhook_router, prefix="/vapi", tags=["Vapi"])
    app.include_router(dashboard_router, prefix="/dashboard_api", tags=["Dashboard API"])
    app.include_router(call_logs_router, prefix="/call-logs", tags=["Call Logs"])

    # ── Static Files & Admin Dashboard ─────────────────────────────────────────
    import os
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse

    static_dir = os.path.join(os.path.dirname(__file__), "static")
    if os.path.exists(static_dir):
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/dashboard", include_in_schema=True, tags=["Dashboard"])
    async def admin_dashboard():
        """Serve the Luxe Salon & Spa Admin Dashboard HTML."""
        index_file = os.path.join(static_dir, "index.html")
        if os.path.exists(index_file):
            return FileResponse(index_file)
        return JSONResponse(status_code=404, content={"message": "Dashboard UI not found"})

    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.is_development,
        log_config=None,  # We supply our own JSON logger
    )
