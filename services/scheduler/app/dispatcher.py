"""
Dispatcher — dequeues jobs from Redis and launches them as Docker containers
or Kubernetes Jobs depending on the configured launcher_type.

Lifecycle per job:
  QUEUED → DISPATCHING → RUNNING → SUCCEEDED | FAILED | CANCELLED

The Dispatcher intentionally avoids importing ORM models from the API service;
it uses SQLAlchemy ``text()`` queries so it remains a self-contained service.

Launcher backends
-----------------
* ``local_docker``  — inline Docker SDK code (original implementation).
* ``kubernetes``    — _KubernetesBridge thin wrapper around the kubernetes SDK.

The _KubernetesBridge is an internal class that lives in this file so the
scheduler Docker image does not need to depend on worker_sdk.
"""
import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from functools import partial

import docker
import docker.errors
import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings

log = logging.getLogger(__name__)

QUEUE_KEY = "jobs:queue"
_MAX_DISPATCHES_PER_TICK = 10


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _k8s_job_name(job_id: str) -> str:
    """
    Build a valid Kubernetes resource name from a job_id.

    - Lowercase
    - Non-alphanumeric chars → "-"
    - "worker-" prefix
    - Max 63 chars, no trailing hyphen
    """
    slug = re.sub(r"[^a-z0-9]+", "-", job_id.lower()).strip("-")
    name = f"worker-{slug}"
    return name[:63].rstrip("-")


# ── Kubernetes bridge ─────────────────────────────────────────────────────────


