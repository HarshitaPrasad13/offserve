"""Phase 4 step 1 (draining), gateway side. Each test name starts with the number of the
approved drain rule it checks. A draining copy is one the control plane has taken out of the
route list; the gateway learns this at its next route refresh."""

import asyncio
import time

from fakes import fake_vllm
from fakes.keys import MODEL, auth
from fakes.routes import FakeRoutes, not_ready, ready
from support import CHAT, assert_error, chat_body, events, stream_body


async def test_drain_rule2_and_rule3_new_requests_refused_while_a_running_stream_finishes(
    make_client, vllm_url
) -> None:
    routes = FakeRoutes([ready(MODEL, vllm_url)])
    client = await make_client(route_loader=routes, routes_refresh_seconds=0.02)

    async def drain_midway():
        await asyncio.sleep(0.1)
        routes.routes = []  # the control plane set the only copy to draining
        await asyncio.sleep(0.1)
        return await client.post(CHAT, headers=auth(), json=chat_body()), time.monotonic()

    started = time.monotonic()
    running, (new_request, refused_at) = await asyncio.gather(
        client.post(CHAT, headers=auth(), json=stream_body(fake="paced")), drain_midway()
    )
    finished_at = time.monotonic()

    # The new request was refused while the old stream was still running...
    assert refused_at - started < 0.35 < finished_at - started
    assert_error(new_request, 404, "model_not_found", "invalid_request_error")
    # ...and the old stream still got its whole answer.
    assert running.status_code == 200
    chunks = events(running)
    assert chunks[-1] == "[DONE]"
    assert len(chunks) == fake_vllm.PACED_CHUNKS + 1
    assert not fake_vllm.stream_closed_early.is_set()


async def test_drain_rule15_failed_model_is_503_without_retry_after(make_client) -> None:
    client = await make_client(route_loader=FakeRoutes([not_ready(MODEL, "failed")]))

    response = await client.post(CHAT, headers=auth(), json=chat_body())

    assert_error(response, 503, "model_failed", "api_error")
    assert response.json()["error"]["message"] == (
        "model 'qwen3-0.6b' has failed and will not come back by itself; "
        "an admin must deploy it again"
    )
    assert "retry-after" not in response.headers
    assert fake_vllm.calls == []


async def test_drain_rule15_failed_model_streaming_request_gets_the_same_503(make_client) -> None:
    client = await make_client(route_loader=FakeRoutes([not_ready(MODEL, "failed")]))

    response = await client.post(CHAT, headers=auth(), json=stream_body())

    assert_error(response, 503, "model_failed", "api_error")
    assert "retry-after" not in response.headers


async def test_drain_rule16_restarting_model_keeps_not_ready_with_retry_after(
    make_client,
) -> None:
    client = await make_client(route_loader=FakeRoutes([not_ready(MODEL, "restarting")]))

    response = await client.post(CHAT, headers=auth(), json=chat_body())

    assert_error(response, 503, "model_not_ready", "api_error")
    assert response.json()["error"]["message"] == (
        "model 'qwen3-0.6b' is not ready yet (state: restarting)"
    )
    assert response.headers["retry-after"] == "5"
