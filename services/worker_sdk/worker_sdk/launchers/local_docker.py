"""
LocalDockerLauncher — runs jobs as Docker containers on the host daemon.

Requires the `docker` Python SDK and access to /var/run/docker.sock.
"""
import asyncio
import logging
from functools import partial

import docker
import docker.errors
from docker.models.containers import Container

from worker_sdk.launchers.base import BaseLauncher
from worker_sdk.models import JobSpec, LaunchResult, RunStatus

log = logging.getLogger(__name__)

# Map Docker container states to internal statuses
_STATE_MAP: dict[str, str] = {
    "running": "running",
    "exited": "succeeded",   # refined by exit_code below
    "created": "running",
    "paused": "running",
    "restarting": "running",
    "removing": "running",
    "dead": "failed",
}


class LocalDockerLauncher(BaseLauncher):
    """Runs each job as a short-lived Docker container."""

    def __init__(self, docker_host: str | None = None) -> None:
        self._client: docker.DockerClient = docker.from_env(
            environment={"DOCKER_HOST": docker_host} if docker_host else None
        )

    # ── helpers ──────────────────────────────────────────────────────────────

    def _get_container(self, run_id: str) -> Container:
        return self._client.containers.get(run_id)

    # Run blocking docker-sdk calls in a thread pool so we don't block asyncio
    async def _run_in_thread(self, fn, *args, **kwargs):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, partial(fn, *args, **kwargs))

    # ── interface ─────────────────────────────────────────────────────────────

    async def launch(self, spec: JobSpec) -> LaunchResult:
        log.info("Launching container", extra={"job_id": spec.job_id, "image": spec.image})

        def _run():
            return self._client.containers.run(
                image=spec.image,
                command=spec.command,
                environment={**spec.env, "JOB_ID": spec.job_id},
                labels={
                    "ai-orchestrator/job-id": spec.job_id,
                    "ai-orchestrator/job-type": spec.job_type,
                    "ai-orchestrator/attempt": str(spec.attempt_number),
                },
                detach=True,
                mem_limit=spec.memory_limit,
                cpu_period=100_000,
                # convert "500m" → 50000 microseconds of CPU per 100ms period
                cpu_quota=int(float(spec.cpu_limit.rstrip("m")) * 1000),
            )

        try:
            container: Container = await self._run_in_thread(_run)
        except docker.errors.ImageNotFound as exc:
            log.error("Image not found", extra={"image": spec.image})
            raise RuntimeError(f"Image not found: {spec.image}") from exc

        log.info("Container started", extra={"run_id": container.id[:12]})
        return LaunchResult(run_id=container.id, status="running")

    async def get_status(self, run_id: str) -> RunStatus:
        def _inspect():
            container = self._get_container(run_id)
            container.reload()
            return container

        try:
            container: Container = await self._run_in_thread(_inspect)
        except docker.errors.NotFound:
            return RunStatus(run_id=run_id, status="unknown", message="Container not found")

        state = container.status  # "running", "exited", etc.
        exit_code: int | None = container.attrs["State"].get("ExitCode")

        status = _STATE_MAP.get(state, "unknown")
        if state == "exited" and exit_code is not None and exit_code != 0:
            status = "failed"

        return RunStatus(run_id=run_id, status=status, exit_code=exit_code)

    async def cancel(self, run_id: str) -> bool:
        def _stop():
            container = self._get_container(run_id)
            container.stop(timeout=10)

        try:
            await self._run_in_thread(_stop)
            log.info("Container stopped", extra={"run_id": run_id[:12]})
            return True
        except docker.errors.NotFound:
            log.warning("Container not found for cancel", extra={"run_id": run_id[:12]})
            return False

    async def cleanup(self, run_id: str) -> None:
        def _remove():
            container = self._get_container(run_id)
            container.remove(force=True)

        try:
            await self._run_in_thread(_remove)
            log.info("Container removed", extra={"run_id": run_id[:12]})
        except docker.errors.NotFound:
            pass  # already gone