class _KubernetesBridge:
    """
    Thin Kubernetes launcher used exclusively by the Dispatcher.

    Wraps the kubernetes BatchV1Api.  All blocking SDK calls run in a
    thread-pool executor so they don't block the asyncio event loop.

    The kubernetes package is imported lazily inside each method so the
    scheduler can start without the SDK (e.g. in test environments or when
    running in local_docker mode).
    """

    def __init__(self, namespace: str, ttl: int = 600) -> None:
        self._namespace = namespace
        self._ttl = ttl
        self._api = self._init_api()

    def _init_api(self):
        try:
            from kubernetes import client as k8s_client, config as k8s_config
        except ImportError as exc:
            raise ImportError(
                "The 'kubernetes' package is required when LAUNCHER_TYPE=kubernetes. "
                "Install it with: pip install kubernetes>=29.0.0"
            ) from exc

        try:
            k8s_config.load_incluster_config()
            log.info("Kubernetes bridge: loaded in-cluster config")
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()
            log.info("Kubernetes bridge: loaded kubeconfig from file")

        return k8s_client.BatchV1Api()

    async def launch(
        self,
        job_id: str,
        job_row: dict,
        api_url: str,
        default_image: str,
    ) -> str:
        """
        Create a Kubernetes Job for the given job_row.

        Returns the Kubernetes Job name (used as run_id).
        """
        from kubernetes import client as k8s_client

        job_name = _k8s_job_name(job_id)
        image: str = job_row.get("image_uri") or default_image

        env_dict: dict[str, str] = {
            "JOB_ID": job_id,
            "JOB_CONFIG": json.dumps(job_row.get("args_json") or {}),
            "ORCHESTRATOR_API_URL": api_url,
        }
        if job_row.get("env_json"):
            env_dict.update(
                {str(k): str(v) for k, v in job_row["env_json"].items()}
            )

        resources: dict = job_row.get("resources_json") or {}
        cpu_request = str(resources.get("cpu_request", "100m"))
        memory_request = str(resources.get("memory_request", "128Mi"))
        cpu_limit = str(resources.get("cpu_limit", "500m"))
        memory_limit = str(resources.get("memory_limit", "512Mi"))

        command = job_row.get("command")
        cmd_list = (
            command.split() if isinstance(command, str) and command else None
        )

        job_type: str = job_row.get("job_type", "generic")
        # attempt_number: read from the DB row when available, default 1
        attempt_number: int = job_row.get("attempt_number", 1)

        labels = {
            "app": "worker",
            "ai-orchestrator/job-id": job_id,
            "ai-orchestrator/job-type": job_type,
            "ai-orchestrator/attempt": str(attempt_number),
        }

        env_list = [
            k8s_client.V1EnvVar(name=k, value=v) for k, v in env_dict.items()
        ]

        container = k8s_client.V1Container(
            name="worker",
            image=image,
            command=cmd_list,
            env=env_list,
            resources=k8s_client.V1ResourceRequirements(
                requests={"cpu": cpu_request, "memory": memory_request},
                limits={"cpu": cpu_limit, "memory": memory_limit},
            ),
        )

        pod_template = k8s_client.V1PodTemplateSpec(
            metadata=k8s_client.V1ObjectMeta(labels=labels),
            spec=k8s_client.V1PodSpec(
                restart_policy="Never",
                containers=[container],
            ),
        )

        k8s_job = k8s_client.V1Job(
            api_version="batch/v1",
            kind="Job",
            metadata=k8s_client.V1ObjectMeta(
                name=job_name,
                namespace=self._namespace,
                labels=labels,
            ),
            spec=k8s_client.V1JobSpec(
                ttl_seconds_after_finished=self._ttl,
                backoff_limit=0,
                template=pod_template,
            ),
        )

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: self._api.create_namespaced_job(
                namespace=self._namespace, body=k8s_job
            ),
        )

        log.info(
            "Kubernetes Job created",
            extra={"job_id": job_id, "k8s_job": job_name},
        )
        return job_name

    async def get_status(self, run_id: str) -> tuple[str, int | None]:
        """
        Poll the Kubernetes Job status.

        Returns ``(status, exit_code)`` where status is one of:
        ``"running"`` | ``"succeeded"`` | ``"failed"`` | ``"unknown"``
        """
        from kubernetes.client.exceptions import ApiException

        loop = asyncio.get_running_loop()

        def _read():
            return self._api.read_namespaced_job_status(
                name=run_id, namespace=self._namespace
            )

        try:
            job = await loop.run_in_executor(None, _read)
        except ApiException as exc:
            if exc.status == 404:
                log.warning(
                    "Kubernetes Job not found while polling",
                    extra={"run_id": run_id},
                )
                return "unknown", None
            raise

        s = job.status
        if s.active:
            return "running", None
        if s.succeeded:
            return "succeeded", 0
        if s.failed:
            return "failed", 1
        # Pod not yet scheduled
        return "running", None

    async def cancel(self, run_id: str) -> None:
        """Delete the Kubernetes Job with Foreground propagation."""
        from kubernetes import client as k8s_client
        from kubernetes.client.exceptions import ApiException

        loop = asyncio.get_running_loop()
        delete_options = k8s_client.V1DeleteOptions(
            propagation_policy="Foreground",
            grace_period_seconds=0,
        )

        def _delete():
            self._api.delete_namespaced_job(
                name=run_id,
                namespace=self._namespace,
                body=delete_options,
            )

        try:
            await loop.run_in_executor(None, _delete)
            log.info("Kubernetes Job deleted", extra={"run_id": run_id})
        except ApiException as exc:
            if exc.status == 404:
                log.warning(
                    "Kubernetes Job not found for cancel",
                    extra={"run_id": run_id},
                )
            else:
                raise

    async def cleanup(self, run_id: str) -> None:
        """No-op — TTL controller and Foreground deletion handle cleanup."""


# ── Dispatcher ────────────────────────────────────────────────────────────────


