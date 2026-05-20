# Kubernetes Execution Mode

This document describes how the AI Orchestrator runs worker jobs as Kubernetes
`batch/v1` Jobs, the RBAC permissions required, environment variables, and
step-by-step instructions for local cluster testing and production deployment.

---

## Architecture overview

```
API (FastAPI)
  │  POST /api/v1/jobs → writes to PostgreSQL + pushes to Redis queue
  │
  ▼
Redis queue  (FIFO LPUSH / RPOP)
  │
  ▼
Scheduler (Dispatcher loop)
  │  dequeues job_id
  │  reads job row from PostgreSQL
  │  calls _KubernetesBridge.launch()
  │
  ▼
Kubernetes BatchV1Api
  │  creates batch/v1 Job in namespace "ai-orchestrator"
  │  Job → Pod → container (worker image)
  │
  ▼
Worker container
  │  runs job logic
  │  POSTs heartbeats to ORCHESTRATOR_API_URL/api/v1/workers/heartbeat
  │
  ▼
Scheduler (polling loop)
  │  reads job.status from BatchV1Api
  │  transitions DB: RUNNING → SUCCEEDED | FAILED | CANCELLED
```

---

## Job flow detail

1. Client submits a job via `POST /api/v1/jobs`.  The API persists the job
   with status `SUBMITTED`, validates it, transitions to `QUEUED`, and pushes
   the job ID onto the Redis queue.

2. The Scheduler's `tick()` calls `redis.rpop(QUEUE_KEY)` to dequeue up to 10
   job IDs per cycle.

3. For each job ID the Scheduler:
   - reads the full job row from PostgreSQL
   - transitions status to `DISPATCHING`
   - calls `_KubernetesBridge.launch()`, which calls
     `BatchV1Api.create_namespaced_job()` in a thread-pool executor
   - transitions status to `RUNNING`, records the Kubernetes Job name as
     `worker_id` in `job_attempts`

4. On every subsequent tick the Scheduler calls `_KubernetesBridge.get_status()`
   (`BatchV1Api.read_namespaced_job_status()`).  When the Job's
   `status.succeeded` or `status.failed` field becomes non-zero the Scheduler
   transitions the DB record to `SUCCEEDED` or `FAILED`.

5. If `cancel_requested` is set on the job row the Scheduler calls
   `_KubernetesBridge.cancel()`, which deletes the Job with
   `propagationPolicy=Foreground` so the Pod is also terminated.

6. Completed Jobs are cleaned up automatically by the Kubernetes TTL controller
   after `ttlSecondsAfterFinished` seconds (default 600).

---

## Kubernetes Job naming

Job names follow the pattern `worker-<sanitized-job-id>`:

- The job ID is lowercased.
- Non-alphanumeric characters are replaced with `-`.
- The result is truncated to 63 characters and trailing hyphens are stripped.

Example: `550e8400-e29b-41d4-a716-446655440000`
→ `worker-550e8400-e29b-41d4-a716-446655440000`

---

## Required labels

Every worker Job and its Pod template carry:

| Label | Value |
|-------|-------|
| `app` | `worker` |
| `ai-orchestrator/job-id` | the orchestrator job UUID |
| `ai-orchestrator/job-type` | the job type string |
| `ai-orchestrator/attempt` | the attempt number (integer as string) |

---

## Required RBAC

The Scheduler Pod must run as the `scheduler` ServiceAccount, which needs a
`Role` granting the following permissions in the `ai-orchestrator` namespace:

| API group | Resource | Verbs |
|-----------|----------|-------|
| `batch`   | `jobs`   | `create`, `get`, `list`, `watch`, `delete`, `patch` |
| `` (core) | `pods`   | `get`, `list`, `watch` |

The RBAC manifests live at `infra/k8s/scheduler/rbac.yaml`.  Apply them with:

```bash
kubectl apply -f infra/k8s/namespace.yaml
kubectl apply -f infra/k8s/scheduler/rbac.yaml
```

---

