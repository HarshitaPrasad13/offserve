"""Registering models: rules 1 to 14 (sections A and B of the agreed rules)."""

import hashlib
import os
from pathlib import Path

from httpx import AsyncClient

from fakes.model_files import QWEN3_CONFIG, write_gguf_model, write_safetensors_model
from support import add_model


async def test_rule_01_files_in_the_folder_are_not_listed_until_registered(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "qwen3-0.6b")
    write_gguf_model(models_dir / "qwen3-0.6b.gguf")

    response = await client.get("/admin/models")

    assert response.status_code == 200
    assert response.json()["data"] == []


async def test_rule_03_paths_outside_the_models_folder_are_refused(
    client: AsyncClient, models_dir: Path, tmp_path: Path
) -> None:
    outside = write_safetensors_model(tmp_path / "secret-model")
    (models_dir / "link-out").symlink_to(outside)

    for path in ("../secret-model", "/etc/passwd", str(outside), "link-out", ".", "a/../.."):
        response = await add_model(client, path, "evil", "1", license="mit")
        assert response.status_code == 400, path
        assert response.json()["detail"] == "path must be inside the models folder", path


async def test_rule_04_add_registers_with_name_version_license_and_description(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "qwen3-0.6b")

    response = await add_model(
        client, "qwen3-0.6b", "qwen3-0.6b", "1", license="apache-2.0", description="small chat"
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["name"], body["version"], body["license"]) == ("qwen3-0.6b", "1", "apache-2.0")
    assert body["description"] == "small chat"
    assert body["path"] == "qwen3-0.6b"
    assert body["added_by"] == "tester"  # Phase 5 step 1 rule 26


async def test_rule_05_names_and_versions_must_use_safe_characters(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "m")
    bad = [
        ("Qwen", "1"),
        ("has space", "1"),
        ("x" * 65, "1"),
        ("", "1"),
        ("-starts-with-dash", "1"),
        ("ok", "V1"),
        ("ok", "1" * 33),
        ("ok", ".."),
        ("ok", "a/b"),
        ("ok:1", "1"),
    ]
    for name, version in bad:
        response = await add_model(client, "m", name, version, license="mit")
        assert response.status_code == 422, (name, version)
        assert "small letters, numbers, '.', '-' and '_'" in response.text, (name, version)

    for name, version in (("qwen3-0.6b", "1"), ("a_b.c-d", "2026-11"), ("x" * 64, "v" * 32)):
        response = await add_model(client, "m", name, version, license="mit")
        assert response.status_code == 201, (name, version, response.text)


async def test_rule_06_folder_with_config_and_safetensors_is_safetensors(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "hf")

    response = await add_model(client, "hf", "hf-model", "1", license="mit")

    assert response.status_code == 201, response.text
    assert response.json()["format"] == "safetensors"


async def test_rule_06_single_gguf_file_is_gguf(client: AsyncClient, models_dir: Path) -> None:
    write_gguf_model(models_dir / "ggufs" / "qwen3-0.6b-Q8_0.gguf")

    response = await add_model(client, "ggufs/qwen3-0.6b-Q8_0.gguf", "q-gguf", "1", license="mit")

    assert response.status_code == 201, response.text
    assert response.json()["format"] == "gguf"
    assert response.json()["quantization"] == "Q8_0"


async def test_rule_06_anything_else_is_not_a_model(client: AsyncClient, models_dir: Path) -> None:
    (models_dir / "empty").mkdir()
    (models_dir / "only-config").mkdir()
    (models_dir / "only-config" / "config.json").write_text("{}")
    (models_dir / "notes.txt").write_text("hello")
    folder_with_gguf = models_dir / "gguf-folder"
    write_gguf_model(folder_with_gguf / "model.gguf")

    for path in ("empty", "only-config", "notes.txt", "gguf-folder"):
        response = await add_model(client, path, "m", "1", license="mit")
        assert response.status_code == 400, path
        assert response.json()["detail"] == (
            f"{path} is not a model: expected a folder with config.json and .safetensors "
            "files, or a .gguf file"
        )


