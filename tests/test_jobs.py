"""
Integration tests for the Jobs API.

Tests cover:
- Job creation (POST /jobs) — status, shape, events, attempt record
- State transitions emitted as JobEvent rows
- Redis queue push on submission
- Listing jobs with pagination and filtering
- Job detail endpoint (attempts + events)
- Cancel happy paths (pre-dispatch and in-flight)
- Retry from FAILED / CANCELLED
- Error cases (404, 409)
"""
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import JobStatus
from app.models.job import Job
from app.models.job_attempt import JobAttempt
from app.models.job_event import JobEvent


# ── Helpers ────────────────────────────────────────────────────────────────────

JOB_PAYLOAD = {
    "name": "demo-ai-job",
    "job_type": "generic-python",
    "priority": "normal",
    "args": {"duration_seconds": 15, "payload": "sample text"},
}


async def _create_job(client: AsyncClient, payload: dict | None = None) -> dict:
    resp = await client.post("/api/v1/jobs", json=payload or JOB_PAYLOAD)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ── POST /jobs ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_job_returns_201(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    assert resp.status_code == 201


@pytest.mark.asyncio
async def test_create_job_final_status_is_queued(client: AsyncClient, mock_redis: MagicMock) -> None:
    data = await _create_job(client)
    assert data["status"] == JobStatus.QUEUED.value


@pytest.mark.asyncio
async def test_create_job_response_shape(client: AsyncClient, mock_redis: MagicMock) -> None:
    data = await _create_job(client)
    assert "id" in data
    assert data["name"] == JOB_PAYLOAD["name"]
    assert data["job_type"] == JOB_PAYLOAD["job_type"]
    assert data["priority"] == "normal"
    assert data["args"] == JOB_PAYLOAD["args"]
    assert data["cancel_requested"] is False
    assert data["queued_at"] is not None


@pytest.mark.asyncio
async def test_create_job_pushes_to_redis(client: AsyncClient, mock_redis: MagicMock) -> None:
    data = await _create_job(client)
    mock_redis.lpush.assert_called_once_with("jobs:queue", data["id"])


@pytest.mark.asyncio
async def test_create_job_missing_required_fields(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.post("/api/v1/jobs", json={"name": "only-name"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_create_job_invalid_priority(client: AsyncClient, mock_redis: MagicMock) -> None:
    payload = {**JOB_PAYLOAD, "priority": "critical"}
    resp = await client.post("/api/v1/jobs", json=payload)
    assert resp.status_code == 422


# ── State transitions & events ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_create_job_emits_three_events(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    data = await _create_job(client)
    result = await db.execute(
        select(JobEvent).where(JobEvent.job_id == data["id"]).order_by(JobEvent.created_at)
    )
    events = result.scalars().all()
    event_types = [e.event_type for e in events]
    assert "JOB_SUBMITTED" in event_types
    assert "JOB_VALIDATED" in event_types
    assert "JOB_QUEUED" in event_types


@pytest.mark.asyncio
async def test_create_job_creates_attempt_record(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    data = await _create_job(client)
    result = await db.execute(
        select(JobAttempt).where(JobAttempt.job_id == data["id"])
    )
    attempts = result.scalars().all()
    assert len(attempts) == 1
    assert attempts[0].attempt_number == 1
    assert attempts[0].status == JobStatus.QUEUED.value


# ── GET /jobs ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_jobs_empty(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.get("/api/v1/jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_list_jobs_returns_created_jobs(client: AsyncClient, mock_redis: MagicMock) -> None:
    await _create_job(client)
    await _create_job(client, {**JOB_PAYLOAD, "name": "second-job"})
    resp = await client.get("/api/v1/jobs")
    data = resp.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2


@pytest.mark.asyncio
async def test_list_jobs_status_filter(client: AsyncClient, mock_redis: MagicMock) -> None:
    await _create_job(client)
    resp = await client.get("/api/v1/jobs", params={"status": "QUEUED"})
    data = resp.json()
    assert data["total"] == 1

    resp2 = await client.get("/api/v1/jobs", params={"status": "RUNNING"})
    assert resp2.json()["total"] == 0


@pytest.mark.asyncio
async def test_list_jobs_job_type_filter(client: AsyncClient, mock_redis: MagicMock) -> None:
    await _create_job(client)
    await _create_job(client, {**JOB_PAYLOAD, "name": "other-type-job", "job_type": "llm-eval"})

    resp = await client.get("/api/v1/jobs", params={"job_type": "generic-python"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["job_type"] == "generic-python"

    resp2 = await client.get("/api/v1/jobs", params={"job_type": "llm-eval"})
    assert resp2.json()["total"] == 1

    resp3 = await client.get("/api/v1/jobs", params={"job_type": "nonexistent"})
    assert resp3.json()["total"] == 0


@pytest.mark.asyncio
async def test_list_jobs_pagination(client: AsyncClient, mock_redis: MagicMock) -> None:
    for i in range(5):
        await _create_job(client, {**JOB_PAYLOAD, "name": f"job-{i}"})

    resp = await client.get("/api/v1/jobs", params={"limit": 2, "offset": 0})
    data = resp.json()
    assert data["total"] == 5
    assert len(data["items"]) == 2
    assert data["limit"] == 2
    assert data["offset"] == 0


# ── GET /jobs/{job_id} ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_job_detail(client: AsyncClient, mock_redis: MagicMock) -> None:
    created = await _create_job(client)
    resp = await client.get(f"/api/v1/jobs/{created['id']}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == created["id"]
    assert "attempts" in data
    assert "events" in data
    assert len(data["attempts"]) == 1
    assert len(data["events"]) >= 3  # SUBMITTED, VALIDATED, QUEUED


@pytest.mark.asyncio
async def test_get_job_not_found(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.get("/api/v1/jobs/nonexistent-id")
    assert resp.status_code == 404


# ── POST /jobs/{job_id}/cancel ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cancel_queued_job(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    created = await _create_job(client)
    resp = await client.post(f"/api/v1/jobs/{created['id']}/cancel")
    assert resp.status_code == 200
    assert resp.json()["status"] == JobStatus.CANCELLED.value

    # Verify in DB
    result = await db.execute(select(Job).where(Job.id == created["id"]))
    job = result.scalar_one()
    await db.refresh(job)
    assert job.status == JobStatus.CANCELLED.value
    assert job.completed_at is not None


@pytest.mark.asyncio
async def test_cancel_running_job_sets_flag(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    """Jobs in DISPATCHING/RUNNING get cancel_requested=True instead of immediate cancel."""
    created = await _create_job(client)

    # Manually force job to RUNNING state
    result = await db.execute(select(Job).where(Job.id == created["id"]))
    job = result.scalar_one()
    job.status = JobStatus.RUNNING.value
    await db.commit()

    resp = await client.post(f"/api/v1/jobs/{created['id']}/cancel")
    assert resp.status_code == 200
    data = resp.json()
    assert data["cancel_requested"] is True
    assert data["status"] == JobStatus.RUNNING.value  # status unchanged


@pytest.mark.asyncio
async def test_cancel_terminal_job_returns_409(client: AsyncClient, mock_redis: MagicMock) -> None:
    created = await _create_job(client)
    # Cancel once
    await client.post(f"/api/v1/jobs/{created['id']}/cancel")
    # Try again
    resp = await client.post(f"/api/v1/jobs/{created['id']}/cancel")
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_cancel_nonexistent_job_returns_404(
    client: AsyncClient, mock_redis: MagicMock
) -> None:
    resp = await client.post("/api/v1/jobs/does-not-exist/cancel")
    assert resp.status_code == 404


# ── POST /jobs/{job_id}/retry ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_retry_failed_job(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    created = await _create_job(client)

    # Force job to FAILED
    result = await db.execute(select(Job).where(Job.id == created["id"]))
    job = result.scalar_one()
    job.status = JobStatus.FAILED.value
    await db.commit()

    resp = await client.post(f"/api/v1/jobs/{created['id']}/retry")
    assert resp.status_code == 202
    data = resp.json()
    assert data["status"] == JobStatus.QUEUED.value
    assert data["cancel_requested"] is False


@pytest.mark.asyncio
async def test_retry_cancelled_job(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    created = await _create_job(client)
    await client.post(f"/api/v1/jobs/{created['id']}/cancel")

    resp = await client.post(f"/api/v1/jobs/{created['id']}/retry")
    assert resp.status_code == 202
    assert resp.json()["status"] == JobStatus.QUEUED.value


@pytest.mark.asyncio
async def test_retry_increments_attempt_number(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    created = await _create_job(client)

    result = await db.execute(select(Job).where(Job.id == created["id"]))
    job = result.scalar_one()
    job.status = JobStatus.FAILED.value
    await db.commit()

    await client.post(f"/api/v1/jobs/{created['id']}/retry")

    result = await db.execute(
        select(JobAttempt)
        .where(JobAttempt.job_id == created["id"])
        .order_by(JobAttempt.attempt_number)
    )
    attempts = result.scalars().all()
    assert len(attempts) == 2
    assert attempts[1].attempt_number == 2


@pytest.mark.asyncio
async def test_retry_queued_job_returns_409(client: AsyncClient, mock_redis: MagicMock) -> None:
    created = await _create_job(client)
    resp = await client.post(f"/api/v1/jobs/{created['id']}/retry")
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_retry_pushes_to_redis(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    created = await _create_job(client)

    result = await db.execute(select(Job).where(Job.id == created["id"]))
    job = result.scalar_one()
    job.status = JobStatus.FAILED.value
    await db.commit()

    mock_redis.lpush.reset_mock()
    await client.post(f"/api/v1/jobs/{created['id']}/retry")
    mock_redis.lpush.assert_called_once_with("jobs:queue", created["id"])
