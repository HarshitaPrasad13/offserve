"""Set a new password for an admin who forgot theirs, straight in the database.

Run inside the control plane container by `./dev.sh reset-admin NAME`, which sends the new
password on stdin. There is no web address for this: it needs access to this machine's Docker.
"""

import asyncio
import os
import sys
from datetime import UTC, datetime

from controlplane.core.audit import SCOPE_KEY, Entry, Pending, write_now
from controlplane.core.config import DatabaseSettings
from controlplane.core.db import create_engine, create_sessionmaker
from controlplane.features.users import service
from controlplane.features.users.errors import UserError
from controlplane.features.users.passwords import Passwords, check_length


async def _reset(username: str, password: str) -> None:
    """Changes the password and records it in the audit log in one transaction, or records
    the failure on its own."""
    # Who ran ./dev.sh reset-admin on this machine (their login name there).
    by = os.environ.get("OFFSERVE_RESET_BY", "").strip() or "unknown"
    entry = Entry(
        username=f"local:{by}",
        role="local",
        action="users.reset-admin",
        target=username,
        at=datetime.now(UTC),
    )
    engine = create_engine(DatabaseSettings().database_url)
    sessionmaker = create_sessionmaker(engine)
    try:
        try:
            password_hash = await Passwords().hash(check_length(password))
            async with sessionmaker() as session:
                session.info["audit_scope"] = {SCOPE_KEY: Pending(entry, ok_status=None)}
                await service.set_password(session, username, password_hash, active_admin_only=True)
        except (UserError, ValueError) as exc:
            entry.result, entry.details = "failed", {"error": str(exc)}
            await write_now(sessionmaker, entry)
            raise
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
