"""Secrets read from files (Phase 5 step 5, rules 5 and 8).

In Compose no secret is in a container's environment. For a secret setting such as
`routes_token`, the environment names a file instead (`{PREFIX}ROUTES_TOKEN_FILE`), and the
value is read from it. `{PREFIX}DATABASE_PASSWORD_FILE` holds the database password, which is
added to `{PREFIX}DATABASE_URL` (that address names the user but has no password). A file
that is missing, unreadable or empty stops the start with an error naming the file, never
its value. One newline at the end of a file is ignored.
"""

import os
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource


def read_secret_file(path: str) -> str:
    """The secret in the file at `path`, without one trailing newline."""
    try:
        with open(path, encoding="utf-8") as file:
            value = file.read()
    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or type(exc).__name__
        raise ValueError(f"cannot read the secret file {path} ({reason})") from None
    value = value.removesuffix("\n").removesuffix("\r")
    if not value:
        raise ValueError(f"the secret file {path} is empty")
    return value


def with_password(url: str, password: str) -> str:
    """`url` with `password` added after the user name (URL-quoted)."""
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        raise ValueError("the database address names no user, so a password cannot be added")
    user, host = parts.netloc.rsplit("@", 1)
    user = user.split(":", 1)[0]
    return urlunsplit(parts._replace(netloc=f"{user}:{quote(password, safe='')}@{host}"))


class SecretFiles(PydanticBaseSettingsSource):
    """Reads `{prefix}{NAME}_FILE` for each name, and `{prefix}DATABASE_PASSWORD_FILE`."""

    def __init__(self, settings_cls: type[BaseSettings], prefix: str, names: tuple[str, ...]):
        super().__init__(settings_cls)
        self.prefix = prefix
        self.names = names

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False  # unused: __call__ reads everything at once

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for name in self.names:
            path = os.environ.get(f"{self.prefix}{name.upper()}_FILE")
            if path:
                values[name] = read_secret_file(path)
        path = os.environ.get(f"{self.prefix}DATABASE_PASSWORD_FILE")
        if path:
            url = os.environ.get(f"{self.prefix}DATABASE_URL", "")
            values["database_url"] = with_password(url, read_secret_file(path))
        return values


def secret_from_env(name: str) -> str | None:
    """For scripts: `{name}_FILE`'s content if it is set, otherwise `{name}`, otherwise None."""
    path = os.environ.get(f"{name}_FILE")
    if path:
        return read_secret_file(path)
    return os.environ.get(name) or None
