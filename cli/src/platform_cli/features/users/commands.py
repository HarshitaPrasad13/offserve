"""Logging in, and managing the people who may use the platform."""

from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

import typer

from platform_cli.core import client
from platform_cli.core.client import call, fail
from platform_cli.core.config import (
    CliError,
    Settings,
    delete_login,
    login_url,
    save_login,
    setup_settings,
)
from platform_cli.core.output import print_table, short_time
from platform_cli.core.passwords import PasswordStdin, read_password, read_username

users_app = typer.Typer(
    help="Manage the people who may use this CLI. Only for admins.", no_args_is_help=True
)
admin_app = typer.Typer(help="Set up the platform's first admin.", no_args_is_help=True)

UserName = Annotated[str, typer.Argument(metavar="NAME", help="The username.")]
OwnName = Annotated[
    str | None, typer.Argument(metavar="[NAME]", help="Your username (asked for if left out).")
]


def register(app: typer.Typer) -> None:
    app.add_typer(users_app, name="users")
    app.command()(login)
    app.command()(logout)
    app.command()(passwd)
    app.add_typer(admin_app, name="admin")


AdminTokenFile = Annotated[
    Path | None,
    typer.Option(
        "--admin-token-file",
        metavar="FILE",
        help="The file with the admin token (secrets/admin_token). "
        "Without it, PLATFORM_ADMIN_TOKEN is used.",
    ),
]


@admin_app.command()
def init(
    name: OwnName = None,
    password_stdin: PasswordStdin = False,
    admin_token_file: AdminTokenFile = None,
) -> None:
    """Create the first admin. Works once; needs the admin token (--admin-token-file)."""
    try:
        settings = setup_settings(admin_token_file)
    except CliError as exc:
        fail(str(exc))
    username = read_username(name, password_stdin)
    body = {"username": username, "password": read_password(password_stdin, new=True)}
    user = call("POST", "/admin/init", json=body, settings=settings)
    typer.echo(f"created the first admin, {user['username']}; now run: platform login")


def login(name: OwnName = None, password_stdin: PasswordStdin = False) -> None:
    """Log in for 12 hours."""
    url = login_url()
    username = read_username(name, password_stdin)
    body = {"username": username, "password": read_password(password_stdin, new=False)}
    session = call("POST", "/admin/login", json=body, settings=Settings(url=url))
    try:
        save_login(url, session["token"], session["username"])
    except CliError as exc:
        fail(str(exc))
    until = short_time(session["expires_at"])
    typer.echo(f"logged in as {session['username']} ({session['role']}) until {until} UTC")


def logout() -> None:
    """End this login, here and on the control plane."""
    try:
        client.api_request("POST", "/admin/logout")
    except CliError as exc:
        # 401: the login had already ended on the control plane, so only the file is left.
        if not str(exc).startswith("request failed (401)"):
            fail(str(exc))
    delete_login()
    typer.echo("logged out")


def passwd(password_stdin: PasswordStdin = False) -> None:
    """Change your own password. Your other logins end; this one stays."""
    body = {"password": read_password(password_stdin, new=True)}
    user = call("POST", "/admin/passwd", json=body)
    typer.echo(f"changed the password of {user['username']}; other logins have ended")


def _describe(user: dict[str, Any]) -> str:
    return f"{user['role']}, team {user['team']}" if user["team"] else user["role"]


@users_app.command()
def create(
    name: UserName,
    role: Annotated[str, typer.Option(help="admin, deployer or user.")],
    team: Annotated[
        str | None, typer.Option(help="The deployer's team (needed for deployers only).")
    ] = None,
    password_stdin: PasswordStdin = False,
) -> None:
    """Create a user with a first password, which they can change with `platform passwd`."""
    body = {"username": name, "role": role}
    if team is not None:
        body["team"] = team
    body["password"] = read_password(password_stdin, new=True)
    user = call("POST", "/admin/users", json=body)
    typer.echo(f"created user {user['username']} ({_describe(user)})")


@users_app.command("list")
def list_users() -> None:
    """List users with their role, team and state."""
    items = call("GET", "/admin/users")["data"]
    print_table(
        ("NAME", "ROLE", "TEAM", "STATE", "CREATED"),
        [
            (
                item["username"],
                item["role"],
                item["team"] or "-",
                "disabled" if item["disabled"] else "active",
                short_time(item["created_at"]),
            )
            for item in items
        ],
    )


@users_app.command()
def disable(name: UserName) -> None:
    """Stop a user from logging in, and end their logins at once."""
    user = call("POST", f"/admin/users/{quote(name, safe='')}/disable")
    typer.echo(f"disabled user {user['username']}; their logins have ended")


@users_app.command()
def enable(name: UserName) -> None:
    """Let a disabled user log in again."""
    user = call("POST", f"/admin/users/{quote(name, safe='')}/enable")
    typer.echo(f"enabled user {user['username']}")


@users_app.command("reset-password")
def reset_password(name: UserName, password_stdin: PasswordStdin = False) -> None:
    """Give a user a new password. Their logins end."""
    body = {"password": read_password(password_stdin, new=True)}
    user = call("POST", f"/admin/users/{quote(name, safe='')}/reset-password", json=body)
    typer.echo(f"set a new password for {user['username']}; their logins have ended")
