"""Time between tokens: the gap between consecutive streamed content chunks.

Each test name starts with the number of the approved rule it checks (rules 11 to 15 are checked
by tests/e2e/monitoring.sh and tests/e2e/monitoring-config.sh). Metrics are read from
GET /metrics the way Prometheus reads them. The fake model server's "paced" stream sends 5
content chunks 0.1 s apart, so it has 4 gaps of about 0.1 s.
"""

import asyncio
import json

import httpx

from fakes import fake_vllm
from fakes.keys import KEY_QWEN, MODEL, auth, fake_key_loader
from fakes.tokens import metrics_auth
from gateway.main import create_app
from support import BODY, CHAT, ServerThread, events, pairs, samples, scrape, stream_body, value

TBT = "gateway_time_between_tokens_seconds"
REQUESTS = "gateway_requests_total"
LABELS = {"team": "alpha", "model": MODEL}


async def stream(client, **extra) -> httpx.Response:
    resp = await client.post(CHAT, headers=auth(), json=stream_body(**extra))
    assert resp.status_code == 200
    return resp


def series(found: list) -> list:
    return [s for s in found if s.name.startswith(TBT)]


def count(found: list) -> float | None:
    return value(found, TBT + "_count", **LABELS)


async def live_gateway_stream(make_settings, routes, read_events: int, check) -> list:
    """A real client reads `read_events` events of a long stream, calls `check(http)` while the
    stream is still open, then hangs up. Returns /metrics once the gateway has noticed."""
    app = create_app(settings=make_settings(), key_loader=fake_key_loader, route_loader=routes)
    with ServerThread(app) as gateway:
        async with httpx.AsyncClient(base_url=gateway.url) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(), json=body) as resp:
                assert resp.status_code == 200
                # Kept in a variable: breaking out of `async for` would close the connection.
                lines = resp.aiter_lines()
                seen = 0
                while seen < read_events:
                    seen += (await anext(lines)).startswith("data: ")
                await check(http)
            found = []
            for _ in range(50):
                found = samples((await http.get("/metrics", headers=metrics_auth())).text)
                if value(found, REQUESTS, **LABELS):
                    break
                await asyncio.sleep(0.1)
    assert value(found, REQUESTS, **LABELS) == 1
    return found


# ---- rule 1: one observation per gap between consecutive content chunks ----


async def test_rule1_one_gap_per_pair_of_chunks(client):
    await stream(client, fake="paced")  # 5 content chunks
    assert count(await scrape(client)) == 4


async def test_rule1_three_chunks_give_two_gaps(client):
    await stream(client)
    assert count(await scrape(client)) == 2


async def test_rule1_gaps_add_up_over_streams(client):
    await stream(client, fake="paced")
    await stream(client)
    assert count(await scrape(client)) == 4 + 2


# ---- rule 2: usage chunk, [DONE] and the gateway's error event are not content chunks ----


async def test_rule2_usage_chunk_and_done_are_not_content(client):
    resp = await stream(client, fake="paced", stream_options={"include_usage": True})
    assert len(events(resp)) == 5 + 2  # 5 content chunks, the usage chunk and [DONE]
    assert count(await scrape(client)) == 4


async def test_rule2_error_event_is_not_content(client):
    resp = await stream(client, fake="break")  # 2 content chunks, then the gateway's error event
    assert "error" in json.loads(events(resp)[-1])
    assert count(await scrape(client)) == 1


# ---- rule 3: measured as each chunk is passed on, recorded right away ----


async def test_rule3_gap_length_matches_the_pacing(client):
    await stream(client, fake="paced")  # 4 gaps of 0.1 s
    total = value(await scrape(client), TBT + "_sum", **LABELS)
    assert 0.38 <= total < 0.8


async def test_rule3_gaps_recorded_while_the_stream_is_still_open(make_settings, routes):
    mid_stream = {}

    async def check(http):
        await asyncio.sleep(0.3)  # the gateway keeps passing chunks on, 0.05 s apart
        mid_stream["found"] = samples((await http.get("/metrics", headers=metrics_auth())).text)

    await live_gateway_stream(make_settings, routes, read_events=5, check=check)
    found = mid_stream["found"]
    assert value(found, REQUESTS, **LABELS) is None  # the request has not finished yet
    assert count(found) >= 4


# ---- rule 4: only streamed chats with a 200 and at least 2 content chunks ----


