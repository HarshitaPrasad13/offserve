# /// script
# requires-python = ">=3.12"
# dependencies = ["openai>=1.0,<3"]
# ///
"""Chat with offserve through the OpenAI SDK.

    OFFSERVE_API_KEY=sk-os-... uv run examples/chat.py

max_tokens is not set on purpose: the gateway fills in its default.
"""

import os
import sys

from openai import OpenAI

MODEL = "qwen3-0.6b"
NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}


def main() -> None:
    api_key = os.environ.get("OFFSERVE_API_KEY")
    if not api_key:
        sys.exit("Set OFFSERVE_API_KEY (create a team, then: platform keys create --team NAME)")
    base_url = os.environ.get("OFFSERVE_BASE_URL", "http://localhost:8000/v1")
    client = OpenAI(api_key=api_key, base_url=base_url)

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
