"""Deploying: rules 22 to 35 (section E), including the fit check.

Numbers used below (Qwen3-0.6B's real shape): KV cache per token
= 2 x 28 layers x 8 KV heads x 128 x 2 bytes = 114 688 bytes, so 2048 tokens = 0.22 GB.
"""

from pathlib import Path

from httpx import AsyncClient

from fakes.runtime import FakeDriver
from support import (
    deploy,
    deployment,
    register_cpu_model,
    register_gpu_model,
    state_of,
    undeploy,
)

GB = 1024**3


async def test_rule_22_deploy_accepts_max_model_len_and_gpu_share(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b", "1", max_model_len=1024, gpu_share=0.5)

    assert response.status_code == 201, response.text
    item = response.json()["deployment"]
    assert (item["max_model_len"], item["gpu_share"]) == (1024, 0.5)


async def test_rule_23_deployments_are_named_by_model_and_version(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")

    item = await deployment(client, "qwen3-0.6b", "1")

    assert (item["name"], item["version"]) == ("qwen3-0.6b", "1")
    assert "id" not in item


async def test_rule_24_default_max_model_len_is_2048(client: AsyncClient, models_dir: Path) -> None:
    await register_gpu_model(client, models_dir)

    item = (await deploy(client, "qwen3-0.6b", "1")).json()["deployment"]

    assert item["max_model_len"] == 2048


async def test_rule_24_default_is_the_model_maximum_when_smaller(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir, context_length=1000)

    item = (await deploy(client, "qwen3-0.6b-gguf", "1")).json()["deployment"]

    assert item["max_model_len"] == 1000


async def test_rule_24_more_than_the_model_supports_is_refused(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b", "1", max_model_len=40961)

    assert response.status_code == 422
    assert response.json()["detail"] == "qwen3-0.6b:1 supports at most 40960 tokens"


async def test_rule_25_missing_files_are_refused_and_named(
    client: AsyncClient, models_dir: Path, driver: FakeDriver
) -> None:
    await register_gpu_model(client, models_dir)
    (models_dir / "qwen3-0.6b-v1" / "tokenizer.json").unlink()

    response = await deploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "qwen3-0.6b:1 cannot start: files are missing: tokenizer.json"
    )
    assert driver.starts == []


async def test_rule_26_model_that_fits_its_gpu_share_is_accepted(
    client: AsyncClient, models_dir: Path
) -> None:
    # 1.2 GB weights + 0.22 GB KV cache + 0.5 GB overhead = 1.9 GB <= 4 GB x 0.6 = 2.4 GB
    await register_gpu_model(client, models_dir, weights_size=int(1.2 * GB))

    response = await deploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 201, response.text


async def test_rule_27_model_too_big_for_its_share_is_refused_with_the_numbers(
    client: AsyncClient, models_dir: Path, driver: FakeDriver
) -> None:
    # 1.2 GB weights + 12 288 tokens x 114 688 bytes (1.3 GB) + 0.5 GB = 3.0 GB > 2.4 GB
    await register_gpu_model(client, models_dir, weights_size=int(1.2 * GB))

    response = await deploy(client, "qwen3-0.6b", "1", max_model_len=12288)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "qwen3-0.6b:1 does not fit: needs 3 GB (weights 1.2 GB + KV cache 1.3 GB + overhead "
        "0.5 GB), but its share of the GPU is 2.4 GB (4 GB × 0.6). Try a smaller "
        "--max-model-len or a bigger --gpu-share."
    )
    assert driver.starts == []
    assert (await client.get("/admin/deployments")).json()["data"] == []


async def test_rule_27_a_bigger_share_can_make_it_fit(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir, weights_size=int(1.2 * GB))

    response = await deploy(client, "qwen3-0.6b", "1", max_model_len=12288, gpu_share=0.8)

    assert response.status_code == 201, response.text


async def test_rule_28_second_gpu_model_is_refused_when_shares_pass_the_limit(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir, name="qwen3-0.6b")
    await register_gpu_model(client, models_dir, name="other")
    assert (await deploy(client, "qwen3-0.6b", "1")).status_code == 201

    response = await deploy(client, "other", "1")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "not enough GPU memory left: qwen3-0.6b:1 already uses 0.6 of the GPU "
        "(at most 0.9 can be used in total)"
    )


async def test_rule_28_shares_that_add_up_to_the_limit_are_allowed(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir, name="a")
    await register_gpu_model(client, models_dir, name="b")
    await deploy(client, "a", "1", gpu_share=0.6, max_model_len=512)

    response = await deploy(client, "b", "1", gpu_share=0.3, max_model_len=512)

    assert response.status_code == 201, response.text


async def test_rule_28_a_stopped_or_failed_deployment_frees_its_share(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir, name="a")
    await register_gpu_model(client, models_dir, name="b")
    await deploy(client, "a", "1")
    await undeploy(client, "a", "1")
    still_stopping = await deploy(client, "b", "1")
    await reconcile()

    response = await deploy(client, "b", "1")

    assert still_stopping.status_code == 422
    assert response.status_code == 201, response.text


async def test_rule_28_a_share_above_the_limit_is_refused(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b", "1", gpu_share=0.95)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "--gpu-share 0.95 is more than the 0.9 of the GPU that models may use in total"
    )


