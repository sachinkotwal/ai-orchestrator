"""
Abstract launcher interface.

All execution backends (Docker, Kubernetes, ...) must implement this ABC.
The scheduler calls only these methods; it is launcher-agnostic.
"""
from abc import ABC, abstractmethod

from worker_sdk.models import JobSpec, LaunchResult, RunStatus


class BaseLauncher(ABC):
    """Abstract base class for job launchers."""

    @abstractmethod
    async def launch(self, spec: JobSpec) -> LaunchResult:
        """
        Start the job described by `spec`.

        Returns a LaunchResult with a launcher-assigned `run_id`
        (e.g. Docker container ID, Kubernetes Job name).
        """
        ...

    @abstractmethod
    async def get_status(self, run_id: str) -> RunStatus:
        """Poll the current status of a launched job."""
        ...

    @abstractmethod
    async def cancel(self, run_id: str) -> bool:
        """Request cancellation of a running job. Returns True if successful."""
        ...

    @abstractmethod
    async def cleanup(self, run_id: str) -> None:
        """Release any resources associated with `run_id` after completion."""
        ...
