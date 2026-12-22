"""Golden datasets: `<evals folder>/<name>/v<N>.jsonl`, one case per line (eval rules 1, 2, 9).

A dataset version never changes once used: the SHA-256 of the file is stored with every run,
so a changed file can be noticed and refused (eval rule 8)."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from controlplane.features.evals import errors

DEFAULT_DATASET = "general"
CHECKS = ("exact", "contains", "regex", "json")
MAX_TOKENS_LIMIT = 256
_VERSION_FILE = re.compile(r"^v([1-9][0-9]*)\.jsonl$")
REQUIRED_FIELDS = ("id", "messages", "check", "expected")


@dataclass(frozen=True)
class Case:
    id: str
    messages: list[dict[str, str]]
    check: str
    expected: Any
    max_tokens: int | None


@dataclass(frozen=True)
class Dataset:
    name: str
    version: int
    sha256: str
    cases: list[Case]


def load(evals_dir: str, spec: str | None) -> Dataset:
    """`spec` is `name` (its newest version), `name:version`, or None for `general`."""
    name, _, wanted = (spec or DEFAULT_DATASET).partition(":")
    folder = Path(evals_dir) / name
    version = int(wanted) if wanted else _newest_version(folder, name)
    path = folder / f"v{version}.jsonl"
    if not path.is_file():
        raise errors.DatasetNotFound(name, version)
    raw = path.read_bytes()
    return Dataset(name, version, hashlib.sha256(raw).hexdigest(), _parse(raw, name, version))


def _newest_version(folder: Path, name: str) -> int:
    versions = [
        int(match.group(1))
        for file in (folder.iterdir() if folder.is_dir() else [])
        if (match := _VERSION_FILE.match(file.name))
    ]
    if not versions:
        raise errors.DatasetNotFound(name, None)
    return max(versions)


def _parse(raw: bytes, name: str, version: int) -> list[Case]:
    cases: list[Case] = []
    seen: set[str] = set()
    for number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = _parse_case(line, seen)
        except ValueError as exc:
            raise errors.DatasetInvalid(name, version, str(exc), number) from None
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise errors.DatasetInvalid(name, version, "has no cases")
    return cases


def _parse_case(line: str, seen: set[str]) -> Case:
    try:
        item = json.loads(line)
    except json.JSONDecodeError:
        raise ValueError("not valid JSON") from None
    if not isinstance(item, dict):
        raise ValueError("not a JSON object")
    for field in REQUIRED_FIELDS:
        if field not in item:
            raise ValueError(f"missing field '{field}'")

    case_id, messages, check, expected = (item[f] for f in REQUIRED_FIELDS)
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("id must be a non-empty string")
    if case_id in seen:
        raise ValueError(f"duplicate id '{case_id}'")
    if not _valid_messages(messages):
        raise ValueError("messages must be a list of objects with a role and a content")
    if check not in CHECKS:
        raise ValueError(f"unknown check '{check}' (use exact, contains, regex or json)")
    _check_expected(check, expected)
    max_tokens = item.get("max_tokens")
    if max_tokens is not None and (
        not isinstance(max_tokens, int)
        or isinstance(max_tokens, bool)
        or not 1 <= max_tokens <= MAX_TOKENS_LIMIT
    ):
        raise ValueError(f"max_tokens must be between 1 and {MAX_TOKENS_LIMIT}")
    return Case(case_id, messages, check, expected, max_tokens)


def _valid_messages(messages: Any) -> bool:
    return (
        isinstance(messages, list)
        and bool(messages)
        and all(
            isinstance(m, dict)
            and isinstance(m.get("role"), str)
            and isinstance(m.get("content"), str)
            for m in messages
        )
    )


def _check_expected(check: str, expected: Any) -> None:
    if check == "json":
        if not isinstance(expected, dict):
            raise ValueError("a json check needs expected to be a JSON object")
        return
    if not isinstance(expected, str):
        raise ValueError(f"an {check} check needs expected to be a string")
    if check == "regex":
        try:
            re.compile(expected)
        except re.error:
            raise ValueError("expected is not a valid regular expression") from None
