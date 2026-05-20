"""
JobService — single source of truth for all job lifecycle operations.

Rules:
- All status mutations must go through ``_transition()``.
- All events must be emitted via ``_emit_event()``.
- DB is committed once per public method (atomicity).
- Redis enqueue happens AFTER the DB commit (best-effort; see architecture.md).
"""
import logging
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import EventType, JobStatus
from app.domain.queue import JobQueue
from app.models.job import Job
from app.models.job_attempt import JobAttempt
from app.models.job_event import JobEvent
from app.schemas.job import JobCreate

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    """Return the current time as a naive UTC datetime."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Domain exceptions ──────────────────────────────────────────────────────────

class JobNotFoundError(LookupError):
    """Raised when a requested job does not exist."""


class InvalidTransitionError(ValueError):
    """Raised when a requested state transition is not allowed."""


# ── Service ────────────────────────────────────────────────────────────────────

class JobService:
    """Manages the full lifecycle of a Job: creation, queueing, cancellation, retry."""

    # Jobs that can transition back to SUBMITTED via retry
    RETRYABLE_STATUSES: frozenset[JobStatus] = frozenset({
        JobStatus.FAILED, JobStatus.CANCELLED
    })

    # Terminal states — no further system transitions possible
    TERMINAL_STATUSES: frozenset[JobStatus] = frozenset({
        JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED
    })

    # In-flight — cancel_requested flag is set and scheduler handles the stop
    INFLIGHT_STATUSES: frozenset[JobStatus] = frozenset({
        JobStatus.DISPATCHING, JobStatus.RUNNING
    })

    def __init__(self, db: AsyncSession, queue: JobQueue) -> None:
        self._db = db
        self._queue = queue

    # ── Public API ─────────────────────────────────────────────────────────────

    async def submit_job(self, payload: JobCreate) -> Job:
        """
        Create a new job and synchronously transition it through:
        SUBMITTED → VALIDATED → QUEUED.

        Persists all events and the initial JobAttempt record.
        Commits to the DB first, then pushes to Redis (best-effort).
        """
        job = Job(
            id=str(uuid4()),
            name=payload.name,
            job_type=payload.job_type,
            priority=payload.priority,
            image_uri=payload.image_uri,
            command=payload.command,
            args_json=payload.args,
            env_json=payload.env,
            resources_json=payload.resources,
            submitted_by=payload.submitted_by,
            status=JobStatus.SUBMITTED.value,
            cancel_requested=False,
            created_at=_utcnow(),
        )
        self._db.add(job)
        await self._db.flush()  # assign PK before FK inserts

        await self._emit_event(job.id, EventType.JOB_SUBMITTED, f"Job '{job.name}' submitted")

        # Validation (synchronous for MVP; extend as an async plugin in future phases)
        await self._transition(job, JobStatus.VALIDATED, "Passed basic validation")
        await self._emit_event(job.id, EventType.JOB_VALIDATED, "Validation passed")

        # Queue
        job.queued_at = _utcnow()
        await self._transition(job, JobStatus.QUEUED, "Pushed to execution queue")
        await self._emit_event(job.id, EventType.JOB_QUEUED, "Job enqueued for execution")

        # First attempt record
        attempt = JobAttempt(
            id=str(uuid4()),
            job_id=job.id,
            attempt_number=1,
            status=JobStatus.QUEUED.value,
        )
        self._db.add(attempt)

        await self._db.commit()
        await self._db.refresh(job)

        # Redis push is outside the DB transaction — recoverable if it fails
        await self._queue.enqueue(job.id)
        log.info("Job submitted", extra={"job_id": job.id, "name": job.name})
        return job

    async def get_job(self, job_id: str) -> Job | None:
        """Return a single Job row, or None if not found."""
        result = await self._db.execute(select(Job).where(Job.id == job_id))
        return result.scalar_one_or_none()

    async def get_job_with_details(
        self, job_id: str
    ) -> tuple[Job, list[JobAttempt], list[JobEvent]] | tuple[None, None, None]:
        """
        Return a job together with its attempts and events loaded via
        separate queries (avoids lazy-load issues in async context).
        """
        job = await self.get_job(job_id)
        if job is None:
            return None, None, None

        attempts = list(
            (
                await self._db.execute(
                    select(JobAttempt)
                    .where(JobAttempt.job_id == job_id)
                    .order_by(JobAttempt.attempt_number)
                )
            ).scalars().all()
        )
        events = list(
            (
                await self._db.execute(
                    select(JobEvent)
                    .where(JobEvent.job_id == job_id)
                    .order_by(JobEvent.created_at)
                )
            ).scalars().all()
        )
        return job, attempts, events

    async def list_jobs(
        self,
        status: str | None = None,
        job_type: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        """Return a paginated slice of jobs plus the total matching count."""
        base_q = select(Job)
        count_q = select(func.count(Job.id))

        if status:
            base_q = base_q.where(Job.status == status)
            count_q = count_q.where(Job.status == status)
        if job_type:
            base_q = base_q.where(Job.job_type == job_type)
            count_q = count_q.where(Job.job_type == job_type)

        total: int = (await self._db.execute(count_q)).scalar_one()
        rows = list(
            (
                await self._db.execute(
                    base_q.order_by(Job.created_at.desc()).limit(limit).offset(offset)
                )
            ).scalars().all()
        )
        return rows, total

    async def cancel_job(self, job_id: str) -> Job:
        """
        Cancel a job according to its current state:

        - SUBMITTED / VALIDATED / QUEUED → immediately transition to CANCELLED.
        - DISPATCHING / RUNNING → set ``cancel_requested=True``; the scheduler
          is responsible for stopping the running container/pod.
        - Terminal states (SUCCEEDED / FAILED / CANCELLED) → raises
          ``InvalidTransitionError``.
        """
        job = await self._require_job(job_id)

        if job.status in {s.value for s in self.TERMINAL_STATUSES}:
            raise InvalidTransitionError(
                f"Job {job_id!r} is already in terminal state '{job.status}'"
            )

        if job.status in {s.value for s in self.INFLIGHT_STATUSES}:
            job.cancel_requested = True
            await self._emit_event(
                job.id,
                EventType.JOB_CANCEL_REQUESTED,
                "Cancellation requested; scheduler will stop the running job",
            )
            log.info("Cancel requested for in-flight job", extra={"job_id": job.id})
        else:
            # Job hasn't been dispatched yet — cancel immediately
            job.completed_at = _utcnow()
            await self._transition(job, JobStatus.CANCELLED, "Cancelled before dispatch")
            await self._emit_event(job.id, EventType.JOB_CANCELLED, "Job cancelled")

        await self._db.commit()
        await self._db.refresh(job)
        return job

    async def retry_job(self, job_id: str) -> Job:
        """
        Retry a failed or cancelled job.

        Resets the job back through SUBMITTED → VALIDATED → QUEUED and
        appends a new JobAttempt with an incremented attempt_number.
        Only FAILED and CANCELLED jobs are eligible.
        """
        job = await self._require_job(job_id)

        if job.status not in {s.value for s in self.RETRYABLE_STATUSES}:
            raise InvalidTransitionError(
                f"Job {job_id!r} with status '{job.status}' is not retryable. "
                f"Eligible statuses: {[s.value for s in self.RETRYABLE_STATUSES]}"
            )

        # Count existing attempts for the new attempt_number
        attempt_count: int = (
            await self._db.execute(
                select(func.count(JobAttempt.id)).where(JobAttempt.job_id == job_id)
            )
        ).scalar_one()

        # Reset ephemeral fields
        job.cancel_requested = False
        job.queued_at = None
        job.started_at = None
        job.completed_at = None

        await self._transition(job, JobStatus.SUBMITTED, "Reset for retry")
        await self._emit_event(
            job.id,
            EventType.JOB_RETRY,
            f"Retry attempt #{attempt_count + 1} initiated",
        )

        await self._transition(job, JobStatus.VALIDATED, "Retry validation passed")
        await self._emit_event(job.id, EventType.JOB_VALIDATED, "Retry validation passed")

        job.queued_at = _utcnow()
        await self._transition(job, JobStatus.QUEUED, "Re-queued after retry")
        await self._emit_event(job.id, EventType.JOB_QUEUED, "Job re-enqueued for retry")

        new_attempt = JobAttempt(
            id=str(uuid4()),
            job_id=job.id,
            attempt_number=attempt_count + 1,
            status=JobStatus.QUEUED.value,
        )
        self._db.add(new_attempt)

        await self._db.commit()
        await self._db.refresh(job)
        await self._queue.enqueue(job.id)

        log.info("Job retried", extra={"job_id": job.id, "attempt": attempt_count + 1})
        return job

    async def count_by_status(self) -> dict[str, int]:
        """Return a mapping of status → job count for all statuses."""
        result = await self._db.execute(
            select(Job.status, func.count(Job.id)).group_by(Job.status)
        )
        return {row[0]: row[1] for row in result.all()}

    async def avg_duration_seconds(self) -> float | None:
        """
        Mean wall-clock duration of SUCCEEDED jobs that have both
        started_at and completed_at set.  Returns None if no such jobs exist.
        """
        result = await self._db.execute(
            select(Job.started_at, Job.completed_at)
            .where(Job.status == JobStatus.SUCCEEDED.value)
            .where(Job.started_at.isnot(None))
            .where(Job.completed_at.isnot(None))
        )
        rows = result.all()
        if not rows:
            return None
        durations = [
            (row[1] - row[0]).total_seconds()
            for row in rows
            if row[1] >= row[0]
        ]
        return round(sum(durations) / len(durations), 2) if durations else None

    # ── Private helpers ────────────────────────────────────────────────────────

    async def _require_job(self, job_id: str) -> Job:
        """Return a job or raise JobNotFoundError."""
        job = await self.get_job(job_id)
        if job is None:
            raise JobNotFoundError(f"Job {job_id!r} not found")
        return job

    async def _transition(self, job: Job, new_status: JobStatus, reason: str) -> None:
        """Apply a status transition and flush to the DB immediately."""
        old = job.status
        job.status = new_status.value
        await self._db.flush()
        log.debug(
            "Job transition",
            extra={"job_id": job.id, "from": old, "to": new_status.value, "reason": reason},
        )

    async def _emit_event(
        self,
        job_id: str,
        event_type: EventType,
        message: str,
        payload: dict | None = None,
    ) -> None:
        """Append a JobEvent row and flush it."""
        event = JobEvent(
            id=str(uuid4()),
            job_id=job_id,
            event_type=event_type.value,
            message=message,
            payload_json=payload,
            created_at=_utcnow(),
        )
        self._db.add(event)
        await self._db.flush()
