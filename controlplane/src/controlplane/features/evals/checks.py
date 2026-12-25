"""Whether an answer passes its case's check (eval rules 3 to 7)."""

import json
import re
from typing import Any

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE = re.compile(r"^```[a-zA-Z]*\s*(.*?)\s*```$", re.DOTALL)


def passes(check: str, expected: Any, answer: str) -> bool:
    text = _THINK.sub("", answer).strip()
    if check == "exact":
        return _without_final_period(text).casefold() == expected.casefold()
    if check == "contains":
        return expected.casefold() in text.casefold()
    if check == "regex":
        return re.search(expected, text) is not None
    if check == "json":
        return _json_matches(text, expected)
    raise ValueError(f"unknown check {check!r}")


def _without_final_period(text: str) -> str:
    return text[:-1] if text.endswith(".") else text


def _json_matches(text: str, expected: dict[str, Any]) -> bool:
    fenced = _FENCE.match(text)
    try:
        found = json.loads(fenced.group(1) if fenced else text)
    except json.JSONDecodeError:
        return False
    return isinstance(found, dict) and all(
        key in found and _same(found[key], value) for key, value in expected.items()
    )


def _same(found: Any, wanted: Any) -> bool:
    # 1 == True in Python; a JSON answer must match the type too.
    return type(found) is type(wanted) and found == wanted
