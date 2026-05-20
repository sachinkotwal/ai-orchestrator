"""
Unit tests for KubernetesJobLauncher and the Dispatcher's kubernetes path.

These tests do NOT require a live kubernetes cluster or the kubernetes SDK
to be installed.  They mock _init_api (KubernetesJobLauncher) and
_KubernetesBridge (dispatcher) so every assertion is against pure Python.
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Put services/scheduler on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# Put services/worker_sdk on the path so KubernetesJobLauncher can be imported
sys.path.insert(
    0,
    os.path.join(os.path.dirname(__file__), "..", "..", "worker_sdk"),
)

from app.config import Settings  # noqa: E402
from app.dispatcher import Dispatcher, _KubernetesBridge, _k8s_job_name  # noqa: E402
from worker_sdk.launchers.kubernetes import KubernetesJobLauncher  # noqa: E402
from worker_sdk.models import JobSpec  # noqa: E402


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def launcher() -> KubernetesJobLauncher:
    """KubernetesJobLauncher with _init_api mocked out (no SDK needed)."""
    with patch.object(KubernetesJobLauncher, "_init_api", return_value=MagicMock()):
        return KubernetesJobLauncher(namespace="test-ns")


@pytest.fixture
def basic_spec() -> JobSpec:
    return JobSpec(
        job_id="550e8400-e29b-41d4-a716-446655440000",
        name="test-job",
        image="my-registry/worker:latest",
        env={
            "ORCHESTRATOR_API_URL": "http://api:8000",
            "JOB_CONFIG": '{"key": "value"}',
            "CUSTOM_VAR": "custom-value",
        },
        cpu_request="200m",
        memory_request="256Mi",
        cpu_limit="1000m",
        memory_limit="1Gi",
        job_type="ml-training",
        attempt_number=2,
    )


# ── build_job_manifest: labels ────────────────────────────────────────────────


def test_build_job_manifest_labels(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)

    job_labels = manifest["metadata"]["labels"]
    pod_labels = manifest["spec"]["template"]["metadata"]["labels"]

    assert job_labels["app"] == "worker"
    assert job_labels["ai-orchestrator/job-id"] == basic_spec.job_id
    assert job_labels["ai-orchestrator/job-type"] == "ml-training"
    assert job_labels["ai-orchestrator/attempt"] == "2"

    # Pod labels must mirror job labels
    assert pod_labels == job_labels


# ── build_job_manifest: env vars ──────────────────────────────────────────────


def test_build_job_manifest_env_vars(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    env_list = manifest["spec"]["template"]["spec"]["containers"][0]["env"]
    env_map = {e["name"]: e["value"] for e in env_list}

    assert env_map["JOB_ID"] == basic_spec.job_id
    assert env_map["JOB_CONFIG"] == '{"key": "value"}'
    assert env_map["ORCHESTRATOR_API_URL"] == "http://api:8000"
    # Custom env var must be included
    assert env_map["CUSTOM_VAR"] == "custom-value"


def test_build_job_manifest_env_vars_no_duplicate_reserved_keys(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    env_list = manifest["spec"]["template"]["spec"]["containers"][0]["env"]
    names = [e["name"] for e in env_list]

    # Reserved keys must appear exactly once
    assert names.count("JOB_ID") == 1
    assert names.count("JOB_CONFIG") == 1
    assert names.count("ORCHESTRATOR_API_URL") == 1


# ── build_job_manifest: resources ─────────────────────────────────────────────


def test_build_job_manifest_resources(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    resources = manifest["spec"]["template"]["spec"]["containers"][0]["resources"]

    assert resources["requests"]["cpu"] == "200m"
    assert resources["requests"]["memory"] == "256Mi"
    assert resources["limits"]["cpu"] == "1000m"
    assert resources["limits"]["memory"] == "1Gi"


# ── build_job_manifest: job spec fields ───────────────────────────────────────


def test_build_job_manifest_spec_fields(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    spec = manifest["spec"]

    assert spec["backoffLimit"] == 0
    assert spec["ttlSecondsAfterFinished"] == 600
    assert spec["template"]["spec"]["restartPolicy"] == "Never"


# ── build_job_manifest: command ───────────────────────────────────────────────


def test_build_job_manifest_with_command(launcher, basic_spec):
    basic_spec = basic_spec.model_copy(update={"command": ["python", "worker.py", "--steps=5"]})
    manifest = launcher.build_job_manifest(basic_spec)
    container = manifest["spec"]["template"]["spec"]["containers"][0]

    assert container["command"] == ["python", "worker.py", "--steps=5"]


def test_build_job_manifest_no_command(launcher, basic_spec):
    basic_spec = basic_spec.model_copy(update={"command": None})
    manifest = launcher.build_job_manifest(basic_spec)
    container = manifest["spec"]["template"]["spec"]["containers"][0]

    assert "command" not in container


# ── build_job_manifest: job name ─────────────────────────────────────────────


def test_build_job_manifest_job_name_in_metadata(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    name = manifest["metadata"]["name"]

    assert name.startswith("worker-")
    assert len(name) <= 63


def test_build_job_manifest_namespace(launcher, basic_spec):
    manifest = launcher.build_job_manifest(basic_spec)
    assert manifest["metadata"]["namespace"] == "test-ns"


# ── _k8s_job_name: sanitization ───────────────────────────────────────────────


def test_k8s_job_name_basic():
    name = _k8s_job_name("550e8400-e29b-41d4-a716-446655440000")
    assert name == "worker-550e8400-e29b-41d4-a716-446655440000"
    assert len(name) <= 63


def test_k8s_job_name_uppercase_lowercased():
    name = _k8s_job_name("ABC-DEF")
    assert name == "worker-abc-def"


def test_k8s_job_name_special_chars_replaced():
    name = _k8s_job_name("job_with.special!chars")
    assert "." not in name
    assert "_" not in name
    assert "!" not in name
    assert name.startswith("worker-")


def test_k8s_job_name_truncation():
    long_id = "a" * 100
    name = _k8s_job_name(long_id)
    assert len(name) <= 63
    assert name.startswith("worker-")
    assert not name.endswith("-")


def test_k8s_job_name_no_trailing_hyphen():
    # If truncation lands on a hyphen it must be stripped
    # Craft an id that causes the prefix to end with a hyphen at char 63
    # "worker-" = 7 chars, so we need 56 chars that end with "-"
    padded = "a" * 55 + "-extra-stuff"
    name = _k8s_job_name(padded)
    assert len(name) <= 63
    assert not name.endswith("-")


# ── Dispatcher: kubernetes bridge initialized ─────────────────────────────────


@pytest.mark.asyncio
async def test_dispatcher_k8s_bridge_initialized_on_connect():
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        launcher_type="kubernetes",
        api_url="http://test-api:8000",
        k8s_namespace="test-ns",
    )
    d = Dispatcher(settings)

    mock_bridge_instance = MagicMock()

    with patch("app.dispatcher._KubernetesBridge", return_value=mock_bridge_instance) as mock_bridge_cls, \
         patch("app.dispatcher.aioredis.from_url", return_value=AsyncMock()), \
         patch("app.dispatcher.create_async_engine", return_value=MagicMock(spec=["dispose"])):
        await d.connect()

    mock_bridge_cls.assert_called_once_with(namespace="test-ns")
    assert d._k8s_bridge is mock_bridge_instance
    assert d._docker is None


@pytest.mark.asyncio
async def test_dispatcher_docker_initialized_when_local_docker():
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        launcher_type="local_docker",
        api_url="http://test-api:8000",
    )
    d = Dispatcher(settings)

    mock_docker_client = MagicMock()

    with patch("app.dispatcher.docker.from_env", return_value=mock_docker_client), \
         patch("app.dispatcher.aioredis.from_url", return_value=AsyncMock()), \
         patch("app.dispatcher.create_async_engine", return_value=MagicMock(spec=["dispose"])):
        await d.connect()

    assert d._docker is mock_docker_client
    assert d._k8s_bridge is None


# ── Dispatcher: k8s bridge delegates ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_launch_container_delegates_to_k8s_bridge(dispatcher_k8s):
    d, mock_bridge = dispatcher_k8s

    mock_bridge.launch = AsyncMock(return_value="worker-abc123")

    job_row = {
        "job_type": "generic",
        "image_uri": "my-worker:latest",
        "command": None,
        "args_json": {},
        "env_json": None,
        "resources_json": None,
    }
    run_id = await d._launch_container("test-job-id", job_row)

    mock_bridge.launch.assert_called_once()
    assert run_id == "worker-abc123"


@pytest.mark.asyncio
async def test_get_container_status_delegates_to_k8s_bridge(dispatcher_k8s):
    d, mock_bridge = dispatcher_k8s

    mock_bridge.get_status = AsyncMock(return_value=("running", None))

    status, exit_code = await d._get_container_status("worker-abc123")

    mock_bridge.get_status.assert_called_once_with("worker-abc123")
    assert status == "running"
    assert exit_code is None


@pytest.mark.asyncio
async def test_cancel_container_delegates_to_k8s_bridge(dispatcher_k8s, db_engine):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    from sqlalchemy import text

    d, mock_bridge = dispatcher_k8s
    d._engine = db_engine
    d._session_factory = async_sessionmaker(
        db_engine, expire_on_commit=False, class_=AsyncSession
    )
    mock_bridge.cancel = AsyncMock()

    # Insert a minimal job so the DB update succeeds
    from tests.conftest import insert_job
    async with d._session_factory() as session:
        # Re-use insert_job helper with a known id
        job_id = await insert_job(session, status="RUNNING")

    await d._cancel_container(job_id, "worker-abc123")

    mock_bridge.cancel.assert_called_once_with("worker-abc123")


# ── Fixtures for k8s dispatcher ───────────────────────────────────────────────


@pytest.fixture
def dispatcher_k8s(settings):
    """Dispatcher wired with a mocked _KubernetesBridge (no Docker needed)."""
    k8s_settings = Settings(
        database_url=settings.database_url,
        redis_url=settings.redis_url,
        launcher_type="kubernetes",
        api_url=settings.api_url,
        default_worker_image=settings.default_worker_image,
        k8s_namespace="test-ns",
    )
    d = Dispatcher(k8s_settings)
    mock_bridge = MagicMock()
    d._k8s_bridge = mock_bridge

    mock_redis = MagicMock()
    mock_redis.rpop = AsyncMock(return_value=None)
    mock_redis.aclose = AsyncMock()
    d._redis = mock_redis

    return d, mock_bridge


@pytest.fixture
def settings():
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        redis_url="redis://localhost:6379/0",
        launcher_type="local_docker",
        api_url="http://test-api:8000",
        default_worker_image="test-worker:latest",
    )


@pytest.fixture
async def db_engine():
    """SQLite in-memory engine with the required schema (reuses conftest DDL)."""
    from tests.conftest import _CREATE_TABLES
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        for stmt in _CREATE_TABLES.strip().split(";"):
            stmt = stmt.strip()
            if stmt:
                from sqlalchemy import text
                await conn.execute(text(stmt))
    yield engine
    await engine.dispose()
