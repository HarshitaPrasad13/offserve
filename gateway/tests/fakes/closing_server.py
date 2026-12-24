"""A raw-socket model server that misbehaves on purpose, for the upstream retry tests.

Its default mode acts like llama.cpp (measured on 2026-12-24 with server-b11977): a streamed
answer says `Keep-Alive: timeout=5, max=100`, yet the server closes the connection soon after
the last chunk, without reading or answering anything sent on it in between. A normal (not
streamed) answer keeps the connection open for the next request.

`mode` changes how requests are answered:
- "llamacpp": as above.
- "drop_first": the first request is read and then its connection is closed without a
  response; after that, like "llamacpp".
- "drop_always": every request is read and its connection closed without a response.
- "status500": every request gets a 500 with a JSON error.
- "midstream_break": a 200 stream that sends one chunk, then the connection is closed.
- "silent": the request is read and never answered (for timeouts).

Every request is recorded in `requests` with its connection number, its lowercased headers and
its JSON body.
"""

import json
import socket
import threading
import time

ANSWER = "Paris is the capital."
CLOSE_DELAY = 0.2


def _chunk(data: str) -> bytes:
    raw = data.encode()
    return f"{len(raw):x}\r\n".encode() + raw + b"\r\n"


def _event(obj: object) -> str:
    return f"data: {json.dumps(obj)}\n\n"


class ClosingServer:
    def __init__(self, mode: str = "llamacpp") -> None:
        self.mode = mode
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._sock = socket.socket()
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}"
        self._connections = 0
        self._stop = False
        self._thread = threading.Thread(target=self._accept, daemon=True)

    def __enter__(self) -> "ClosingServer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop = True
        self._sock.close()

    def _accept(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with self._lock:
                self._connections += 1
                number = self._connections
            threading.Thread(target=self._serve, args=(conn, number), daemon=True).start()

    @staticmethod
    def _read_request(conn: socket.socket, buffer: bytes) -> tuple[dict, bytes, bytes] | None:
        while b"\r\n\r\n" not in buffer:
            data = conn.recv(65536)
            if not data:
                return None
            buffer += data
        head, rest = buffer.split(b"\r\n\r\n", 1)
        headers = {}
        for line in head.decode().split("\r\n")[1:]:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        length = int(headers.get("content-length", 0))
        while len(rest) < length:
            data = conn.recv(65536)
            if not data:
                return None
            rest += data
        return headers, rest[:length], rest[length:]

    def _serve(self, conn: socket.socket, number: int) -> None:
        buffer = b""
        try:
            while True:
                got = self._read_request(conn, buffer)
                if got is None:
                    return
                headers, raw, buffer = got
                body = json.loads(raw or b"{}")
                with self._lock:
                    index = len(self.requests)
                    self.requests.append({"connection": number, "headers": headers, "body": body})
                if not self._answer(conn, headers, body, index):
                    return
        except OSError:
            return
        finally:
            conn.close()

    def _answer(self, conn: socket.socket, headers: dict, body: dict, index: int) -> bool:
        """Sends the answer. Returns False when the connection must be closed now."""
        mode = self.mode
        if mode == "drop_first":
            if index == 0:
                return False
            mode = "llamacpp"
        if mode == "drop_always":
            return False
        if mode == "silent":
            time.sleep(30)
            return False
        if mode == "status500":
            raw = json.dumps({"error": {"message": "boom"}}).encode()
            conn.sendall(
                b"HTTP/1.1 500 Internal Server Error\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(raw)}\r\n\r\n".encode()
                + raw
            )
            return True
        close_asked = headers.get("connection", "").lower() == "close"
        if not body.get("stream"):
            raw = json.dumps(
                {
                    "choices": [{"message": {"role": "assistant", "content": ANSWER}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4},
                }
            ).encode()
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + b"Keep-Alive: timeout=5, max=100\r\n"
                + f"Content-Length: {len(raw)}\r\n\r\n".encode()
                + raw
            )
            return not close_asked
        conn.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
            + b"Keep-Alive: timeout=5, max=100\r\nTransfer-Encoding: chunked\r\n\r\n"
        )
        conn.sendall(_chunk(_event({"choices": [{"delta": {"content": "Paris "}}]})))
        if mode == "midstream_break":
            return False
        conn.sendall(_chunk(_event({"choices": [{"delta": {"content": "is the capital."}}]})))
        usage = {"prompt_tokens": 3, "completion_tokens": 4}
        conn.sendall(_chunk(_event({"choices": [], "usage": usage})))
        conn.sendall(_chunk("data: [DONE]\n\n") + b"0\r\n\r\n")
        if not close_asked:
            # Like llama.cpp: the header promised keep-alive, but the connection is closed
            # a moment later, whatever arrives on it meanwhile.
            time.sleep(CLOSE_DELAY)
        return False
