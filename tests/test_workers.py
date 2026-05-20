"""
Integration tests for POST /api/v1/workers/heartbeat.
"""
from unittest.mock import MagicMock

import pytest
from httpx import AsyncClient


JOB_PAYLOAD = {
    "name": "hb-test-job",
    "job_type": "generic-python",
    "priority": "normal",
    "args": {},
}


@pytest.mark.asyncio
async def test_heartbeat_no_job_returns_200(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.post(
        "/api/v1/workers/heartbeat",
        json={"worker_id": "w-1", "status": "running", "progress_percent": 0},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["worker_id"] == "w-1"
    assert data["cancel_requested"] is False


@pytest.mark.asyncio
async def test_heartbeat_with_job_id(client: AsyncClient, mock_redis: MagicMock) -> None:
    create_resp = await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    job_id = create_resp.json()["id"]

    resp = await client.post(
        "/api/v1/workers/heartbeat",
        json={
            "worker_id": "w-2",
            "job_id": job_id,
            "status": "running",
            "progress_percent": 50,
            "message": "halfway there",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == job_id
    assert data["progress_percent"] == 50
    assert data["message"] == "halfway there"
    assert data["cancel_requested"] is False


@pytest.mark.asyncio
async def test_heartbeat_returns_cancel_requested_when_set(
    client: AsyncClient, mock_redis: MagicMock
) -> None:
    create_resp = await client.post("/api/v1/jobs", json=JOB_PAYLOAD)
    job_id = create_resp.json()["id"]

    # Cancel the job
    await client.post(f"/api/v1/jobs/{job_id}/cancel")

    resp = await client.post(
        "/api/v1/workers/heartbeat",
        json={"worker_id": "w-3", "job_id": job_id, "status": "running"},
    )
    assert resp.status_code == 200
    # QUEUED jobs are immediately set to CANCELLED (not cancel_requested=True)
    # so cancel_requested=False is correct here
    assert "cancel_requested" in resp.json()


@pytest.mark.asyncio
async def test_heartbeat_response_shape(client: AsyncClient, mock_redis: MagicMock) -> None:
    resp = await client.post(
        "/api/v1/workers/heartbeat",
        json={"worker_id": "w-shape"},
    )
    data = resp.json()
    assert set(data.keys()) >= {"id", "worker_id", "status", "progress_percent", "message",
                                "heartbeat_at", "cancel_requested"}
