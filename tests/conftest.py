import pytest


@pytest.fixture(autouse=True)
async def _dispose_db_engine_between_tests():
    from app.db.session import engine as _engine, AsyncSessionLocal as _factory
    try:
        yield
    finally:
        try:
            await _engine.dispose()
        except Exception:
            pass
