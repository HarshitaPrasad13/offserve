"""Where the control plane is, and the login that `platform login` saved.

The control plane serves HTTPS only (Phase 5 step 6). Its certificate is checked against
PLATFORM_CA_FILE (the local CA, certs/ca.crt) if set, otherwise against the system's trust
store. There is no way to turn the check off."""

import contextlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_URL = "https://127.0.0.1:8080"


class CliError(Exception):
    """An expected error: printed as one line on stderr, exit code 1."""


@dataclass(frozen=True)
class Settings:
    url: str
    # Empty for `platform login`, which has no token yet.
    token: str = field(default="", repr=False)


def _url_from_environment() -> str:
    return os.environ.get("PLATFORM_URL", "").strip().rstrip("/")


def login_url() -> str:
    """The control plane that `platform login` and `platform admin init` talk to."""
    return _url_from_environment() or DEFAULT_URL


def setup_settings(token_file: Path | None = None) -> Settings:
    """For `platform admin init` only: the admin token, from `token_file` (secrets/admin_token
    since Phase 5 step 5) or else from PLATFORM_ADMIN_TOKEN."""
    if token_file is not None:
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            token = ""
        if not token:
            raise CliError(f"cannot read the admin token from {token_file}")
    else:
        token = os.environ.get("PLATFORM_ADMIN_TOKEN", "").strip()
    if not token:
        raise CliError(
            "PLATFORM_ADMIN_TOKEN is not set; give the token file instead: "
            "platform admin init --admin-token-file secrets/admin_token"
        )
    return Settings(url=login_url(), token=token)


def load_settings() -> Settings:
    """The saved login. Its token is only ever sent to the address it came from."""
    path = credentials_path()
    try:
        with path.open() as file:
            if stat.S_IMODE(os.fstat(file.fileno()).st_mode) & 0o077:
                raise CliError(f"other people can read {path}; run: chmod 600 '{path}'")
            saved = json.load(file)
        settings = Settings(url=saved["url"], token=saved["token"])
    except FileNotFoundError:
        raise CliError("not logged in; run platform login") from None
    except OSError as exc:
        raise CliError(f"cannot read {path}: {exc.strerror}") from None
    except (ValueError, KeyError, TypeError):
        raise CliError(f"{path} is damaged; run platform login again") from None
    url = _url_from_environment() or settings.url
    # A login saved for an http:// address (before step 6) is never sent anywhere else.
    if url != settings.url or not settings.url.startswith("https://"):
        raise CliError(
            f"not logged in to {_url_from_environment() or DEFAULT_URL}; run platform login"
        )
    return settings


def ca_file() -> str:
    """The local CA to trust (PLATFORM_CA_FILE), or "" for the system's trust store."""
    return os.environ.get("PLATFORM_CA_FILE", "").strip()


def credentials_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "").strip() or Path.home() / ".config"
    return Path(base) / "offserve" / "credentials.json"


def save_login(url: str, token: str, username: str) -> None:
    """Write a new file (mode 600 from the start) and move it over the old one."""
    path = credentials_path()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".credentials-")
        try:
            with os.fdopen(handle, "w") as file:
                json.dump({"url": url, "token": token, "username": username}, file)
            os.replace(temporary, path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
    except OSError as exc:
        raise CliError(f"cannot save the login in {path}: {exc.strerror}") from None


def delete_login() -> None:
    credentials_path().unlink(missing_ok=True)
