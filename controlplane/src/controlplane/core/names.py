"""Allowed spelling of model names and versions (rule 5).

Both appear in URLs, container names and the OpenAI `model` field, so they are limited to
characters that are safe in all of them. The first character must be a letter or number, so
values like `..` or `-x` can never be read as a path or a command-line option.
"""

import re
from typing import Annotated

from pydantic import AfterValidator

ALLOWED = "small letters, numbers, '.', '-' and '_', starting with a letter or number"
MODEL_NAME_MAX = 64
VERSION_MAX = 32

_NAME_RE = re.compile(rf"^[a-z0-9][a-z0-9._-]{{0,{MODEL_NAME_MAX - 1}}}$")
_VERSION_RE = re.compile(rf"^[a-z0-9][a-z0-9._-]{{0,{VERSION_MAX - 1}}}$")


def _checker(kind: str, pattern: re.Pattern[str], max_length: int):
    def check(value: str) -> str:
        if not pattern.match(value):
            raise ValueError(f"a {kind} may use {ALLOWED}, up to {max_length} characters")
        return value

    return check


def is_model_name(value: str) -> bool:
    return bool(_NAME_RE.match(value))


def is_version(value: str) -> bool:
    return bool(_VERSION_RE.match(value))


ModelName = Annotated[str, AfterValidator(_checker("model name", _NAME_RE, MODEL_NAME_MAX))]
Version = Annotated[str, AfterValidator(_checker("version", _VERSION_RE, VERSION_MAX))]


def model_ref(name: str, version: str) -> str:
    """How users write one model version everywhere: `qwen3-0.6b:1`."""
    return f"{name}:{version}"
