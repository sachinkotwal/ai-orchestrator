"""
Jobs router — REST endpoints for the full job lifecycle.

All business logic lives in JobService; this module handles only
HTTP concerns: request parsing, dependency injection, and response mapping.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

import redis.asyncio as aioredis

from app.db.session import get_db
from app.db.redis_client import get_redis
from app.domain.job_service import InvalidTransitionError, JobNotFoundError, JobService
from app.domain.queue import JobQueue
from app.schemas.job import (
    JobCreate,
    JobDetailResponse,
    JobResponse,
    PaginatedJobsResponse,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["jobs"])


# ── Dependency ─────────────────────────────────────────────────────────────────

async def get_job_service(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> JobService:
    """Compose and return a JobService for the current request."""
    return JobService(db, JobQueue(redis))


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.post(
    "/jobs",
    response_model=JobResponse,
    status_code=201,
    summary="Submit a new job",
)
async def create_job(
    payload: JobCreate,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """
    Create a new job and move it through SUBMITTED → VALIDATED → QUEUED.
    The job ID is pushed to the Redis execution queue after the DB commit.
    """
    job = await service.submit_job(payload)
    return JobResponse.model_validate(job)


@router.get(
    "/jobs",
    response_model=PaginatedJobsResponse,
    summary="List jobs",
)
async def list_jobs(
    status: str | None = Query(default=None, description="Filter by exact status string"),
    job_type: str | None = Query(default=None, description="Filter by job_type"),
    limit: int = Query(default=20, ge=1, le=100, description="Page size"),
    offset: int = Query(default=0, ge=0, description="Page offset"),
    service: JobService = Depends(get_job_service),
) -> PaginatedJobsResponse:
    """
    Return a paginated list of jobs, newest first.
    Optionally filter by ``status`` and/or ``job_type``.
    """
    jobs, total = await service.list_jobs(
        status=status, job_type=job_type, limit=limit, offset=offset
    )
    return PaginatedJobsResponse(
        items=[JobResponse.model_validate(j) for j in jobs],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/jobs/{job_id}",
    response_model=JobDetailResponse,
    summary="Get job details",
)
async def get_job(
    job_id: str,
    service: JobService = Depends(get_job_service),
) -> JobDetailResponse:
    """Return a single job with its full attempt history and event log."""
    job, attempts, events = await service.get_job_with_details(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    return JobDetailResponse.from_data(job, attempts, events)


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobResponse,
    summary="Cancel a job",
)
async def cancel_job(
    job_id: str,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """
    Cancel a job.

    - Pre-dispatch jobs (SUBMITTED / VALIDATED / QUEUED) are cancelled immediately.
    - In-flight jobs (DISPATCHING / RUNNING) have ``cancel_requested`` set to ``true``;
      the scheduler will stop the running container/pod.
    - Terminal jobs cannot be cancelled.
    """
    try:
        job = await service.cancel_job(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return JobResponse.model_validate(job)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=JobResponse,
    status_code=202,
    summary="Retry a failed or cancelled job",
)
async def retry_job(
    job_id: str,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    """
    Retry a FAILED or CANCELLED job.

    Resets the job back through SUBMITTED → VALIDATED → QUEUED and
    records a new JobAttempt with an incremented attempt_number.
    """
    try:
        job = await service.retry_job(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail=f"Job {job_id!r} not found")
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return JobResponse.model_validate(job)