async def test_rule_29_cpu_model_skips_the_gpu_check(client: AsyncClient, models_dir: Path) -> None:
    await register_gpu_model(client, models_dir, name="gpu")
    await register_cpu_model(client, models_dir, name="cpu")
    await deploy(client, "gpu", "1", gpu_share=0.9)

    response = await deploy(client, "cpu", "1")

    assert response.status_code == 201, response.text
    assert response.json()["deployment"]["gpu_share"] is None


async def test_rule_29_cpu_model_too_big_for_cpu_memory_is_refused(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir)

    # 40960 tokens x 114 688 bytes = 4.4 GB of KV cache > 4 GB of CPU memory for models.
    # (Plus llama.cpp's 0.5 GB prompt cache since the "prompt cache memory" fix, rule 5.)
    response = await deploy(client, "qwen3-0.6b-gguf", "1", max_model_len=40960)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "qwen3-0.6b-gguf:1 does not fit: needs 5.4 GB (weights 0 GB + KV cache 4.4 GB + "
        "overhead 0.5 GB + prompt cache 0.5 GB), but the CPU memory for models is 4 GB. "
        "Try a smaller --max-model-len."
    )


async def test_rule_29_cpu_memory_used_by_other_cpu_models_counts(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir, name="a")
    await register_cpu_model(client, models_dir, name="b")
    # 16384 tokens = 1.75 GB of KV cache, + 0.5 GB overhead + 0.5 GB prompt cache (since the
    # "prompt cache memory" fix) = 2.75 GB each; two need 5.5 GB. (Shown rounded to one
    # decimal, so 1.75 shows as 1.8, and 2.75 plus the file as 2.8.)
    assert (await deploy(client, "a", "1", max_model_len=16384)).status_code == 201

    response = await deploy(client, "b", "1", max_model_len=16384)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "b:1 does not fit: needs 2.8 GB (weights 0 GB + KV cache 1.8 GB + overhead 0.5 GB + "
        "prompt cache 0.5 GB), but only 1.2 GB of the 4 GB CPU memory for models is free "
        "(a:1 uses 2.8 GB). Try a smaller --max-model-len."
    )


async def test_rule_29_gpu_share_is_refused_for_a_cpu_model(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_cpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b-gguf", "1", gpu_share=0.5)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "qwen3-0.6b-gguf:1 runs on the CPU with llama.cpp; --gpu-share is only for GPU models"
    )


async def test_rule_30_deploy_returns_at_once_in_pending(
    client: AsyncClient, models_dir: Path, driver: FakeDriver
) -> None:
    await register_gpu_model(client, models_dir)

    response = await deploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 201
    assert response.json()["created"] is True
    assert response.json()["deployment"]["state"] == "pending"
    # Starting the container is the background loop's job, not the request's.
    assert driver.starts == []


async def test_rule_33_same_deploy_twice_returns_the_existing_deployment(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await reconcile()

    again = await deploy(client, "qwen3-0.6b", "1")
    same_options = await deploy(client, "qwen3-0.6b", "1", max_model_len=2048, gpu_share=0.6)
    await reconcile()

    for response in (again, same_options):
        assert response.status_code == 200
        assert response.json()["created"] is False
        assert response.json()["deployment"]["state"] == "ready"
    assert len(driver.starts) == 1
    assert len((await client.get("/admin/deployments")).json()["data"]) == 1


async def test_rule_34_same_deploy_with_different_settings_is_refused(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")

    longer = await deploy(client, "qwen3-0.6b", "1", max_model_len=4096)
    bigger = await deploy(client, "qwen3-0.6b", "1", gpu_share=0.8)

    assert longer.status_code == 409
    assert longer.json()["detail"] == (
        "qwen3-0.6b:1 is already deployed with --max-model-len 2048; undeploy it first"
    )
    assert bigger.status_code == 409
    assert bigger.json()["detail"] == (
        "qwen3-0.6b:1 is already deployed with --gpu-share 0.6; undeploy it first"
    )


async def test_rule_35_deploying_a_stopped_version_starts_it_with_new_settings(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1", max_model_len=1024)
    await reconcile()
    await undeploy(client, "qwen3-0.6b", "1")
    await reconcile()
    assert await state_of(client, "qwen3-0.6b", "1") == "stopped"

    response = await deploy(client, "qwen3-0.6b", "1")
    await reconcile()

    assert response.status_code == 201
    assert response.json()["deployment"]["max_model_len"] == 2048
    assert await state_of(client, "qwen3-0.6b", "1") == "loading"
    assert len(driver.starts) == 2


async def test_rule_35_deploying_a_failed_version_resets_its_crash_count(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile, clock
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    assert await state_of(client, "qwen3-0.6b", "1") == "failed"
    driver.next_start_error = None

    response = await deploy(client, "qwen3-0.6b", "1")
    await reconcile()

    item = await deployment(client, "qwen3-0.6b", "1")
    assert response.status_code == 201
    assert (item["state"], item["restarts"], item["reason"]) == ("loading", 0, None)
    assert item["saved_logs"] is None


async def test_rule_35_deploy_while_still_stopping_is_refused(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await undeploy(client, "qwen3-0.6b", "1")

    response = await deploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 409
    assert response.json()["detail"] == "qwen3-0.6b:1 is still stopping; try again in a few seconds"
