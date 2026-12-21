"""API key hashing and the in-memory copy of active keys, refreshed in the background."""

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable

from gateway.features.auth.models import KeyRecord

KeyLoader = Callable[[], Awaitable[list[KeyRecord]]]
log = logging.getLogger("gateway.keys")


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class KeyCache:
    def __init__(self, loader: KeyLoader) -> None:
        self._loader = loader
        self._by_hash: dict[str, KeyRecord] | None = None

    @property
    def loaded(self) -> bool:
        return self._by_hash is not None

    def lookup(self, key: str) -> KeyRecord | None:
        return (self._by_hash or {}).get(hash_key(key))

    async def refresh(self) -> bool:
        """Reload keys. On failure keep the last good copy and return False."""
        try:
            records = await self._loader()
        except Exception as exc:
            log.warning("key refresh failed", extra={"fields": {"error": type(exc).__name__}})
            return False
        self._by_hash = {r.key_hash: r for r in records}
        return True

    async def refresh_forever(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            await self.refresh()
