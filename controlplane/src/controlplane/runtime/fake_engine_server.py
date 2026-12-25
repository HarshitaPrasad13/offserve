"""The fake engine's model server (Phase 4 step 5, rules 23, 25 and 26). A test double for
rollouts, never a real model.

It runs inside python:3.12.16-slim-bookworm with only the standard library, started as
`python -c <this file> <file.fake.json> <port>`. It answers chats from the file's table of
answers (by the last user message, else "I don't know"), and fails every Nth chat with a 500,
where N = 100 / error_percent, so a run always fails the same chats.
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UNKNOWN = "I don't know"


class FakeModel:
    def __init__(self, path: str) -> None:
        with open(path) as f:
            content = json.load(f)
        self.answers = content.get("answers", {})
        percent = content.get("error_percent", 0)
        self.every = round(100 / percent) if percent else 0
        self.lock = threading.Lock()
        self.chats = 0
        self.processing = 0

    def next_chat_fails(self) -> bool:
        with self.lock:
            self.chats += 1
            return self.every > 0 and self.chats % self.every == 0

    def answer(self, body: dict) -> str:
        users = [m for m in body.get("messages", []) if m.get("role") == "user"]
        question = users[-1].get("content", "") if users else ""
        return self.answers.get(question, UNKNOWN) if isinstance(question, str) else UNKNOWN


def make_handler(model: FakeModel):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # quiet: no request lines in the logs
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

        def do_GET(self) -> None:
            if self.path == "/health":
                self._json(200, {"status": "ok"})
            elif self.path == "/metrics":
                text = f"fake:requests_processing {model.processing}\n"
                self._send(200, text.encode(), "text/plain; version=0.0.4")
            else:
                self._json(404, {"error": {"message": "not found"}})

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self._json(404, {"error": {"message": "not found"}})
                return
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._json(400, {"error": {"message": "the body is not JSON"}})
                return
            with model.lock:
                model.processing += 1
            try:
                if model.next_chat_fails():
                    self._json(500, {"error": {"message": "fake engine: injected failure"}})
                    return
                text = model.answer(body)
                usage = {
                    "prompt_tokens": 1,
                    "completion_tokens": max(len(text.split()), 1),
                    "total_tokens": 1 + max(len(text.split()), 1),
                }
                if body.get("stream"):
                    self._stream(body, text, usage)
                else:
                    message = {"role": "assistant", "content": text}
                    self._json(
                        200,
                        {
                            "id": "fake-1",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": body.get("model", "fake"),
                            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                            "usage": usage,
                        },
                    )
            finally:
                with model.lock:
                    model.processing -= 1

        def _stream(self, body: dict, text: str, usage: dict) -> None:
            def event(payload: dict) -> bytes:
                return f"data: {json.dumps(payload)}\n\n".encode()

            chunk = {
                "id": "fake-1",
                "object": "chat.completion.chunk",
                "model": body.get("model", "fake"),
                "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": "stop"}],
            }
            parts = [event(chunk)]
            if (body.get("stream_options") or {}).get("include_usage"):
                parts.append(
                    event(
                        {
                            "id": "fake-1",
                            "object": "chat.completion.chunk",
                            "choices": [],
                            "usage": usage,
                        }
                    )
                )
            parts.append(b"data: [DONE]\n\n")
            self._send(200, b"".join(parts), "text/event-stream")

    return Handler


def main(path: str, port: int) -> None:
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(FakeModel(path)))
    print(f"fake engine listening on port {port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
