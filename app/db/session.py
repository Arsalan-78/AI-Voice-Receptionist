"""
Async SQLAlchemy session factory and DB lifecycle helpers.
"""
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.sql import text

from app.config import get_settings
from app.utils.logging_config import get_logger

settings = get_settings()
logger = get_logger(__name__)

# ── Engine (created once at module import; started in lifespan) ───────────────
engine: AsyncEngine = create_async_engine(
    settings.database_url,
    echo=settings.is_development,  # SQL log only in dev
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,  # Detect stale connections before use
    pool_recycle=1800,   # Recycle connections every 30 min
)

# ── Session factory ────────────────────────────────────────────────────────────
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def init_db() -> None:
    """Verify database connectivity on startup."""
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("Database connection verified", extra={"url": settings.database_url.split("@")[-1]})
    except Exception as exc:
        logger.critical("Cannot connect to database on startup: %s", exc)
        raise


async def close_db() -> None:
    """Dispose the connection pool on shutdown."""
    await engine.dispose()
    logger.info("Database connection pool closed")


async def get_db() -> AsyncSession:  # type: ignore[return]
    """
    FastAPI dependency that yields an async DB session.

    Usage:
        @router.get("/")
        async def endpoint(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
