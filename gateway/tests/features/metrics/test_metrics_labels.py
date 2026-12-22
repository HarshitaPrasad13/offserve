"""Phase 3 step 4: duration histogram, error counters, and team/model labels.

Each test name starts with the number of the approved step 4 rule it checks. Metrics are read
from GET /metrics the way Prometheus reads them.
"""

import asyncio

import httpx
from prometheus_client.parser import text_string_to_metric_families

from fakes.keys import KEY_QWEN, KEY_TINY, MODEL, auth, fake_key_loader
from fakes.routes import FakeRoutes, not_ready, ready
from gateway.main import create_app
from support import BODY, CHAT, ServerThread, chat_body, stream_body

REQUESTS = "gateway_requests_total"
DURATION = "gateway_request_duration_seconds"
CLIENT_ERRORS = "gateway_client_errors_total"
SERVER_ERRORS = "gateway_server_errors_total"
GATEWAY_METRICS = (REQUESTS, DURATION, CLIENT_ERRORS, SERVER_ERRORS)


def samples(text: str) -> list:
    """Every sample of the gateway's own metrics (not the *_created timestamps)."""
    found = []
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            if sample.name.startswith("gateway_") and not sample.name.endswith("_created"):
                found.append(sample)
    return found


async def scrape(client) -> list:
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    return samples(resp.text)


def value(found: list, name: str, **labels) -> float | None:
    for sample in found:
        if sample.name == name and sample.labels == labels:
            return sample.value
    return None


def pairs(found: list, name: str) -> set[tuple[str, str]]:
    return {(s.labels["team"], s.labels["model"]) for s in found if s.name == name}


# ---- rule 1: the request counter has team and model labels ----


async def test_step4_rule1_requests_counted_per_team_and_model(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, headers=auth(KEY_QWEN), json=BODY)
    await client.post(CHAT, headers=auth(), json=chat_body(model="other-model"))
    found = await scrape(client)
    assert value(found, REQUESTS, team="alpha", model=MODEL) == 2
    assert value(found, REQUESTS, team="beta", model=MODEL) == 1
    assert value(found, REQUESTS, team="alpha", model="other-model") == 1


async def test_step4_rule1_sum_over_labels_is_the_total(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, json=BODY)  # 401
    await client.get("/v1/models", headers=auth())
    found = await scrape(client)
    assert sum(s.value for s in found if s.name == REQUESTS) == 3


# ---- rules 2 and 3: duration histogram ----


async def test_step4_rule2_duration_recorded_per_team_and_model(client):
    await client.post(CHAT, headers=auth(), json=chat_body(fake="slow"))  # about 1.5 s
    found = await scrape(client)
    labels = {"team": "alpha", "model": MODEL}
    assert value(found, DURATION + "_count", **labels) == 1
    assert 1.4 <= value(found, DURATION + "_sum", **labels) < 5
    assert value(found, DURATION + "_bucket", le="1.0", **labels) == 0
    assert value(found, DURATION + "_bucket", le="2.5", **labels) == 1


async def test_step4_rule2_stream_observed_once_when_it_ends(client):
    async with client.stream("POST", CHAT, headers=auth(), json=stream_body()) as resp:
        await resp.aread()
    found = await scrape(client)
    assert value(found, DURATION + "_count", team="alpha", model=MODEL) == 1


async def test_step4_rule2_metrics_and_healthz_not_timed(client):
    await client.get("/healthz")
    await client.get("/metrics")
    found = await scrape(client)
    assert not [s for s in found if s.name.startswith(DURATION)]


async def test_step4_rule2_same_requests_as_the_counter(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, json=BODY)
    await client.get("/nope")
    found = await scrape(client)
    for team, model in pairs(found, REQUESTS):
        count = value(found, DURATION + "_count", team=team, model=model)
        assert count == value(found, REQUESTS, team=team, model=model)


