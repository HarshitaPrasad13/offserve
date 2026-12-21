from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GATEWAY_")

    database_url: str = ""
    # Where the gateway asks which models are deployed and where they run.
    controlplane_url: str = "http://controlplane:8080"
    routes_refresh_seconds: float = 2
    # Sent as Retry-After when a model is deployed but not ready yet (rule 53).
    not_ready_retry_after_seconds: int = 5
    default_max_tokens: int = 256
    max_tokens_cap: int = 1024
    max_body_bytes: int = 1_048_576
    key_refresh_seconds: float = 5
    connect_timeout: float = 5
    read_timeout: float = 120
