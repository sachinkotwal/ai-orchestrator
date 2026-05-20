"""
Pydantic schemas for the Jobs API.

Naming convention:
  - ``JobCreate``       request body for POST /jobs
  - ``JobResponse``     single job in list results
  - ``JobDetailResponse`` single job with attempts + events
  - ``PaginatedJobsResponse`` paginated list wrapper
  - ``JobAttemptResponse``, ``JobEventResponse``  nested sub-objects

ORM → schema field mapping (validation_alias handles the rename):
  Job.args_json  → args
  Job.env_json   → env
  Job.resources_json → resources
"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# ── Request ───────────────────────────────────────────────────────────────────

class JobCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Human-readable name")
    job_type: str = Field(..., min_length=1, max_length=100, description="Worker type identifier")
    priority: str = Field(
        default="normal",
        pattern="^(low|normal|high)$",
        description="Execution priority: low | normal | high",
    )
    image_uri: str | None = Field(default=None, description="Container image URI")
    command: str | None = Field(default=None, description="Container entrypoint override")
    args: dict = Field(default_factory=dict, description="Job-specific arguments passed to the worker")
    env: dict[str, str] | None = Field(default=None, description="Extra environment variables")
    resources: dict | None = Field(
        default=None, description="Resource requests/limits (cpu, memory, gpu, ...)"
    )
    submitted_by: str | None = Field(default=None, description="Caller identifier (user or service name)")


# ── Nested response schemas ───────────────────────────────────────────────────

class JobAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    attempt_number: int
    status: str
    worker_id: str | None = None
    launcher_type: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    exit_code: int | None = None
    failure_reason: str | None = None
    logs_path: str | None = None


class JobEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: str
    event_type: str
    message: str
    payload: dict | None = Field(default=None, validation_alias="payload_json")
    created_at: datetime


# ── Primary response schemas ──────────────────────────────────────────────────

class JobResponse(BaseModel):
    """
    Flat job representation used in list results and as a base for detail view.

    Uses ``validation_alias`` to map *_json ORM fields to clean client-facing names.
    """
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: str
    name: str
    job_type: str
    priority: str
    status: str
    image_uri: str | None = None
    command: str | None = None
    args: dict = Field(default_factory=dict, validation_alias="args_json")
    env: dict | None = Field(default=None, validation_alias="env_json")
    resources: dict | None = Field(default=None, validation_alias="resources_json")
    submitted_by: str | None = None
    cancel_requested: bool
    created_at: datetime
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class JobDetailResponse(JobResponse):
    """Full job view: includes attempts and events."""

    attempts: list[JobAttemptResponse] = []
    events: list[JobEventResponse] = []

    @classmethod
    def from_data(
        cls,
        job: object,
        attempts: list,
        events: list,
    ) -> "JobDetailResponse":
        """Build from ORM job + explicitly-loaded attempts/events."""
        base = JobResponse.model_validate(job).model_dump()
        return cls(
            **base,
            attempts=[JobAttemptResponse.model_validate(a) for a in attempts],
            events=[JobEventResponse.model_validate(e) for e in events],
        )


class PaginatedJobsResponse(BaseModel):
    items: list[JobResponse]
    total: int
    limit: int
    offset: int
