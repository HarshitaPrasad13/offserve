"""A throwaway CA, certificates and a local HTTPS server for tests (Phase 5 step 6).

Made with the `openssl` command, as ./dev.sh does, so the tests need no extra package.
"""

import http.server
import ssl
import subprocess
import threading
from pathlib import Path


def _openssl(*args: object) -> None:
    subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True)


def make_ca(folder: Path, name: str = "test-ca") -> tuple[Path, Path]:
    """A CA key and certificate, valid for two days."""
    key, crt = folder / f"{name}.key", folder / f"{name}.crt"
    _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", key)
    _openssl(
        "req", "-x509", "-new", "-key", key, "-subj", f"/CN={name}", "-days", 2, "-sha256",
        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-out", crt,
    )  # fmt: skip
    return key, crt


def make_cert(
    folder: Path, ca: tuple[Path, Path], names: str, name: str = "server"
) -> tuple[Path, Path]:
    """A server key and certificate signed by `ca`, for `names`, such as
    "DNS:localhost,IP:127.0.0.1"."""
    key, csr, crt, ext = (folder / f"{name}.{s}" for s in ("key", "csr", "crt", "ext"))
    ext.write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
        f"extendedKeyUsage=serverAuth\nsubjectAltName={names}\n"
    )
    _openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", key)
    _openssl("req", "-new", "-key", key, "-subj", f"/CN={name}", "-out", csr)
    _openssl(
        "x509", "-req", "-in", csr, "-CA", ca[1], "-CAkey", ca[0], "-days", 2, "-sha256",
        "-extfile", ext, "-out", crt,
    )  # fmt: skip
    return key, crt


class TlsServer:
    """An HTTPS server on 127.0.0.1 in a thread. `pages` maps a path to (status, content type,
    body); every request's path and headers are kept in `seen`."""

    def __init__(self, cert: tuple[Path, Path], pages: dict[str, tuple[int, str, str]]) -> None:
        self.pages = pages
        self.seen: list[tuple[str, str, dict[str, str]]] = []
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                server.seen.append((self.command, self.path, dict(self.headers)))
                status, kind, body = server.pages.get(
                    self.path, (404, "application/json", '{"detail": "Not Found"}')
                )
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

            def log_message(self, *args: object) -> None:
                pass

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert[1], cert[0])
        self._httpd.socket = context.wrap_socket(self._httpd.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> "TlsServer":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
