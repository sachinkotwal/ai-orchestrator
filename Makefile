.PHONY: help up down build logs restart \
        migrate migrate-down revision \
        dev-api dev-scheduler dev-frontend install-frontend \
        test test-local test-scheduler lint \
        build-worker clean

# ── Help ─────────────────────────────────────────────────────────────────────
help:
	@echo ""
	@echo "AI Orchestrator — available commands:"
	@echo ""
	@echo "  Docker Compose"
	@echo "    make up               Start all services (detached)"
	@echo "    make down             Stop all services"
	@echo "    make build            Rebuild Docker images"
	@echo "    make logs             Tail all service logs"
	@echo "    make restart          Restart all services"
	@echo ""
	@echo "  Database"
	@echo "    make migrate          Run alembic upgrade head"
	@echo "    make migrate-down     Roll back one revision"
	@echo "    make revision msg=... Create a new auto-migration"
	@echo ""
	@echo "  Local development (no Docker)"
	@echo "    make dev-api          Run API with --reload"
	@echo "    make dev-scheduler    Run scheduler"
	@echo "    make dev-frontend     Run Vite dev server"
	@echo "    make install-frontend npm install in dashboard/"
	@echo ""
	@echo "  Testing"
	@echo "    make test             pytest inside api container (Docker)"
	@echo "    make test-local       pytest locally (no Docker; venv required)"
	@echo "    make test-scheduler   pytest scheduler tests locally"
	@echo ""
	@echo "  Cleanup"
	@echo "    make clean            Remove containers, volumes, pycache"
	@echo ""

# ── Docker Compose ───────────────────────────────────────────────────────────
up:
	docker compose up -d

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f

restart:
	docker compose restart

# ── Database ─────────────────────────────────────────────────────────────────
migrate:
	docker compose run --rm api alembic upgrade head

migrate-down:
	docker compose run --rm api alembic downgrade -1

revision:
	@if [ -z "$(msg)" ]; then echo "Usage: make revision msg='your message'"; exit 1; fi
	docker compose run --rm api alembic revision --autogenerate -m "$(msg)"

# ── Local development ─────────────────────────────────────────────────────────
dev-api:
	cd services/api && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

dev-scheduler:
	cd services/scheduler && python -m app.main

dev-frontend:
	cd frontend/dashboard && npm run dev

install-frontend:
	cd frontend/dashboard && npm install

# ── Testing ──────────────────────────────────────────────────────────────────
test:
	docker compose run --rm -e PYTHONPATH=/app api pytest /tests -v

test-local:
	PYTHONPATH=services/api pytest tests -v

test-scheduler:
	cd services/scheduler && python -m pytest tests -v

build-worker:
	docker compose build generic-worker

# ── Cleanup ───────────────────────────────────────────────────────────────────
clean:
	docker compose down -v --remove-orphans
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
