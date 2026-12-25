import ssl
from typing import Any, NoReturn

import httpx
import typer

from platform_cli.core.config import CliError, Settings, ca_file, load_settings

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
    if not settings.url.startswith("https://"):
        raise CliError("PLATFORM_URL must start with https://")
    headers = {"Authorization": f"Bearer {settings.token}"} if settings.token else {}
    try:
        with httpx.Client(
            base_url=settings.url,
            headers=headers,
            timeout=timeout,
            transport=transport,
            verify=_trusted(),
        ) as http:
            response = http.request(method, path, json=json, params=params)
    except httpx.HTTPError as exc:
        if _untrusted_certificate(exc):
            raise CliError(
                "the control plane's certificate is not trusted; "
                "set PLATFORM_CA_FILE to certs/ca.crt"
            ) from None
        reason = str(exc) or type(exc).__name__
        raise CliError(f"cannot reach the control plane at {settings.url}: {reason}") from None

    # A redirect is an error too: a password or token is never sent on to another address.
    if not response.is_success:
        raise CliError(f"request failed ({response.status_code}): {_error_detail(response)}")
    try:
        return response.json()
    except ValueError:
        raise CliError("the control plane returned a response that is not JSON") from None


def _trusted() -> ssl.SSLContext | bool:
    """Only the CA in PLATFORM_CA_FILE if it is set, else the system's trust store. The name
    is always checked."""
    path = ca_file()
    if not path:
        return True
    try:
        return ssl.create_default_context(cafile=path)
    except (OSError, ssl.SSLError):
        raise CliError(f"cannot read PLATFORM_CA_FILE {path}") from None


def _untrusted_certificate(exc: BaseException) -> bool:
    """Whether the connection failed because the certificate did not check out (unknown CA,
    wrong name, expired). Nothing was sent then."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, ssl.SSLCertVerificationError):
            return True
        seen = seen.__cause__ or seen.__context__
    return "CERTIFICATE_VERIFY_FAILED" in str(exc)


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
