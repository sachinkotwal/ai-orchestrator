"""
Metrics router — lightweight observability endpoints.

GET /metrics/summary returns a snapshot of job counts, queue depth,
active workers, and average job duration.
No auth in v1; tighten with middleware in a later phase.
"""
import logging
from datetime import datetime, timezone

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.redis_client import get_redis
from app.db.session import get_db
from app.domain.job_service import JobService
from app.domain.queue import JobQueue
from app.schemas.metrics import MetricsSummary

log = logging.getLogger(__name__)

router = APIRouter(prefix="/metrics", tags=["metrics"])

_ACTIVE_STATUSES = {"DISPATCHING", "RUNNING"}


@router.get("/summary", response_model=MetricsSummary, summary="Platform metrics snapshot")
async def get_metrics_summary(
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
) -> MetricsSummary:
    """
    Returns:
    - Total job count
    - Job count broken down by status
    - Count of actively executing jobs (DISPATCHING + RUNNING)
    - Current Redis queue depth
    - Mean duration of completed (SUCCEEDED) jobs
    """
    service = JobService(db, JobQueue(redis))
    by_status = await service.count_by_status()
    total = sum(by_status.values())
    active_jobs = sum(by_status.get(s, 0) for s in _ACTIVE_STATUSES)
    queue_depth = await JobQueue(redis).depth()
    avg_duration = await service.avg_duration_seconds()

    log.info(
        "Metrics snapshot",
        extra={
            "total": total,
            "active": active_jobs,
            "queue_depth": queue_depth,
            "avg_duration_s": avg_duration,
        },
    )

    return MetricsSummary(
        total_jobs=total,
        by_status=by_status,
        active_jobs=active_jobs,
        queue_depth=queue_depth,
        avg_duration_seconds=avg_duration,
        timestamp=datetime.now(timezone.utc),
    )
