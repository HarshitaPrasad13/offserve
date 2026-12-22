from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """The settings Alembic needs. Kept separate so migrations never need the admin token."""

    # hide_input_in_errors: a bad value (e.g. a too-short token) is never echoed in the error.
    model_config = SettingsConfigDict(env_prefix="CONTROLPLANE_", hide_input_in_errors=True)

    database_url: str


class Settings(DatabaseSettings):
    """Settings for the control plane API."""

    admin_token: SecretStr = Field(min_length=32)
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

    # Docker runtime. host_models_dir is the same models folder as the Docker host sees it:
    # model containers are started by the host's Docker, so their mounts use host paths.
    host_models_dir: str = ""
    docker_network: str = "offserve_default"
    vllm_image: str = "vllm/vllm-openai:v0.33.0"
    llamacpp_image: str = "ghcr.io/ggml-org/llama.cpp:server-b11977"

    # Deployment manager. 0 turns the background loop off (tests drive it by hand).
    reconcile_interval_seconds: float = Field(default=5.0, ge=0)
    # Longest wait for running requests to finish before an undeployed model is stopped
    # anyway. 0 stops it at once.
    drain_timeout_seconds: float = Field(default=60.0, ge=0, allow_inf_nan=False)
