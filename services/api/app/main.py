import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pythonjsonlogger import jsonlogger

from app.config import settings
from app.routers import health, jobs, metrics, workers


def _setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        jsonlogger.JsonFormatter(
            fmt="%(asctime)s %(name)s %(levelname)s %(message)s"
        )
    )
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    root.handlers.clear()
    root.addHandler(handler)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    _setup_logging()
    log = logging.getLogger(__name__)
    log.info("Starting %s v%s", settings.app_name, settings.version)
    yield
    log.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title="AI Orchestrator API",
    description="Control plane for AI job orchestration",
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(health.router)                            # GET /health
app.include_router(jobs.router, prefix=settings.api_v1_prefix)       # /api/v1/jobs
app.include_router(workers.router, prefix=settings.api_v1_prefix)   # /api/v1/workers
app.include_router(metrics.router)                                   # GET /metrics/summary
