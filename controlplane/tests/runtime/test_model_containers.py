"""What each model container looks like: rules 62 to 65 (section K and L)."""

from pathlib import Path

from httpx import AsyncClient

from fakes.runtime import FakeDriver
from support import deploy, register_cpu_model, register_gpu_model

HOST_MODELS_DIR = "/srv/models"  # the conftest's CONTROLPLANE_HOST_MODELS_DIR


async def _started(client: AsyncClient, reconcile, driver: FakeDriver, name: str, **options):
    await deploy(client, name, "1", **options)
    await reconcile()
    return driver.by_name(f"offserve-model-{name}-1")[1].spec


async def test_rule_62_containers_are_named_after_model_and_version(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await register_cpu_model(client, models_dir)

    await _started(client, reconcile, driver, "qwen3-0.6b")
    await _started(client, reconcile, driver, "qwen3-0.6b-gguf")

    assert driver.names() == ["offserve-model-qwen3-0.6b-1", "offserve-model-qwen3-0.6b-gguf-1"]


async def test_rule_63_model_containers_publish_no_port(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)

    spec = await _started(client, reconcile, driver, "qwen3-0.6b")

    # The spec has no way to publish a port at all: the only address is on the Docker network.
    assert not hasattr(spec, "ports")
    assert spec.network_alias.startswith("offserve-model-")


async def test_rule_64_offline_settings_and_read_only_model_files(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await register_cpu_model(client, models_dir)

    for spec in (
        await _started(client, reconcile, driver, "qwen3-0.6b"),
        await _started(client, reconcile, driver, "qwen3-0.6b-gguf"),
    ):
        assert spec.environment["HF_HUB_OFFLINE"] == "1"
        assert spec.environment["TRANSFORMERS_OFFLINE"] == "1"
        assert spec.environment["VLLM_NO_USAGE_STATS"] == "1"
        assert spec.environment["DO_NOT_TRACK"] == "1"
        assert [m.read_only for m in spec.mounts] == [True]


async def test_rule_64_vllm_gets_the_model_folder_and_its_settings(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)

    spec = await _started(
        client, reconcile, driver, "qwen3-0.6b", max_model_len=1024, gpu_share=0.5
    )

    assert spec.image == "vllm/vllm-openai:v0.33.0"
    assert spec.gpu is True
    [mount] = spec.mounts
    assert (mount.source, mount.target) == (f"{HOST_MODELS_DIR}/qwen3-0.6b-v1", "/model")
    command = list(spec.command)
    assert command[0] == "/model"
    assert command[command.index("--served-model-name") + 1] == "qwen3-0.6b"
    assert command[command.index("--max-model-len") + 1] == "1024"
    assert command[command.index("--gpu-memory-utilization") + 1] == "0.5"


async def test_rule_65_llamacpp_runs_the_gguf_file_on_the_cpu(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)

    spec = await _started(client, reconcile, driver, "qwen3-0.6b-gguf", max_model_len=4096)

    assert spec.image.startswith("ghcr.io/ggml-org/llama.cpp:server-b")
    assert spec.gpu is False
    [mount] = spec.mounts
    assert mount.source == f"{HOST_MODELS_DIR}/qwen3-0.6b-gguf-v1.gguf"
    command = list(spec.command)
    assert command[command.index("--model") + 1] == mount.target
    assert command[command.index("--alias") + 1] == "qwen3-0.6b-gguf"
    assert command[command.index("--ctx-size") + 1] == "4096"