async def test_rule_07_missing_path_says_nothing_found(client: AsyncClient) -> None:
    response = await add_model(client, "qwen3-0.6b", "qwen3-0.6b", "1", license="mit")

    assert response.status_code == 400
    assert response.json()["detail"] == "nothing found at qwen3-0.6b in the models folder"


async def test_rule_08_details_are_read_from_the_files(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(
        models_dir / "hf", tensor_shapes={"a": [100, 8], "b": [8, 4]}
    )  # 800 + 32 parameters
    write_gguf_model(
        models_dir / "m.gguf",
        block_count=24,
        head_count=14,
        head_count_kv=2,
        key_length=64,
        context_length=32768,
        tensor_shapes=[[10, 10], [5]],
    )

    hf = (await add_model(client, "hf", "hf", "1", license="mit")).json()
    gguf = (await add_model(client, "m.gguf", "gg", "1", license="mit")).json()

    assert hf["parameter_count"] == 832
    assert (hf["num_layers"], hf["num_kv_heads"], hf["head_dim"]) == (28, 8, 128)
    assert hf["max_context"] == 40960
    assert hf["quantization"] == "bfloat16"
    assert gguf["parameter_count"] == 105
    assert (gguf["num_layers"], gguf["num_kv_heads"], gguf["head_dim"]) == (24, 2, 64)
    assert gguf["max_context"] == 32768


async def test_rule_08_head_size_and_kv_heads_fall_back_to_attention_heads(
    client: AsyncClient, models_dir: Path
) -> None:
    config = {k: v for k, v in QWEN3_CONFIG.items() if k not in ("head_dim", "num_key_value_heads")}
    write_safetensors_model(models_dir / "hf", config=config)
    write_gguf_model(models_dir / "m.gguf", head_count_kv=None, key_length=None)

    hf = (await add_model(client, "hf", "hf", "1", license="mit")).json()
    gguf = (await add_model(client, "m.gguf", "gg", "1", license="mit")).json()

    # hidden size 1024 / 16 attention heads = 64; one KV head per attention head.
    assert (hf["num_kv_heads"], hf["head_dim"]) == (16, 64)
    assert (gguf["num_kv_heads"], gguf["head_dim"]) == (16, 64)


async def test_rule_08_a_missing_value_is_refused_and_named(
    client: AsyncClient, models_dir: Path
) -> None:
    config = {k: v for k, v in QWEN3_CONFIG.items() if k != "num_hidden_layers"}
    write_safetensors_model(models_dir / "hf", config=config)
    write_gguf_model(models_dir / "m.gguf", omit=("qwen3.context_length",))
    write_safetensors_model(models_dir / "broken")
    (models_dir / "broken" / "config.json").write_text("{not json")
    (models_dir / "junk.gguf").write_bytes(b"not a gguf file at all")

    expected = {
        "hf": "cannot read the model: config.json has no 'num_hidden_layers'",
        "m.gguf": "cannot read the model: m.gguf has no 'qwen3.context_length'",
        "broken": "cannot read the model: config.json is not valid JSON",
        "junk.gguf": "cannot read the model: junk.gguf is not a valid GGUF file",
    }
    for path, message in expected.items():
        response = await add_model(client, path, "m", "1", license="mit")
        assert response.status_code == 400, path
        assert response.json()["detail"] == message
    assert (await client.get("/admin/models")).json()["data"] == []


async def test_rule_09_every_file_gets_its_sha256(client: AsyncClient, models_dir: Path) -> None:
    folder = write_safetensors_model(models_dir / "hf", extra_files={"sub/extra.txt": "x"})
    # Hidden files and folders (download caches, .git) are not part of the model.
    (folder / ".cache").mkdir()
    (folder / ".cache" / "lock").write_text("ignored")

    body = (await add_model(client, "hf", "hf", "1", license="mit")).json()

    files = {f["path"]: f["sha256"] for f in body["files"]}
    assert set(files) == {"config.json", "model.safetensors", "tokenizer.json", "sub/extra.txt"}
    for path, sha in files.items():
        assert sha == hashlib.sha256((folder / path).read_bytes()).hexdigest()
    manifest = "".join(f"{files[p]}  {p}\n" for p in sorted(files))
    assert body["sha256"] == hashlib.sha256(manifest.encode()).hexdigest()


async def test_rule_11_summary_has_size_parameters_context_and_hash(
    client: AsyncClient, models_dir: Path
) -> None:
    folder = write_safetensors_model(models_dir / "hf")
    total = sum(f.stat().st_size for f in folder.iterdir())

    body = (await add_model(client, "hf", "hf", "1", license="mit")).json()

    assert body["size_bytes"] == total
    assert body["weights_bytes"] == (folder / "model.safetensors").stat().st_size
    for field in ("format", "parameter_count", "max_context", "sha256"):
        assert body[field], field


async def test_rule_12_same_name_and_version_twice_is_409(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "a")
    write_safetensors_model(models_dir / "b", tensor_shapes={"other": [3]})
    assert (await add_model(client, "a", "qwen3-0.6b", "1", license="mit")).status_code == 201

    for path in ("a", "b"):
        response = await add_model(client, path, "qwen3-0.6b", "1", license="mit")
        assert response.status_code == 409
        assert response.json()["detail"] == "qwen3-0.6b:1 is already registered"
    assert (await add_model(client, "b", "qwen3-0.6b", "2")).status_code == 201


async def test_rule_12_duplicate_is_refused_before_reading_the_files(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "a")
    assert (await add_model(client, "a", "m", "1", license="mit")).status_code == 201

    # The path does not even exist: the duplicate is reported first, at once.
    response = await add_model(client, "gone", "m", "1", license="mit")
    assert response.status_code == 409


async def test_rule_13_license_is_required_for_a_new_model(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "a")

    response = await add_model(client, "a", "qwen3-0.6b", "1")

    assert response.status_code == 400
    assert response.json()["detail"] == "qwen3-0.6b is a new model: give its license with --license"


async def test_rule_13_new_version_keeps_the_model_license(
    client: AsyncClient, models_dir: Path
) -> None:
    write_safetensors_model(models_dir / "a")
    write_safetensors_model(models_dir / "b")
    await add_model(client, "a", "qwen3-0.6b", "1", license="apache-2.0")

    same = await add_model(client, "b", "qwen3-0.6b", "2", license="Apache-2.0")
    left_out = await add_model(client, "b", "qwen3-0.6b", "3")
    different = await add_model(client, "b", "qwen3-0.6b", "4", license="mit")

    assert same.status_code == 201 and same.json()["license"] == "apache-2.0"
    assert left_out.status_code == 201 and left_out.json()["license"] == "apache-2.0"
    assert different.status_code == 409
    assert different.json()["detail"] == "qwen3-0.6b is registered with license apache-2.0, not mit"


async def test_rule_14_engine_comes_from_the_format(client: AsyncClient, models_dir: Path) -> None:
    write_safetensors_model(models_dir / "hf")
    write_gguf_model(models_dir / "m.gguf")
    await add_model(client, "hf", "gpu-model", "1", license="mit")
    await add_model(client, "m.gguf", "cpu-model", "1", license="mit")

    rows = (await client.get("/admin/models")).json()["data"]

    assert {r["name"]: r["engine"] for r in rows} == {"cpu-model": "llamacpp", "gpu-model": "vllm"}
    response = await add_model(client, "hf", "x", "1", license="mit", engine="llamacpp")
    assert response.status_code == 422


async def test_rule_02_registering_never_changes_the_files(
    client: AsyncClient, models_dir: Path
) -> None:
    folder = write_safetensors_model(models_dir / "hf")
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.iterdir()}
    os.chmod(folder, 0o555)
    try:
        response = await add_model(client, "hf", "hf", "1", license="mit")
        await client.post("/admin/models/hf/versions/1/verify")
    finally:
        os.chmod(folder, 0o755)

    assert response.status_code == 201
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in folder.iterdir()} == before
