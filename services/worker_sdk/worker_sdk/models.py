"""
Shared data models for job specification and launcher results.
"""
from pydantic import BaseModel, Field


class JobSpec(BaseModel):
    """Describes everything a launcher needs to run a job."""

    job_id: str
    name: str
    image: str
    command: list[str] | None = None
    env: dict[str, str] = Field(default_factory=dict)
    cpu_request: str = "100m"
    memory_request: str = "128Mi"
    cpu_limit: str = "500m"
    memory_limit: str = "512Mi"
    job_type: str = "generic"
    attempt_number: int = 1


class LaunchResult(BaseModel):
    """Returned by BaseLauncher.launch()."""

    run_id: str
    status: str  # "running" | "failed_to_start"


class RunStatus(BaseModel):
    """Returned by BaseLauncher.get_status()."""

    run_id: str
    status: str  # "running" | "succeeded" | "failed" | "unknown"
    exit_code: int | None = None
    message: str | None = None
