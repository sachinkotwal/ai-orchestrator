"""
Integration tests for GET /metrics/summary.
"""
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


JOB_PAYLOAD = {
    "name": "metrics-test-job",
    "job_type": "generic-python",
    "priority": "normal",
    "args": {},
}


@pytest.mark.asyncio
async def test_metrics_empty_db(client: AsyncClient, mock_redis: MagicMock) -> None:
    mock_redis.llen.return_value = 0
    resp = await client.get("/metrics/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_jobs"] == 0
    assert data["by_status"] == {}
    assert data["queue_depth"] == 0
    assert data["active_jobs"] == 0
    assert data["avg_duration_seconds"] is None
    assert "timestamp" in data


@pytest.mark.asyncio
async def test_metrics_counts_by_status(client: AsyncClient, mock_redis: MagicMock) -> None:
    await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    await client.post("/api/v1/jobs", json={**JOB_PAYLOAD, "name": "second"})

    resp = await client.get("/metrics/summary")
    data = resp.json()
    assert data["total_jobs"] == 2
    assert data["by_status"].get("QUEUED") == 2


@pytest.mark.asyncio
async def test_metrics_queue_depth(client: AsyncClient, mock_redis: MagicMock) -> None:
    mock_redis.llen.return_value = 7

    resp = await client.get("/metrics/summary")
    assert resp.json()["queue_depth"] == 7


@pytest.mark.asyncio
async def test_metrics_active_jobs(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    create_resp = await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    job_id = create_resp.json()["id"]

    # Force job to RUNNING
    await db.execute(
        text("UPDATE jobs SET status = 'RUNNING' WHERE id = :id"), {"id": job_id}
    )
    await db.commit()

    resp = await client.get("/metrics/summary")
    data = resp.json()
    assert data["active_jobs"] == 1
    assert data["by_status"].get("RUNNING") == 1


@pytest.mark.asyncio
async def test_metrics_avg_duration_with_succeeded_job(
    client: AsyncClient, db: AsyncSession, mock_redis: MagicMock
) -> None:
    create_resp = await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    job_id = create_resp.json()["id"]

    # Simulate a completed job with known duration (10 seconds)
    await db.execute(
        text(
            "UPDATE jobs SET status = 'SUCCEEDED', "
            "started_at = '2026-01-01 10:00:00', "
            "completed_at = '2026-01-01 10:00:10' "
            "WHERE id = :id"
        ),
        {"id": job_id},
    )
    await db.commit()

    resp = await client.get("/metrics/summary")
    data = resp.json()
    assert data["avg_duration_seconds"] == pytest.approx(10.0, abs=0.1)


@pytest.mark.asyncio
async def test_metrics_avg_duration_no_succeeded_jobs(
    client: AsyncClient, mock_redis: MagicMock
) -> None:
    resp = await client.get("/metrics/summary")
    assert resp.json()["avg_duration_seconds"] is None


@pytest.mark.asyncio
async def test_metrics_response_shape(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.get("/metrics/summary")
    data = resp.json()
    assert set(data.keys()) >= {
        "total_jobs", "by_status", "active_jobs", "queue_depth",
        "avg_duration_seconds", "timestamp",
    }
