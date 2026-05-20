"""
Import all ORM models here so they are registered with Base.metadata
before Alembic autogenerate or ``metadata.create_all()`` is called.
"""
from app.models.job import Job  # noqa: F401
from app.models.job_attempt import JobAttempt  # noqa: F401
from app.models.job_event import JobEvent  # noqa: F401
from app.models.worker_heartbeat import WorkerHeartbeat  # noqa: F401

__all__ = ["Job", "JobAttempt", "JobEvent", "WorkerHeartbeat"]