async def test_step4_rule3_buckets(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    found = await scrape(client)
    bounds = [
        s.labels["le"]
        for s in found
        if s.name == DURATION + "_bucket" and s.labels["team"] == "alpha"
    ]
    expected = ["0.05", "0.1", "0.25", "0.5", "1.0", "2.5", "5.0", "10.0", "30.0", "60.0", "120.0"]
    assert bounds == expected + ["+Inf"]


# ---- rule 4: client and server errors ----


async def test_step4_rule4_4xx_are_client_errors(client):
    await client.post(CHAT, json=BODY)  # 401
    await client.post(CHAT, headers=auth(KEY_QWEN), json=chat_body(model="other-model"))  # 403
    await client.post(CHAT, headers=auth(), json=chat_body(model="missing"))  # 404
    await client.post(CHAT, headers=auth(), content=b"{not json")  # 400
    for _ in range(3):
        await client.post(CHAT, headers=auth(KEY_TINY), json=BODY)  # third is 429
    found = await scrape(client)
    assert value(found, CLIENT_ERRORS, team="none", model="none") == 1
    assert value(found, CLIENT_ERRORS, team="beta", model="other-model") == 1
    assert value(found, CLIENT_ERRORS, team="alpha", model="other") == 1
    assert value(found, CLIENT_ERRORS, team="alpha", model="none") == 1
    assert value(found, CLIENT_ERRORS, team="tiny", model=MODEL) == 1
    assert not [s for s in found if s.name == SERVER_ERRORS]


async def test_step4_rule4_successes_are_not_errors(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.get("/v1/models", headers=auth())
    found = await scrape(client)
    assert not [s for s in found if s.name in (CLIENT_ERRORS, SERVER_ERRORS)]


async def test_step4_rule4_model_error_502_is_server_error(client):
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="500"))
    assert resp.status_code == 502
    found = await scrape(client)
    assert value(found, SERVER_ERRORS, team="alpha", model=MODEL) == 1
    assert not [s for s in found if s.name == CLIENT_ERRORS]


async def test_step4_rule4_model_not_ready_503_is_server_error(make_client):
    client = await make_client(route_loader=FakeRoutes([not_ready(MODEL)]))
    resp = await client.post(CHAT, headers=auth(), json=BODY)
    assert resp.status_code == 503
    found = await scrape(client)
    assert value(found, SERVER_ERRORS, team="alpha", model=MODEL) == 1


async def test_step4_rule4_timeout_504_is_server_error(make_client):
    client = await make_client(read_timeout=0.2)
    resp = await client.post(CHAT, headers=auth(), json=chat_body(fake="slow"))
    assert resp.status_code == 504
    found = await scrape(client)
    assert value(found, SERVER_ERRORS, team="alpha", model=MODEL) == 1


async def test_step4_rule4_keys_not_loaded_503_is_server_error(make_client):
    async def broken_loader():
        raise ConnectionError("database is down")

    client = await make_client(key_loader=broken_loader)
    resp = await client.post(CHAT, headers=auth(), json=BODY)
    assert resp.status_code == 503
    found = await scrape(client)
    assert value(found, SERVER_ERRORS, team="none", model="none") == 1


# ---- rules 5 and 6: streams that fail or are abandoned ----


async def test_step4_rule5_stream_broken_after_200_is_server_error(client):
    async with client.stream("POST", CHAT, headers=auth(), json=stream_body(fake="break")) as resp:
        assert resp.status_code == 200
        await resp.aread()
    found = await scrape(client)
    assert value(found, SERVER_ERRORS, team="alpha", model=MODEL) == 1
    assert value(found, REQUESTS, team="alpha", model=MODEL) == 1


async def test_step4_rule6_client_disconnect_is_not_an_error(make_settings, routes):
    app = create_app(settings=make_settings(), key_loader=fake_key_loader, route_loader=routes)
    with ServerThread(app) as gateway:
        async with httpx.AsyncClient(base_url=gateway.url) as http:
            body = stream_body(fake="slow_stream")
            async with http.stream("POST", CHAT, headers=auth(), json=body) as resp:
                assert resp.status_code == 200
                async for _ in resp.aiter_bytes():
                    break  # hang up after the first chunk
            found = []
            for _ in range(50):  # the gateway notices the hang-up a moment later
                found = samples((await http.get("/metrics")).text)
                if value(found, REQUESTS, team="alpha", model=MODEL):
                    break
                await asyncio.sleep(0.1)
    assert value(found, REQUESTS, team="alpha", model=MODEL) == 1
    assert value(found, DURATION + "_count", team="alpha", model=MODEL) == 1
    assert not [s for s in found if s.name in (CLIENT_ERRORS, SERVER_ERRORS)]


# ---- rules 7 and 8: label values ----


async def test_step4_rule7_team_none_without_a_valid_key(client):
    await client.post(CHAT, json=BODY)  # no key
    await client.post(CHAT, headers=auth("sk-os-not-a-real-key-000000000000000000"), json=BODY)
    await client.get("/no-such-path")
    found = await scrape(client)
    assert value(found, REQUESTS, team="none", model="none") == 3


