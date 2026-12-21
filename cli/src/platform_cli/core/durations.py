"""Durations as people type and read them: `90s`, `15m`, `1h 5m`."""

import re
from datetime import UTC, datetime

_DURATION_RE = re.compile(r"^(\d+)([smh]?)$")
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_duration(text: str) -> float:
    """`90` or `90s`, `15m`, `1h` -> seconds. Raises ValueError for anything else."""
    match = _DURATION_RE.match(text.strip())
    if not match or int(match.group(1)) == 0:
        raise ValueError(f"'{text}' is not a duration like 90s, 15m or 1h")
    return int(match.group(1)) * _UNIT_SECONDS[match.group(2)]


def format_duration(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m {secs}s" if secs else f"{minutes}m"
    return f"{secs}s"


def since(timestamp: str, now: datetime | None = None) -> str:
    """How long ago an ISO timestamp from the control plane was."""
    then = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return format_duration(((now or datetime.now(UTC)) - then).total_seconds())
