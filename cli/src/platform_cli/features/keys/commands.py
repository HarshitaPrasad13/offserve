from typing import Annotated, Any
from urllib.parse import quote

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.output import print_table, short_time

app = typer.Typer(
    help="Manage API keys. A key belongs to a team; create the team first.",
    no_args_is_help=True,
)


def _parse_models(value: str) -> list[str]:
    models = [m.strip() for m in value.split(",") if m.strip()]
    if not models:
        fail("--models must name at least one model")
    return models


@app.command()
def create(
    team: Annotated[str, typer.Option(help="The team that owns the key (it must exist).")],
    models: Annotated[
        str | None, typer.Option(help="Comma-separated model names (default: all models).")
    ] = None,
) -> None:
    """Create an API key. Prints only the key on stdout."""
    body: dict[str, Any] = {"team": team}
    if models is not None:
        body["allowed_models"] = _parse_models(models)

    key = call("POST", "/admin/keys", json=body)

    typer.echo(key["key"])
    typer.echo(f"id:     {key['id']}", err=True)
    typer.echo(f"team:   {key['team']}", err=True)
    typer.echo(f"models: {','.join(key['allowed_models'])}", err=True)
    typer.echo("Store this key now: it will not be shown again.", err=True)


@app.command("list")
def list_keys() -> None:
    """List API keys (newest first)."""
    items = call("GET", "/admin/keys")["data"]
    print_table(
        ("ID", "PREFIX", "TEAM", "MODELS", "CREATED", "REVOKED"),
        [
            (
                item["id"],
                item["prefix"],
                item["team"],
                ",".join(item["allowed_models"]),
                short_time(item["created_at"]),
                short_time(item["revoked_at"]),
            )
            for item in items
        ],
    )


@app.command()
def revoke(key_id: Annotated[str, typer.Argument(metavar="ID", help="Key id.")]) -> None:
    """Revoke an API key."""
    key = call("POST", f"/admin/keys/{quote(key_id, safe='')}/revoke")
    typer.echo(f"revoked {key['id']} ({key['prefix']}, team {key['team']})")
