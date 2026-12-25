from typing import Annotated, Any
from urllib.parse import quote

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.output import print_table, short_time

app = typer.Typer(
    help="Manage teams. Every API key belongs to a team, and a team's keys share its rate limit.",
    no_args_is_help=True,
)

TeamName = Annotated[
    str, typer.Argument(metavar="NAME", help="Team name: small letters, numbers, - and _.")
]
Burst = Annotated[
    int | None,
    typer.Option(min=1, help="How many requests the team can send at once (bucket size)."),
]
RefillPerSecond = Annotated[
    float | None,
    typer.Option(help="How many requests per second are added back to the bucket."),
]


def _limits(burst: int | None, refill_per_second: float | None) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if burst is not None:
        body["burst"] = burst
    if refill_per_second is not None:
        body["refill_per_second"] = refill_per_second
    return body


def _describe(team: dict[str, Any]) -> str:
    return f"burst {team['burst']}, refill {team['refill_per_second']:g}/s"


@app.command()
def create(
    name: TeamName,
    burst: Burst = None,
    refill_per_second: RefillPerSecond = None,
) -> None:
    """Create a team. Limits you leave out use the defaults (burst 20, refill 2/s, unless
    CONTROLPLANE_DEFAULT_BURST or _REFILL_PER_SECOND in .env change them)."""
    team = call("POST", "/admin/teams", json={"name": name, **_limits(burst, refill_per_second)})
    typer.echo(f"created team {team['name']} ({_describe(team)})")


@app.command("list")
def list_teams() -> None:
    """List teams with their rate limits and number of active keys."""
    items = call("GET", "/admin/teams")["data"]
    print_table(
        ("NAME", "BURST", "REFILL/S", "ACTIVE KEYS", "CREATED"),
        [
            (
                item["name"],
                str(item["burst"]),
                f"{item['refill_per_second']:g}",
                str(item["active_keys"]),
                short_time(item["created_at"]),
            )
            for item in items
        ],
    )


@app.command()
def update(
    name: TeamName,
    burst: Burst = None,
    refill_per_second: RefillPerSecond = None,
) -> None:
    """Change a team's rate limit. The gateway uses the new limit within about 5 seconds."""
    body = _limits(burst, refill_per_second)
    if not body:
        fail("nothing to change: give --burst, --refill-per-second, or both")
    team = call("PATCH", f"/admin/teams/{quote(name, safe='')}", json=body)
    typer.echo(f"updated team {team['name']} ({_describe(team)})")
