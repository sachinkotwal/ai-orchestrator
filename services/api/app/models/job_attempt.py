"""
JobAttempt — tracks each execution attempt for a job.

A job has attempt_number=1 on first run; retry increments it.
Workers and the scheduler update this record as execution progresses.
"""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class JobAttempt(Base):
    __tablename__ = "job_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)

    # Set by the scheduler / launcher
    worker_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    launcher_type: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Timestamps (naive UTC)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Outcome
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    logs_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<JobAttempt id={self.id!r} job_id={self.job_id!r} "
            f"attempt={self.attempt_number} status={self.status!r}>"
        )
