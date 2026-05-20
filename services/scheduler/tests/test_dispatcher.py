"""
Unit tests for the Dispatcher.

Tests use SQLite in-memory + mocked Redis + mocked Docker so no live
services are required.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import text

from app.dispatcher import Dispatcher
from tests.conftest import insert_job


# ── tick(): empty queue ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tick_empty_queue_does_nothing(dispatcher):
    d, mock_redis, _ = dispatcher
    mock_redis.rpop = AsyncMock(return_value=None)
    await d.tick()
    assert d._in_flight == {}


# ── _dispatch_job(): happy path ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_dispatch_job_transitions_to_running(dispatcher, db):
    d, mock_redis, mock_docker = dispatcher

    job_id = await insert_job(db, status="QUEUED")

    # Simulate rpop returning the job_id once then None
    mock_redis.rpop = AsyncMock(side_effect=[job_id, None])

    # Docker returns a container with a fake ID
    fake_container = MagicMock()
    fake_container.id = "abc123def456" * 3
    mock_docker.containers.run.return_value = fake_container

    await d.tick()

    # Job should now be RUNNING
    row = (
        await db.execute(text("SELECT status, started_at FROM jobs WHERE id = :id"), {"id": job_id})
    ).mappings().one()
    assert row["status"] == "RUNNING"
    assert row["started_at"] is not None

    # Should be tracked as in-flight
    assert job_id in d._in_flight
    assert d._in_flight[job_id] == fake_container.id

    # Attempt should be RUNNING with worker_id set
    attempt = (
        await db.execute(
            text("SELECT status, worker_id, launcher_type FROM job_attempts WHERE job_id = :id"),
            {"id": job_id},
        )
    ).mappings().one()
    assert attempt["status"] == "RUNNING"
    assert attempt["worker_id"] == fake_container.id[:12]
    assert attempt["launcher_type"] == "local_docker"

    # Events: JOB_DISPATCHING and JOB_STARTED
    events = list(
        (
            await db.execute(
                text("SELECT event_type FROM job_events WHERE job_id = :id ORDER BY created_at"),
                {"id": job_id},
            )
        ).scalars().all()
    )
    assert "JOB_DISPATCHING" in events
    assert "JOB_STARTED" in events


@pytest.mark.asyncio
async def test_dispatch_skips_non_queued_job(dispatcher, db):
    d, mock_redis, mock_docker = dispatcher

    job_id = await insert_job(db, status="RUNNING")
    mock_redis.rpop = AsyncMock(side_effect=[job_id, None])

    await d.tick()

    # Docker should not have been called
    mock_docker.containers.run.assert_not_called()
    assert job_id not in d._in_flight


@pytest.mark.asyncio
async def test_dispatch_unknown_job_id_skips(dispatcher):
    d, mock_redis, mock_docker = dispatcher

    mock_redis.rpop = AsyncMock(side_effect=["nonexistent-job-id", None])

    await d.tick()  # should not raise

    mock_docker.containers.run.assert_not_called()


# ── Docker launch failure → FAILED ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_launch_failure_marks_job_failed(dispatcher, db):
    d, mock_redis, mock_docker = dispatcher

    job_id = await insert_job(db, status="QUEUED")
    mock_redis.rpop = AsyncMock(side_effect=[job_id, None])

    # Simulate Docker error
    import docker.errors
    mock_docker.containers.run.side_effect = docker.errors.ImageNotFound("boom")

    await d.tick()

    row = (
        await db.execute(
            text("SELECT status, completed_at FROM jobs WHERE id = :id"), {"id": job_id}
        )
    ).mappings().one()
    assert row["status"] == "FAILED"
    assert row["completed_at"] is not None
    assert job_id not in d._in_flight


# ── _check_job(): container succeeded ────────────────────────────────────────


@pytest.mark.asyncio
async def test_check_job_container_succeeded(dispatcher, db):
    d, _, mock_docker = dispatcher

    job_id = await insert_job(db, status="RUNNING")
    run_id = "abc123"
    d._in_flight[job_id] = run_id

    # Mock container as exited with code 0
    fake_container = MagicMock()
    fake_container.status = "exited"
    fake_container.attrs = {"State": {"ExitCode": 0}}
    mock_docker.containers.get.return_value = fake_container

    await d._check_job(job_id, run_id)

    row = (
        await db.execute(
            text("SELECT status, completed_at FROM jobs WHERE id = :id"), {"id": job_id}
        )
    ).mappings().one()
    assert row["status"] == "SUCCEEDED"
    assert row["completed_at"] is not None
    assert job_id not in d._in_flight

    events = list(
        (
            await db.execute(
                text("SELECT event_type FROM job_events WHERE job_id = :id"), {"id": job_id}
            )
        ).scalars().all()
    )
    assert "JOB_SUCCEEDED" in events


# ── _check_job(): container failed ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_check_job_container_failed(dispatcher, db):
    d, _, mock_docker = dispatcher

    job_id = await insert_job(db, status="RUNNING")
    run_id = "abc123"
    d._in_flight[job_id] = run_id

    fake_container = MagicMock()
    fake_container.status = "exited"
    fake_container.attrs = {"State": {"ExitCode": 1}}
    mock_docker.containers.get.return_value = fake_container

    await d._check_job(job_id, run_id)

    row = (
        await db.execute(
            text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
        )
    ).mappings().one()
    assert row["status"] == "FAILED"

    attempt = (
        await db.execute(
            text("SELECT exit_code, failure_reason FROM job_attempts WHERE job_id = :id"),
            {"id": job_id},
        )
    ).mappings().one()
    assert attempt["exit_code"] == 1
    assert attempt["failure_reason"] is not None


# ── _check_job(): cancel requested ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_check_job_cancel_requested(dispatcher, db):
    d, _, mock_docker = dispatcher

    job_id = await insert_job(db, status="RUNNING", cancel_requested=True)
    run_id = "abc123"
    d._in_flight[job_id] = run_id

    # Mock container.stop() to succeed
    fake_container = MagicMock()
    fake_container.stop = MagicMock()
    mock_docker.containers.get.return_value = fake_container

    await d._check_job(job_id, run_id)

    row = (
        await db.execute(
            text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
        )
    ).mappings().one()
    assert row["status"] == "CANCELLED"
    assert job_id not in d._in_flight

    events = list(
        (
            await db.execute(
                text("SELECT event_type FROM job_events WHERE job_id = :id"), {"id": job_id}
            )
        ).scalars().all()
    )
    assert "JOB_CANCELLED" in events


# ── _check_job(): container still running ────────────────────────────────────


@pytest.mark.asyncio
async def test_check_job_still_running(dispatcher, db):
    d, _, mock_docker = dispatcher

    job_id = await insert_job(db, status="RUNNING")
    run_id = "abc123"
    d._in_flight[job_id] = run_id

    fake_container = MagicMock()
    fake_container.status = "running"
    fake_container.attrs = {"State": {"ExitCode": None}}
    mock_docker.containers.get.return_value = fake_container

    await d._check_job(job_id, run_id)

    # Status should remain RUNNING
    row = (
        await db.execute(
            text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
        )
    ).mappings().one()
    assert row["status"] == "RUNNING"
    assert job_id in d._in_flight
