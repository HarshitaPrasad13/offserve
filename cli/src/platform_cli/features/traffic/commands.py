"""`platform traffic set/show/clear`: which share of a model name's chats each version gets."""

from typing import Annotated, Any

import typer

from platform_cli.core.client import call
from platform_cli.core.output import print_table
from platform_cli.core.refs import escaped, parse_ref

app = typer.Typer(
    help=(
        "Split a model's chats between two of its versions, for example 10% to a new version "
        "and 90% to the old one. The gateway follows a change within about 2 seconds."
    ),
    no_args_is_help=True,
)

Name = Annotated[str, typer.Argument(metavar="NAME", help="The model name, like qwen3-0.6b.")]


def _path(name: str) -> str:
    return f"/admin/traffic/{escaped(name)}"


@app.command("set")
def set_split(
    ref: Annotated[
        str,
        typer.Argument(metavar="NAME:VERSION", help="The version that gets PERCENT, like m:2."),
    ],
    percent: Annotated[
        int, typer.Argument(min=0, max=100, help="Whole percent of the chats, 0 to 100.")
    ],
    rest: Annotated[
        str, typer.Option("--rest", metavar="VERSION", help="The version that gets the rest.")
    ],
) -> None:
    """Send PERCENT of NAME's chats to VERSION and the rest to the --rest version.

    Both versions must be ready. If one of them stops serving, the other gets all the chats.
    """
    name, version = parse_ref(ref)
    result = call("PUT", _path(name), json={"version": version, "percent": percent, "rest": rest})
    chosen, other = result["split"]
    typer.echo(
        f"{name}: {chosen['percent']}% to version {chosen['version']}, "
        f"{other['percent']}% to version {other['version']}"
    )


@app.command()
def show(name: Name) -> None:
    """Show the split of a model's chats, with each version's state."""
    result: dict[str, Any] = call("GET", _path(name))
    if result["split"] is None:
        typer.echo(f"{name}: no split; chats go to the least busy ready version")
        return
    print_table(
        ("VERSION", "PERCENT", "STATE"),
        [(s["version"], f"{s['percent']}%", s["state"]) for s in result["split"]],
    )


@app.command()
def clear(name: Name) -> None:
    """Remove the split: chats go to the least busy ready version again."""
    result = call("DELETE", _path(name))
    typer.echo(f"{name}: {'split removed' if result['removed'] else 'no split to remove'}")
