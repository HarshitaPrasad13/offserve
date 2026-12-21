"""GET /v1/models."""

from fakes.keys import KEY_QWEN, MODEL, auth


async def test_models_filtered_by_key(client):
    resp = await client.get("/v1/models", headers=auth())
    assert [m["id"] for m in resp.json()["data"]] == ["other-model", MODEL]

    resp = await client.get("/v1/models", headers=auth(KEY_QWEN))
    assert resp.json() == {
        "object": "list",
        "data": [{"id": MODEL, "object": "model", "created": 0, "owned_by": "offserve"}],
    }


async def test_models_needs_auth(client):
    resp = await client.get("/v1/models")
    assert resp.status_code == 401
    assert resp.json()["error"]["type"] == "authentication_error"
