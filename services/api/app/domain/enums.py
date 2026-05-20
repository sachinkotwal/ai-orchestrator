"""
Domain enumerations shared across models, services, and routers.
All string-based so they serialize naturally to JSON and store cleanly in VARCHAR columns.
"""
from enum import Enum


class JobStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    VALIDATED = "VALIDATED"
    QUEUED = "QUEUED"
    DISPATCHING = "DISPATCHING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JobPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class EventType(str, Enum):
    JOB_SUBMITTED = "JOB_SUBMITTED"
    JOB_VALIDATED = "JOB_VALIDATED"
    JOB_QUEUED = "JOB_QUEUED"
    JOB_DISPATCHING = "JOB_DISPATCHING"
    JOB_STARTED = "JOB_STARTED"
    JOB_SUCCEEDED = "JOB_SUCCEEDED"
    JOB_FAILED = "JOB_FAILED"
    JOB_CANCELLED = "JOB_CANCELLED"
    JOB_CANCEL_REQUESTED = "JOB_CANCEL_REQUESTED"
    JOB_RETRY = "JOB_RETRY"
