import json

from pydantic import BaseModel, ConfigDict, ValidationError

from gateway.core.config import Settings
from gateway.core.errors import ApiError


class ChatRequest(BaseModel):
    """Only the fields the gateway checks. Everything else is forwarded to vLLM unchanged."""

    model_config = ConfigDict(extra="allow", strict=True)

    model: str
    stream: bool = False
    max_tokens: int | None = None
    max_completion_tokens: int | None = None


def parse_chat_request(raw: bytes, settings: Settings) -> tuple[dict, ChatRequest]:
    """Returns (body to forward, parsed view of it). Raises 400 on anything invalid."""
    try:
        body = json.loads(raw)
    except ValueError:
        raise ApiError(400, "invalid_request", "request body must be valid JSON") from None
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_request", "request body must be a JSON object")

    try:
        chat = ChatRequest.model_validate(body)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "body"
        raise ApiError(400, "invalid_request", f"{where}: {first['msg']}") from None

    cap = settings.max_tokens_cap
    for name in ("max_tokens", "max_completion_tokens"):
        value = getattr(chat, name)
        if value is None:
            continue
        if value < 1:
            raise ApiError(400, "invalid_request", f"{name} must be at least 1")
        if value > cap:
            raise ApiError(400, "max_tokens_too_large", f"{name} must be at most {cap}")

    if chat.max_tokens is None and chat.max_completion_tokens is None:
        body["max_tokens"] = settings.default_max_tokens
    return body, chat
