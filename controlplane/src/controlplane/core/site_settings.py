"""Settings a site may change in .env (Phase 7, ".env settings" rules 1 to 6).

Compose passes each of them from .env, empty when .env leaves it out; an empty value keeps the
default (env_ignore_empty in config.py). A wrong value stops the start with one line per
setting, naming it as it is written in .env, for example
`error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0`. The value itself is never shown.
"""

import sys
from typing import Any

from pydantic import ValidationError
from pydantic_settings import BaseSettings

PREFIX = "CONTROLPLANE_"


def env_errors(exc: ValidationError, names: tuple[str, ...]) -> list[str]:
    """One line for each wrong site setting; nothing for other (internal) settings."""
    lines = []
    for error in exc.errors(include_input=False):
        field = str(error["loc"][0]) if error["loc"] else ""
        if field in names:
            line = f"error: .env: {PREFIX}{field.upper()} {_explain(error)}"
            if line not in lines:
                lines.append(line)
    return lines


def load(settings_cls: type[BaseSettings], names: tuple[str, ...]) -> Any:
    """Read the settings; a wrong site setting prints its lines and exits with code 1."""
    try:
        return settings_cls()
    except ValidationError as exc:
        lines = env_errors(exc, names)
        if not lines:
            raise
        for line in lines:
            print(line, file=sys.stderr, flush=True)
        raise SystemExit(1) from None


def _explain(error: Any) -> str:
    kind, ctx = error["type"], error.get("ctx") or {}
    if kind == "greater_than":
        return f"must be greater than {_number(ctx['gt'])}"
    if kind == "greater_than_equal":
        return f"must be at least {_number(ctx['ge'])}"
    if kind == "less_than":
        return f"must be less than {_number(ctx['lt'])}"
    if kind == "less_than_equal":
        return f"must be at most {_number(ctx['le'])}"
    if kind in ("int_parsing", "int_from_float", "int_type"):
        return "must be a whole number"
    if kind in ("float_parsing", "float_type"):
        return "must be a number"
    if kind == "finite_number":
        return "must be a finite number"
    if kind in ("bool_parsing", "bool_type"):
        return "must be true or false"
    return str(error["msg"]).replace("Input should be", "must be", 1)


def _number(value: Any) -> str:
    """0.0 as 0, 0.5 as 0.5: the limit as a person would write it in .env."""
    return f"{value:g}" if isinstance(value, int | float) else str(value)
