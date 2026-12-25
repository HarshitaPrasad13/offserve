"""Model container names per install (Phase 6 step 4, rule 2): they start with the install's
project name, so two installs on one Docker never ask for the same container name. Install
`offserve` (the default) keeps the names it always had."""

from controlplane.core.config import Settings
from controlplane.core.engines import Engine
from controlplane.runtime.engines import ServerPlan, build_adapters

PLAN = ServerPlan(
    deployment_id="0b6f8a2e-5f0c-4d47-9d55-0a7a3f9e1c11",
    model_name="qwen3-0.6b-gguf",
    version="1",
    host_model_path="/srv/models/qwen3-0.6b-gguf/model.gguf",
    max_model_len=2048,
    gpu_share=None,
)


def _name(engine: Engine, **install) -> str:
    adapters = build_adapters("vllm:1", "llamacpp:1", "fake:1", **install)
    return adapters[engine].container_spec(PLAN).name


def test_install_rule2_another_project_s_model_containers_start_with_its_name() -> None:
    for engine in (Engine.LLAMACPP, Engine.VLLM, Engine.FAKE):
        assert _name(engine, install="offserve-t") == "offserve-t-model-qwen3-0.6b-gguf-1"


def test_install_rule2_install_offserve_keeps_its_names() -> None:
    assert _name(Engine.LLAMACPP) == "offserve-model-qwen3-0.6b-gguf-1"
    assert _name(Engine.LLAMACPP, install="offserve") == "offserve-model-qwen3-0.6b-gguf-1"


def test_install_rule1_the_install_is_offserve_unless_compose_says_otherwise(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "r" * 32)
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", "m" * 32)
    monkeypatch.delenv("CONTROLPLANE_INSTALL_ID", raising=False)
    assert Settings().install_id == "offserve"
    monkeypatch.setenv("CONTROLPLANE_INSTALL_ID", "offserve-t")
    assert Settings().install_id == "offserve-t"
