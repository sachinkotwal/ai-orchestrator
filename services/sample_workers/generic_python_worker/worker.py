"""
Generic Python worker — a reference implementation.

The orchestrator injects job context via environment variables:

    JOB_ID                — UUID of the job being run
    JOB_CONFIG            — JSON-encoded dict from JobCreate.args
    ORCHESTRATOR_API_URL  — base URL for heartbeat reporting
    WORKER_ID             — container hostname (set by launcher)

JOB_CONFIG keys (all optional):
    duration_seconds (int, default 10)  — how long to simulate work
    steps            (int, default 5)   — number of progress steps to report
    should_fail      (bool, default false) — exit non-zero to trigger FAILED
    fail_at_step     (int, default -1)  — if >=0, fail at that step index

Exit codes:
    0  — success  → scheduler transitions job to SUCCEEDED
    1  — failure  → scheduler transitions job to FAILED
"""
import json
import logging
import os
import sys
import time

import requests

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("generic-worker")


# ── Config from environment ───────────────────────────────────────────────────

JOB_ID = os.environ.get("JOB_ID", "unknown")
WORKER_ID = os.environ.get("WORKER_ID") or os.uname().nodename
API_URL = os.environ.get("ORCHESTRATOR_API_URL", "http://api:8000").rstrip("/")
HEARTBEAT_PATH = f"{API_URL}/api/v1/workers/heartbeat"

try:
    CONFIG: dict = json.loads(os.environ.get("JOB_CONFIG", "{}"))
except json.JSONDecodeError:
    log.error("Invalid JOB_CONFIG JSON; using empty config")
    CONFIG = {}

DURATION: float = float(CONFIG.get("duration_seconds", 10))
STEPS: int = max(1, int(CONFIG.get("steps", 5)))
SHOULD_FAIL: bool = bool(CONFIG.get("should_fail", False))
FAIL_AT_STEP: int = int(CONFIG.get("fail_at_step", -1))


# ── Heartbeat helper ──────────────────────────────────────────────────────────


def send_heartbeat(progress_percent: int, message: str) -> bool:
    """
    POST a heartbeat to the API.

    Returns ``False`` if the server signals cancellation; otherwise ``True``.
    Swallows all network errors — a heartbeat failure must never crash the worker.
    """
    try:
        resp = requests.post(
            HEARTBEAT_PATH,
            json={
                "worker_id": WORKER_ID,
                "job_id": JOB_ID,
                "status": "running",
                "progress_percent": progress_percent,
                "message": message,
            },
            timeout=5,
        )
        if resp.ok:
            return not resp.json().get("cancel_requested", False)
        log.warning("Heartbeat non-OK: %s", resp.status_code)
    except Exception as exc:
        log.warning("Heartbeat failed (non-fatal): %s", exc)
    return True  # assume continue on transient failures


# ── Main ──────────────────────────────────────────────────────────────────────


def main() -> int:
    log.info("Worker starting", extra={"job_id": JOB_ID, "config": CONFIG})

    step_duration = DURATION / STEPS

    for step in range(STEPS):
        # Simulate work for this step
        time.sleep(step_duration)

        progress = int((step + 1) / STEPS * 100)
        message = f"Step {step + 1}/{STEPS} complete"
        log.info(message, extra={"job_id": JOB_ID, "progress": progress})

        # Report progress — stop early if cancellation is requested
        should_continue = send_heartbeat(progress_percent=progress, message=message)
        if not should_continue:
            log.warning("Cancellation signalled; exiting", extra={"job_id": JOB_ID})
            return 2  # non-zero so scheduler marks job FAILED then CANCELLED

        # Configurable early failure
        if FAIL_AT_STEP >= 0 and step >= FAIL_AT_STEP:
            log.error(
                "Forced failure at step %d", step, extra={"job_id": JOB_ID}
            )
            return 1

    if SHOULD_FAIL:
        log.error("Job configured to fail; exiting 1", extra={"job_id": JOB_ID})
        return 1

    log.info("Worker finished successfully", extra={"job_id": JOB_ID})
    return 0


if __name__ == "__main__":
    sys.exit(main())
