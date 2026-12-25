"""One adapter per engine: how to run a deployment as a container.

Which engine runs a model (here) and where the container runs (the driver) are separate, so
two engines and two drivers need two adapters and two drivers, not four combinations.
"""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from controlplane.core.engines import Engine
from controlplane.runtime.driver import ContainerSpec, Mount

# Keep model servers from ever reaching out to the internet for downloads or telemetry.
OFFLINE_ENVIRONMENT = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "VLLM_NO_USAGE_STATS": "1",
    "DO_NOT_TRACK": "1",
}


@dataclass(frozen=True)
class ServerPlan:
    """What an adapter needs to know about one deployment."""

    deployment_id: str
    model_name: str
    version: str
    host_model_path: str
    max_model_len: int
    gpu_share: float | None


class EngineAdapter(Protocol):
    engine: Engine

    def container_spec(self, plan: ServerPlan) -> ContainerSpec: ...

    def base_url(self, plan: ServerPlan) -> str:
        """Where the gateway and the health check reach this server."""
        ...

    def health_url(self, plan: ServerPlan) -> str: ...

    def busy_url(self, plan: ServerPlan) -> str:
        """The server's metrics page, which says how many requests it is working on."""
        ...

    # The metrics on that page whose sum is the requests running plus the requests queued.
    busy_metrics: tuple[str, ...]


# Model servers that work this way run as this user, with a read-only root (Phase 5 step 5,
# rule 20). It is the same uid as the control plane's, which checks the files before a start.
MODEL_USER_ID = 10001
HARDENED = {
    "user": f"{MODEL_USER_ID}:{MODEL_USER_ID}",
    "read_only": True,
    "tmpfs": ("/tmp",),
    "no_new_privileges": True,
    "cap_drop": ("ALL",),
}


def container_name(model_name: str, version: str, install: str = "offserve") -> str:
    """Readable in `docker ps` (rule 62), and starting with the install's project name (Phase 6
    step 4 rule 2), so two installs never ask for the same name."""
    return f"{install}-model-{model_name}-{version}"


def network_alias(deployment_id: str) -> str:
    """DNS name on the Docker network. Built from the ID, because model names may contain
    dots, which DNS would read as separate name parts."""
    return f"offserve-model-{deployment_id.replace('-', '')[:16]}"


class _HttpServerAdapter:
    port: int
    health_path = "/health"

    def base_url(self, plan: ServerPlan) -> str:
        return f"http://{network_alias(plan.deployment_id)}:{self.port}"

    def health_url(self, plan: ServerPlan) -> str:
        return self.base_url(plan) + self.health_path

    def busy_url(self, plan: ServerPlan) -> str:
        return self.base_url(plan) + "/metrics"


class VllmAdapter(_HttpServerAdapter):
    # Not locked down like the others: untested without a GPU (Phase 5 step 5, rule 21).
    engine = Engine.VLLM
    port = 8000
    busy_metrics = ("vllm:num_requests_running", "vllm:num_requests_waiting")
    model_dir = "/model"

    def __init__(self, image: str, install: str = "offserve") -> None:
        self.image = image
        self.install = install

    def container_spec(self, plan: ServerPlan) -> ContainerSpec:
        return ContainerSpec(
            name=container_name(plan.model_name, plan.version, self.install),
            image=self.image,
            command=(
                self.model_dir,
                "--served-model-name",
                plan.model_name,
                "--max-model-len",
                str(plan.max_model_len),
                "--gpu-memory-utilization",
                str(plan.gpu_share),
                "--port",
                str(self.port),
                # CUDA graphs need extra GPU memory that a 4 GB card does not have.
                "--enforce-eager",
            ),
            environment=OFFLINE_ENVIRONMENT,
            mounts=(Mount(source=plan.host_model_path, target=self.model_dir),),
            network_alias=network_alias(plan.deployment_id),
            gpu=True,
        )


class LlamaCppAdapter(_HttpServerAdapter):
    engine = Engine.LLAMACPP
    port = 8080
    busy_metrics = ("llamacpp:requests_processing", "llamacpp:requests_deferred")
    model_dir = "/model"

    def __init__(self, image: str, install: str = "offserve", cache_ram_mb: int = 512) -> None:
        self.image = image
        self.install = install
        self.cache_ram_mb = cache_ram_mb

    def container_spec(self, plan: ServerPlan) -> ContainerSpec:
        model_file = f"{self.model_dir}/{PurePosixPath(plan.host_model_path).name}"
        return ContainerSpec(
            name=container_name(plan.model_name, plan.version, self.install),
            image=self.image,
            command=(
                "--model",
                model_file,
                "--alias",
                plan.model_name,
                "--ctx-size",
                str(plan.max_model_len),
                "--host",
                "0.0.0.0",
                "--port",
                str(self.port),
                # Use the chat template stored in the .gguf file.
                "--jinja",
                # GET /metrics: how many requests it is running and queueing, for draining.
                "--metrics",
                # The prompt cache's size in MiB, bounded (CONTROLPLANE_LLAMACPP_CACHE_RAM_MB).
                "--cache-ram",
                str(self.cache_ram_mb),
            ),
            environment=OFFLINE_ENVIRONMENT,
            mounts=(Mount(source=plan.host_model_path, target=model_file),),
            network_alias=network_alias(plan.deployment_id),
            gpu=False,
            **HARDENED,
        )


class FakeAdapter(_HttpServerAdapter):
    """The fake engine (Phase 4 step 5, rule 23): a small standard-library server run by the
    plain Python image, with the `*.fake.json` file mounted read-only."""

    engine = Engine.FAKE
    port = 8080
    busy_metrics = ("fake:requests_processing",)
    model_dir = "/model"
    # Passed with `python -c`, so the image needs nothing of ours.
    server_source = (Path(__file__).parent / "fake_engine_server.py").read_text()

    def __init__(self, image: str, install: str = "offserve") -> None:
        self.image = image
        self.install = install

    def container_spec(self, plan: ServerPlan) -> ContainerSpec:
        model_file = f"{self.model_dir}/{PurePosixPath(plan.host_model_path).name}"
        return ContainerSpec(
            name=container_name(plan.model_name, plan.version, self.install),
            image=self.image,
            command=("python", "-c", self.server_source, model_file, str(self.port)),
            environment=OFFLINE_ENVIRONMENT,
            mounts=(Mount(source=plan.host_model_path, target=model_file),),
            network_alias=network_alias(plan.deployment_id),
            gpu=False,
            **HARDENED,
        )


def build_adapters(
    vllm_image: str,
    llamacpp_image: str,
    fake_image: str = "python:3.12.16-slim-bookworm",
    install: str = "offserve",
    llamacpp_cache_ram_mb: int = 512,
) -> dict[Engine, EngineAdapter]:
    return {
        Engine.VLLM: VllmAdapter(vllm_image, install),
        Engine.LLAMACPP: LlamaCppAdapter(llamacpp_image, install, llamacpp_cache_ram_mb),
        Engine.FAKE: FakeAdapter(fake_image, install),
    }
