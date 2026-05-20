"""
Scheduler test fixtures.

- Uses SQLite in-memory (no Postgres required).
- Mocks Docker client (no daemon required).
- Mocks Redis client (no Redis required).
"""
import os
import sys
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Put services/scheduler on the path so ``app.*`` imports work
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import Settings  # noqa: E402
from app.dispatcher import Dispatcher  # noqa: E402


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Settings ──────────────────────────────────────────────────────────────────


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        launcher_type="local_docker",
        api_url="http://test-api:8000",
        default_worker_image="test-worker:latest",
    )


# ── Database ──────────────────────────────────────────────────────────────────

_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    job_type TEXT NOT NULL DEFAULT 'test',
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'SUBMITTED',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    image_uri TEXT,
    command TEXT,
    args_json TEXT NOT NULL DEFAULT '{}',
    env_json TEXT,
    resources_json TEXT,
    submitted_by TEXT,
    created_at TIMESTAMP NOT NULL,
    queued_at TIMESTAMP,
    started_at TIMESTAMP,
    completed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS job_attempts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    attempt_number INTEGER NOT NULL,
    status TEXT NOT NULL,
    worker_id TEXT,
    launcher_type TEXT,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    exit_code INTEGER,
    failure_reason TEXT,
    logs_path TEXT
);

CREATE TABLE IF NOT EXISTS job_events (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    payload_json TEXT,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL,
    job_id TEXT REFERENCES jobs(id),
    status TEXT NOT NULL,
    progress_percent INTEGER,
    message TEXT,
    heartbeat_at TIMESTAMP NOT NULL
);
"""


@pytest.fixture
async def db_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        for stmt in _CREATE_TABLES.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                await conn.execute(text(stmt))
    yield engine
    await engine.dispose()


@pytest.fixture
async def db(db_engine) -> AsyncSession:
    factory = async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)
    async with factory() as session:
        yield session


# ── Helpers ───────────────────────────────────────────────────────────────────


async def insert_job(
    db: AsyncSession,
    job_id: str | None = None,
    status: str = "QUEUED",
    image_uri: str = "test-worker:latest",
    cancel_requested: bool = False,
) -> str:
    jid = job_id or str(uuid4())
    now = _utcnow()
    await db.execute(
        text(
            "INSERT INTO jobs "
            "(id, name, job_type, priority, status, cancel_requested, image_uri, "
            " args_json, created_at) "
            "VALUES (:id, :name, 'test', 'normal', :status, :cr, :img, '{}', :now)"
        ),
        {
            "id": jid,
            "name": f"test-job-{jid[:8]}",
            "status": status,
            "cr": int(cancel_requested),
            "img": image_uri,
            "now": now,
        },
    )
    await db.execute(
        text(
            "INSERT INTO job_attempts (id, job_id, attempt_number, status) "
            "VALUES (:id, :job_id, 1, :status)"
        ),
        {"id": str(uuid4()), "job_id": jid, "status": status},
    )
    await db.commit()
    return jid


# ── Dispatcher fixture ────────────────────────────────────────────────────────


@pytest.fixture
async def dispatcher(settings, db_engine) -> tuple[Dispatcher, MagicMock, MagicMock]:
    """
    Return ``(dispatcher, mock_redis, mock_docker)`` with:
    - real SQLite-backed session factory
    - mocked async Redis client
    - mocked Docker client
    """
    d = Dispatcher(settings)

    mock_redis = MagicMock()
    mock_redis.rpop = AsyncMock(return_value=None)
    mock_redis.aclose = AsyncMock()
    d._redis = mock_redis

    mock_docker = MagicMock()
    d._docker = mock_docker

    d._engine = db_engine
    d._session_factory = async_sessionmaker(
        db_engine, expire_on_commit=False, class_=AsyncSession
    )

    return d, mock_redis, mock_docker
