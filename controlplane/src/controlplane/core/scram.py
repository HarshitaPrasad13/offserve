"""Prints a SCRAM-SHA-256 hash of the password on stdin (Phase 5 step 5, rule 13).

`./dev.sh rotate` uses it to change a database password: Postgres is given only this hash
(`ALTER ROLE ... PASSWORD 'SCRAM-SHA-256$...'`), so the new password itself is never in a SQL
statement, a server log or a command line. The hash is what Postgres stores anyway, in the same
format (RFC 5802 and RFC 7677, 4096 iterations, a random 16-byte salt).
"""

import base64
import hashlib
import hmac
import os
import sys

ITERATIONS = 4096


def scram_sha256(password: str) -> str:
    salt = os.urandom(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    client_key = hmac.digest(salted, b"Client Key", "sha256")
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.digest(salted, b"Server Key", "sha256")

    def b64(data: bytes) -> str:
        return base64.b64encode(data).decode()

    return f"SCRAM-SHA-256${ITERATIONS}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def main() -> int:
    password = sys.stdin.read().removesuffix("\n")
    if not password:
        print("error: no password on stdin", file=sys.stderr)
        return 1
    print(scram_sha256(password))
    return 0


if __name__ == "__main__":
    sys.exit(main())
