"""Fake API keys and the key loader the tests inject instead of Postgres."""

from gateway.features.auth.models import KeyRecord
from gateway.features.auth.service import hash_key

KEY_ALL = "sk-os-all-models-test-key-0000000000000000"


KEY_QWEN = "sk-os-qwen-only-test-key-1111111111111111"


KEY_TINY = "sk-os-tiny-limit-test-key-222222222222222"


MODEL = "qwen3-0.6b"


def _record(key: str, team: str, allowed: tuple[str, ...], burst: int, refill: float) -> KeyRecord:
    return KeyRecord(hash_key(key), key[:12], team, allowed, burst, refill)


async def fake_key_loader() -> list[KeyRecord]:
    return [
        _record(KEY_ALL, "alpha", ("*",), 100, 100.0),
        _record(KEY_QWEN, "beta", (MODEL,), 100, 100.0),
        _record(KEY_TINY, "tiny", ("*",), 2, 0.01),
    ]


def auth(key: str = KEY_ALL) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}
