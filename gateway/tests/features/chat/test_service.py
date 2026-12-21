"""Forwarding to vLLM: upstream error mapping and streaming (SSE) relay."""

import asyncio
import json

import httpx

from fakes import fake_vllm
from fakes.keys import MODEL, auth, fake_key_loader
from fakes.routes import FakeRoutes, ready
from gateway.main import create_app
from support import (
    CHAT,
    ServerThread,
    assert_error,
    chat_body,
    events,
    stream_body,
    unused_url,
)


async def test_vllm_unreachable_is_503(make_client):
    client = await make_client(route_loader=FakeRoutes([ready(MODEL, unused_url())]))
    resp = await client.post(CHAT, headers=auth(), json=chat_body())
    assert_error(resp, 503, "upstream_unavailable", "api_error")


async def test_vllm_timeout_is_504(make_client):
    client = await make_client(read_timeout=0.3)
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="slow"))
    assert_error(resp, 504, "upstream_timeout", "api_error")


async def test_vllm_5xx_is_502(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="500"))
    assert_error(resp, 502, "upstream_error", "api_error")


async def test_vllm_4xx_error_passed_through(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="400"))
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "prompt is too long"


async def test_vllm_4xx_non_json_wrapped(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="400text"))
    assert_error(resp, 400, "invalid_request", "invalid_request_error")


async def test_stream_relays_chunks_and_drops_usage_when_not_asked(client):
    resp = await client.post(CHAT, headers=auth(), json=stream_body())
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    data = events(resp)
    assert data[-1] == "[DONE]"
    chunks = [json.loads(d) for d in data[:-1]]
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["tok0", "tok1", "tok2"]
    # The gateway asked vLLM for usage, but the client did not, so the usage chunk is dropped.
    assert fake_vllm.calls[-1]["body"]["stream_options"] == {"include_usage": True}


async def test_stream_keeps_usage_when_asked(client):
    body = stream_body(stream_options={"include_usage": True})
    resp = await client.post(CHAT, headers=auth(), json=body)
    chunks = [json.loads(d) for d in events(resp)[:-1]]
    assert chunks[-1]["choices"] == []
    assert chunks[-1]["usage"]["completion_tokens"] == 3


async def test_stream_upstream_failure_ends_with_error_event(client):
    resp = await client.post(CHAT, headers=auth(), json=stream_body(fake="break"))
    assert resp.status_code == 200
    data = events(resp)
    assert len(data) == 3  # two chunks, then the error
    assert json.loads(data[-1])["error"]["code"] == "upstream_error"


async def test_stream_upstream_error_status_before_stream(client):
    resp = await client.post(CHAT, headers=auth(), json=stream_body(fake="500"))
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "upstream_error"


async def test_client_disconnect_closes_upstream_stream(make_settings, routes):
    app = create_app(settings=make_settings(), key_loader=fake_key_loader, route_loader=routes)
    with ServerThread(app) as gateway:
        async with httpx.AsyncClient(base_url=gateway.url) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(), json=body) as resp:
                assert resp.status_code == 200
                async for _ in resp.aiter_bytes():
                    break  # hang up after the first chunk
        closed = await asyncio.to_thread(fake_vllm.stream_closed_early.wait, 5)
    assert closed, "vLLM kept streaming after the client went away"
