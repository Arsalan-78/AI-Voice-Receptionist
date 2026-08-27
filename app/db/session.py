"""
Async SQLAlchemy session factory and DB lifecycle helpers.
"""
import asyncio

from sqlalchemy.exc import (
    DBAPIError,
    InterfaceError,
    OperationalError,
)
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


def _looks_like_localhost(url: str) -> bool:
    return any(h in url for h in ["localhost", "127.0.0.1", "0.0.0.0", "@db:", "@postgres:"])


CONNECTION_FAILURE_MESSAGE = """
═══════════════════════════════════════════════════════════════════════
  ❌  COULD NOT CONNECT TO DATABASE ❌
═══════════════════════════════════════════════════════════════════════

  Tried to connect using: {masked_url}
  Environment: {environment}

  Most likely causes (Render / Neon / Railway / production deployments):
  ───────────────────────────────────────────────────────────────────
  1. DATABASE_URL is still the default localhost-only value
     from docker-compose. On Render/Neon you MUST set DATABASE_URL
     to the full external Postgres connection string provided by
     your hosted database (NOT postgres://...@localhost:5432/...).
  2. In production, SSL (ssl=require) is automatically appended,
     but make sure ENVIRONMENT=production is set on your service.
  3. The Postgres server is not running / is not reachable from
     the current network. Hosted providers sometimes require IP
     allowlisting (Neon/Supabase) or attach to the same private
     network (Render private services).

  Quick checklist:
  ▢ Render Dashboard → Environment → add DATABASE_URL with the
    full 'External Database URL' from your Render Postgres
    service. Set ENVIRONMENT=production.
  ▢ Neon Dashboard → copy the full connection string
    (postgresql://user:pw@endpoint/dbname) and paste it as DATABASE_URL.
  ▢ Verify the database user/password/db-name match what the
    hosted provider shows for your instance.

  Underlying error: {err_type}: {err_message}
═══════════════════════════════════════════════════════════════════════
"""


class DatabaseConnectionError(RuntimeError):
    """Raised when init_db() cannot connect to Postgres.

    Distinct from a generic Exception so lifespan can distinguish
    DB-connect failures from other startup errors (e.g. imports).
    """


async def init_db() -> None:
    """Verify database connectivity on startup.

    On failure raises DatabaseConnectionError after logging a
    clear, operator-friendly diagnostic block. The intention is
    that Render logs show this block FIRST, not a 100-line
    asyncpg connect_utils traceback.
    """
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info(
            "Database connection verified",
            extra={"url": settings.masked_database_url},
        )
    except (OperationalError, InterfaceError, DBAPIError, ConnectionRefusedError, OSError) as exc:
        logger.critical(
            CONNECTION_FAILURE_MESSAGE.format(
                masked_url=settings.masked_database_url,
                environment=settings.environment,
                err_type=type(exc).__name__,
                err_message=str(exc).splitlines()[0],
            ),
        )
        raise DatabaseConnectionError(
            f"Failed to connect to {settings.masked_database_url}"
        ) from exc
    except Exception as exc:
        logger.critical(
            CONNECTION_FAILURE_MESSAGE.format(
                masked_url=settings.masked_database_url,
                environment=settings.environment,
                err_type=type(exc).__name__,
                err_message=str(exc).splitlines()[0],
            ),
        )
        raise DatabaseConnectionError(
            f"Unexpected DB initialisation error for {settings.masked_database_url}"
        ) from exc

    # Run migrations on startup
    logger.info("Running database migrations...")
    await _run_migrations()


async def _run_migrations() -> None:
    """Run pending Alembic migrations."""
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from alembic.runtime.migration import MigrationContext
        
        # Create Alembic config
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", settings.database_url)
        
        # Run migrations using async
        def sync_run_migrations():
            from alembic import command
            command.upgrade(alembic_cfg, "head")
        
        # Run in thread pool to avoid blocking async
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, sync_run_migrations)
        
        logger.info("Database migrations completed successfully")
    except Exception as exc:
        logger.warning(f"Migration error (continuing anyway): {exc}")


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
