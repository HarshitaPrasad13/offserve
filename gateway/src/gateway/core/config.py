from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # hide_input_in_errors: a bad value (e.g. a too-short token) is never echoed in the error.
    model_config = SettingsConfigDict(env_prefix="GATEWAY_", hide_input_in_errors=True)

    database_url: str = ""
    # Where the gateway asks which models are deployed and where they run.
    controlplane_url: str = "http://controlplane:8080"
    routes_refresh_seconds: float = 2
    # Sent with each route list request (Phase 5 step 3 rule 5).
    routes_token: SecretStr = Field(min_length=32)
    # What Prometheus and the control plane must send to read /metrics (rule 7).
    metrics_token: SecretStr = Field(min_length=32)
    # Sent as Retry-After when a model is deployed but not ready yet (rule 53).
    not_ready_retry_after_seconds: int = 5
    default_max_tokens: int = 256
    max_tokens_cap: int = 1024
    max_body_bytes: int = 1_048_576
    key_refresh_seconds: float = 5
    connect_timeout: float = 5
    read_timeout: float = 120
