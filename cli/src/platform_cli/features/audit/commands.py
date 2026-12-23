"""Reading the audit log: who did what, and whether anything was changed afterwards."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.durations import parse_duration
from platform_cli.core.output import print_table, short_time

app = typer.Typer(
    help="Read the audit log of admin actions. Only for admins.", no_args_is_help=True
)


@app.command("list")
def list_entries(
    user: Annotated[str | None, typer.Option(help="Only this user's actions.")] = None,
    action: Annotated[str | None, typer.Option(help="Only this action, e.g. deploy.")] = None,
    since: Annotated[
        str | None, typer.Option(help="Only the last 90s, 15m, 1h ... (default: all).")
    ] = None,
    limit: Annotated[int, typer.Option(min=1, max=1000, help="At most this many.")] = 50,
) -> None:
    """Show audit entries, newest first."""
    params: dict[str, Any] = {"limit": limit}
    if user is not None:
        params["user"] = user
    if action is not None:
        params["action"] = action
    if since is not None:
        try:
            seconds = parse_duration(since)
        except ValueError as exc:
            fail(str(exc))
        params["since"] = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
    items = call("GET", "/admin/audit", params=params)["data"]
    print_table(
        ("TIME", "USER", "ACTION", "TARGET", "RESULT"),
        [
            (short_time(i["at"]), i["username"], i["action"], i["target"], i["result"])
            for i in items
        ],
    )


@app.command()
def verify() -> None:
    """Check that no entry was changed or removed since it was written. Exit 1 if one was."""
    result = call("GET", "/admin/audit/verify")
    if result["intact"]:
        typer.echo(
            f"ok: {result['entries']} entries, chain intact, last hash {result['last_hash']}"
        )
        return
    when = short_time(result["broken_at_time"])
    typer.echo(f"broken at entry #{result['broken_at']} ({when}): changed or removed")
    raise typer.Exit(1)
