"""Key hashing and the in-memory key cache."""

from fakes.keys import KEY_ALL, fake_key_loader
from gateway.features.auth.service import KeyCache, hash_key


def test_hash_key_sha256_vector():
    assert hash_key("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


async def test_cache_keeps_last_good_copy_when_refresh_fails():
    fail = False

    async def loader():
        if fail:
            raise ConnectionError("db down")
        return await fake_key_loader()

    cache = KeyCache(loader)
    assert not cache.loaded
    assert await cache.refresh()
    assert cache.lookup(KEY_ALL).team == "alpha"

    fail = True
    assert not await cache.refresh()
    assert cache.lookup(KEY_ALL).team == "alpha"
    assert cache.lookup("sk-os-unknown") is None
