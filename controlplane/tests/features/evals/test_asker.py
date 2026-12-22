"""Phase 4 eval rules 12 to 14: how one case is sent to a model server over HTTP."""

import json

import httpx
import pytest

from controlplane.features.evals.asker import CaseFailed, http_asker

URL = "http://offserve-model-x:8080/v1/chat/completions"
BODY = {"messages": [{"role": "user", "content": "hi"}], "temperature": 0, "max_tokens": 64}


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_eval_rule12_posts_the_body_and_returns_the_answer_text() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Paris"}}]})

    async with _client(handler) as client:
        assert await http_asker(client)(URL, BODY, 60) == "Paris"
    assert seen == [(URL, BODY)]


async def test_eval_rule14_a_case_that_takes_too_long_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with _client(handler) as client:
        with pytest.raises(CaseFailed, match=r"^no answer within 60 s$"):
            await http_asker(client)(URL, BODY, 60)


async def test_eval_rule14_an_http_error_fails_the_case() -> None:
    async with _client(lambda r: httpx.Response(500, text="boom")) as client:
        with pytest.raises(CaseFailed, match=r"^the model server answered 500$"):
            await http_asker(client)(URL, BODY, 60)


async def test_eval_rule14_an_unreachable_server_fails_the_case() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with _client(handler) as client:
        with pytest.raises(CaseFailed, match=r"^could not reach the model server$"):
            await http_asker(client)(URL, BODY, 60)


async def test_eval_rule14_an_answer_without_a_message_fails_the_case() -> None:
    async with _client(lambda r: httpx.Response(200, json={"oops": 1})) as client:
        with pytest.raises(CaseFailed, match=r"^the model server's answer had no message$"):
            await http_asker(client)(URL, BODY, 60)
