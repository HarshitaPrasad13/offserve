"""Request IDs and the one-JSON-line-per-request access log."""

import json

from fakes import fake_vllm
from fakes.keys import MODEL, auth
from support import (
    BODY,
    CHAT,
    chat_body,
)


async def test_request_id_echoed_and_forwarded(client):
    resp = await client.post(CHAT, headers=auth() | {"X-Request-ID": "abc.123_x-y"}, json=BODY)
    assert resp.headers["x-request-id"] == "abc.123_x-y"
    assert fake_vllm.calls[-1]["request_id"] == "abc.123_x-y"


async def test_invalid_request_id_replaced(client):
    resp = await client.post(CHAT, headers=auth() | {"X-Request-ID": "bad id!"}, json=BODY)
    generated = resp.headers["x-request-id"]
    assert len(generated) == 32 and generated != "bad id!"
    assert fake_vllm.calls[-1]["request_id"] == generated


async def test_request_id_on_errors(client):
    resp = await client.post(CHAT, headers={"X-Request-ID": "err-1"}, json=BODY)
    assert resp.status_code == 401
    assert resp.headers["x-request-id"] == "err-1"


async def test_access_log_line_has_fields_and_no_secrets(capsys, make_client):
    client = await make_client()  # created after capsys so the log handler writes into it
    secret = [{"role": "user", "content": "secret prompt"}]
    await client.post(CHAT, headers=auth(), json=chat_body(messages=secret))
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line["logger"] == "gateway.access"][-1]
    assert access["status"] == 200
    assert access["team"] == "alpha"
    assert access["model"] == MODEL
    assert access["prompt_tokens"] == 5
    assert access["completion_tokens"] == 3
    assert access["error_code"] is None
    assert "secret prompt" not in out
    assert "hello" not in out
    assert "sk-os-all-models-test-key" not in out
