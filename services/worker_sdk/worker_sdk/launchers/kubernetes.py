"""
KubernetesJobLauncher — runs jobs as Kubernetes batch/v1 Jobs.

Install the kubernetes SDK: ``pip install kubernetes>=29.0.0``

The kubernetes package is imported lazily (inside methods) so this module can
be imported even when the SDK is not installed.
"""
import asyncio
import logging
import re

from worker_sdk.launchers.base import BaseLauncher
from worker_sdk.models import JobSpec, LaunchResult, RunStatus

log = logging.getLogger(__name__)


def _sanitize_job_name(job_id: str, prefix: str = "worker-") -> str:
    """
    Build a valid Kubernetes Job name from a job_id.

    Rules:
    - Lowercase
    - Non-alphanumeric characters replaced with "-"
    - Maximum 63 characters
    - Must not end with a hyphen (we strip trailing hyphens just in case)
    """
    slug = re.sub(r"[^a-z0-9]+", "-", job_id.lower()).strip("-")
    name = f"{prefix}{slug}"
    return name[:63].rstrip("-")


class KubernetesJobLauncher(BaseLauncher):
    """
    Runs each AI job as a Kubernetes batch/v1 Job.

    Configuration is loaded from the in-cluster service account (preferred)
    or KUBECONFIG on the host machine.

    All blocking kubernetes SDK calls are executed in a thread-pool via
    ``asyncio.get_running_loop().run_in_executor(None, ...)`` so they never
    block the event loop.
    """

    def __init__(
        self,
        namespace: str = "ai-orchestrator",
        ttl_seconds_after_finished: int = 600,
    ) -> None:
        self._namespace = namespace
        self._ttl = ttl_seconds_after_finished
        self._api = self._init_api()

    # ── Internal setup ────────────────────────────────────────────────────────

    def _init_api(self):
        """Load kube config and return a BatchV1Api client."""
        try:
            from kubernetes import client as k8s_client, config as k8s_config
        except ImportError as exc:
            raise ImportError(
                "The 'kubernetes' package is required for KubernetesJobLauncher. "
                "Install it with: pip install kubernetes>=29.0.0"
            ) from exc

        try:
            k8s_config.load_incluster_config()
            log.info("Kubernetes: loaded in-cluster config")
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()
            log.info("Kubernetes: loaded kubeconfig from file")

        return k8s_client.BatchV1Api()

    # ── Manifest builder (pure Python dict — no SDK types) ───────────────────

    def build_job_manifest(self, spec: JobSpec) -> dict:
        """
        Return a plain Python dict representing the Kubernetes Job manifest.

        This method contains no kubernetes SDK types, making it trivially
        unit-testable without the SDK installed.
        """
        job_name = _sanitize_job_name(spec.job_id)

        labels = {
            "app": "worker",
            "ai-orchestrator/job-id": spec.job_id,
            "ai-orchestrator/job-type": spec.job_type,
            "ai-orchestrator/attempt": str(spec.attempt_number),
        }

        env = [
            {"name": "JOB_ID", "value": spec.job_id},
            {"name": "JOB_CONFIG", "value": spec.env.get("JOB_CONFIG", "{}")},
            {
                "name": "ORCHESTRATOR_API_URL",
                "value": spec.env.get("ORCHESTRATOR_API_URL", ""),
            },
        ]
        # Append all other spec.env vars (skip ones already listed above)
        _reserved = {"JOB_ID", "JOB_CONFIG", "ORCHESTRATOR_API_URL"}
        for k, v in spec.env.items():
            if k not in _reserved:
                env.append({"name": k, "value": v})

        container: dict = {
            "name": "worker",
            "image": spec.image,
            "env": env,
            "resources": {
                "requests": {
                    "cpu": spec.cpu_request,
                    "memory": spec.memory_request,
                },
                "limits": {
                    "cpu": spec.cpu_limit,
                    "memory": spec.memory_limit,
                },
            },
        }
        if spec.command:
            container["command"] = list(spec.command)

        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": job_name,
                "namespace": self._namespace,
                "labels": labels,
            },
            "spec": {
                "ttlSecondsAfterFinished": self._ttl,
                "backoffLimit": 0,
                "template": {
                    "metadata": {"labels": labels},
                    "spec": {
                        "restartPolicy": "Never",
                        "containers": [container],
                    },
                },
            },
        }

    # ── BaseLauncher interface ────────────────────────────────────────────────

    async def launch(self, spec: JobSpec) -> LaunchResult:
        from kubernetes import client as k8s_client

        manifest = self.build_job_manifest(spec)
        job_name: str = manifest["metadata"]["name"]

        log.info(
            "Launching Kubernetes Job",
            extra={"job_id": spec.job_id, "k8s_job": job_name},
        )

        # Build SDK objects from the manifest dict
        meta = k8s_client.V1ObjectMeta(
            name=job_name,
            namespace=self._namespace,
            labels=manifest["metadata"]["labels"],
        )

        container_spec = manifest["spec"]["template"]["spec"]["containers"][0]
        env_list = [
            k8s_client.V1EnvVar(name=e["name"], value=e["value"])
            for e in container_spec["env"]
        ]
        resources_dict = container_spec["resources"]
        resources = k8s_client.V1ResourceRequirements(
            requests=resources_dict["requests"],
            limits=resources_dict["limits"],
        )
        container = k8s_client.V1Container(
            name=container_spec["name"],
            image=container_spec["image"],
            command=container_spec.get("command"),
            env=env_list,
            resources=resources,
        )
        pod_spec = k8s_client.V1PodSpec(
            restart_policy="Never",
            containers=[container],
        )
        pod_template = k8s_client.V1PodTemplateSpec(
            metadata=k8s_client.V1ObjectMeta(
                labels=manifest["spec"]["template"]["metadata"]["labels"]
            ),
            spec=pod_spec,
        )
        job_spec = k8s_client.V1JobSpec(
            ttl_seconds_after_finished=self._ttl,
            backoff_limit=0,
            template=pod_template,
        )
        k8s_job = k8s_client.V1Job(
            api_version="batch/v1",
            kind="Job",
            metadata=meta,
            spec=job_spec,
        )

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: self._api.create_namespaced_job(
                namespace=self._namespace, body=k8s_job
            ),
        )

        log.info("Kubernetes Job created", extra={"k8s_job": job_name})
        return LaunchResult(run_id=job_name, status="running")

    async def get_status(self, run_id: str) -> RunStatus:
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
                    "Kubernetes Job not found", extra={"run_id": run_id}
                )
                return RunStatus(run_id=run_id, status="unknown")
            raise

        s = job.status
        if s.active:
            return RunStatus(run_id=run_id, status="running")
        if s.succeeded:
            return RunStatus(run_id=run_id, status="succeeded", exit_code=0)
        if s.failed:
            return RunStatus(run_id=run_id, status="failed", exit_code=1)
        # Pod not scheduled yet or other transient state
        return RunStatus(run_id=run_id, status="running")

    async def cancel(self, run_id: str) -> bool:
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
            return True
        except ApiException as exc:
            if exc.status == 404:
                log.warning(
                    "Kubernetes Job not found for cancel", extra={"run_id": run_id}
                )
                return False
            raise

    async def cleanup(self, run_id: str) -> None:
        """No-op — TTL controller handles pod/job cleanup after completion.

        ``cancel()`` already deletes the Job with Foreground propagation when
        cancellation is requested.  For naturally completed jobs the
        ``ttlSecondsAfterFinished`` field on the Job spec drives cleanup.
        """
