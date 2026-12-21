from collections.abc import Sequence

import typer


def short_time(value: str | None) -> str:
    """'2026-11-07T10:00:00.123Z' -> '2026-11-07 10:00:00', and '-' for no value."""
    if not value:
        return "-"
    return value[:19].replace("T", " ")


def print_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    """Print rows as columns lined up under the header."""
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        cells = (cell.ljust(width) for cell, width in zip(row, widths, strict=True))
        typer.echo("  ".join(cells).rstrip())


def human_size(size_bytes: int) -> str:
    """Bytes in the largest fitting unit: `1.4 GB`, `512 KB` (1 GB = 1024**3 bytes)."""
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def human_count(count: int) -> str:
    """Parameter counts as people say them: `596M`, `7.6B`."""
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if count >= limit:
            return f"{count / limit:.3g}{suffix}"
    return str(count)
