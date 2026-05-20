# AI Orchestrator

A production-oriented AI job orchestration platform. Submit containerised jobs via a REST API, track them through a queue, and watch them execute — all through a real-time polling dashboard.

## Architecture Overview

```
Frontend (React)  →  API (FastAPI)  →  Redis queue  →  Scheduler  →  Launcher  →  Docker / K8s
                                  ↕
                             PostgreSQL
```

- **Control plane (API)**: accepts job definitions, persists metadata, exposes REST endpoints.
- **Scheduler**: polls Redis every N seconds, dispatches pending jobs via the launcher abstraction.
- **Launcher abstraction**: `LocalDockerLauncher` for local dev; `KubernetesJobLauncher` stub for production.
- **Worker SDK**: `JobReporter` helper for workers to send heartbeats and progress back to the API.
- **Dashboard**: React SPA polling the API every few seconds — no WebSockets in v1.

See [docs/architecture.md](docs/architecture.md) for the full design.

---

## Quick Start

```bash
git clone <repo>
cd ai-orchestrator

cp .env.example .env
make up            # starts postgres, redis, api, scheduler, frontend
make migrate       # runs Alembic migrations
make build-worker  # builds the sample worker image (required for local Docker execution)
```

Open http://localhost:3000.

> **Note**: `make build-worker` must be run before submitting jobs that use the
> `ai-orchestrator/generic-python-worker:latest` image.  The worker image is not
> built as part of `make up` to keep startup fast.  If you supply your own image
> URI in `POST /jobs`, skip this step.

---

## Example: end-to-end job execution

### 1 — Submit a job

```bash
curl -s -X POST http://localhost:8000/api/v1/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "name": "my-first-job",
    "job_type": "generic-python",
    "priority": "normal",
    "image_uri": "ai-orchestrator/generic-python-worker:latest",
    "args": {
      "duration_seconds": 15,
      "steps": 5
    }
  }' | jq .
```

Expected response (truncated):
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "my-first-job",
  "status": "QUEUED",
  ...
}
```

### 2 — Poll job status

```bash
JOB_ID="550e8400-e29b-41d4-a716-446655440000"

curl -s http://localhost:8000/api/v1/jobs/$JOB_ID | jq '.status'
# "RUNNING"  (once scheduler picks it up)
# "SUCCEEDED" (once container exits 0)
```

### 3 — Get full job details (attempts + events)

```bash
curl -s http://localhost:8000/api/v1/jobs/$JOB_ID | jq '{status, attempts, events}'
```

### 4 — Cancel a running job

```bash
curl -s -X POST http://localhost:8000/api/v1/jobs/$JOB_ID/cancel | jq .status
# "RUNNING" with cancel_requested=true (scheduler stops the container)
```

### 5 — Retry a failed job

```bash
curl -s -X POST http://localhost:8000/api/v1/jobs/$JOB_ID/retry | jq .status
# "QUEUED"
```

### 6 — List jobs

```bash
# All jobs
curl -s "http://localhost:8000/api/v1/jobs" | jq '{total, items: [.items[].status]}'

# Filter by status
curl -s "http://localhost:8000/api/v1/jobs?status=SUCCEEDED" | jq .total

# Paginate
curl -s "http://localhost:8000/api/v1/jobs?limit=5&offset=10" | jq .
```

### 7 — Metrics

```bash
curl -s http://localhost:8000/metrics/summary | jq .
```

```json
{
  "total_jobs": 12,
  "by_status": { "QUEUED": 2, "RUNNING": 1, "SUCCEEDED": 9 },
  "active_jobs": 1,
  "queue_depth": 2,
  "avg_duration_seconds": 18.4,
  "timestamp": "2026-05-13T12:34:56Z"
}
```

### 8 — API docs

Interactive Swagger UI: http://localhost:8000/docs

---

## Submit a job that fails

```bash
curl -s -X POST http://localhost:8000/api/v1/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "name": "failing-job",
    "job_type": "generic-python",
    "priority": "normal",
    "image_uri": "ai-orchestrator/generic-python-worker:latest",
    "args": { "should_fail": true }
  }' | jq .id
```

The container exits 1 → scheduler transitions job to `FAILED`.

---

## Frontend Dashboard

The React SPA lives at `frontend/dashboard/` and is served on port 3000.

### Running locally

```bash
cd frontend/dashboard
npm install
npm run dev          # http://localhost:3000
```

The Vite dev server proxies `/api`, `/health`, and `/metrics` to `http://localhost:8000`
(or `$VITE_API_PROXY_TARGET` when running inside Docker Compose).

### Pages

| Route | Description |
|-------|-------------|
| `/jobs` | Paginated jobs table — id, name, type, status, priority, created/started/completed |
| `/jobs/:jobId` | Job detail — metadata, attempts table, events timeline, cancel/retry actions |
| `/health` | API status + metrics summary (total jobs, queue depth, by-status breakdown) |

### How polling works

| Page | Poll interval | Stops when |
|------|---------------|------------|
| Jobs list | 7 s | — (always active) |
| Job detail | 3 s | Job reaches a terminal state (SUCCEEDED, FAILED, CANCELLED) |
| Health / Metrics | 10 s | — (always active) |

Polling is implemented with TanStack React Query's `refetchInterval`. On the job detail page,
`refetchInterval` is a function that returns `false` once the job is terminal, so the browser
stops making requests automatically without any manual cleanup.

