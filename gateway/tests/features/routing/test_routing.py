"""Requests through the gateway with deployed models: rules 49 to 57 (section J)."""

import asyncio

import httpx

from fakes import fake_vllm
from fakes.keys import KEY_QWEN, KEY_TINY, MODEL, auth, fake_key_loader
from fakes.routes import FakeRoutes, not_ready, ready
from gateway.features.routing.models import ModelRoute, ReadyCopy
from gateway.main import create_app
from support import CHAT, ServerThread, assert_error, chat_body, stream_body


async def _wait_for(client: httpx.AsyncClient, status: int, body: dict, seconds: float = 3):
    response = None
    for _ in range(int(seconds / 0.05)):
        response = await client.post(CHAT, headers=auth(), json=body)
        if response.status_code == status:
            return response
        await asyncio.sleep(0.05)
    return response


async def test_rule_49_apps_use_the_same_address_and_keys(client) -> None:
    response = await client.post(CHAT, headers=auth(), json=chat_body())

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "hello"


async def test_rule_50_new_and_removed_models_are_picked_up_without_a_restart(
    make_client, vllm_url
) -> None:
    routes = FakeRoutes([])
    client = await make_client(route_loader=routes, routes_refresh_seconds=0.05)
    before = await client.post(CHAT, headers=auth(), json=chat_body())

    routes.routes = [ready(MODEL, vllm_url)]
    added = await _wait_for(client, 200, chat_body())
    routes.routes = []
    removed = await _wait_for(client, 404, chat_body())

    assert_error(before, 404, "model_not_found", "invalid_request_error")
    assert added.status_code == 200
    assert_error(removed, 404, "model_not_found", "invalid_request_error")


async def test_rule_51_the_model_field_is_the_registered_name(client) -> None:
    await client.post(CHAT, headers=auth(), json=chat_body(model=MODEL))
    by_version = await client.post(CHAT, headers=auth(), json=chat_body(model=f"{MODEL}:1"))

    assert fake_vllm.calls[-1]["body"]["model"] == MODEL
    assert_error(by_version, 404, "model_not_found", "invalid_request_error")


async def test_rule_52_a_model_with_no_deployment_is_404(client) -> None:
    response = await client.post(CHAT, headers=auth(), json=chat_body(model="not-deployed"))

    assert_error(response, 404, "model_not_found", "invalid_request_error")
    assert response.json()["error"]["message"] == "model 'not-deployed' does not exist"


async def test_rule_53_deployed_but_not_ready_is_503_with_retry_after(make_client) -> None:
    client = await make_client(
        route_loader=FakeRoutes(
            [not_ready(MODEL, "loading"), not_ready("other-model", "restarting")]
        )
    )

    loading = await client.post(CHAT, headers=auth(), json=chat_body())
    restarting = await client.post(CHAT, headers=auth(), json=chat_body(model="other-model"))

    assert_error(loading, 503, "model_not_ready", "api_error")
    assert (
        loading.json()["error"]["message"] == "model 'qwen3-0.6b' is not ready yet (state: loading)"
    )
    assert loading.headers["retry-after"] == "5"
    # A failed model gets its own 503 without Retry-After (Phase 4 drain rule 15).
    assert restarting.json()["error"]["message"] == (
        "model 'other-model' is not ready yet (state: restarting)"
    )
    assert fake_vllm.calls == []


async def test_rule_53_not_ready_does_not_use_up_the_rate_limit(make_client, vllm_url) -> None:
    routes = FakeRoutes([not_ready(MODEL)])
    client = await make_client(route_loader=routes, routes_refresh_seconds=0.05)
    for _ in range(5):
        response = await client.post(CHAT, headers=auth(KEY_TINY), json=chat_body())
        assert response.status_code == 503

    routes.routes = [ready(MODEL, vllm_url)]
    await asyncio.sleep(0.2)
    response = await client.post(CHAT, headers=auth(KEY_TINY), json=chat_body())

    assert response.status_code == 200


async def test_rule_54_requests_go_to_the_least_busy_ready_copy(make_settings, vllm_url) -> None:
    with ServerThread(fake_vllm.app) as second:
        first_host = httpx.URL(vllm_url).netloc.decode()
        second_host = httpx.URL(second.url).netloc.decode()
        # One model name with two ready copies (versions 1 and 2), as the control plane sends it.
        two_copies = ModelRoute(
            MODEL, "ready", (ReadyCopy("1", vllm_url), ReadyCopy("2", second.url))
        )
        routes = FakeRoutes([two_copies])
        # A real server, so a streamed answer is really still in progress while we send more.
        app = create_app(settings=make_settings(), key_loader=fake_key_loader, route_loader=routes)
        with ServerThread(app) as gateway:
            async with httpx.AsyncClient(base_url=gateway.url, timeout=30) as http:
                body = stream_body(fake="slow_stream")
                async with http.stream("POST", CHAT, headers=auth(), json=body) as streaming:
                    chunks = streaming.aiter_bytes()
                    await anext(chunks)  # the long answer has started on one copy, and goes on
                    busy_host = fake_vllm.calls[-1]["host"]
                    for _ in range(3):
                        response = await http.post(CHAT, headers=auth(), json=chat_body())
                        assert response.status_code == 200
                    others = [c["host"] for c in fake_vllm.calls[1:]]

    assert busy_host == first_host
    assert others == [second_host] * 3


async def test_rule_55_models_list_has_only_ready_models_the_key_may_use(make_client, vllm_url):
    client = await make_client(
        route_loader=FakeRoutes(
            [ready(MODEL, vllm_url), ready("other-model", vllm_url), not_ready("loading-model")]
        )
    )

    every_model = await client.get("/v1/models", headers=auth())
    qwen_only = await client.get("/v1/models", headers=auth(KEY_QWEN))

    assert [m["id"] for m in every_model.json()["data"]] == ["other-model", MODEL]
    assert [m["id"] for m in qwen_only.json()["data"]] == [MODEL]


async def test_rule_56_key_model_list_still_applies_to_loading_models(make_client) -> None:
    client = await make_client(route_loader=FakeRoutes([not_ready("other-model")]))

    response = await client.post(CHAT, headers=auth(KEY_QWEN), json=chat_body(model="other-model"))

    assert_error(response, 403, "model_not_allowed", "permission_error")


async def test_rule_57_last_good_list_is_kept_while_the_control_plane_is_down(
    make_client, routes: FakeRoutes
) -> None:
    client = await make_client(routes_refresh_seconds=0.05)
    routes.fail = True
    calls_before = routes.calls
    await asyncio.sleep(0.3)

    response = await client.post(CHAT, headers=auth(), json=chat_body())

    assert routes.calls > calls_before  # it kept trying
    assert response.status_code == 200


async def test_rule_57_before_the_first_list_everything_is_503(make_client, vllm_url) -> None:
    routes = FakeRoutes([ready(MODEL, vllm_url)])
    routes.fail = True
    client = await make_client(route_loader=routes, routes_refresh_seconds=0.05)

    chat = await client.post(CHAT, headers=auth(), json=chat_body())
    models = await client.get("/v1/models", headers=auth())
    routes.fail = False
    recovered = await _wait_for(client, 200, chat_body())

    assert_error(chat, 503, "routes_unavailable", "api_error")
    assert_error(models, 503, "routes_unavailable", "api_error")
    assert recovered.status_code == 200