class Dispatcher:
    """
    Core scheduling loop.

    ``connect()`` must be called before ``tick()``.
    ``tick()`` is called on a fixed interval by the main loop.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._redis: aioredis.Redis | None = None
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker | None = None
        self._docker: docker.DockerClient | None = None
        self._k8s_bridge: _KubernetesBridge | None = None
        # job_id → container/job run_id
        self._in_flight: dict[str, str] = {}

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def connect(self) -> None:
        self._redis = aioredis.from_url(
            self._settings.redis_url, decode_responses=True
        )
        self._engine = create_async_engine(
            self._settings.database_url, pool_pre_ping=True
        )
        self._session_factory = async_sessionmaker(
            self._engine, expire_on_commit=False, class_=AsyncSession
        )
        if self._settings.launcher_type == "local_docker":
            loop = asyncio.get_running_loop()
            self._docker = await loop.run_in_executor(None, docker.from_env)
        elif self._settings.launcher_type == "kubernetes":
            self._k8s_bridge = _KubernetesBridge(
                namespace=self._settings.k8s_namespace
            )
        log.info(
            "Dispatcher connected",
            extra={"launcher": self._settings.launcher_type},
        )

    async def disconnect(self) -> None:
        if self._redis:
            await self._redis.aclose()
        if self._engine:
            await self._engine.dispose()
        if self._docker:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._docker.close)
        self._k8s_bridge = None

    # ── Main tick ─────────────────────────────────────────────────────────────

    async def tick(self) -> None:
        """
        One scheduling cycle:
        1. Poll all in-flight containers/jobs for status changes.
        2. Dequeue up to ``_MAX_DISPATCHES_PER_TICK`` new jobs.
        """
        if not self._redis or not self._session_factory:
            log.warning("Dispatcher not connected; skipping tick")
            return

        await self._poll_running_jobs()

        for _ in range(_MAX_DISPATCHES_PER_TICK):
            job_id = await self._redis.rpop(QUEUE_KEY)
            if job_id is None:
                break
            await self._dispatch_job(job_id)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    async def _dispatch_job(self, job_id: str) -> None:
        """Transition QUEUED → DISPATCHING → RUNNING and start a container/job."""
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    text(
                        "SELECT id, status, job_type, image_uri, command, "
                        "       args_json, env_json, resources_json "
                        "FROM jobs WHERE id = :id"
                    ),
                    {"id": job_id},
                )
            ).mappings().one_or_none()

            if row is None:
                log.error("Job not found; skipping dispatch", extra={"job_id": job_id})
                return

            if row["status"] != "QUEUED":
                log.warning(
                    "Job is not QUEUED; skipping",
                    extra={"job_id": job_id, "status": row["status"]},
                )
                return

            # QUEUED → DISPATCHING
            await db.execute(
                text(
                    "UPDATE jobs SET status = 'DISPATCHING', started_at = :now "
                    "WHERE id = :id"
                ),
                {"now": _utcnow(), "id": job_id},
            )
            await _insert_event(db, job_id, "JOB_DISPATCHING", "Launcher preparing to start worker")
            await db.commit()
            job_row = dict(row)

        # Launch outside the DB session to avoid holding the connection
        try:
            run_id = await self._launch_container(job_id, job_row)
        except Exception as exc:
            log.exception("Launch failed", extra={"job_id": job_id})
            await self._fail_job(job_id, reason=str(exc), exit_code=None)
            return

        # DISPATCHING → RUNNING
        async with self._session_factory() as db:
            await db.execute(
                text("UPDATE jobs SET status = 'RUNNING' WHERE id = :id"),
                {"id": job_id},
            )
            await db.execute(
                text(
                    "UPDATE job_attempts "
                    "SET status = 'RUNNING', worker_id = :worker_id, "
                    "    launcher_type = :launcher_type, started_at = :now "
                    "WHERE job_id = :job_id "
                    "  AND attempt_number = ("
                    "      SELECT MAX(attempt_number) FROM job_attempts WHERE job_id = :job_id2"
                    "  )"
                ),
                {
                    "worker_id": run_id[:12],
                    "launcher_type": self._settings.launcher_type,
                    "now": _utcnow(),
                    "job_id": job_id,
                    "job_id2": job_id,
                },
            )
            await _insert_event(
                db, job_id, "JOB_STARTED", f"Worker started (run_id={run_id[:12]})"
            )
            await db.commit()

        self._in_flight[job_id] = run_id
        log.info("Job dispatched", extra={"job_id": job_id, "run_id": run_id[:12]})

    # ── Poll in-flight jobs ────────────────────────────────────────────────────

    async def _poll_running_jobs(self) -> None:
        for job_id, run_id in list(self._in_flight.items()):
            try:
                await self._check_job(job_id, run_id)
            except Exception:
                log.exception("Error polling job", extra={"job_id": job_id})

    async def _check_job(self, job_id: str, run_id: str) -> None:
        """Handle cancellation or completion of a single in-flight job."""
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    text("SELECT cancel_requested FROM jobs WHERE id = :id"),
                    {"id": job_id},
                )
            ).mappings().one_or_none()

        if row is None:
            self._in_flight.pop(job_id, None)
            return

        if row["cancel_requested"]:
            await self._cancel_container(job_id, run_id)
            return

        status, exit_code = await self._get_container_status(run_id)
        if status == "running":
            return
        if status == "succeeded":
            await self._complete_job(job_id, run_id, exit_code=0)
        else:
            await self._fail_job(
                job_id,
                reason=f"Worker exited with code {exit_code}",
                exit_code=exit_code,
            )

    # ── Terminal transitions ───────────────────────────────────────────────────

    async def _complete_job(self, job_id: str, run_id: str, exit_code: int) -> None:
        now = _utcnow()
        async with self._session_factory() as db:
            await db.execute(
                text(
                    "UPDATE jobs SET status = 'SUCCEEDED', completed_at = :now WHERE id = :id"
                ),
                {"now": now, "id": job_id},
            )
            await _update_attempt(db, job_id, "SUCCEEDED", exit_code, now)
            await _insert_event(db, job_id, "JOB_SUCCEEDED", "Job completed successfully")
            await db.commit()
        self._in_flight.pop(job_id, None)
        await self._cleanup_container(run_id)
        log.info("Job succeeded", extra={"job_id": job_id})

    async def _fail_job(
        self, job_id: str, reason: str, exit_code: int | None
    ) -> None:
        now = _utcnow()
        async with self._session_factory() as db:
            await db.execute(
                text(
                    "UPDATE jobs SET status = 'FAILED', completed_at = :now WHERE id = :id"
                ),
                {"now": now, "id": job_id},
            )
            await _update_attempt(db, job_id, "FAILED", exit_code, now, failure_reason=reason)
            await _insert_event(db, job_id, "JOB_FAILED", f"Job failed: {reason}")
            await db.commit()
        self._in_flight.pop(job_id, None)
        log.error("Job failed", extra={"job_id": job_id, "reason": reason})

    async def _cancel_container(self, job_id: str, run_id: str) -> None:
        if self._k8s_bridge:
            await self._k8s_bridge.cancel(run_id)
        elif self._docker:
            loop = asyncio.get_running_loop()
            try:
                container = await loop.run_in_executor(
                    None, self._docker.containers.get, run_id
                )
                await loop.run_in_executor(None, partial(container.stop, timeout=10))
            except docker.errors.NotFound:
                pass

        now = _utcnow()
        async with self._session_factory() as db:
            await db.execute(
                text(
                    "UPDATE jobs SET status = 'CANCELLED', completed_at = :now WHERE id = :id"
                ),
                {"now": now, "id": job_id},
            )
            await _update_attempt(db, job_id, "CANCELLED", None, now)
            await _insert_event(db, job_id, "JOB_CANCELLED", "Job cancelled by request")
            await db.commit()
        self._in_flight.pop(job_id, None)
        if self._docker:
            await self._cleanup_container(run_id)
        log.info("Job cancelled", extra={"job_id": job_id})

    # ── Launch / status / cleanup helpers ─────────────────────────────────────

    async def _launch_container(self, job_id: str, row: dict) -> str:
        """Launch via kubernetes bridge or local Docker. Returns run_id."""
        if self._k8s_bridge:
            return await self._k8s_bridge.launch(
                job_id=job_id,
                job_row=row,
                api_url=self._settings.api_url,
                default_image=self._settings.default_worker_image,
            )

        if not self._docker:
            raise RuntimeError(
                f"No launcher available (launcher_type={self._settings.launcher_type!r})"
            )

        env: dict[str, str] = {
            "JOB_ID": job_id,
            "JOB_CONFIG": json.dumps(row.get("args_json") or {}),
            "ORCHESTRATOR_API_URL": self._settings.api_url,
            "WORKER_ID": "",
        }
        if row.get("env_json"):
            env.update({str(k): str(v) for k, v in row["env_json"].items()})

        resources: dict = row.get("resources_json") or {}
        image: str = row.get("image_uri") or self._settings.default_worker_image
        command = row.get("command")
        cmd_list = command.split() if isinstance(command, str) and command else None

        job_type: str = row.get("job_type", "generic")

        loop = asyncio.get_running_loop()

        def _run():
            return self._docker.containers.run(
                image=image,
                command=cmd_list,
                environment=env,
                labels={
                    "ai-orchestrator/job-id": job_id,
                    "ai-orchestrator/job-type": job_type,
                    "ai-orchestrator/attempt": str(row.get("attempt_number", 1)),
                },
                detach=True,
                mem_limit=str(resources.get("memory_limit", "512m")),
                cpu_period=100_000,
                cpu_quota=int(
                    float(str(resources.get("cpu_limit", "500m")).rstrip("m")) * 1000
                ),
            )

        container = await loop.run_in_executor(None, _run)
        return container.id

    async def _get_container_status(self, run_id: str) -> tuple[str, int | None]:
        """
        Returns ``(status, exit_code)``.
        Status values: ``"running"`` | ``"succeeded"`` | ``"failed"`` | ``"unknown"``
        """
        if self._k8s_bridge:
            return await self._k8s_bridge.get_status(run_id)

        if not self._docker:
            return "unknown", None

        loop = asyncio.get_running_loop()

        def _inspect():
            c = self._docker.containers.get(run_id)
            c.reload()
            return c

        try:
            container = await loop.run_in_executor(None, _inspect)
        except docker.errors.NotFound:
            return "unknown", None

        state: str = container.status
        exit_code: int | None = container.attrs["State"].get("ExitCode")

        if state in ("running", "created", "paused", "restarting", "removing"):
            return "running", None
        if state == "dead":
            return "failed", exit_code
        if state == "exited":
            return ("succeeded" if exit_code == 0 else "failed"), exit_code
        return "unknown", exit_code

    async def _cleanup_container(self, run_id: str) -> None:
        if self._k8s_bridge:
            await self._k8s_bridge.cleanup(run_id)
            return

        if not self._docker:
            return
        loop = asyncio.get_running_loop()

        def _remove():
            try:
                self._docker.containers.get(run_id).remove(force=True)
            except docker.errors.NotFound:
                pass

        await loop.run_in_executor(None, _remove)


# ── Module-level DB helpers (used by Dispatcher methods) ─────────────────────


async def _insert_event(
    db: AsyncSession, job_id: str, event_type: str, message: str
) -> None:
    await db.execute(
        text(
            "INSERT INTO job_events (id, job_id, event_type, message, created_at) "
            "VALUES (:id, :job_id, :event_type, :message, :created_at)"
        ),
        {
            "id": str(uuid.uuid4()),
            "job_id": job_id,
            "event_type": event_type,
            "message": message,
            "created_at": _utcnow(),
        },
    )


async def _update_attempt(
    db: AsyncSession,
    job_id: str,
    status: str,
    exit_code: int | None,
    completed_at: datetime,
    failure_reason: str | None = None,
) -> None:
    await db.execute(
        text(
            "UPDATE job_attempts "
            "SET status = :status, exit_code = :exit_code, "
            "    completed_at = :completed_at, failure_reason = :failure_reason "
            "WHERE job_id = :job_id "
            "  AND attempt_number = ("
            "      SELECT MAX(attempt_number) FROM job_attempts WHERE job_id = :job_id2"
            "  )"
        ),
        {
            "status": status,
            "exit_code": exit_code,
            "completed_at": completed_at,
            "failure_reason": failure_reason,
            "job_id": job_id,
            "job_id2": job_id,
        },
    )
