# AGENTS.md

This file documents repo conventions for human and AI engineers working on `ai-orchestrator`.

---

## Repo Layout

```
ai-orchestrator/
├── AGENTS.md                  # This file
├── README.md                  # Project overview and phases
├── .env.example               # Environment variable template
├── docker-compose.yml         # Local development stack
├── Makefile                   # Common task shortcuts
├── docs/
│   └── architecture.md        # System design and data flows
├── services/
│   ├── api/                   # FastAPI control plane (Python 3.12)
│   │   ├── app/
│   │   │   ├── main.py        # App entrypoint, lifespan, router registration
│   │   │   ├── config.py      # Pydantic Settings, env-driven config
│   │   │   ├── db/            # SQLAlchemy engine, session, Base
│   │   │   ├── models/        # ORM models (job.py, ...)
│   │   │   ├── routers/       # FastAPI routers (health, jobs, ...)
│   │   │   └── schemas/       # Pydantic request/response schemas
│   │   ├── alembic/           # DB migration scripts
│   │   ├── alembic.ini
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   ├── scheduler/             # Standalone scheduler/dispatcher service
│   │   ├── app/
│   │   │   ├── main.py        # Async loop entrypoint
│   │   │   ├── config.py
│   │   │   └── dispatcher.py  # Job dispatch logic
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   ├── worker_sdk/            # Installable launcher abstraction package
│   │   ├── worker_sdk/
│   │   │   ├── models.py      # JobSpec, LaunchResult, RunStatus
│   │   │   ├── reporter.py    # JobReporter — worker heartbeat helper
│   │   │   └── launchers/
│   │   │       ├── base.py         # BaseLauncher ABC
│   │   │       ├── local_docker.py # LocalDockerLauncher (implemented)
│   │   │       └── kubernetes.py   # KubernetesJobLauncher (implemented)
│   │   └── pyproject.toml
│   └── sample_workers/
│       └── generic_python_worker/  # Reference worker image
├── frontend/
│   └── dashboard/             # React + TypeScript + Vite SPA
│       ├── src/
│       │   ├── main.tsx       # React root
│       │   ├── App.tsx        # Router setup
│       │   ├── index.css      # Tailwind base
│       │   ├── api/           # API fetch helpers
│       │   ├── components/    # Shared UI components
│       │   ├── lib/           # queryClient, utils
│       │   ├── pages/         # Route-level page components
│       │   └── types/         # TypeScript interfaces
│       ├── package.json
│       ├── vite.config.ts
│       └── tailwind.config.js
├── infra/
│   └── k8s/                   # Kubernetes manifests
│       ├── base/
│       ├── api/
│       ├── scheduler/
│       └── workers/
└── tests/                     # Integration tests (pytest + httpx)
```

---

## How to Run Services

### Full local stack (Docker Compose)

```bash
cp .env.example .env          # configure once
make up                        # starts postgres, redis, api, scheduler, frontend
make migrate                   # run DB migrations
```

Services:
| Service    | URL                       |
|------------|---------------------------|
| API        | http://localhost:8000     |
| API docs   | http://localhost:8000/docs|
| Frontend   | http://localhost:3000     |
| PostgreSQL | localhost:5432            |
| Redis      | localhost:6379            |

### Local dev (without Docker)

```bash
# Backend API
cd services/api
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Scheduler
cd services/scheduler
pip install -r requirements.txt
python -m app.main

# Frontend
cd frontend/dashboard
npm install
npm run dev
```

---

## Commands (Makefile)

| Command              | Description                                  |
|----------------------|----------------------------------------------|
| `make up`            | Start all services                           |
| `make down`          | Stop all services                            |
| `make build`         | Rebuild Docker images                        |
| `make logs`          | Tail all service logs                        |
| `make migrate`       | Run Alembic `upgrade head`                   |
| `make migrate-down`  | Rollback one Alembic revision                |
| `make revision msg=` | Create a new Alembic auto-migration          |
| `make test`          | Run pytest inside the API container          |
| `make dev-api`       | Run API locally with hot reload              |
| `make dev-scheduler` | Run scheduler locally                        |
| `make dev-frontend`  | Run Vite dev server                          |
| `make clean`         | Remove containers, volumes, pycache          |

---

## Engineering Conventions

### Python (backend)

- Python 3.12+, type annotations on all public functions.
- Pydantic v2 for schemas, `pydantic-settings` for config.
- SQLAlchemy 2.0 declarative style (`Mapped`, `mapped_column`).
- Async throughout: `AsyncSession`, `asyncpg`, `redis.asyncio`.
- Structured JSON logging via `pythonjsonlogger` in every service.
- One router file per resource. Routers only handle HTTP concerns; business logic goes in a separate `services/` layer as it grows.
- New DB columns require an Alembic migration.

### Frontend (TypeScript / React)

- TypeScript strict mode. No `any` unless unavoidable.
- React Query for all data fetching — no manual `useEffect` + `fetch` patterns.
- Polling via `refetchInterval` — no WebSockets in v1.
- Tailwind utility classes only; no custom CSS unless absolutely required.
- Pages live in `src/pages/`, shared components in `src/components/`.
- API functions isolated in `src/api/`.

### Git

- Branch naming: `feat/<slug>`, `fix/<slug>`, `chore/<slug>`.
- Commit messages: imperative, present tense ("Add job cancel endpoint").
- PRs must have a passing `make test` run.

---

## What "Done" Means

A feature is **done** when:

1. The backend route returns the correct HTTP status and response shape.
2. An Alembic migration exists if the schema changed.
3. The frontend page renders real data from the API (not mocks).
4. At least one integration test covers the happy path.
5. `make up && make migrate` produces a working local stack with no manual steps.
6. Structured logs are emitted for the code path (no `print()`).
