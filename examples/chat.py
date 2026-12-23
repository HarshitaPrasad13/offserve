# /// script
# requires-python = ">=3.12"
# dependencies = ["openai>=1.0,<3"]
# ///
"""Chat with offserve through the OpenAI SDK.

    OFFSERVE_API_KEY=sk-os-... uv run examples/chat.py

The gateway serves HTTPS with a certificate from the local CA that ./dev.sh made (Phase 5
step 6). This trusts that CA only: certs/ca.crt, or the file in OFFSERVE_CA_FILE.

The model: OFFSERVE_MODEL if it is set; otherwise the first model the gateway lists for this
key (GET /v1/models: models that are ready and that the key may use, sorted by name).

max_tokens is not set on purpose: the gateway fills in its default.
"""

import os
import ssl
import sys
from pathlib import Path

import httpx  # installed with the openai package
import openai
from openai import OpenAI

NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}


def main() -> None:
    api_key = os.environ.get("OFFSERVE_API_KEY")
    if not api_key:
        sys.exit("Set OFFSERVE_API_KEY (create a team, then: platform keys create --team NAME)")
    base_url = os.environ.get("OFFSERVE_BASE_URL", "https://localhost:8000/v1")
    default_ca = Path(__file__).resolve().parent.parent / "certs" / "ca.crt"
    ca_file = os.environ.get("OFFSERVE_CA_FILE", str(default_ca))
    try:
        trusted = ssl.create_default_context(cafile=ca_file)
    except (OSError, ssl.SSLError):
        sys.exit(f"Cannot read the CA file {ca_file}; ./dev.sh up makes certs/ca.crt")
    client = OpenAI(api_key=api_key, base_url=base_url, http_client=httpx.Client(verify=trusted))
    model = choose_model(client, base_url)

    reply = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Say hello in one short sentence."}],
        extra_body=NO_THINKING,
    )
    print("Normal:", reply.choices[0].message.content)

    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Count from 1 to 5."}],
        stream=True,
        extra_body=NO_THINKING,
    )
    print("Stream: ", end="", flush=True)
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            print(chunk.choices[0].delta.content, end="", flush=True)
    print()


def choose_model(client: OpenAI, base_url: str) -> str:
    """OFFSERVE_MODEL, or the first model /v1/models lists. Says which, on the first line."""
    chosen = os.environ.get("OFFSERVE_MODEL", "").strip()
    if chosen:
        print(f"Model: {chosen} (from OFFSERVE_MODEL)")
        return chosen
    try:
        models = [m.id for m in client.models.list()]
    except openai.APIStatusError as exc:
        sys.exit(f"Cannot list models at {base_url}: {_message(exc)} ({exc.status_code})")
    except openai.APIConnectionError as exc:
        sys.exit(f"Cannot list models at {base_url}: {_connection_problem(exc)}")
    if not models:
        sys.exit(
            "No model is ready for this key; deploy one (platform deploy MODEL:VERSION --wait) "
            "or set OFFSERVE_MODEL"
        )
    print(f"Model: {models[0]} (first ready model; set OFFSERVE_MODEL to choose)")
    return models[0]


def _message(exc: openai.APIStatusError) -> str:
    """The gateway's own error message (OpenAI format), or the HTTP reason."""
    body = exc.body if isinstance(exc.body, dict) else {}
    error = body.get("error", body)
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        return error["message"]
    return exc.response.reason_phrase or "request failed"


def _connection_problem(exc: BaseException) -> str:
    """Why the connection failed, in one line: an untrusted certificate, or the cause."""
    reason = "cannot connect"
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, ssl.SSLCertVerificationError):
            return "the gateway's certificate is not trusted; set OFFSERVE_CA_FILE to certs/ca.crt"
        if str(seen) and seen is not exc:
            reason = str(seen)
        seen = seen.__cause__ or seen.__context__
    return reason


if __name__ == "__main__":
    main()
