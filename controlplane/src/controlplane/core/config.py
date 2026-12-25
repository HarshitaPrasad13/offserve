from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from controlplane.core.secret_files import SecretFiles

# Settings that may come from files named by CONTROLPLANE_<NAME>_FILE (Phase 5 step 5).
SECRET_SETTINGS = ("admin_token", "routes_token", "metrics_token")
# Settings a site may change in .env (Phase 7): Compose passes exactly these from .env, and
# deploy/settings.env.example lists them with their defaults. The rest is internal wiring.
SITE_SETTINGS = (
    "gpu_memory_gb",
    "cpu_memory_gb",
    "gpu_share_limit",
    "default_gpu_share",
    "default_max_model_len",
    "gpu_overhead_gb",
    "cpu_overhead_gb",
    "llamacpp_cache_ram_mb",
    "eval_gate_margin",
    "drain_timeout_seconds",
    "allow_fake_engine",
    "default_burst",
    "default_refill_per_second",
)


class DatabaseSettings(BaseSettings):
    """The settings Alembic needs. Kept separate so migrations never need the admin token."""

    # hide_input_in_errors: a bad value (e.g. a too-short token) is never echoed in the error.
    # env_ignore_empty: a setting .env leaves out arrives empty from Compose and keeps its default.
    model_config = SettingsConfigDict(
        env_prefix="CONTROLPLANE_", hide_input_in_errors=True, env_ignore_empty=True
    )

    database_url: str

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Secret files win over plain environment variables. Only the fields this class has:
        # DatabaseSettings never reads the token files.
        names = tuple(name for name in SECRET_SETTINGS if name in settings_cls.model_fields)
        files = SecretFiles(settings_cls, "CONTROLPLANE_", names)
        return init_settings, files, env_settings, dotenv_settings, file_secret_settings


class Settings(DatabaseSettings):
    """Settings for the control plane API."""

    admin_token: SecretStr = Field(min_length=32)
    # Internal tokens (Phase 5 step 3): the gateway sends ROUTES_TOKEN for /internal/routes;
    # Prometheus sends METRICS_TOKEN for /metrics, and so does this app for the gateway's.
    routes_token: SecretStr = Field(min_length=32)
    metrics_token: SecretStr = Field(min_length=32)
    default_burst: int = Field(default=20, ge=1)
    default_refill_per_second: float = Field(default=2.0, gt=0, allow_inf_nan=False)

    # Model registry. models_dir is the models folder as this container sees it (read-only).
    models_dir: str = "/models"
    evals_dir: str = "/evals"

    # Memory available to models, in GB (1 GB = 1024**3 bytes).
    gpu_memory_gb: float = Field(default=4.0, gt=0)
    cpu_memory_gb: float = Field(default=4.0, gt=0)
    # Most of the GPU that all GPU deployments together may take.
    gpu_share_limit: float = Field(default=0.9, gt=0, le=1)
    default_gpu_share: float = Field(default=0.6, gt=0, le=1)
    default_max_model_len: int = Field(default=2048, ge=1)
    # Fixed extra memory each model server needs beyond weights and KV cache.
    gpu_overhead_gb: float = Field(default=0.5, ge=0)
    cpu_overhead_gb: float = Field(default=0.5, ge=0)
    # llama.cpp's prompt cache, in MiB (its --cache-ram). When a slot starts a new chat,
    # llama.cpp saves that slot's previous prompt state here; a later chat whose prompt starts
    # the same way (same system prompt, the next turn, a repeated question) reloads it instead
    # of reading the prompt again, so its first token comes sooner. Full: older states are
    # dropped. llama.cpp's own default (8192) is more than a small machine has, so it is
    # bounded, and the fit check counts it. 512 is the largest round value with which two
    # versions of qwen3-0.6b-gguf still fit the default 4 GB during a rollout. 0 turns the cache
    # off (only the prompt still in a slot is reused); llama.cpp's -1 (unlimited) is refused.
    llamacpp_cache_ram_mb: int = Field(default=512, ge=0)

    # Docker runtime. host_models_dir is the same models folder as the Docker host sees it:
    # model containers are started by the host's Docker, so their mounts use host paths.
    host_models_dir: str = ""
    # The internal network model containers run on: no internet (Phase 5 step 4).
    docker_network: str = "offserve_models"
    # Which install this control plane belongs to: its Compose project name (Phase 6 step 4).
    # Its model containers are labelled with it and named after it, and it lists, removes and
    # moves only containers with its own label, so two installs on one Docker never touch each
    # other's models. Containers from before the label count as install "offserve".
    install_id: str = Field(default="offserve", pattern=r"^[a-z0-9][a-z0-9_-]*$")
    vllm_image: str = "vllm/vllm-openai:v0.33.0"
    llamacpp_image: str = "ghcr.io/ggml-org/llama.cpp:server-b11977"
    # The fake engine (Phase 4 step 5): a tiny test server for rollouts, never a real model.
    # Off by default: registering, deploying, rolling out to or evaluating a fake version is
    # refused, and the loop never starts a fake container.
    allow_fake_engine: bool = False
    fake_engine_image: str = "python:3.12.16-slim-bookworm"

    # Rollouts (Phase 4 step 5). The eval gate's margin below the old version's score, and
    # where the gateway's /metrics page is (the canary checks read it directly).
    eval_gate_margin: float = Field(default=10.0, ge=0, le=100)
    gateway_url: str = "https://gateway:8000"
    # The local CA's certificate (Phase 5 step 6). When set, the gateway's certificate must be
    # signed by it; nothing else is trusted. Empty: the system's trust store.
    ca_file: str = ""

    # Deployment manager. 0 turns the background loop off (tests drive it by hand).
    reconcile_interval_seconds: float = Field(default=5.0, ge=0)
    # Longest wait for running requests to finish before an undeployed model is stopped
    # anyway. 0 stops it at once.
    drain_timeout_seconds: float = Field(default=60.0, ge=0, allow_inf_nan=False)
