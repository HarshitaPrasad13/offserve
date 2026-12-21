"""Shared test helpers (not fixtures)."""

import httpx
from typer.testing import CliRunner

TOKEN = "t" * 40

runner = CliRunner()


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