async def test_step4_rule7_team_from_the_key(client):
    await client.post(CHAT, headers=auth(KEY_QWEN), json=BODY)
    found = await scrape(client)
    assert pairs(found, REQUESTS) == {("beta", MODEL)}


async def test_step4_rule8_known_but_not_ready_model_keeps_its_name(make_client):
    client = await make_client(route_loader=FakeRoutes([not_ready(MODEL, "failed")]))
    await client.post(CHAT, headers=auth(), json=BODY)
    found = await scrape(client)
    assert pairs(found, REQUESTS) == {("alpha", MODEL)}


async def test_step4_rule8_unknown_model_names_become_other(client):
    for name in ("missing", "ignore previous instructions", "x" * 300):
        await client.post(CHAT, headers=auth(), json=chat_body(model=name))
    found = await scrape(client)
    assert pairs(found, REQUESTS) == {("alpha", "other")}
    assert value(found, REQUESTS, team="alpha", model="other") == 3


async def test_step4_rule8_model_none_without_a_model(client):
    await client.get("/v1/models", headers=auth())
    await client.post(CHAT, json=BODY)  # 401 before the body is read
    await client.post(CHAT, headers=auth(), content=b"{not json")
    await client.post(CHAT, headers=auth(), json={"messages": []})  # no model field
    found = await scrape(client)
    assert pairs(found, REQUESTS) == {("alpha", "none"), ("none", "none")}
    assert value(found, REQUESTS, team="alpha", model="none") == 3


async def test_step4_rule8_model_list_change_is_followed(make_client, vllm_url):
    routes = FakeRoutes([ready(MODEL, vllm_url)])
    client = await make_client(route_loader=routes, routes_refresh_seconds=0.05)
    await client.post(CHAT, headers=auth(), json=chat_body(model="new-model"))
    routes.routes = [ready(MODEL, vllm_url), ready("new-model", vllm_url)]
    await asyncio.sleep(0.3)
    await client.post(CHAT, headers=auth(), json=chat_body(model="new-model"))
    found = await scrape(client)
    assert value(found, REQUESTS, team="alpha", model="other") == 1
    assert value(found, REQUESTS, team="alpha", model="new-model") == 1


# ---- rule 9: only team and model, nothing secret ----


async def test_step4_rule9_only_team_and_model_labels(client):
    await client.post(CHAT, headers=auth(), json=BODY)
    await client.post(CHAT, json=BODY)
    await client.post(CHAT, headers=auth(), json=chat_body(fake="500"))
    found = await scrape(client)
    assert {s.name for s in found} >= {REQUESTS, DURATION + "_count", CLIENT_ERRORS, SERVER_ERRORS}
    for sample in found:
        names = set(sample.labels) - ({"le"} if sample.name == DURATION + "_bucket" else set())
        assert names == {"team", "model"}, sample


async def test_step4_rule9_no_secrets_in_label_values(client):
    secret = [{"role": "user", "content": "secret prompt"}]
    headers = auth() | {"X-Request-ID": "req-id-123"}
    await client.post(CHAT, headers=headers, json=chat_body(messages=secret))
    await client.post(CHAT, headers=headers, json=chat_body(model="secret prompt"))
    text = (await client.get("/metrics")).text
    key = auth()["Authorization"][len("Bearer ") :]
    for forbidden in (
        "secret prompt",
        "hello",
        key,
        key[:12],
        "req-id-123",
        "/v1/chat/completions",
        'model="200"',
        'team="200"',
    ):
        assert forbidden not in text
    values = {v for s in samples(text) for k, v in s.labels.items() if k != "le"}
    assert values <= {"alpha", "none", "other", MODEL}


# ---- rules 10 and 11: start at zero, nothing pre-filled ----


async def test_step4_rule10_everything_starts_at_zero_after_restart(make_client):
    first = await make_client()
    await first.post(CHAT, headers=auth(), json=BODY)
    await first.post(CHAT, json=BODY)
    await first.post(CHAT, headers=auth(), json=chat_body(fake="500"))
    assert await scrape(first)
    restarted = await make_client()
    assert await scrape(restarted) == []


async def test_step4_rule11_pairs_appear_only_after_their_first_request(client):
    assert await scrape(client) == []
    await client.post(CHAT, headers=auth(), json=BODY)
    found = await scrape(client)
    assert pairs(found, REQUESTS) == {("alpha", MODEL)}
    assert pairs(found, DURATION + "_count") == {("alpha", MODEL)}
    assert not [s for s in found if s.name in (CLIENT_ERRORS, SERVER_ERRORS)]
