"""`platform rollout`, `platform rollout status` and `platform rollback`: move a model's chats
to a new version in steps, and go back with one command (Phase 4 step 4)."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.durations import format_duration, parse_duration
from platform_cli.core.output import print_table
from platform_cli.core.refs import escaped, parse_ref

ROLLOUTS = "/admin/rollouts"
POLL_SECONDS = 2.0
MIN_STEP_SECONDS, MAX_STEP_SECONDS = 10, 24 * 3600
# Exit code for "stopped by Ctrl+C", as shells use it.
INTERRUPTED_EXIT_CODE = 130
ENDED = {"complete", "rolled_back"}

# Swapped by tests, so waiting takes no real time.
sleep: Callable[[float], None] = time.sleep


def _step_seconds(value: str) -> int:
    try:
        seconds = int(parse_duration(value))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    if not MIN_STEP_SECONDS <= seconds <= MAX_STEP_SECONDS:
        raise typer.BadParameter("the step time must be from 10s to 24h")
    return seconds


def rollout(
    target: Annotated[
        str,
        typer.Argument(
            metavar="NAME:VERSION | status",
            help="The new version, like qwen3-0.6b:2; or 'status' to show rollouts.",
        ),
    ],
    name: Annotated[
        str | None,
        typer.Argument(metavar="[NAME]", help="With 'status': show only this model."),
    ] = None,
    canary: Annotated[
        int, typer.Option(min=1, max=99, help="First share of the chats for the new version.")
    ] = 10,
    then: Annotated[
        int, typer.Option(min=1, max=99, help="Second share; above --canary, below 100.")
    ] = 50,
    step_time: Annotated[
        str, typer.Option(help="Time at each share before the next, like 30s or 10m.")
    ] = "10m",
    wait: Annotated[bool, typer.Option("--wait", help="Follow the rollout until it ends.")] = False,
) -> None:
    """Move a model's chats to a new version in steps: --canary %, then --then %, then 100%.
    At 100% the old version drains and stops. `platform rollout status` shows rollouts."""
    if target == "status":
        _status(name)
        return
    if then <= canary:
        raise typer.BadParameter("--then must be above --canary and below 100", param_hint="--then")
    seconds = _step_seconds(step_time)
    model, version = parse_ref(target)
    body = {
        "name": model,
        "version": version,
        "canary": canary,
        "then": then,
        "step_seconds": seconds,
    }
    started = call("POST", ROLLOUTS, json=body)
    typer.echo(
        f"rollout of {model} from version {started['old_version']} to version "
        f"{started['new_version']} started: {started['canary_percent']}%, then "
        f"{started['then_percent']}%, then 100%, {format_duration(started['step_seconds'])} "
        "per step",
        err=wait,
    )
    if wait:
        _follow(model)


def rollback(
    name: Annotated[str, typer.Argument(metavar="NAME", help="The model name.")],
) -> None:
    """Go back to the version before the latest rollout. During a rollout, all chats go to the
    old version at once and the new one drains. After a complete rollout, the old version is
    deployed again first."""
    result = call("POST", f"{ROLLOUTS}/{escaped(name)}/rollback")
    outcome = result["outcome"]
    if outcome == "already_rolling_back":
        typer.echo(f"{name} is already rolling back")
    elif outcome == "already_rolled_back":
        typer.echo(f"{name}'s latest rollout is already rolled back")
    else:
        typer.echo(f"rolling back {name} to version {result['rollout']['old_version']}")


def _status(name: str | None) -> None:
    params = {"model": name} if name else None
    items = call("GET", ROLLOUTS, params=params)["data"]
    print_table(
        ("MODEL", "FROM", "TO", "STATE", "TRAFFIC", "NEXT STEP", "REASON"),
        [
            (
                item["model"],
                item["old_version"],
                item["new_version"],
                item["state"],
                f"{item['traffic_percent']}%",
                _next_step(item["next_step_at"]),
                item["reason"] or "-",
            )
            for item in items
        ],
    )


def _next_step(timestamp: str | None) -> str:
    if not timestamp:
        return "-"
    at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return format_duration((at - datetime.now(UTC)).total_seconds())


def _follow(name: str) -> None:
    """Print each state or share change until the rollout ends (rule 16)."""
    last = None
    item: dict[str, Any] = {}
    try:
        while True:
            [item] = call("GET", ROLLOUTS, params={"model": name})["data"]
            shown = item["state"]
            if item["state"] in ("canary", "finishing"):
                shown += f" {item['traffic_percent']}%"
            if shown != last:
                typer.echo(f"  {shown}", err=True)
                last = shown
            if item["state"] in ENDED:
                break
            sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        typer.echo(
            "stopped following; the rollout continues. Check: platform rollout status", err=True
        )
        raise typer.Exit(INTERRUPTED_EXIT_CODE) from None
    if item["state"] == "rolled_back":
        fail(f"rollout of {name} was rolled back: {item['reason']}")
    typer.echo(f"rollout of {name} to version {item['new_version']} is complete")


def register(app: typer.Typer) -> None:
    app.command()(rollout)
    app.command()(rollback)
