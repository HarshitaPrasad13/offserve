from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from gateway.core.secret_files import SecretFiles

# Settings a site may change in .env (Phase 7): Compose passes exactly these from .env, and
# deploy/settings.env.example lists them with their defaults. The rest is internal wiring.
SITE_SETTINGS = (
    "default_max_tokens",
    "max_tokens_cap",
    "max_body_bytes",
    "connect_timeout",
    "read_timeout",
    "not_ready_retry_after_seconds",
    "routes_refresh_seconds",
    "key_refresh_seconds",
)


class Settings(BaseSettings):
    # hide_input_in_errors: a bad value (e.g. a too-short token) is never echoed in the error.
    # env_ignore_empty: a setting .env leaves out arrives empty from Compose and keeps its default.
    model_config = SettingsConfigDict(
        env_prefix="GATEWAY_", hide_input_in_errors=True, env_ignore_empty=True
    )

    database_url: str = ""
    # Where the gateway asks which models are deployed and where they run.
    controlplane_url: str = "https://controlplane:8080"
    # The local CA's certificate (Phase 5 step 6). When set, the control plane's certificate
    # must be signed by it; nothing else is trusted. Empty: the system's trust store.
    ca_file: str = ""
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

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Secret files (Phase 5 step 5) win over plain environment variables.
        files = SecretFiles(settings_cls, "GATEWAY_", ("routes_token", "metrics_token"))
        return init_settings, files, env_settings, dotenv_settings, file_secret_settings
