"""Set a new password for an admin who forgot theirs, straight in the database.

Run inside the control plane container by `./dev.sh reset-admin NAME`, which sends the new
password on stdin. There is no web address for this: it needs access to this machine's Docker.
"""

import asyncio
import sys

from controlplane.core.config import DatabaseSettings
from controlplane.core.db import create_engine, create_sessionmaker
from controlplane.features.users import service
from controlplane.features.users.errors import UserError
from controlplane.features.users.passwords import Passwords, check_length


async def _reset(username: str, password: str) -> None:
    password_hash = await Passwords().hash(check_length(password))
    engine = create_engine(DatabaseSettings().database_url)
    try:
        async with create_sessionmaker(engine)() as session:
            await service.set_password(session, username, password_hash, active_admin_only=True)
    finally:
        await engine.dispose()


def main() -> int:
    if len(sys.argv) != 2:
        print("error: give one username", file=sys.stderr)
        return 1
    username = sys.argv[1]
    try:
        asyncio.run(_reset(username, sys.stdin.readline().rstrip("\r\n")))
    except (UserError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"new password set for {username}; their sessions have ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
