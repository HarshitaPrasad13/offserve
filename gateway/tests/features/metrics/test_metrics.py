"""Phase 3 step 1: GET /metrics with a total-requests counter, and quiet httpx logs.

Each test name starts with the number of the approved step 1 rule it checks. Step 1 rule 5
("no labels yet") was replaced by step 4 rule 1; see test_metrics_labels.py.
"""

import json
import logging

from fakes.keys import KEY_TINY, auth
from fakes.tokens import metrics_auth
from support import BODY, CHAT, chat_body, stream_body

COUNTER = "gateway_requests_total"


async def requests_total(client) -> float:
    """The counter summed over all its labels, read from the /metrics text like Prometheus."""
    resp = await client.get("/metrics", headers=metrics_auth())
    assert resp.status_code == 200
    assert f"# TYPE {COUNTER} counter" in resp.text
    total = 0.0
    for line in resp.text.splitlines():
        if line.startswith(COUNTER + " ") or line.startswith(COUNTER + "{"):
            total += float(line.rsplit(" ", 1)[1])
    return total


async def test_rule1_metrics_is_prometheus_text(client):
    resp = await client.get("/metrics", headers=metrics_auth())
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain; version=0.0.4")


async def test_rule2_counter_is_declared_as_counter(client):
    resp = await client.get("/metrics", headers=metrics_auth())
    assert f"# TYPE {COUNTER} counter" in resp.text


async def test_rule2_counter_counts_finished_requests(client):
    before = await requests_total(client)
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.get("/v1/models", headers=auth())
    assert await requests_total(client) == before + 2


async def test_rule3_failed_requests_count(client):
    before = await requests_total(client)
    await client.post(CHAT, json=BODY)  # 401: no key
    await client.get("/no-such-path")  # 404
    await client.post(CHAT, headers=auth(), json=chat_body(model="missing"))  # 404 model
    await client.post(CHAT, headers=auth(), json=chat_body(fake="500"))  # 5xx from the model
    assert await requests_total(client) == before + 4


async def test_rule3_rate_limited_requests_count(client):
    before = await requests_total(client)
    statuses = [
        (await client.post(CHAT, headers=auth(KEY_TINY), json=BODY)).status_code for _ in range(3)
    ]
    assert 429 in statuses
    assert await requests_total(client) == before + 3


async def test_rule3_streamed_chat_counts_once(client):
    before = await requests_total(client)
    async with client.stream("POST", CHAT, headers=auth(), json=stream_body()) as resp:
        assert resp.status_code == 200
        await resp.aread()
    assert await requests_total(client) == before + 1


async def test_rule4_metrics_and_healthz_not_counted(client):
    before = await requests_total(client)
    for _ in range(3):
        await client.get("/metrics", headers=metrics_auth())
        await client.get("/healthz")
    assert await requests_total(client) == before


async def test_rule6_counter_starts_at_zero_after_restart(make_client):
    first = await make_client()
    await first.post(CHAT, headers=auth(), json=BODY)
    assert await requests_total(first) == 1
    restarted = await make_client()  # a new gateway process starts from nothing
    assert await requests_total(restarted) == 0


async def test_rule7_metrics_needs_no_api_key_only_the_metrics_token(client):
    """Phase 5 step 3 rule 7 replaces "no key at all": the metrics token, still no API key."""
    assert (await client.get("/metrics", headers=metrics_auth())).status_code == 200
    assert (await client.get("/metrics", headers=auth())).status_code == 401


async def test_rule8_no_prompts_answers_keys_or_ids(client):
    secret = [{"role": "user", "content": "secret prompt"}]
    chat = await client.post(
        CHAT, headers=auth() | {"X-Request-ID": "req-id-123"}, json=chat_body(messages=secret)
    )
    assert chat.status_code == 200
    text = (await client.get("/metrics", headers=metrics_auth())).text
    for forbidden in (
        "secret prompt",
        "hello",  # the fake model's answer
        "sk-os-all-models-test-key",
        auth()["Authorization"][len("Bearer ") :][:12],  # key prefix
        "req-id-123",
        "/v1/chat/completions",
    ):
        assert forbidden not in text


async def test_rule9_metrics_requests_write_no_access_line(capsys, make_client):
    client = await make_client()  # created after capsys so the log handler writes into it
    await client.get("/metrics", headers=metrics_auth())
    await client.get("/healthz")
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    paths = [line["path"] for line in lines if line["logger"] == "gateway.access"]
    assert "/metrics" not in paths
    assert "/healthz" in paths  # other requests keep their access line


async def test_rule10_no_httpx_request_lines(capsys, make_client):
    client = await make_client()
    await client.post(CHAT, headers=auth(), json=BODY)
    async with client.stream("POST", CHAT, headers=auth(), json=stream_body()) as resp:
        await resp.aread()
    out = capsys.readouterr().out
    assert "HTTP Request:" not in out


async def test_rule10_httpx_warnings_still_logged(capsys, make_client):
    await make_client()
    logging.getLogger("httpx").warning("connection trouble")
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    assert any(line["logger"] == "httpx" and line["level"] == "warning" for line in lines)
