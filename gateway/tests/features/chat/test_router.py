"""Chat endpoint: request checks in order (413, 400, 404, 403, 429) and forwarding."""

from fakes import fake_vllm
from fakes.keys import KEY_QWEN, KEY_TINY, auth
from support import (
    CHAT,
    assert_error,
    chat_body,
)


async def test_chat_ok_and_extra_fields_forwarded(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(temperature=0.2))
    assert resp.status_code == 200
    assert resp.json()["choices"][0]["message"]["content"] == "hello"
    sent = fake_vllm.calls[-1]["body"]
    assert sent["temperature"] == 0.2
    assert sent["messages"] == [{"role": "user", "content": "hi"}]


async def test_default_max_tokens_injected(client):
    await client.post(CHAT, headers=auth(), json=chat_body())
    assert fake_vllm.calls[-1]["body"]["max_tokens"] == 256


async def test_client_max_tokens_kept(client):
    await client.post(CHAT, headers=auth(), json=chat_body(max_completion_tokens=50))
    sent = fake_vllm.calls[-1]["body"]
    assert sent["max_completion_tokens"] == 50
    assert "max_tokens" not in sent


async def test_bad_json_is_400(client):
    resp = await client.post(CHAT, headers=auth(), content=b"{not json")
    assert_error(resp, 400, "invalid_request", "invalid_request_error")


async def test_missing_model_is_400(client):
    resp = await client.post(CHAT, headers=auth(), json={"messages": []})
    assert_error(resp, 400, "invalid_request", "invalid_request_error")


async def test_max_tokens_over_cap_is_400(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(max_tokens=5000))
    assert_error(resp, 400, "max_tokens_too_large", "invalid_request_error")
    resp = await client.post(CHAT, headers=auth(), json=chat_body(max_tokens=0))
    assert_error(resp, 400, "invalid_request", "invalid_request_error")
    assert fake_vllm.calls == []


async def test_oversized_body_is_413(make_client):
    client = await make_client(max_body_bytes=1000)
    big = chat_body(messages=[{"role": "user", "content": "x" * 2000}])
    resp = await client.post(CHAT, headers=auth(), json=big)
    assert_error(resp, 413, "request_too_large", "invalid_request_error")


async def test_oversized_chunked_body_is_413(make_client):
    client = await make_client(max_body_bytes=1000)

    async def chunks():
        for _ in range(10):
            yield b"x" * 200

    resp = await client.post(CHAT, headers=auth(), content=chunks())
    assert "content-length" not in resp.request.headers
    assert_error(resp, 413, "request_too_large", "invalid_request_error")


async def test_auth_checked_before_body(client):
    resp = await client.post(CHAT, content=b"{not json")
    assert resp.status_code == 401


async def test_model_not_allowed_is_403(client):
    resp = await client.post(CHAT, headers=auth(KEY_QWEN), json=chat_body(model="other-model"))
    assert_error(resp, 403, "model_not_allowed", "permission_error")


async def test_unknown_model_is_404(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(model="gpt-9"))
    assert_error(resp, 404, "model_not_found", "invalid_request_error")


async def test_rate_limit_is_429_with_retry_after(client):
    for _ in range(2):
        resp = await client.post(CHAT, headers=auth(KEY_TINY), json=chat_body())
        assert resp.status_code == 200
    resp = await client.post(CHAT, headers=auth(KEY_TINY), json=chat_body())
    assert_error(resp, 429, "rate_limit_exceeded", "rate_limit_error")
    assert int(resp.headers["retry-after"]) >= 1