async def test_rule4_non_streamed_chat_records_nothing(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    assert not series(await scrape(client))


async def test_rule4_errors_before_the_stream_record_nothing(client):
    await client.post(CHAT, json=stream_body())  # 401
    await client.post(CHAT, headers=auth(), json=stream_body(model="missing"))  # 404
    resp = await client.post(CHAT, headers=auth(), json=stream_body(fake="500"))
    assert resp.status_code == 502
    assert not series(await scrape(client))


async def test_rule4_stream_without_content_records_nothing(client):
    await stream(client, fake="usage_only")
    assert not series(await scrape(client))


async def test_rule4_one_chunk_stream_records_nothing(client):
    await stream(client, fake="one_token")
    assert not series(await scrape(client))


# ---- rule 5: a broken or abandoned stream keeps the gaps already sent, adds none after ----


async def test_rule5_broken_stream_keeps_its_gaps(client):
    await stream(client, fake="break")
    assert count(await scrape(client)) == 1


async def test_rule5_disconnected_stream_keeps_its_gaps_and_adds_none(make_settings, routes):
    async def check(http):
        pass

    found = await live_gateway_stream(make_settings, routes, read_events=4, check=check)
    assert count(found) >= 3
    # The model server stopped early, so far fewer than its 199 gaps were recorded.
    assert fake_vllm.stream_closed_early.is_set()
    assert count(found) < 100


# ---- rule 6: buckets ----


async def test_rule6_buckets(client):
    await stream(client, fake="paced")
    found = await scrape(client)
    buckets = [s for s in found if s.name == TBT + "_bucket" and s.labels.items() >= LABELS.items()]
    expected = ["0.005", "0.01", "0.015", "0.02", "0.025", "0.03", "0.04", "0.05", "0.075"]
    assert [s.labels["le"] for s in buckets] == expected + ["0.1", "0.25", "0.5", "1.0", "+Inf"]


# ---- rule 7: labels team and model only, nothing secret ----


async def test_rule7_team_and_model_labels(client):
    await stream(client, fake="paced")
    await client.post(CHAT, headers=auth(KEY_QWEN), json=stream_body(fake="paced"))
    await stream(client, model="other-model")
    found = await scrape(client)
    expected = {("alpha", MODEL), ("beta", MODEL), ("alpha", "other-model")}
    assert pairs(found, TBT + "_count") == expected
    for sample in series(found):
        names = set(sample.labels) - ({"le"} if sample.name.endswith("_bucket") else set())
        assert names == {"team", "model"}, sample


async def test_rule7_no_secrets_in_metrics(client):
    secret = [{"role": "user", "content": "secret prompt"}]
    headers = auth() | {"X-Request-ID": "req-id-123"}
    await client.post(CHAT, headers=headers, json=stream_body(messages=secret, fake="paced"))
    text = (await client.get("/metrics", headers=metrics_auth())).text
    key = auth()["Authorization"][len("Bearer ") :]
    for forbidden in ("secret prompt", "tok0", key, key[:12], "req-id-123"):
        assert forbidden not in text
    values = {v for s in series(samples(text)) for k, v in s.labels.items() if k != "le"}
    assert values == {"alpha", MODEL}


# ---- rule 8: no rollout version ----


async def test_rule8_only_one_time_between_tokens_metric(client):
    await stream(client, fake="paced")
    names = {s.name for s in await scrape(client) if "between" in s.name}
    assert names == {TBT + "_bucket", TBT + "_count", TBT + "_sum"}


# ---- rule 9: what clients receive does not change ----


async def test_rule9_stream_bytes_unchanged(client):
    resp = await stream(client)
    chunks = "".join(fake_vllm._chunk(f"tok{i}") for i in range(3))
    assert resp.content == (chunks + "data: [DONE]\n\n").encode()


async def test_rule9_stream_bytes_unchanged_with_usage(client):
    resp = await stream(client, stream_options={"include_usage": True})
    chunks = "".join(fake_vllm._chunk(f"tok{i}") for i in range(3))
    usage = {"id": "c1", "object": "chat.completion.chunk", "choices": []}
    usage["usage"] = fake_vllm._usage(None)
    expected = chunks + f"data: {json.dumps(usage)}\n\n" + "data: [DONE]\n\n"
    assert resp.content == expected.encode()


async def test_rule9_access_log_unchanged(capsys, make_client):
    client = await make_client()
    await stream(client, fake="paced")
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line["logger"] == "gateway.access"][-1]
    assert set(access) == {
        "ts", "level", "logger", "msg", "request_id", "method", "path", "status", "team",
        "key_prefix", "model", "stream", "duration_ms", "ttft_ms", "prompt_tokens",
        "completion_tokens", "error_code",
    }  # fmt: skip


# ---- rule 10: the series appears only after the first gap ----


async def test_rule10_series_appears_only_after_a_gap(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await stream(client, fake="one_token")
    assert not series(await scrape(client))
    await stream(client)
    assert pairs(await scrape(client), TBT + "_count") == {("alpha", MODEL)}
