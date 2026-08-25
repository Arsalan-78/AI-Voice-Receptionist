"""
/health endpoint — lightweight liveness + readiness probe.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_db

router = APIRouter()
settings = get_settings()


@router.get("/health", summary="Health check")
async def health(db: AsyncSession = Depends(get_db)):
    """
    Returns 200 when the service is up and the database is reachable.
    Returns 503 if the database is unreachable.
    """
    from fastapi.responses import JSONResponse

    db_ok = False
    db_error: str | None = None
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = str(exc)

    payload = {
        "status": "ok" if db_ok else "degraded",
        "version": settings.app_version,
        "environment": settings.environment,
        "database": "ok" if db_ok else f"error: {db_error}",
    }

    return JSONResponse(
        content=payload,
        status_code=200 if db_ok else 503,
    )
