"""
Job ORM model — core entity representing a single unit of work.

All datetime columns are naive UTC (no tzinfo).
The ``status`` column stores the string value of ``JobStatus`` enum.
"""
from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    from datetime import timezone
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))

    # Identity
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    job_type: Mapped[str] = mapped_column(String(100), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")

    # Lifecycle state
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="SUBMITTED")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Execution spec
    image_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    command: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    args_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    env_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resources_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Audit
    submitted_by: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Timestamps (naive UTC)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return f"<Job id={self.id!r} name={self.name!r} status={self.status!r}>"
