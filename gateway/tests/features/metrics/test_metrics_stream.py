"""Phase 3 step 5: time to first token, tokens per second, and completion tokens.

Each test name starts with the number of the approved step 5 rule it checks. Metrics are read
from GET /metrics the way Prometheus reads them. The fake model server's "paced" stream sends
5 chunks 0.1 s apart and reports 9 completion tokens, so its speed is (9 - 1) / 0.4 = 20 tokens/s.
"""

import asyncio
import json

import httpx

from fakes.keys import KEY_QWEN, MODEL, auth, fake_key_loader
from fakes.tokens import metrics_auth
from gateway.main import create_app
from support import (
    BODY,
    CHAT,
    ServerThread,
    chat_body,
    events,
    pairs,
    samples,
    scrape,
    stream_body,
    value,
)

TTFT = "gateway_time_to_first_token_seconds"
SPEED = "gateway_tokens_per_second"
TOKENS = "gateway_completion_tokens_total"
REQUESTS = "gateway_requests_total"
LABELS = {"team": "alpha", "model": MODEL}


async def stream(client, **extra) -> httpx.Response:
    resp = await client.post(CHAT, headers=auth(), json=stream_body(**extra))
    assert resp.status_code == 200
    return resp


def series(found: list, name: str) -> list:
    return [s for s in found if s.name.startswith(name)]


def bounds(found: list, name: str) -> list[str]:
    buckets = [s for s in found if s.name == name + "_bucket"]
    return [s.labels["le"] for s in buckets if s.labels.items() >= LABELS.items()]


async def disconnect_after_first_chunk(make_settings, routes) -> list:
    """A real client that hangs up mid-stream; returns /metrics once the gateway noticed."""
    app = create_app(settings=make_settings(), key_loader=fake_key_loader, route_loader=routes)
    with ServerThread(app) as gateway:
        async with httpx.AsyncClient(base_url=gateway.url) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(), json=body) as resp:
                assert resp.status_code == 200
                async for _ in resp.aiter_bytes():
                    break
            found = []
            for _ in range(50):
                found = samples((await http.get("/metrics", headers=metrics_auth())).text)
                if value(found, REQUESTS, **LABELS):
                    break
                await asyncio.sleep(0.1)
    assert value(found, REQUESTS, **LABELS) == 1
    return found


# ---- rule 1: time to first token, from arrival to the first content chunk ----


async def test_step5_rule1_ttft_recorded_for_a_stream(client):
    await stream(client, fake="slow")  # the model server waits 1.5 s before answering
    found = await scrape(client)
    assert value(found, TTFT + "_count", **LABELS) == 1
    assert 1.4 <= value(found, TTFT + "_sum", **LABELS) < 5


async def test_step5_rule1_ttft_matches_the_access_log(capsys, make_client):
    client = await make_client()
    await stream(client, fake="slow")
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line["logger"] == "gateway.access"][-1]
    found = await scrape(client)
    assert abs(value(found, TTFT + "_sum", **LABELS) - access["ttft_ms"] / 1000) < 0.01


# ---- rule 2: only streamed chats with a 200 and a content chunk ----


