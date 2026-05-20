# Architecture

## Overview

```
┌──────────────────────────────────────────────────────────────────┐
│  Client (Browser)                                                │
│  React SPA — polling every N seconds via TanStack React Query   │
└─────────────────────────┬────────────────────────────────────────┘
                          │ HTTP
                          ▼
┌──────────────────────────────────────────────────────────────────┐
│  Control Plane — FastAPI (services/api)                          │
│  • REST endpoints: /health, /api/v1/jobs, /metrics/summary       │
│  • Reads/writes job metadata in PostgreSQL                       │
│  • Enqueues pending jobs into Redis (LPUSH / RPOP FIFO)          │
└──────────────┬───────────────────────┬───────────────────────────┘
               │ PostgreSQL            │ Redis
               ▼                       ▼
┌──────────────────────┐  ┌───────────────────────────────────────┐
│  PostgreSQL           │  │  Scheduler (services/scheduler)       │
│  • jobs table         │  │  • Polls Redis queue (RPOP, non-blocking) │
│  • job_attempts       │  │  • Dispatches jobs via Launcher       │
│  • job_events         │  │  • Updates job status in PostgreSQL   │
│  • worker_heartbeats  │  │  • Polls running containers/K8s Jobs  │
└──────────────────────┘  └───────────────┬───────────────────────┘
                                          │
                          ┌───────────────▼───────────────────────┐
                          │  Launcher Abstraction                  │
                          │                                        │
                          │  LocalDockerLauncher (docker-py)       │
                          │    docker run <image> — local dev      │
                          │                                        │
                          │  _KubernetesBridge (kubernetes SDK)    │
                          │    batch/v1 Job — production           │
                          └───────────────┬───────────────────────┘
                                          │
                          ┌───────────────▼───────────────────────┐
                          │  Worker Container                      │
                          │  • Receives JobSpec via env vars       │
                          │  • Executes business logic             │
                          │  • POSTs heartbeats to /workers/heartbeat │
                          │  • Exits 0 (success) or non-0 (fail)  │
                          └───────────────────────────────────────┘
```

---

## Job status state machine

```
SUBMITTED → VALIDATED → QUEUED → DISPATCHING → RUNNING → SUCCEEDED
                                                        → FAILED
                                                        → CANCELLED
FAILED | CANCELLED → (retry) → SUBMITTED → ...
```

Transitions by actor:
- **API** (JobService): SUBMITTED → VALIDATED → QUEUED on job creation; flags `cancel_requested` for in-flight jobs.
- **Scheduler** (Dispatcher): QUEUED → DISPATCHING → RUNNING → SUCCEEDED | FAILED | CANCELLED.

---

## Control Plane (services/api)

The API is a stateless FastAPI application. On `POST /api/v1/jobs` it:

1. Inserts a `Job` row in PostgreSQL with `status=SUBMITTED`.
2. Immediately transitions SUBMITTED → VALIDATED → QUEUED (synchronously in JobService).
3. Pushes the job ID onto the Redis list `jobs:queue` (LPUSH) **after** the DB commit.
4. Returns the created job with `status=QUEUED`.

**Key modules:**

| Module | Responsibility |
|--------|---------------|
| `app/main.py` | FastAPI app, lifespan, router registration |
| `app/config.py` | Pydantic Settings — reads from env |
| `app/db/session.py` | Async SQLAlchemy engine and session factory |
| `app/domain/job_service.py` | All job lifecycle logic — single source of truth |
| `app/domain/queue.py` | Redis queue wrapper (LPUSH enqueue, LLEN depth) |
| `app/models/job.py` | ORM model for the `jobs` table |
| `app/schemas/job.py` | Pydantic request/response shapes |
| `app/routers/jobs.py` | Job CRUD endpoints |
| `app/routers/metrics.py` | `GET /metrics/summary` |
| `app/routers/workers.py` | `POST /workers/heartbeat` |

---

## Queue Flow

```
POST /jobs (API)
    → insert Job row in PostgreSQL (SUBMITTED → VALIDATED → QUEUED)
    → LPUSH jobs:queue <job_id>

Scheduler tick (every N seconds)
    → RPOP jobs:queue  (non-blocking)
    → fetch job row from PostgreSQL
    → UPDATE status = DISPATCHING
    → call _launch_container() / _KubernetesBridge.launch()
    → UPDATE status = RUNNING

Worker exits (scheduler poll)
    → _get_container_status() → succeeded | failed
    → UPDATE status = SUCCEEDED | FAILED
```

Redis key conventions:
- `jobs:queue` — FIFO list of pending job IDs (LPUSH enqueue, RPOP dequeue)

---

## Cancellation Flow

