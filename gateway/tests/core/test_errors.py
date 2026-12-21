"""OpenAI-style error bodies for framework errors (unknown route, wrong method)."""

from support import CHAT


async def test_unknown_route_and_wrong_method_use_error_format(client):
    resp = await client.get("/nope")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "invalid_request"

    resp = await client.get(CHAT)
    assert resp.status_code == 405
    assert resp.json()["error"]["type"] == "invalid_request_error"
