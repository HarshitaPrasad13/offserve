"""Connections the model server closes, and one safe retry (bug fix "502 after a streamed
answer", rules 1 to 7; rules 8 to 11 are the live check and the docs).

llama.cpp says `Keep-Alive` on a streamed answer but closes the connection right after it. The
gateway's connection pool reused such a connection for the next chat, which then failed with
502 `upstream_error` (httpx.RemoteProtocolError: "Server disconnected without sending a
response"). Each test name starts with the number of the rule it checks. The fake model server
is a raw socket server (fakes/closing_server.py), because the race needs a real connection.
"""

import json
import logging

import pytest

from fakes.closing_server import ANSWER, ClosingServer
from fakes.keys import KEY_ALL, MODEL, auth
from fakes.routes import FakeRoutes, ready
from support import CHAT, assert_error, events, scrape, unused_url, value

PROMPT = "what is the capital of france, secret-prompt-7f3a"
RETRIES = "gateway_upstream_retries_total"


def body(stream: bool = True) -> dict:
    return {"model": MODEL, "messages": [{"role": "user", "content": PROMPT}], "stream": stream}


@pytest.fixture
def server():
    with ClosingServer() as s:
        yield s


@pytest.fixture
async def gateway(make_client, server):
    return await make_client(route_loader=FakeRoutes([ready(MODEL, server.url)]))


def text_of(resp) -> str:
    """The answer text of a streamed response, from its content chunks."""
    out = ""
    for data in events(resp):
        if data == "[DONE]":
            continue
        for choice in json.loads(data).get("choices", []):
            out += choice.get("delta", {}).get("content") or ""
    return out


def failures(caplog) -> list[dict]:
    return [
        getattr(r, "fields", {})
        for r in caplog.records
        if r.name == "gateway.chat" and r.getMessage() == "upstream request failed"
    ]


# ---- rule 1: the bug: a streamed chat right after another one ----


async def test_rule1_two_streamed_chats_back_to_back_both_succeed(gateway, server):
    first = await gateway.post(CHAT, headers=auth(), json=body())
    second = await gateway.post(CHAT, headers=auth(), json=body())
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text  # was 502 upstream_error before the fix
    assert text_of(first) == text_of(second) == ANSWER
    assert events(second)[-1] == "[DONE]"


async def test_rule1_many_streamed_chats_in_a_row_all_succeed(gateway, server):
    for _ in range(5):
        resp = await gateway.post(CHAT, headers=auth(), json=body())
        assert resp.status_code == 200, resp.text
        assert text_of(resp) == ANSWER


# ---- rule 2: Connection: close for streamed chats only ----


async def test_rule2_streamed_chats_ask_the_model_server_to_close(gateway, server):
    await gateway.post(CHAT, headers=auth(), json=body())
    assert server.requests[0]["headers"].get("connection") == "close"


async def test_rule2_normal_chats_keep_reusing_one_connection(gateway, server):
    for _ in range(3):
        resp = await gateway.post(CHAT, headers=auth(), json=body(stream=False))
        assert resp.status_code == 200, resp.text
    assert [r["connection"] for r in server.requests] == [1, 1, 1]
    assert all(r["headers"].get("connection") != "close" for r in server.requests)


# ---- rule 3: one retry, same copy, when no response byte came ----


async def test_rule3_a_dropped_connection_is_retried_once_and_succeeds(gateway, server):
    server.mode = "drop_first"
    resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert resp.status_code == 200, resp.text
    assert text_of(resp) == ANSWER
    assert len(server.requests) == 2  # the dropped one and the retry, to the same server
    assert server.requests[0]["body"] == server.requests[1]["body"]


async def test_rule3_a_dropped_normal_chat_is_retried_too(gateway, server):
    server.mode = "drop_first"
    resp = await gateway.post(CHAT, headers=auth(), json=body(stream=False))
    assert resp.status_code == 200, resp.text
    assert len(server.requests) == 2


async def test_rule3_at_most_one_retry(gateway, server):
    server.mode = "drop_always"
    resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert_error(resp, 502, "upstream_error", "api_error")
    assert len(server.requests) == 2


