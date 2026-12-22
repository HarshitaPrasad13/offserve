from typing import Annotated, Any

import typer

from platform_cli.core.client import NO_READ_TIMEOUT, call
from platform_cli.core.output import human_count, human_size, print_table, short_time
from platform_cli.core.refs import escaped, parse_ref

app = typer.Typer(
    help=(
        "Register and manage models. Put the files in your models folder first, then register "
        "them with `platform model add`."
    ),
    no_args_is_help=True,
)

Ref = Annotated[str, typer.Argument(metavar="NAME:VERSION", help="For example qwen3-0.6b:1.")]
DEVICE_FOR_ENGINE = {"vllm": "GPU", "llamacpp": "CPU"}


def _versions_path(name: str, version: str) -> str:
    return f"/admin/models/{escaped(name)}/versions/{escaped(version)}"


@app.command()
def add(
    path: Annotated[
        str,
        typer.Argument(
            help="Where the model is, inside the models folder: a folder with config.json and "
            ".safetensors files, or a .gguf file. For example qwen3-0.6b."
        ),
    ],
    name: Annotated[str, typer.Option(help="Model name, used in requests. Example: qwen3-0.6b")],
    version: Annotated[str, typer.Option(help="Version of this model. Example: 1")],
    license: Annotated[
        str | None,
        typer.Option(help="Licence, for example apache-2.0. Needed for a new model name."),
    ] = None,
    description: Annotated[str | None, typer.Option(help="A short description.")] = None,
) -> None:
    """Register a model that is already in the models folder. Reads and hashes its files."""
    body: dict[str, Any] = {"path": path, "name": name, "version": version}
    if license is not None:
        body["license"] = license
    if description is not None:
        body["description"] = description

    typer.echo("Reading and hashing files (this can take a minute for big models)...", err=True)
    found = call("POST", "/admin/models", json=body, timeout=NO_READ_TIMEOUT)

    typer.echo(f"registered {found['name']}:{found['version']}")
    _print_summary(found)


@app.command("list")
def list_models() -> None:
    """List registered models, one row per version."""
    items = call("GET", "/admin/models")["data"]
    print_table(
        ("NAME", "VERSION", "FORMAT", "ENGINE", "SIZE", "LICENSE", "ADDED"),
        [
            (
                item["name"],
                item["version"],
                item["format"],
                item["engine"],
                human_size(item["size_bytes"]),
                item["license"],
                short_time(item["created_at"]),
            )
            for item in items
        ],
    )


@app.command()
def show(ref: Ref) -> None:
    """Show every detail of one model version, including its files and their hashes."""
    name, version = parse_ref(ref)
    found = call("GET", _versions_path(name, version))

    typer.echo(f"{found['name']}:{found['version']}")
    _print_summary(found)
    for label, value in (
        ("license", found["license"]),
        ("description", found["description"] or "-"),
        ("path", found["path"]),
        ("quantization", found["quantization"]),
        ("layers", found["num_layers"]),
        ("KV heads", found["num_kv_heads"]),
        ("head size", found["head_dim"]),
        ("added", f"{short_time(found['created_at'])} by {found['added_by']}"),
        ("deployed", found["deployment"]["state"] if found["deployment"] else "no"),
        ("eval score", _eval_score(found.get("eval_score"))),
    ):
        typer.echo(f"  {label + ':':<14}{value}")
    typer.echo("  files:")
    for file in found["files"]:
        typer.echo(f"    {file['sha256']}  {file['path']} ({human_size(file['size_bytes'])})")


@app.command()
def verify(ref: Ref) -> None:
    """Hash the files again and check that none changed. Exit code 1 if any did."""
    name, version = parse_ref(ref)
    typer.echo("Hashing files again (this can take a minute for big models)...", err=True)
    result = call("POST", _versions_path(name, version) + "/verify", timeout=NO_READ_TIMEOUT)
    if result["ok"]:
        typer.echo("ok: all files match")
        return
    for problem in result["problems"]:
        typer.echo(f"{problem['problem']}: {problem['file']}")
    raise typer.Exit(1)


@app.command()
def delete(ref: Ref) -> None:
    """Remove a version from the registry. The files in the models folder are never touched."""
    name, version = parse_ref(ref)
    call("DELETE", _versions_path(name, version))
    typer.echo(
        f"deleted {name}:{version} from the registry (files in the models folder were not touched)"
    )


def _print_summary(found: dict[str, Any]) -> None:
    device = DEVICE_FOR_ENGINE.get(found["engine"], found["engine"])
    for label, value in (
        ("format", f"{found['format']} (runs on {found['engine']}, {device})"),
        ("size", human_size(found["size_bytes"])),
        ("parameters", human_count(found["parameter_count"])),
        ("max context", f"{found['max_context']} tokens"),
        ("sha256", found["sha256"]),
    ):
        typer.echo(f"  {label + ':':<14}{value}")


def _eval_score(score: dict[str, Any] | None) -> str:
    """The latest finished eval run, as `85.0 (general v1, 2026-12-22 19:50)`, or `-`."""
    if not score:
        return "-"
    when = short_time(score["finished_at"])[:16]
    return f"{score['score']:.1f} ({score['dataset']} v{score['dataset_version']}, {when})"
