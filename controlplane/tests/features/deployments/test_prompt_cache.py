"""llama.cpp's prompt cache: bounded, and counted by the fit check (fix "prompt cache memory",
rules 1 to 6; rule 7 is docs, rules 9 to 12 the live check and docs).

llama.cpp keeps a prompt cache in memory, up to 8192 MiB by default (`--cache-ram`), which
grew a model container to 4 GiB in the Phase 7 benchmark. Each test name starts with the
number of the rule it checks. Rule 6 uses files with the real sizes of the three
qwen3-0.6b-gguf versions (sparse, so they take no disk space).
"""

from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from controlplane.core.config import Settings
from fakes.model_files import write_gguf_model
from fakes.runtime import FakeDriver
from support import add_model, deploy, register_cpu_model, register_gpu_model

# The real files (docs/inventory.md): Q8_0, Q4_K_M and Q2_K.
REAL_SIZES = {"1": 639_446_688, "2": 396_705_472, "3": 296_238_784}


async def _command(client: AsyncClient, reconcile, driver: FakeDriver, name: str) -> tuple:
    assert (await deploy(client, name, "1")).status_code == 201
    await reconcile()
    return driver.by_name(f"offserve-model-{name}-1")[1].spec.command


def _option(command: tuple, flag: str) -> str | None:
    command = list(command)
    return command[command.index(flag) + 1] if flag in command else None


async def _register_real_size(client: AsyncClient, models_dir: Path, version: str) -> None:
    file = models_dir / f"qwen3-0.6b-gguf-v{version}.gguf"
    write_gguf_model(file)
    with file.open("r+b") as handle:
        handle.truncate(REAL_SIZES[version])
    response = await add_model(client, file.name, "qwen3-0.6b-gguf", version, license="apache-2.0")
    assert response.status_code == 201, response.text


# ---- rule 1: llama.cpp starts with a bounded prompt cache ----


async def test_rule1_llamacpp_starts_with_cache_ram_512(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)

    command = await _command(client, reconcile, driver, "qwen3-0.6b-gguf")

    assert _option(command, "--cache-ram") == "512"


# ---- rule 2: the setting ----


class TestSetting:
    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
        monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
        monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "r" * 32)
        monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", "m" * 32)

    def test_rule2_default_is_512(self) -> None:
        assert Settings().llamacpp_cache_ram_mb == 512

    def test_rule2_can_be_set_and_0_is_allowed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CONTROLPLANE_LLAMACPP_CACHE_RAM_MB", "0")
        assert Settings().llamacpp_cache_ram_mb == 0

    # An empty value is no longer refused: since the ".env settings" change (Phase 7, rule 2) it
    # keeps the default, which test_site_settings.py checks.
    @pytest.mark.parametrize("bad", ["-1", "1.5", "abc"])
    def test_rule2_negative_or_not_whole_is_refused_naming_the_setting(
        self, monkeypatch: pytest.MonkeyPatch, bad: str
    ) -> None:
        monkeypatch.setenv("CONTROLPLANE_LLAMACPP_CACHE_RAM_MB", bad)
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "llamacpp_cache_ram_mb" in str(exc_info.value)


class TestSettingZero:
    @pytest.fixture
    def settings(self, settings: Settings) -> Settings:
        return settings.model_copy(update={"llamacpp_cache_ram_mb": 0})

    async def test_rule2_zero_turns_the_cache_off(
        self, client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
    ) -> None:
        await register_cpu_model(client, models_dir)

        command = await _command(client, reconcile, driver, "qwen3-0.6b-gguf")

        assert _option(command, "--cache-ram") == "0"

    async def test_rule2_zero_adds_nothing_to_the_fit_check(
        self, client: AsyncClient, models_dir: Path
    ) -> None:
        await register_cpu_model(client, models_dir)

        response = await deploy(client, "qwen3-0.6b-gguf", "1", max_model_len=40960)

        assert response.status_code == 422
        assert response.json()["detail"].startswith(
            "qwen3-0.6b-gguf:1 does not fit: needs 4.9 GB (weights 0 GB + KV cache 4.4 GB + "
            "overhead 0.5 GB), "
        )


# ---- rule 3: only llama.cpp ----


async def test_rule3_vllm_gets_no_cache_ram(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)

    command = await _command(client, reconcile, driver, "qwen3-0.6b")

    assert "--cache-ram" not in command


# ---- rules 4 and 5: the fit check counts it, and the message names it ----


async def test_rule4_5_the_cache_is_counted_and_named(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir)

    # 4.4 GB of KV cache + 0.5 GB overhead + 0.5 GB prompt cache.
    response = await deploy(client, "qwen3-0.6b-gguf", "1", max_model_len=40960)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "qwen3-0.6b-gguf:1 does not fit: needs 5.4 GB (weights 0 GB + KV cache 4.4 GB + "
        "overhead 0.5 GB + prompt cache 0.5 GB), but the CPU memory for models is 4 GB. "
        "Try a smaller --max-model-len."
    )


async def test_rule4_other_llamacpp_models_count_their_cache_too(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir, name="a")
    await register_cpu_model(client, models_dir, name="b")
    # 12288 tokens = 1.3125 GB of KV cache. Without the prompt cache each needs 1.81 GB and two
    # fit (3.6 GB); with 0.5 GB of prompt cache each needs 2.31 GB and two need 4.6 GB: refused.
    assert (await deploy(client, "a", "1", max_model_len=12288)).status_code == 201

    response = await deploy(client, "b", "1", max_model_len=12288)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "b:1 does not fit: needs 2.3 GB (weights 0 GB + KV cache 1.3 GB + overhead 0.5 GB + "
        "prompt cache 0.5 GB), but only 1.7 GB of the 4 GB CPU memory for models is free "
        "(a:1 uses 2.3 GB). Try a smaller --max-model-len."
    )


async def test_rule5_gpu_message_does_not_name_a_prompt_cache(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b", "1", max_model_len=40960)

    assert response.status_code == 422
    assert "prompt cache" not in response.json()["detail"]


# ---- rule 6: a rollout's two versions still fit with the defaults ----


@pytest.mark.parametrize("new", ["2", "3"])
async def test_rule6_v1_and_a_new_version_fit_together(
    client: AsyncClient, models_dir: Path, new: str
) -> None:
    await _register_real_size(client, models_dir, "1")
    await _register_real_size(client, models_dir, new)
    assert (await deploy(client, "qwen3-0.6b-gguf", "1")).status_code == 201

    response = await deploy(client, "qwen3-0.6b-gguf", new)

    assert response.status_code == 201, response.text


class TestCache1024:
    @pytest.fixture
    def settings(self, settings: Settings) -> Settings:
        return settings.model_copy(update={"llamacpp_cache_ram_mb": 1024})

    async def test_rule6_with_1024_the_second_version_is_refused(
        self, client: AsyncClient, models_dir: Path
    ) -> None:
        await _register_real_size(client, models_dir, "1")
        await _register_real_size(client, models_dir, "2")
        assert (await deploy(client, "qwen3-0.6b-gguf", "1")).status_code == 201

        response = await deploy(client, "qwen3-0.6b-gguf", "2")

        assert response.status_code == 422
        assert response.json()["detail"] == (
            "qwen3-0.6b-gguf:2 does not fit: needs 2.1 GB (weights 0.4 GB + KV cache 0.2 GB + "
            "overhead 0.5 GB + prompt cache 1 GB), but only 1.7 GB of the 4 GB CPU memory for "
            "models is free (qwen3-0.6b-gguf:1 uses 2.3 GB). Try a smaller --max-model-len."
        )