```
POST /jobs/{id}/cancel (API)

  Case A: Job is SUBMITTED / VALIDATED / QUEUED
      → immediately set status = CANCELLED, completed_at = now

  Case B: Job is DISPATCHING / RUNNING
      → set cancel_requested = True (scheduler handles the stop)

  Case C: Job is SUCCEEDED / FAILED / CANCELLED
      → 409 Conflict

Scheduler (on next tick for Case B):
    → reads cancel_requested = True
    → calls container.stop() or KubernetesBridge.cancel()
    → set status = CANCELLED
```

The worker itself also checks the heartbeat response for `cancel_requested`
and can exit early before the scheduler kills the container.

---

## Retry Flow

```
POST /jobs/{id}/retry (API)

  Eligible statuses: FAILED, CANCELLED

  → reset cancel_requested = False
  → reset queued_at / started_at / completed_at = None
  → transition FAILED/CANCELLED → SUBMITTED → VALIDATED → QUEUED
  → insert new JobAttempt with attempt_number incremented
  → LPUSH jobs:queue <job_id>
```

---

## Execution Flow

### Local Docker mode (default)

1. Scheduler calls `docker.containers.run(image, cmd, detach=True, environment={...})`.
2. Worker container receives `JOB_ID`, `JOB_CONFIG`, `ORCHESTRATOR_API_URL` as env vars.
3. Scheduler polls `container.reload()` each tick; maps `exited(0)` → SUCCEEDED, `exited(non-0)` → FAILED.
4. Cancel: `container.stop(timeout=10)` then `container.remove(force=True)`.

### Kubernetes mode (LAUNCHER_TYPE=kubernetes)

1. Scheduler calls `BatchV1Api.create_namespaced_job()` in a thread-pool executor.
2. Job name: `worker-<sanitized-job-id>` (max 63 chars).
3. Scheduler polls `read_namespaced_job_status()` each tick.
4. Cancel: `delete_namespaced_job(propagation_policy=Foreground)`.
5. Cleanup: handled by `ttlSecondsAfterFinished` (default 600 s).

Both paths are contained in `services/scheduler/app/dispatcher.py`.
The `worker_sdk` package provides `BaseLauncher` / `LocalDockerLauncher` /
`KubernetesJobLauncher` as a reusable abstraction for external launcher code,
but the Dispatcher uses its own inline implementation to avoid a cross-service
import dependency.

---

## Frontend Architecture

```
src/
├── main.tsx          # React root, QueryClientProvider, RouterProvider
├── App.tsx           # createBrowserRouter — route definitions
├── index.css         # Tailwind directives
├── lib/
│   └── queryClient.ts  # Shared QueryClient (staleTime, refetchInterval defaults)
├── api/
│   ├── client.ts     # Thin fetch wrapper with error handling
│   └── jobs.ts       # getJobs(), getJob(), cancelJob(), retryJob()
├── types/
│   └── job.ts        # Job, JobStatus TypeScript interfaces
├── components/
│   └── Layout.tsx    # Nav + <Outlet />
└── pages/
    ├── Jobs.tsx       # /jobs — paginated table, polls every 7 s
    ├── JobDetail.tsx  # /jobs/:jobId — detail view + actions, polls every 3 s
    └── Health.tsx     # /health — API health + metrics summary
```

Polling intervals:

| Page | Interval | Stops when |
|------|----------|------------|
| Jobs list | 7 s | — (always active) |
| Job detail | 3 s | Job reaches SUCCEEDED / FAILED / CANCELLED |
| Health / Metrics | 10 s | — (always active) |

`refetchInterval` is a callback on the job detail page:
```tsx
refetchInterval: (query) =>
  TERMINAL_STATUSES.has(query.state.data?.status) ? false : 3_000,
```

---

## Local Docker Execution

The scheduler container mounts the host Docker socket so it can start sibling containers:

```yaml
# docker-compose.yml
scheduler:
  volumes:
    - /var/run/docker.sock:/var/run/docker.sock
```

Worker images must be built and available to the host Docker daemon before
any jobs are dispatched.  Build the sample worker with:

```bash
make build-worker
# or: docker compose build generic-worker
```

---

## Kubernetes Execution

Switch `LAUNCHER_TYPE=kubernetes` in `.env`.  The scheduler will use
`_KubernetesBridge`, which:

- Creates a `batch/v1 Job` per AI job with the worker image and env injected.
- Monitors Job completion via the Kubernetes API.
- Deletes the Job on cancellation (Foreground propagation).
- Relies on `ttlSecondsAfterFinished` for automatic cleanup.

See [docs/kubernetes.md](kubernetes.md) for the full RBAC setup, environment
variable reference, and step-by-step cluster walkthrough.

---

## Planned Additions (not in v1)

- `GET /jobs/{id}/logs` — stream or page container logs.
- Auth middleware — API key header validation.
- Prometheus `/metrics` scrape endpoint.
- WebSocket / SSE — push job status updates to the frontend.
- MLflow integration — auto-log run parameters and metrics.
