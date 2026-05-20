from datetime import datetime

from pydantic import BaseModel, Field


class MetricsSummary(BaseModel):
    """Snapshot of platform-wide job and queue statistics."""

    total_jobs: int = Field(..., description="Total jobs ever created")
    by_status: dict[str, int] = Field(
        ..., description="Job count keyed by status string (e.g. QUEUED, RUNNING)"
    )
    active_jobs: int = Field(
        ..., description="Jobs currently being dispatched or running (DISPATCHING + RUNNING)"
    )
    queue_depth: int = Field(..., description="Current number of jobs waiting in the Redis queue")
    avg_duration_seconds: float | None = Field(
        default=None,
        description="Mean wall-clock duration of SUCCEEDED jobs in seconds; null when no completed jobs",
    )
    timestamp: datetime = Field(..., description="UTC time this snapshot was taken")