@pytest.fixture
async def refused_gateway(make_client):
    """A gateway whose only copy is a port where nothing listens. Made in a fixture: making the
    app inside a test resets logging and hides the records from caplog."""
    return await make_client(route_loader=FakeRoutes([ready(MODEL, unused_url())]))


async def test_rule3_a_refused_connection_is_retried_once(refused_gateway, caplog):
    gateway = refused_gateway
    with caplog.at_level(logging.WARNING):
        resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert_error(resp, 503, "upstream_unavailable", "api_error")
    assert [f["error"] for f in failures(caplog)] == ["ConnectError", "ConnectError"]


# ---- rule 4: never retried ----


async def test_rule4_a_5xx_answer_is_not_retried(gateway, server):
    server.mode = "status500"
    resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert_error(resp, 502, "upstream_error", "api_error")
    assert len(server.requests) == 1


async def test_rule4_a_timeout_is_not_retried(make_client, server):
    server.mode = "silent"
    gateway = await make_client(
        route_loader=FakeRoutes([ready(MODEL, server.url)]), read_timeout=0.5
    )
    resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert_error(resp, 504, "upstream_timeout", "api_error")
    assert len(server.requests) == 1


async def test_rule4_a_stream_that_breaks_midway_is_not_retried(gateway, server, caplog):
    server.mode = "midstream_break"
    with caplog.at_level(logging.WARNING):
        resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert resp.status_code == 200
    last = json.loads(events(resp)[-1])
    assert last["error"]["code"] == "upstream_error"
    assert len(server.requests) == 1
    logged = failures(caplog)
    assert len(logged) == 1
    assert logged[0]["stage"] == "during_stream" and logged[0]["retried"] is False


# ---- rule 5: the client's error when the retry fails too ----


async def test_rule5_both_attempts_dropped_gives_todays_502(gateway, server):
    server.mode = "drop_always"
    resp = await gateway.post(CHAT, headers=auth(), json=body(stream=False))
    assert_error(resp, 502, "upstream_error", "api_error")


# ---- rule 6: the log line ----


async def test_rule6_each_failed_attempt_is_logged_with_type_stage_and_retried(
    gateway, server, caplog
):
    server.mode = "drop_always"
    with caplog.at_level(logging.WARNING):
        await gateway.post(CHAT, headers=auth(), json=body())
    logged = failures(caplog)
    assert [(f["error"], f["stage"], f["retried"]) for f in logged] == [
        ("RemoteProtocolError", "before_response", True),
        ("RemoteProtocolError", "before_response", False),
    ]
    assert all(f["model"] == MODEL and f["request_id"] for f in logged)


async def test_rule6_the_log_never_holds_prompt_answer_key_or_message(gateway, server, caplog):
    server.mode = "drop_first"
    with caplog.at_level(logging.DEBUG):
        resp = await gateway.post(CHAT, headers=auth(), json=body())
    assert resp.status_code == 200
    assert len(failures(caplog)) == 1
    for record in [r for r in caplog.records if r.name.startswith("gateway")]:
        text = record.getMessage() + json.dumps(getattr(record, "fields", {}), default=str)
        assert "secret-prompt-7f3a" not in text
        assert ANSWER not in text and "Paris" not in text
        assert KEY_ALL not in text
        assert "Server disconnected" not in text  # no error message text


# ---- rule 7: the retry counter ----


async def test_rule7_retries_are_counted_per_model(gateway, server):
    server.mode = "drop_first"
    await gateway.post(CHAT, headers=auth(), json=body())
    await gateway.post(CHAT, headers=auth(), json=body(stream=False))
    found = await scrape(gateway)
    assert value(found, RETRIES, model=MODEL) == 1
    assert {tuple(s.labels) for s in found if s.name == RETRIES} == {("model",)}


async def test_rule7_no_retry_no_count(gateway, server):
    await gateway.post(CHAT, headers=auth(), json=body(stream=False))
    found = await scrape(gateway)
    assert not value(found, RETRIES, model=MODEL)
