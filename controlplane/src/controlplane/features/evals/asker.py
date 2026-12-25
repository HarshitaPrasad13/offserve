"""Sending one eval case straight to a model server (eval rules 12 to 14)."""

from collections.abc import Awaitable, Callable

import httpx

# (url, request body, time limit in seconds) -> the answer's text. Raises CaseFailed.
Asker = Callable[[str, dict, float], Awaitable[str]]


class CaseFailed(Exception):
    """The case got no usable answer. The message says why."""


def http_asker(client: httpx.AsyncClient) -> Asker:
    async def ask(url: str, body: dict, limit_seconds: float) -> str:
        try:
            response = await client.post(url, json=body, timeout=limit_seconds)
        except httpx.TimeoutException:
            raise CaseFailed(f"no answer within {limit_seconds:g} s") from None
        except httpx.HTTPError:
            raise CaseFailed("could not reach the model server") from None
        if response.status_code != 200:
            raise CaseFailed(f"the model server answered {response.status_code}")
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            content = None
        if not isinstance(content, str):
            raise CaseFailed("the model server's answer had no message")
        return content

    return ask
