"""Phase 5 step 5: how model containers run (rules 20 and 21).

Each test name says which approved step 5 rule it checks. The real Docker side is in
tests/integration/test_docker_driver.py.
"""

import json
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from fakes.runtime import FakeDriver
from support import SESSION_TOKEN, add_model, deploy, register_cpu_model, register_gpu_model


def _hardening(spec) -> dict:
    return {
        "user": spec.user,
        "read_only": spec.read_only,
        "tmpfs": spec.tmpfs,
        "no_new_privileges": spec.no_new_privileges,
        "cap_drop": spec.cap_drop,
    }


HARDENED = {
    "user": "10001:10001",
    "read_only": True,
    "tmpfs": ("/tmp",),
    "no_new_privileges": True,
    "cap_drop": ("ALL",),
}
AS_BEFORE = {
    "user": None,
    "read_only": False,
    "tmpfs": (),
    "no_new_privileges": False,
    "cap_drop": (),
}


async def _state(client: AsyncClient, name: str, version: str) -> dict:
    return (await client.get(f"/admin/deployments/{name}/{version}")).json()


async def test_step5_rule20_llamacpp_runs_as_10001_read_only_without_privileges(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b-gguf", "1")
    await reconcile()

    assert _hardening(driver.by_name("offserve-model-qwen3-0.6b-gguf-1")[1].spec) == HARDENED


async def test_step5_rule20_the_fake_engine_runs_the_same_way(
    make_app, models_dir: Path, driver: FakeDriver
) -> None:
    app: FastAPI = make_app(allow_fake_engine=True)
    body = {"engine": "fake", "error_percent": 0, "answers": {"Say hi": "hi"}}
    (models_dir / "m.fake.json").write_text(json.dumps(body))
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://t", headers=headers
    ) as client:
        assert (
            await add_model(client, "m.fake.json", "m", "1", license="apache-2.0")
        ).status_code == 201
        await deploy(client, "m", "1")
        await app.state.reconciler.tick()
    await app.state.engine.dispose()

    assert _hardening(driver.by_name("offserve-model-m-1")[1].spec) == HARDENED


async def test_step5_rule21_vllm_containers_stay_as_they_were(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()

    assert _hardening(driver.by_name("offserve-model-qwen3-0.6b-1")[1].spec) == AS_BEFORE


async def test_step5_rule20_unreadable_model_files_fail_the_deploy_with_the_fix(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)
    model_file = models_dir / "qwen3-0.6b-gguf-v1.gguf"
    model_file.chmod(0o000)
    try:
        await deploy(client, "qwen3-0.6b-gguf", "1")
        await reconcile()
        deployment = await _state(client, "qwen3-0.6b-gguf", "1")
    finally:
        model_file.chmod(0o644)

    assert deployment["state"] == "failed"
    assert deployment["reason"] == (
        "model files are not readable by the model server's user (uid 10001); "
        "run chmod -R a+rX /srv/models/qwen3-0.6b-gguf-v1.gguf"
    )
    assert driver.names() == []
