"""
Workers router — endpoints used by running worker containers.

POST /api/v1/workers/heartbeat
    Workers call this on a regular interval to report progress.
    The response body includes ``cancel_requested`` so workers can stop early.
"""
import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.job import Job
from app.models.worker_heartbeat import WorkerHeartbeat

log = logging.getLogger(__name__)

router = APIRouter(tags=["workers"])


# ── Schemas ───────────────────────────────────────────────────────────────────


class HeartbeatRequest(BaseModel):
    worker_id: str
    job_id: str | None = None
    status: str = "running"
    progress_percent: int = Field(default=0, ge=0, le=100)
    message: str = ""


class HeartbeatResponse(BaseModel):
    id: str
    worker_id: str
    job_id: str | None
    status: str
    progress_percent: int
    message: str
    heartbeat_at: str  # ISO string — avoids timezone serialisation issues
    cancel_requested: bool


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Route ─────────────────────────────────────────────────────────────────────


@router.post(
    "/workers/heartbeat",
    response_model=HeartbeatResponse,
    summary="Worker heartbeat",
)
async def worker_heartbeat(
    payload: HeartbeatRequest,
    db: AsyncSession = Depends(get_db),
) -> HeartbeatResponse:
    """
    Record a heartbeat from a running worker.

    Returns ``cancel_requested: true`` when the job has been cancelled so
    the worker can exit gracefully.
    """
    now = _utcnow()
    hb = WorkerHeartbeat(
        id=str(uuid4()),
        worker_id=payload.worker_id,
        job_id=payload.job_id,
        status=payload.status,
        progress_percent=payload.progress_percent,
        message=payload.message,
        heartbeat_at=now,
    )
    db.add(hb)

    # Check whether the job has a pending cancellation request
    cancel_requested = False
    if payload.job_id:
        row = (
            await db.execute(
                select(Job.cancel_requested).where(Job.id == payload.job_id)
            )
        ).scalar_one_or_none()
        if row is not None:
            cancel_requested = bool(row)

    await db.commit()
    log.info(
        "Heartbeat recorded",
        extra={
            "worker_id": payload.worker_id,
            "job_id": payload.job_id,
            "progress": payload.progress_percent,
        },
    )
    return HeartbeatResponse(
        id=hb.id,
        worker_id=hb.worker_id,
        job_id=hb.job_id,
        status=hb.status,
        progress_percent=hb.progress_percent or 0,
        message=hb.message or "",
        heartbeat_at=now.isoformat(),
        cancel_requested=cancel_requested,
    )
