"""require_key: 401 for missing/unknown keys, 503 before keys are loaded."""

from fakes.keys import auth
from support import CHAT, assert_error, chat_body


async def test_missing_and_unknown_key_are_401(client):
    resp = await client.post(CHAT, json=chat_body())
    assert_error(resp, 401, "invalid_api_key", "authentication_error")
    resp = await client.post(CHAT, headers=auth("sk-os-nope"), json=chat_body())
    assert_error(resp, 401, "invalid_api_key", "authentication_error")


async def test_keys_never_loaded_is_503(make_client):
    async def broken_loader():
        raise ConnectionError("db down")

    client = await make_client(key_loader=broken_loader)
    resp = await client.post(CHAT, headers=auth(), json=chat_body())
    assert_error(resp, 503, "auth_unavailable", "api_error")
