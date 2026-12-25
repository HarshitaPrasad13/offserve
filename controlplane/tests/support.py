"""Shared test helpers (not fixtures)."""

import hashlib
from pathlib import Path

from alembic import command
from alembic.config import Config
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from fakes.model_files import write_gguf_model, write_safetensors_model

# The login token of "tester", the admin that conftest.py stores before each test.
SESSION_TOKEN = "test-session-token-" + "x" * 32
# The two internal tokens the tests' control plane is started with (Phase 5 step 3).
ROUTES_TOKEN = "test-routes-token-" + "r" * 32
METRICS_TOKEN = "test-metrics-token-" + "m" * 32
# Only the internal token: no session token, like the gateway and Prometheus.
ROUTES_HEADERS = {"Authorization": f"Bearer {ROUTES_TOKEN}"}
METRICS_HEADERS = {"Authorization": f"Bearer {METRICS_TOKEN}"}
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def alembic(action: str, revision: str) -> None:
    """Run the real migrations against the test database."""
    getattr(command, action)(Config(str(ALEMBIC_INI)), revision)


async def seed_session(conn: AsyncConnection, username: str, role: str, token: str) -> None:
    """Store a user who is already logged in with `token`. The user has no usable password."""
    await conn.execute(
        text(
            "WITH u AS (INSERT INTO users (id, username, role, password_hash) "
            "VALUES (gen_random_uuid(), :username, :role, 'no-password') RETURNING id) "
            "INSERT INTO user_sessions (id, user_id, token_hash, expires_at) "
            "SELECT gen_random_uuid(), id, :hash, '2100-01-01' FROM u"
        ),
        {"username": username, "role": role, "hash": hashlib.sha256(token.encode()).hexdigest()},
    )


async def create_team(client: AsyncClient, name: str, **limits) -> dict:
    response = await client.post("/admin/teams", json={"name": name, **limits})
    assert response.status_code == 201, response.text
    return response.json()


async def create_key(client: AsyncClient, **body) -> dict:
    response = await client.post("/admin/keys", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def add_model(client: AsyncClient, path: str, name: str, version: str, **extra) -> Response:
    body = {"path": path, "name": name, "version": version, **extra}
    return await client.post("/admin/models", json=body)


async def register_gpu_model(
    client: AsyncClient, models_dir: Path, name: str = "qwen3-0.6b", version: str = "1", **files
) -> dict:
    """Write a Hugging Face folder for `name` and register it (the vLLM / GPU path)."""
    folder = f"{name}-v{version}"
    write_safetensors_model(models_dir / folder, **files)
    response = await add_model(client, folder, name, version, license="apache-2.0")
    assert response.status_code == 201, response.text
    return response.json()


async def register_cpu_model(
    client: AsyncClient, models_dir: Path, name: str = "qwen3-0.6b-gguf", version: str = "1", **meta
) -> dict:
    """Write a .gguf file for `name` and register it (the llama.cpp / CPU path)."""
    file = f"{name}-v{version}.gguf"
    write_gguf_model(models_dir / file, **meta)
    response = await add_model(client, file, name, version, license="apache-2.0")
    assert response.status_code == 201, response.text
    return response.json()


async def deploy(client: AsyncClient, name: str, version: str, **options) -> Response:
    return await client.post(
        "/admin/deployments", json={"name": name, "version": version, **options}
    )


async def deployment(client: AsyncClient, name: str, version: str) -> dict:
    response = await client.get(f"/admin/deployments/{name}/{version}")
    assert response.status_code == 200, response.text
    return response.json()


async def state_of(client: AsyncClient, name: str, version: str) -> str:
    return (await deployment(client, name, version))["state"]


async def undeploy(client: AsyncClient, name: str, version: str) -> Response:
    return await client.post(f"/admin/deployments/{name}/{version}/undeploy")


async def routes(client: AsyncClient) -> list[dict]:
    response = await client.get("/internal/routes", headers=ROUTES_HEADERS)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def write_dataset(evals_dir: Path, name: str, version: int, cases: list[dict]) -> Path:
    """A golden dataset file, one JSON object per line, where the control plane looks."""
    import json

    folder = evals_dir / name
    folder.mkdir(exist_ok=True)
    path = folder / f"v{version}.jsonl"
    path.write_text("".join(json.dumps(case) + "\n" for case in cases))
    return path


def case(case_id: str, question: str, check: str, expected, **extra) -> dict:
    return {
        "id": case_id,
        "messages": [{"role": "user", "content": question}],
        "check": check,
        "expected": expected,
        **extra,
    }


async def start_eval(client: AsyncClient, name: str, version: str, **body) -> Response:
    return await client.post("/admin/evals", json={"name": name, "version": version, **body})


async def latest_eval(client: AsyncClient, name: str, version: str) -> Response:
    return await client.get(f"/admin/evals/{name}/{version}/latest")
