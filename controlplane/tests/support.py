"""Shared test helpers (not fixtures)."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from httpx import AsyncClient, Response

from fakes.model_files import write_gguf_model, write_safetensors_model

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


def alembic(action: str, revision: str) -> None:
    """Run the real migrations against the test database."""
    getattr(command, action)(Config(str(ALEMBIC_INI)), revision)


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
    response = await client.get("/internal/routes", headers={"Authorization": ""})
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
