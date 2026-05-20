"""
Shared pytest fixtures.

Database: in-memory SQLite via aiosqlite (no Postgres needed for tests).
Redis:    replaced with a MagicMock so tests run without a live Redis server.

Usage in a test:
    async def test_something(client, mock_redis): ...
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Put services/api on sys.path so `app.*` imports work
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services", "api"))

# Import AFTER path manipulation
from app.db.base import Base  # noqa: E402
from app.db.redis_client import get_redis  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402


# ── Database fixture ──────────────────────────────────────────────────────────

@pytest.fixture
async def db_engine():
    """Create a fresh in-memory SQLite engine per test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def db(db_engine) -> AsyncSession:
    """Yield an AsyncSession backed by the test SQLite database."""
    factory = async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        yield session


# ── Redis mock fixture ─────────────────────────────────────────────────────────

@pytest.fixture
def mock_redis() -> MagicMock:
    """A mock Redis client with async-compatible lpush and llen."""
    mock = MagicMock()
    mock.lpush = AsyncMock(return_value=1)
    mock.llen = AsyncMock(return_value=0)
    return mock


# ── HTTP client fixture ────────────────────────────────────────────────────────

@pytest.fixture
async def client(db: AsyncSession, mock_redis: MagicMock) -> AsyncClient:
    """
    HTTPX AsyncClient wired to the FastAPI app with overridden dependencies:
      - get_db  → test SQLite session
      - get_redis → mock Redis
    """
    async def _override_db():
        yield db

    async def _override_redis():
        return mock_redis

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_redis] = _override_redis

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c

    app.dependency_overrides.clear()