async def test_step5_rule2_non_streamed_chat_has_no_ttft(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    assert not series(await scrape(client), TTFT)


async def test_step5_rule2_errors_before_the_stream_have_no_ttft(client):
    await client.post(CHAT, json=stream_body())  # 401
    await client.post(CHAT, headers=auth(), json=stream_body(model="missing"))  # 404
    resp = await client.post(CHAT, headers=auth(), json=stream_body(fake="500"))
    assert resp.status_code == 502
    assert not series(await scrape(client), TTFT)


async def test_step5_rule2_stream_without_content_chunk_has_no_ttft(client):
    await stream(client, fake="usage_only")
    assert not series(await scrape(client), TTFT)


# ---- rule 3: broken or abandoned after the first chunk: TTFT still recorded ----


async def test_step5_rule3_broken_stream_records_ttft(client):
    await stream(client, fake="break")
    assert value(await scrape(client), TTFT + "_count", **LABELS) == 1


async def test_step5_rule3_disconnected_stream_records_ttft(make_settings, routes):
    found = await disconnect_after_first_chunk(make_settings, routes)
    assert value(found, TTFT + "_count", **LABELS) == 1


# ---- rule 4: TTFT buckets ----


async def test_step5_rule4_ttft_buckets(client):
    await stream(client)
    expected = ["0.025", "0.05", "0.1", "0.25", "0.5", "1.0", "2.0", "5.0", "10.0", "30.0"]
    assert bounds(await scrape(client), TTFT) == expected + ["+Inf"]


# ---- rule 5: tokens per second = (completion_tokens - 1) / first-to-last chunk time ----


async def test_step5_rule5_speed_of_one_stream(client):
    await stream(client, fake="paced")
    found = await scrape(client)
    assert value(found, SPEED + "_count", **LABELS) == 1
    assert 15 <= value(found, SPEED + "_sum", **LABELS) <= 22


# ---- rule 6: tokens come from the usage report, not from counting chunks ----


async def test_step5_rule6_tokens_from_usage_not_chunks(client):
    resp = await stream(client, fake="paced")
    assert len(events(resp)) == 5 + 1  # 5 chunks and [DONE]; counting them would give 10/s
    assert value(await scrape(client), SPEED + "_sum", **LABELS) > 15


# ---- rule 7: speed only for streams that finish normally with 2+ reported tokens ----


async def test_step5_rule7_broken_stream_has_no_speed(client):
    await stream(client, fake="break")
    assert not series(await scrape(client), SPEED)


async def test_step5_rule7_disconnected_stream_has_no_speed(make_settings, routes):
    found = await disconnect_after_first_chunk(make_settings, routes)
    assert not series(found, SPEED)


async def test_step5_rule7_one_token_stream_has_no_speed(client):
    await stream(client, fake="one_token")
    assert not series(await scrape(client), SPEED)


async def test_step5_rule7_stream_without_usage_has_no_speed(client):
    await stream(client, fake="no_usage")
    found = await scrape(client)
    assert not series(found, SPEED)
    assert value(found, TTFT + "_count", **LABELS) == 1


async def test_step5_rule7_non_streamed_chat_has_no_speed(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    assert not series(await scrape(client), SPEED)


# ---- rule 8: speed buckets ----


async def test_step5_rule8_speed_buckets(client):
    await stream(client, fake="paced")
    expected = ["1.0", "2.0", "5.0", "10.0", "20.0", "30.0", "50.0", "75.0", "100.0", "150.0"]
    assert bounds(await scrape(client), SPEED) == expected + ["200.0", "300.0", "+Inf"]


# ---- rule 9: labels as in step 4, nothing secret ----


async def test_step5_rule9_team_and_model_labels(client):
    await stream(client, fake="paced")
    await client.post(CHAT, headers=auth(KEY_QWEN), json=stream_body(fake="paced"))
    found = await scrape(client)
    for name in (TTFT + "_count", SPEED + "_count", TOKENS):
        assert pairs(found, name) == {("alpha", MODEL), ("beta", MODEL)}
    for sample in series(found, TTFT) + series(found, SPEED) + series(found, TOKENS):
        names = set(sample.labels) - ({"le"} if sample.name.endswith("_bucket") else set())
        assert names == {"team", "model"}, sample


async def test_step5_rule9_no_secrets_in_metrics(client):
    secret = [{"role": "user", "content": "secret prompt"}]
    headers = auth() | {"X-Request-ID": "req-id-123"}
    await client.post(CHAT, headers=headers, json=stream_body(messages=secret, fake="paced"))
    text = (await client.get("/metrics", headers=metrics_auth())).text
    key = auth()["Authorization"][len("Bearer ") :]
    for forbidden in ("secret prompt", "tok0", key, key[:12], "req-id-123"):
        assert forbidden not in text
    values = {v for s in samples(text) for k, v in s.labels.items() if k != "le"}
    assert values <= {"alpha", MODEL}


# ---- rule 10: what clients receive does not change ----


async def test_step5_rule10_stream_unchanged_and_usage_still_hidden(client):
    resp = await stream(client)
    data = events(resp)
    assert data[-1] == "[DONE]"
    chunks = [json.loads(d) for d in data[:-1]]
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["tok0", "tok1", "tok2"]


async def test_step5_rule10_usage_kept_when_asked(client):
    resp = await stream(client, stream_options={"include_usage": True})
    chunks = [json.loads(d) for d in events(resp)[:-1]]
    assert chunks[-1]["usage"]["completion_tokens"] == 3


async def test_step5_rule10_access_log_unchanged(capsys, make_client):
    client = await make_client()
    await stream(client)
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line["logger"] == "gateway.access"][-1]
    assert set(access) >= {"ttft_ms", "prompt_tokens", "completion_tokens", "duration_ms"}
    assert access["completion_tokens"] == 3
    assert isinstance(access["ttft_ms"], float)


# ---- rule 11: nothing pre-filled ----


async def test_step5_rule11_series_appear_only_after_a_stream(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    found = await scrape(client)
    assert not series(found, TTFT) and not series(found, SPEED)
    await stream(client, fake="paced")
    found = await scrape(client)
    assert pairs(found, TTFT + "_count") == {("alpha", MODEL)}
    assert pairs(found, SPEED + "_count") == {("alpha", MODEL)}


# ---- rule 13: completion tokens counter, streamed and non-streamed ----


async def test_step5_rule13_non_streamed_tokens_counted(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, headers=auth(), json=BODY)
    assert value(await scrape(client), TOKENS, **LABELS) == 6


async def test_step5_rule13_streamed_tokens_counted_even_if_usage_hidden(client):
    await stream(client)  # usage not asked for, so the client never sees it
    await stream(client, fake="paced")
    assert value(await scrape(client), TOKENS, **LABELS) == 3 + 9


async def test_step5_rule13_per_team_and_model(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, headers=auth(), json=chat_body(model="other-model"))
    await client.post(CHAT, headers=auth(KEY_QWEN), json=BODY)
    found = await scrape(client)
    assert value(found, TOKENS, **LABELS) == 3
    assert value(found, TOKENS, team="alpha", model="other-model") == 3
    assert value(found, TOKENS, team="beta", model=MODEL) == 3


async def test_step5_rule13_nothing_counted_without_usage(client):
    await client.post(CHAT, headers=auth(), json=chat_body(fake="no_usage"))
    await stream(client, fake="no_usage")
    await stream(client, fake="break")
    await client.post(CHAT, headers=auth(), json=chat_body(fake="500"))
    await client.post(CHAT, headers=auth(), json=chat_body(fake="400"))
    assert not series(await scrape(client), TOKENS)
