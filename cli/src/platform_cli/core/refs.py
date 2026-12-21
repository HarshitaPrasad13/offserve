"""Parsing `<name>:<version>`, the way every command names one model version."""

from urllib.parse import quote

from platform_cli.core.client import fail

EXAMPLE = "qwen3-0.6b:1"


def parse_ref(ref: str) -> tuple[str, str]:
    name, separator, version = ref.partition(":")
    if not separator or not name or not version:
        fail(f"give the model as <name>:<version>, for example {EXAMPLE}")
    return name, version


def escaped(value: str) -> str:
    """One URL path piece, escaped so a strange name cannot change the URL."""
    return quote(value, safe="")
