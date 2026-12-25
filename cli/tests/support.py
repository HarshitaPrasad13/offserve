"""Shared test helpers (not fixtures)."""

import json
from pathlib import Path

import httpx
from typer.testing import CliRunner

TOKEN = "t" * 40

runner = CliRunner()


def save_login(config_home: Path, url: str, token: str = TOKEN) -> Path:
    """The login file as `platform login` leaves it."""
    path = config_home / "offserve" / "credentials.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"url": url, "token": token, "username": "asha"}))
    path.chmod(0o600)
    return path


class FakeControlPlane:
    """Answers the CLI's HTTP calls from a table of canned responses, and records the calls."""

    def __init__(self) -> None:
        self.responses: dict[tuple[str, str], httpx.Response] = {}
        # Answers given one after another (the last one repeats), for commands that poll.
        self.sequences: dict[tuple[str, str], list[httpx.Response]] = {}
        self.seen: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        route = (request.method, request.url.path)
        if route in self.sequences:
            queue = self.sequences[route]
            return queue.pop(0) if len(queue) > 1 else queue[0]
        not_found = httpx.Response(404, json={"detail": "Not Found"})
        return self.responses.get(route, not_found)
