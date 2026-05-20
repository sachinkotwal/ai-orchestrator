"""
JobReporter — sends heartbeat / progress updates from a worker to the Orchestrator API.

Usage inside a worker script::

    from worker_sdk.reporter import JobReporter

    reporter = JobReporter()           # reads JOB_ID, ORCHESTRATOR_API_URL, WORKER_ID from env
    reporter.heartbeat(progress_percent=25, message="Step 1 complete")
    ...
    reporter.heartbeat(progress_percent=100, message="All done")

Environment variables injected by the launcher:
    JOB_ID                — UUID of the job being executed
    ORCHESTRATOR_API_URL  — base URL of the API service (e.g. http://api:8000)
    WORKER_ID             — optional identifier; defaults to the container hostname
"""
import logging
import os
import socket

import requests

log = logging.getLogger(__name__)

_HEARTBEAT_PATH = "/api/v1/workers/heartbeat"
_DEFAULT_TIMEOUT = 5  # seconds


class JobReporter:
    """
    Lightweight helper for workers to report progress back to the orchestrator.

    All methods swallow network errors and log a warning rather than raising,
    so a transient API outage does not crash the worker.
    """

    def __init__(
        self,
        api_url: str | None = None,
        job_id: str | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._api_url = (
            api_url or os.environ.get("ORCHESTRATOR_API_URL", "http://localhost:8000")
        ).rstrip("/")
        self._job_id = job_id or os.environ.get("JOB_ID", "")
        self._worker_id = (
            worker_id
            or os.environ.get("WORKER_ID")
            or socket.gethostname()
        )

    # ── Public interface ──────────────────────────────────────────────────────

    def heartbeat(self, progress_percent: int = 0, message: str = "") -> bool:
        """
        POST a heartbeat to ``/api/v1/workers/heartbeat``.

        Returns ``True`` if the server accepted the heartbeat, ``False``
        on any network or server error (non-fatal).

        The response body includes ``cancel_requested``; if ``True`` the
        worker should stop processing and exit non-zero.
        """
        try:
            resp = requests.post(
                f"{self._api_url}{_HEARTBEAT_PATH}",
                json={
                    "worker_id": self._worker_id,
                    "job_id": self._job_id,
                    "status": "running",
                    "progress_percent": max(0, min(100, progress_percent)),
                    "message": message,
                },
                timeout=_DEFAULT_TIMEOUT,
            )
            if resp.ok:
                data = resp.json()
                if data.get("cancel_requested"):
                    log.warning(
                        "Cancellation requested; worker should stop",
                        extra={"job_id": self._job_id},
                    )
                return not data.get("cancel_requested", False)
            log.warning(
                "Heartbeat non-OK response",
                extra={"status": resp.status_code, "job_id": self._job_id},
            )
            return False
        except Exception as exc:
            log.warning(
                "Heartbeat failed (non-fatal)",
                extra={"error": str(exc), "job_id": self._job_id},
            )
            return True  # assume continue on transient failures