### Architecture

```
src/
  api/        # apiFetch wrapper + typed API functions (getJobs, cancelJob, …)
  hooks/      # React Query hooks (useJobs, useJob, useCancelJob, useHealth, …)
  components/ # Shared UI (StatusBadge, Layout)
  pages/      # Route-level components (Jobs, JobDetail, Health)
  types/      # TypeScript interfaces matching the FastAPI response schemas
  lib/        # QueryClient configuration
```

### Current limitations (v1)

- No WebSocket / server-sent events — polling only.
- No job creation UI — submit jobs via `POST /api/v1/jobs`.
- No authentication.
- No advanced filtering or pagination controls in the UI.

---

## Kubernetes Mode

Set `LAUNCHER_TYPE=kubernetes` (and `K8S_NAMESPACE=ai-orchestrator`) on the
scheduler to run workers as Kubernetes `batch/v1` Jobs instead of local Docker
containers.

### Quick switch

```bash
# In docker-compose.yml or your .env
LAUNCHER_TYPE=kubernetes
K8S_NAMESPACE=ai-orchestrator
API_URL=http://api.ai-orchestrator.svc.cluster.local
```

### Quick local test with kind

```bash
# Create a local cluster
kind create cluster --name ai-orchestrator

# Load images and apply manifests
kind load docker-image ai-orchestrator-scheduler:latest --name ai-orchestrator
kubectl apply -f infra/k8s/namespace.yaml
kubectl apply -f infra/k8s/scheduler/rbac.yaml
kubectl apply -k infra/k8s/base/
```

See [docs/kubernetes.md](docs/kubernetes.md) for the full architecture, RBAC
setup, environment variable reference, and step-by-step cluster walkthrough.

---

## Running Tests

All test suites run without live services (SQLite in-memory + mock Redis/Docker).

```bash
# API integration tests — in Docker (no local Python env needed)
make test

# API integration tests — locally (requires venv with services/api/requirements.txt)
make test-local

# Scheduler unit tests — locally
make test-scheduler
```

For the local runs, install deps first:
```bash
pip install -r services/api/requirements.txt   # API tests
pip install -r services/scheduler/requirements.txt  # scheduler tests
```

---

## Project Phases

### Phase 1 — Scaffolding ✅
- [x] Repo structure, Docker Compose, Makefile
- [x] FastAPI skeleton with `/health` and stubbed routes
- [x] Scheduler service skeleton
- [x] Launcher abstraction (`BaseLauncher`, `LocalDockerLauncher`, `KubernetesJobLauncher` stub)
- [x] React + TypeScript + Tailwind + React Query frontend shell
- [x] Kubernetes manifest stubs

### Phase 2 — Core Data Model ✅
- [x] Alembic migration: `jobs`, `job_attempts`, `job_events`, `worker_heartbeats`
- [x] `POST /jobs`, `GET /jobs`, `GET /jobs/{id}`, cancel, retry
- [x] Full job status state machine (8 states)
- [x] Redis queue integration (LPUSH/RPOP, best-effort after DB commit)
- [x] `GET /metrics/summary`
- [x] 26+ integration tests (SQLite in-memory, no live services)

### Phase 3 — Execution ✅
- [x] Scheduler polls Redis, dequeues jobs, transitions QUEUED → DISPATCHING → RUNNING
- [x] `LocalDockerLauncher` runs worker containers with injected env vars
- [x] Scheduler polls running containers: RUNNING → SUCCEEDED | FAILED
- [x] Cancellation: `cancel_requested` flag → scheduler stops container → CANCELLED
- [x] `POST /api/v1/workers/heartbeat` — workers report progress; response includes `cancel_requested`
- [x] `worker_sdk.reporter.JobReporter` helper for worker heartbeats
- [x] Generic Python sample worker (configurable duration, steps, forced failure)
- [x] Scheduler unit tests (8 tests, mock Docker + mock Redis + SQLite)

### Phase 4 — Kubernetes Execution ✅
- [x] `KubernetesJobLauncher` implemented (lazy kubernetes SDK import)
- [x] Dispatcher `_KubernetesBridge` — kubernetes integration without worker_sdk dependency
- [x] K8s manifests for namespace, API, scheduler, worker Jobs
- [x] RBAC: ServiceAccount, Role, RoleBinding for scheduler
- [x] Kustomize base kustomization updated with namespace + rbac
- [x] Kubernetes unit tests (manifest shape, job name sanitization, dispatcher wiring)

### Phase 5 — Hardening
- [ ] Auth (API key middleware)
- [ ] Retry / dead-letter queue handling
- [ ] Job logs endpoint (`GET /jobs/{id}/logs`)
- [ ] Metrics (Prometheus scrape endpoint)

---

## Stack

| Layer     | Technology                                           |
|-----------|------------------------------------------------------|
| API       | Python 3.12, FastAPI, SQLAlchemy 2, asyncpg          |
| Queue     | Redis (LPUSH / RPOP FIFO)                            |
| DB        | PostgreSQL 16                                        |
| Scheduler | Python asyncio, direct SQLAlchemy text queries       |
| Launcher  | docker-py (local), kubernetes-client stub (K8s)      |
| Worker SDK| `JobReporter` (requests), `BaseLauncher` ABC          |
| Frontend  | React 18, TypeScript, Vite, Tailwind, TanStack Query |
| Infra     | Docker Compose (dev), Kubernetes stubs (prod)        |
