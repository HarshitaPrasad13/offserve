"""Shared test helpers (not fixtures): test servers, request bodies, assertions."""

import socket
import threading
import time

import httpx
import uvicorn

from fakes.keys import MODEL


class ServerThread:
    """Runs an ASGI app on a real localhost port in a background thread."""

    def __init__(self, app) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        config = uvicorn.Config(app, log_level="warning", lifespan="on")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=lambda: self.server.run(sockets=[self.sock]), daemon=True
        )

    def __enter__(self) -> "ServerThread":
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.01)
        return self

    def __exit__(self, *exc) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


def unused_url() -> str:
    """A localhost URL where nothing is listening."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}"


CHAT = "/v1/chat/completions"


BODY = {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]}


def chat_body(**extra) -> dict:
    return {"model": MODEL, "messages": [{"role": "user", "content": "hi"}]} | extra


def assert_error(resp, status: int, code: str, type_: str) -> None:
    assert resp.status_code == status, resp.text
    error = resp.json()["error"]
    assert error["code"] == code
    assert error["type"] == type_
    assert isinstance(error["message"], str)
    assert resp.headers["x-request-id"]


def stream_body(**extra) -> dict:
    return {"model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": True} | extra


def events(resp: httpx.Response) -> list[str]:
    return [line[len("data: ") :] for line in resp.text.splitlines() if line.startswith("data: ")]
