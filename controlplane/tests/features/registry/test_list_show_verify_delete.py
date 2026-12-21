"""Seeing, checking and deleting models: rules 15 to 21 (sections C and D)."""

from pathlib import Path

from httpx import AsyncClient

from fakes.model_files import write_gguf_model, write_safetensors_model
from support import add_model, deploy, register_gpu_model, undeploy


async def test_rule_15_list_has_one_row_per_version(client: AsyncClient, models_dir: Path) -> None:
    write_safetensors_model(models_dir / "a")
    write_gguf_model(models_dir / "b.gguf")
    await add_model(client, "a", "qwen3-0.6b", "1", license="apache-2.0")
    await add_model(client, "a", "qwen3-0.6b", "2")
    await add_model(client, "b.gguf", "qwen3-0.6b-gguf", "1", license="apache-2.0")

    rows = (await client.get("/admin/models")).json()["data"]

    assert [(r["name"], r["version"]) for r in rows] == [
        ("qwen3-0.6b", "1"),
        ("qwen3-0.6b", "2"),
        ("qwen3-0.6b-gguf", "1"),
    ]
    assert set(rows[0]) == {
        "name",
        "version",
        "format",
        "engine",
        "size_bytes",
        "license",
        "created_at",
    }


async def test_rule_15_empty_list(client: AsyncClient) -> None:
    response = await client.get("/admin/models")
    assert response.status_code == 200
    assert response.json() == {"data": []}


async def test_rule_16_show_has_every_detail_and_the_deployment_state(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    before = (await client.get("/admin/models/qwen3-0.6b/versions/1")).json()
    await deploy(client, "qwen3-0.6b", "1")
    after = (await client.get("/admin/models/qwen3-0.6b/versions/1")).json()

    assert before["deployment"] is None
    assert after["deployment"] == {"state": "pending"}
    assert {f["path"] for f in before["files"]} == {
        "config.json",
        "model.safetensors",
        "tokenizer.json",
    }
    assert all(len(f["sha256"]) == 64 for f in before["files"])


async def test_rule_17_verify_ok_when_nothing_changed(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await client.post("/admin/models/qwen3-0.6b/versions/1/verify")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "problems": []}


async def test_rule_17_verify_lists_every_changed_and_missing_file(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)
    folder = models_dir / "qwen3-0.6b-v1"
    (folder / "config.json").write_text('{"changed": true}')
    (folder / "tokenizer.json").unlink()
    with (folder / "model.safetensors").open("ab") as file:
        file.write(b"x")

    response = await client.post("/admin/models/qwen3-0.6b/versions/1/verify")

    assert response.json() == {
        "ok": False,
        "problems": [
            {"file": "config.json", "problem": "changed"},
            {"file": "model.safetensors", "problem": "changed"},
            {"file": "tokenizer.json", "problem": "missing"},
        ],
    }


async def test_rule_17_verify_a_gguf_whose_file_is_gone(
    client: AsyncClient, models_dir: Path
) -> None:
    write_gguf_model(models_dir / "m.gguf")
    await add_model(client, "m.gguf", "gg", "1", license="mit")
    (models_dir / "m.gguf").unlink()

    response = await client.post("/admin/models/gg/versions/1/verify")

    assert response.json() == {"ok": False, "problems": [{"file": "m.gguf", "problem": "missing"}]}


async def test_rule_18_unknown_name_or_version_is_404(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    for method, path in (
        ("GET", "/admin/models/qwen3-0.6b/versions/9"),
        ("POST", "/admin/models/qwen3-0.6b/versions/9/verify"),
        ("DELETE", "/admin/models/qwen3-0.6b/versions/9"),
        ("GET", "/admin/deployments/qwen3-0.6b/9"),
        ("POST", "/admin/deployments/qwen3-0.6b/9/undeploy"),
        ("GET", "/admin/deployments/qwen3-0.6b/9/logs"),
    ):
        response = await client.request(method, path)
        assert response.status_code == 404, (method, path)
        assert response.json()["detail"] == "qwen3-0.6b:9 is not registered"

    response = await deploy(client, "nope", "1")
    assert response.status_code == 404
    assert response.json()["detail"] == "nope:1 is not registered"


async def test_rule_19_delete_forgets_the_version_but_keeps_its_files(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)
    folder = models_dir / "qwen3-0.6b-v1"
    files_before = sorted(p.name for p in folder.iterdir())

    response = await client.delete("/admin/models/qwen3-0.6b/versions/1")

    assert response.status_code == 200
    assert (response.json()["name"], response.json()["version"]) == ("qwen3-0.6b", "1")
    assert sorted(p.name for p in folder.iterdir()) == files_before
    assert (await client.get("/admin/models/qwen3-0.6b/versions/1")).status_code == 404


async def test_rule_20_delete_is_refused_while_deployed(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await reconcile()

    response = await client.delete("/admin/models/qwen3-0.6b/versions/1")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "qwen3-0.6b:1 is deployed (state: ready); run platform undeploy qwen3-0.6b:1 first"
    )


async def test_rule_20_delete_works_once_stopped(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await undeploy(client, "qwen3-0.6b", "1")
    stopping = await client.delete("/admin/models/qwen3-0.6b/versions/1")
    await reconcile()

    stopped = await client.delete("/admin/models/qwen3-0.6b/versions/1")

    assert stopping.status_code == 409
    assert "state: stopping" in stopping.json()["detail"]
    assert stopped.status_code == 200
    assert (await client.get("/admin/deployments")).json()["data"] == []


async def test_rule_21_last_version_deleted_removes_the_model_name(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir, version="1")
    await register_gpu_model(client, models_dir, version="2")

    await client.delete("/admin/models/qwen3-0.6b/versions/1")
    after_first = (await client.get("/admin/models")).json()["data"]
    await client.delete("/admin/models/qwen3-0.6b/versions/2")
    after_both = (await client.get("/admin/models")).json()["data"]

    assert [r["version"] for r in after_first] == ["2"]
    assert after_both == []
    # The name is free again, so a new model may use it with a new licence.
    write_safetensors_model(models_dir / "new")
    response = await add_model(client, "new", "qwen3-0.6b", "1", license="mit")
    assert response.status_code == 201
    assert response.json()["license"] == "mit"
