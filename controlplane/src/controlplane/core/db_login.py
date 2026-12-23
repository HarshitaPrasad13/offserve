"""Says whether the database accepts a password for a user (Phase 5 step 5, rule 15).

`./dev.sh` uses it after a rotation of a database password was interrupted, to keep whichever
value the database accepts. The password comes on stdin, never as an argument. The database's
address is CONTROLPLANE_DATABASE_URL (as in the migrate container); its user and password are
replaced. Exit 0: accepted; 1: refused; 2: the database could not be reached.
"""

import asyncio
import os
import sys

import asyncpg
from sqlalchemy.engine import make_url


async def _accepts(role: str, password: str) -> bool:
    url = make_url(os.environ.get("CONTROLPLANE_DATABASE_URL", ""))
    try:
        conn = await asyncpg.connect(
            host=url.host,
            port=url.port or 5432,
            database=url.database,
            user=role,
            password=password,
            timeout=10,
        )
    except (asyncpg.InvalidPasswordError, asyncpg.InvalidAuthorizationSpecificationError):
        return False
    await conn.close()
    return True


def main() -> int:
    if len(sys.argv) != 2:
        print("error: give one database user", file=sys.stderr)
        return 2
    password = sys.stdin.read().removesuffix("\n")
    if not password:
        print("error: no password on stdin", file=sys.stderr)
        return 2
    try:
        return 0 if asyncio.run(_accepts(sys.argv[1], password)) else 1
    except (OSError, asyncpg.PostgresError, TimeoutError) as exc:
        print(f"error: cannot reach the database ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
