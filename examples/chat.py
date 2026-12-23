# /// script
# requires-python = ">=3.12"
# dependencies = ["openai>=1.0,<3"]
# ///
"""Chat with offserve through the OpenAI SDK.

    OFFSERVE_API_KEY=sk-os-... uv run examples/chat.py

The gateway serves HTTPS with a certificate from the local CA that ./dev.sh made (Phase 5
step 6). This trusts that CA only: certs/ca.crt, or the file in OFFSERVE_CA_FILE.

max_tokens is not set on purpose: the gateway fills in its default.
"""

import os
import ssl
import sys
from pathlib import Path

import httpx  # installed with the openai package
from openai import OpenAI

MODEL = "qwen3-0.6b"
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

    reply = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": "Say hello in one short sentence."}],
        extra_body=NO_THINKING,
    )
    print("Normal:", reply.choices[0].message.content)

    stream = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": "Count from 1 to 5."}],
        stream=True,
        extra_body=NO_THINKING,
    )
    print("Stream: ", end="", flush=True)
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            print(chunk.choices[0].delta.content, end="", flush=True)
    print()


if __name__ == "__main__":
    main()
