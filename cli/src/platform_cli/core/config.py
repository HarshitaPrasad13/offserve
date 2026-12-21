import os
from dataclasses import dataclass

DEFAULT_URL = "http://127.0.0.1:8080"


class CliError(Exception):
    """An expected error: printed as one line on stderr, exit code 1."""


@dataclass(frozen=True)
class Settings:
    url: str
    admin_token: str


def load_settings() -> Settings:
    token = os.environ.get("PLATFORM_ADMIN_TOKEN", "").strip()
    if not token:
        raise CliError("PLATFORM_ADMIN_TOKEN is not set (use the ADMIN_TOKEN value from .env)")
    url = os.environ.get("PLATFORM_URL", "").strip() or DEFAULT_URL
    return Settings(url=url.rstrip("/"), admin_token=token)
