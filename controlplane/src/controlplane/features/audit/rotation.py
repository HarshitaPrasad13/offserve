"""Records a secret rotation in the audit log (Phase 5 step 5, rule 16; step 6, rule 21).

Run inside the control plane image by `./dev.sh rotate NAME`, after the new value is in use.
The entry names the secret and who ran the command on this machine, never the value.
"""

import asyncio
import os
import sys
from datetime import UTC, datetime

from controlplane.core.audit import Entry, write_now
from controlplane.core.config import DatabaseSettings
from controlplane.core.db import create_engine, create_sessionmaker

# The secrets in secrets/, in the order `./dev.sh rotate all` changes them.
SECRETS = (
    "postgres_password",
    "gateway_db_password",
    "controlplane_db_password",
    "admin_token",
    "routes_token",
    "metrics_token",
    "grafana_admin_password",
)
# Not secrets of their own, but rotated and recorded the same way (Phase 5 step 6): new TLS
# keys and certificates (`tls`), or a new local CA and all of them (`ca`).
OTHER_ROTATIONS = ("tls", "ca")


async def _record(name: str) -> None:
    # Who ran ./dev.sh rotate on this machine (their login name there).
    by = os.environ.get("OFFSERVE_ROTATED_BY", "").strip() or "unknown"
    entry = Entry(
        username=f"local:{by}",
        role="local",
        action="secrets.rotate",
        target=name,
        at=datetime.now(UTC),
    )
    engine = create_engine(DatabaseSettings().database_url)
    try:
        await write_now(create_sessionmaker(engine), entry)
    finally:
        await engine.dispose()


def main() -> int:
    if len(sys.argv) != 2:
        print("error: give one secret name", file=sys.stderr)
        return 1
    name = sys.argv[1]
    if name not in SECRETS + OTHER_ROTATIONS:
        names = ", ".join(SECRETS + OTHER_ROTATIONS)
        print(f"error: unknown secret {name} (one of: {names})", file=sys.stderr)
        return 1
    asyncio.run(_record(name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
