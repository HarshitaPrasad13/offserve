"""deploy, undeploy, status and logs: the daily commands for running models."""

from typing import Annotated, Any

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.durations import format_duration, parse_duration, since
from platform_cli.core.output import print_table
from platform_cli.core.refs import escaped, parse_ref
from platform_cli.features.deployments import waiting

Ref = Annotated[str, typer.Argument(metavar="NAME:VERSION", help="For example qwen3-0.6b:1.")]
DEFAULT_TIMEOUT = "15m"
DEFAULT_LOG_LINES = 100
# Exit code for "stopped by Ctrl+C", as shells use it.
INTERRUPTED_EXIT_CODE = 130


def _deployment_path(name: str, version: str) -> str:
    return f"/admin/deployments/{escaped(name)}/{escaped(version)}"


def _fetcher(name: str, version: str):
    return lambda: call("GET", _deployment_path(name, version))


def _parse_timeout(value: str) -> float:
    try:
        return parse_duration(value)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None


def deploy(
    ref: Ref,
    max_model_len: Annotated[
        int | None,
        typer.Option(
            min=1,
            help="Longest prompt plus answer, in tokens. "
            "Default: 2048, or the model's maximum if smaller.",
        ),
    ] = None,
    gpu_share: Annotated[
        float | None,
        typer.Option(min=0.01, max=1.0, help="Share of GPU memory for this model. Default: 0.6."),
    ] = None,
    wait: Annotated[bool, typer.Option("--wait", help="Return only when the model is ready.")] = (
        False
    ),
    timeout: Annotated[
        str, typer.Option(help="With --wait: how long to wait, like 90s, 15m or 1h.")
    ] = DEFAULT_TIMEOUT,
) -> None:
    """Start a registered model. Checks first that it fits in memory."""
    name, version = parse_ref(ref)
    timeout_seconds = _parse_timeout(timeout)
    body: dict[str, Any] = {"name": name, "version": version}
    if max_model_len is not None:
        body["max_model_len"] = max_model_len
    if gpu_share is not None:
        body["gpu_share"] = gpu_share

    result = call("POST", "/admin/deployments", json=body)
    state = result["deployment"]["state"]
    if result["created"]:
        typer.echo(f"deploying {ref} (state: {state})", err=wait)
    else:
        typer.echo(f"{ref} is already deployed (state: {state})", err=wait)
    if wait:
        _wait_until_ready(name, version, ref, timeout_seconds)


def _wait_until_ready(name: str, version: str, ref: str, timeout_seconds: float) -> None:
    try:
        result = waiting.wait_for_state(
            _fetcher(name, version),
            {"ready", "failed"},
            timeout_seconds,
            on_change=lambda state: typer.echo(f"  {state}", err=True),
        )
    except KeyboardInterrupt:
        typer.echo(
            f"stopped waiting; {ref} keeps starting in the background. Check: platform status",
            err=True,
        )
        raise typer.Exit(INTERRUPTED_EXIT_CODE) from None

    deployment = result.deployment
    if result.timed_out:
        fail(
            f"still {deployment['state']} after {format_duration(timeout_seconds)}; it keeps "
            "starting in the background. Check: platform status"
        )
    if deployment["state"] == "failed":
        typer.echo(f"error: {ref} failed: {deployment['reason']}", err=True)
        if deployment.get("saved_logs"):
            typer.echo("last log lines:", err=True)
            typer.echo(deployment["saved_logs"], err=True)
        raise typer.Exit(1)
    typer.echo(f"{ref} is ready")


def undeploy(
    ref: Ref,
    wait: Annotated[bool, typer.Option("--wait", help="Return only when it has stopped.")] = False,
) -> None:
    """Stop a deployed model. A model that is serving first gets no new requests and lets the
    answers in progress finish (draining), for at most the control plane's drain time limit."""
    name, version = parse_ref(ref)
    result = call("POST", _deployment_path(name, version) + "/undeploy")
    if result["already_stopped"]:
        typer.echo(f"{ref} is already stopped")
        return
    if result["deployment"]["state"] == "draining":
        limit = f"{result['drain_timeout_seconds']:g}"
        message = f"draining {ref}; running answers may finish first (at most {limit} s)"
    else:
        message = f"stopping {ref}"
    typer.echo(message, err=wait)
    if wait:
        waiting.wait_for_state(
            _fetcher(name, version), {"stopped"}, float("inf"), on_change=lambda _: None
        )
        typer.echo(f"{ref} is stopped")


def status(
    ref: Annotated[
        str | None,
        typer.Argument(metavar="[NAME:VERSION]", help="Show one deployment in full."),
    ] = None,
) -> None:
    """Show every deployment and its state, or one deployment in full."""
    if ref is None:
        _print_all()
        return
    name, version = parse_ref(ref)
    deployment = call("GET", _deployment_path(name, version))
    for label, value in (
        ("engine", deployment["engine"]),
        ("state", f"{deployment['state']} (for {since(deployment['state_changed_at'])})"),
        ("max length", f"{deployment['max_model_len']} tokens"),
        ("GPU share", _share(deployment)),
        ("restarts", deployment["restarts"]),
        ("reason", deployment["reason"] or "-"),
    ):
        typer.echo(f"{label + ':':<12}{value}")
    if deployment["state"] == "failed" and deployment.get("saved_logs"):
        typer.echo("last log lines:")
        typer.echo(deployment["saved_logs"])


def _print_all() -> None:
    items = call("GET", "/admin/deployments")["data"]
    print_table(
        ("MODEL", "VERSION", "ENGINE", "STATE", "TRAFFIC", "RESTARTS", "SINCE", "REASON"),
        [
            (
                item["name"],
                item["version"],
                item["engine"],
                item["state"],
                _traffic(item),
                str(item["restarts"]),
                since(item["state_changed_at"]),
                (item["reason"] or "-") if item["state"] == "failed" else "-",
            )
            for item in items
        ],
    )


def _traffic(item: dict[str, Any]) -> str:
    """Its percent of the model's chats when a traffic split names it, otherwise '-'."""
    percent = item.get("traffic_percent")
    return "-" if percent is None else f"{percent}%"


def _share(deployment: dict[str, Any]) -> str:
    share = deployment["gpu_share"]
    return "- (runs on the CPU)" if share is None else f"{share:g}"


def logs(
    ref: Ref,
    tail: Annotated[
        int, typer.Option(min=1, max=10_000, help="How many of the last lines to show.")
    ] = DEFAULT_LOG_LINES,
) -> None:
    """Print the model server's last log lines."""
    name, version = parse_ref(ref)
    result = call("GET", _deployment_path(name, version) + "/logs", params={"tail": tail})
    if result["saved"]:
        typer.echo(f"(these lines were saved when {ref} failed; its container is gone)", err=True)
    elif not result["lines"]:
        typer.echo(f"{ref} is {result['state']}; it has no logs", err=True)
        return
    typer.echo(result["lines"].rstrip("\n"))


def register(app: typer.Typer) -> None:
    for command in (deploy, status, logs, undeploy):
        app.command()(command)