## Environment variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `LAUNCHER_TYPE` | yes | `local_docker` | Set to `kubernetes` to enable K8s mode |
| `K8S_NAMESPACE` | no | `ai-orchestrator` | Namespace for worker Jobs |
| `DATABASE_URL` | yes | — | PostgreSQL async URL (`postgresql+asyncpg://...`) |
| `REDIS_URL` | yes | — | Redis URL (`redis://...`) |
| `API_URL` | yes | `http://api:8000` | URL injected into workers as `ORCHESTRATOR_API_URL` |
| `DEFAULT_WORKER_IMAGE` | no | `ai-orchestrator/generic-python-worker:latest` | Fallback image when `image_uri` is not set on the job |
| `SCHEDULER_INTERVAL` | no | `5` | Seconds between scheduler ticks |
| `LOG_LEVEL` | no | `INFO` | Logging level |

---

## Local cluster testing with kind

### Prerequisites

```bash
brew install kind kubectl kustomize
```

### 1 — Create a kind cluster

```bash
kind create cluster --name ai-orchestrator
```

### 2 — Build and load images

```bash
# Build the API image
docker build -t ai-orchestrator-api:latest services/api/

# Build the Scheduler image
docker build -t ai-orchestrator-scheduler:latest services/scheduler/

# Build the sample worker image
docker build -t ai-orchestrator/generic-python-worker:latest \
  services/sample_workers/generic_python_worker/

# Load them into kind (kind nodes don't share the host daemon)
kind load docker-image ai-orchestrator-api:latest --name ai-orchestrator
kind load docker-image ai-orchestrator-scheduler:latest --name ai-orchestrator
kind load docker-image ai-orchestrator/generic-python-worker:latest \
  --name ai-orchestrator
```

### 3 — Create the namespace and RBAC

```bash
kubectl apply -f infra/k8s/namespace.yaml
kubectl apply -f infra/k8s/scheduler/rbac.yaml
```

### 4 — Create secrets

```bash
kubectl -n ai-orchestrator create secret generic ai-orchestrator-secrets \
  --from-literal=database-url="postgresql+asyncpg://ai_orchestrator:secret@postgres:5432/ai_orchestrator" \
  --from-literal=redis-url="redis://redis:6379/0"
```

### 5 — Deploy with kustomize

```bash
kubectl apply -k infra/k8s/base/
```

### 6 — Run Alembic migrations

```bash
kubectl -n ai-orchestrator exec deploy/api -- \
  alembic -c alembic.ini upgrade head
```

### 7 — Submit a test job

```bash
# Port-forward the API
kubectl -n ai-orchestrator port-forward svc/api 8000:80 &

curl -s -X POST http://localhost:8000/api/v1/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "name": "k8s-test-job",
    "job_type": "generic-python",
    "priority": "normal",
    "image_uri": "ai-orchestrator/generic-python-worker:latest",
    "args": {"duration_seconds": 10, "steps": 3}
  }' | jq .
```

### 8 — Watch worker Jobs

```bash
kubectl -n ai-orchestrator get jobs -w
kubectl -n ai-orchestrator get pods -l app=worker -w
```

### 9 — Tear down

```bash
kind delete cluster --name ai-orchestrator
```

---

## Deploying with kustomize (production)

```bash
# Apply the base configuration
kubectl apply -k infra/k8s/base/

# Or with an overlay (create overlays/prod/ extending base/)
kubectl apply -k infra/k8s/overlays/prod/
```

---

## Worker image requirements

Workers launched by the Kubernetes scheduler receive the following environment
variables, which must be handled by the container's entrypoint:

| Variable | Description |
|----------|-------------|
| `JOB_ID` | Orchestrator UUID for this job |
| `JOB_CONFIG` | JSON-encoded `args` from the job definition |
| `ORCHESTRATOR_API_URL` | Base URL for heartbeat POSTs |

Workers should use `worker_sdk.reporter.JobReporter` to send heartbeats:

```python
from worker_sdk.reporter import JobReporter

reporter = JobReporter()  # reads JOB_ID and ORCHESTRATOR_API_URL from env
reporter.heartbeat(progress_percent=50, message="halfway done")
```

The heartbeat response includes a `cancel_requested` flag.  Workers should
check it and exit cleanly when it is `true`.
