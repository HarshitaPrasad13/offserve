"""Reading a password: from a hidden prompt or from stdin, never from the command line."""

import sys
from typing import Annotated

import typer

from platform_cli.core.client import fail

PasswordStdin = Annotated[
    bool,
    typer.Option("--password-stdin", help="Read the password from stdin instead of asking."),
]


def read_password(from_stdin: bool, *, new: bool) -> str:
    """A new password is asked for twice, to catch typing mistakes."""
    if not from_stdin:
        label = "New password (15 to 128 characters)" if new else "Password"
        return typer.prompt(label, hide_input=True, confirmation_prompt=new, err=True)
    password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        fail("no password on stdin")
    return password


def read_username(username: str | None, password_from_stdin: bool) -> str:
    if username:
        return username
    if password_from_stdin:
        fail("give the username on the command line when you use --password-stdin")
    return typer.prompt("Username", err=True)
