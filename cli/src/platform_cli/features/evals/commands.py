"""`platform eval run` and `platform eval show`: score a deployed version on a golden dataset."""

from typing import Annotated, Any

import typer

from platform_cli.core.client import call, fail
from platform_cli.core.output import print_table, short_time
from platform_cli.core.refs import escaped, parse_ref
from platform_cli.features.deployments import waiting

app = typer.Typer(
    help=(
        "Score a deployed model version on a golden dataset (questions with answers that code "
        "can check). The cases go straight to that version, never through the gateway."
    ),
    no_args_is_help=True,
)

Ref = Annotated[str, typer.Argument(metavar="NAME:VERSION", help="For example qwen3-0.6b:1.")]
SHOWN_ANSWER_CHARACTERS = 60


@app.command()
def run(
    ref: Ref,
    dataset: Annotated[
        str | None,
        typer.Option(help="NAME:VERSION of the dataset, like general:1. Default: newest general."),
    ] = None,
    wait: Annotated[
        bool, typer.Option("--wait", help="Return only when the run has ended.")
    ] = False,
) -> None:
    """Start an eval run in the background."""
    name, version = parse_ref(ref)
    body: dict[str, Any] = {"name": name, "version": version}
    if dataset is not None:
        body["dataset"] = dataset
    started = call("POST", "/admin/evals", json=body)
    typer.echo(
        f"eval {started['id']} started on {ref} (dataset {_dataset(started)}, "
        f"{started['total']} cases)",
        err=wait,
    )
    if not wait:
        return
    result = waiting.wait_for_state(
        lambda: call("GET", f"/admin/evals/runs/{started['id']}"),
        {"finished", "failed"},
        float("inf"),
        on_change=lambda _: None,
    ).deployment
    if result["state"] == "failed":
        fail(f"eval {result['id']} failed: {result['reason']}")
    typer.echo(f"{ref} scored {_score(result)} on {_dataset(result)} in {_took(result)}")


@app.command()
def show(ref: Ref) -> None:
    """Show the latest eval run of a version, with the result of every case."""
    name, version = parse_ref(ref)
    found = call("GET", f"/admin/evals/{escaped(name)}/{escaped(version)}/latest")
    state = found["state"]
    if state == "running":
        state = f"running ({found['done']}/{found['total']} cases done)"
    for label, value in (
        ("eval run", found["id"]),
        ("model", f"{found['name']}:{found['version']}"),
        ("state", state),
        ("dataset", _dataset(found)),
        ("score", _score(found) if found["score"] is not None else "-"),
        ("started", short_time(found["started_at"])),
        ("took", _took(found) if found["duration_seconds"] is not None else "-"),
        ("reason", found["reason"] or "-"),
    ):
        typer.echo(f"{label + ':':<11}{value}")
    print_table(
        ("ID", "CHECK", "RESULT", "ANSWER"),
        [
            (c["id"], c["check"], "pass" if c["passed"] else "FAIL", _answer(c))
            for c in found["cases"]
        ],
    )


def _dataset(run: dict[str, Any]) -> str:
    return f"{run['dataset']} v{run['dataset_version']}"


def _score(run: dict[str, Any]) -> str:
    return f"{run['score']:.1f} ({run['passed']}/{run['total']})"


def _took(run: dict[str, Any]) -> str:
    return f"{round(run['duration_seconds'])} s"


def _answer(case: dict[str, Any]) -> str:
    if case["error"]:
        return f"error: {case['error']}"
    text = " ".join((case["answer"] or "").split("\n"))
    return text[:SHOWN_ANSWER_CHARACTERS]
