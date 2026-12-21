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


def _chunk(text: str) -> str:
    choice = {"index": 0, "delta": {"content": text}, "finish_reason": None}
    payload = {"id": "c1", "object": "chat.completion.chunk", "choices": [choice], "usage": None}
    return f"data: {json.dumps(payload)}\n\n"


async def _stream(body: dict, mode: str | None):
    total = 200 if mode == "slow_stream" else 3
    sent = 0
    try:
        for i in range(total):
            yield _chunk(f"tok{i}")
            sent += 1
            if mode == "slow_stream":
                await asyncio.sleep(0.05)
            if mode == "break" and sent == 2:
                raise RuntimeError("simulated crash mid-stream")
        if (body.get("stream_options") or {}).get("include_usage"):
            usage_chunk = {
                "id": "c1",
                "object": "chat.completion.chunk",
                "choices": [],
                "usage": USAGE,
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
    return {
        "id": "c1",
        "object": "chat.completion",
        "model": body["model"],
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": USAGE,
    }
