"""A tiny stand-in for vLLM's OpenAI server. Tests steer it with an extra body field "fake"."""

import asyncio
import json
import threading

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

app = FastAPI()
calls: list[dict] = []
stream_closed_early = threading.Event()

USAGE = {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}
# "paced": 5 chunks 0.1 s apart, but usage reports 9 tokens (a chunk is not always one token).
PACED_CHUNKS, PACED_GAP, PACED_TOKENS = 5, 0.1, 9


def _usage(mode: str | None) -> dict:
    completion = {"paced": PACED_TOKENS, "one_token": 1, "usage_only": 0}.get(mode, 3)
    return {"prompt_tokens": 5, "completion_tokens": completion, "total_tokens": 5 + completion}


def _chunk(text: str) -> str:
    choice = {"index": 0, "delta": {"content": text}, "finish_reason": None}
    payload = {"id": "c1", "object": "chat.completion.chunk", "choices": [choice], "usage": None}
    return f"data: {json.dumps(payload)}\n\n"


async def _stream(body: dict, mode: str | None):
    chunks = {"slow_stream": 200, "paced": PACED_CHUNKS, "one_token": 1, "usage_only": 0}
    total = chunks.get(mode, 3)
    sent = 0
    try:
        for i in range(total):
            yield _chunk(f"tok{i}")
            sent += 1
            if mode == "slow_stream":
                await asyncio.sleep(0.05)
            if mode == "paced" and sent < total:
                await asyncio.sleep(PACED_GAP)
            if mode == "break" and sent == 2:
                raise RuntimeError("simulated crash mid-stream")
        if (body.get("stream_options") or {}).get("include_usage") and mode != "no_usage":
            usage_chunk = {
                "id": "c1",
                "object": "chat.completion.chunk",
                "choices": [],
                "usage": _usage(mode),
            }
            yield f"data: {json.dumps(usage_chunk)}\n\n"
        yield "data: [DONE]\n\n"
    finally:
        if sent < total:
            stream_closed_early.set()


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    calls.append(
        {
            "body": body,
            "request_id": request.headers.get("x-request-id"),
            "host": request.headers.get("host"),
        }
    )
    mode = body.get("fake")

    if mode == "500":
        return JSONResponse({"error": {"message": "boom"}}, status_code=500)
    if mode == "400":
        error = {"message": "prompt is too long", "type": "BadRequestError", "code": 400}
        return JSONResponse({"error": error}, status_code=400)
    if mode == "400text":
        return PlainTextResponse("nope", status_code=400)
    if mode == "slow":
        await asyncio.sleep(1.5)

    if body.get("stream"):
        return StreamingResponse(_stream(body, mode), media_type="text/event-stream")
    message = {"role": "assistant", "content": "hello"}
    answer = {
        "id": "c1",
        "object": "chat.completion",
        "model": body["model"],
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": USAGE,
    }
    if mode == "no_usage":
        del answer["usage"]
    return answer
