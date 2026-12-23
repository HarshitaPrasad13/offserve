from typing import Any, NoReturn

import httpx
import typer

from platform_cli.core.config import CliError, Settings, load_settings

TIMEOUT_SECONDS = 10.0
# For requests that read whole model files (add, verify): connecting must still be quick, but
# the answer may take as long as hashing takes.
NO_READ_TIMEOUT = httpx.Timeout(TIMEOUT_SECONDS, read=None)


def call(
    method: str,
    path: str,
    json: dict[str, Any] | None = None,
    *,
    params: dict[str, Any] | None = None,
    timeout: float | httpx.Timeout = TIMEOUT_SECONDS,
    settings: Settings | None = None,
) -> Any:
    """Like api_request, but an error is printed as one line on stderr and exits with code 1."""
    try:
        return api_request(
            method, path, json=json, params=params, timeout=timeout, settings=settings
        )
    except CliError as exc:
        fail(str(exc))


def fail(message: str) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(1)


def api_request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float | httpx.Timeout = TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
    settings: Settings | None = None,
) -> Any:
    """Call the control plane admin API and return the decoded JSON body.

    Uses the saved login unless `settings` says otherwise (login itself, and admin init)."""
    settings = settings or load_settings()
    headers = {"Authorization": f"Bearer {settings.token}"} if settings.token else {}
    try:
        with httpx.Client(
            base_url=settings.url, headers=headers, timeout=timeout, transport=transport
        ) as http:
            response = http.request(method, path, json=json, params=params)
    except httpx.HTTPError as exc:
        reason = str(exc) or type(exc).__name__
        raise CliError(f"cannot reach the control plane at {settings.url}: {reason}") from None

    # A redirect is an error too: a password or token is never sent on to another address.
    if not response.is_success:
        raise CliError(f"request failed ({response.status_code}): {_error_detail(response)}")
    try:
        return response.json()
    except ValueError:
        raise CliError("the control plane returned a response that is not JSON") from None


def _error_detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):  # FastAPI validation errors
        return "; ".join(_validation_message(item) for item in detail if isinstance(item, dict))
    return response.reason_phrase or "unknown error"


def _validation_message(item: dict[str, Any]) -> str:
    """`Value error, a model name may use ...` -> `a model name may use ...`"""
    return str(item.get("msg", item)).removeprefix("Value error, ")
