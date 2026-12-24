"""Benchmark client (Phase 7 step 1): sends the fixed prompts at N parallel users and prints one
JSON line per request, then one line for the repeat. Standard library only, because it runs in
the plain `python:3.12.16-slim-bookworm` image on the install's internal model network
(bench/run.sh starts it; docs/benchmarks.md explains the numbers).

    client.py run --url URL --path gateway|direct --model NAME --version V --users N
                  --repeat R --requests N --max-tokens N --prompts FILE [--cafile F] [--key-stdin]
    client.py props --url BASE_URL        # llama.cpp's slot count, from GET /props
    client.py ready --url URL --model NAME --timeout S [--cafile F] [--key-stdin]
        # one 1-token chat about every second until one succeeds (exit 0) or S seconds pass
        # (exit 1): the gateway re-reads its routes every 2 s and its keys every 5 s

With --key-stdin the API key is read from the first line of standard input. It is sent only in
the Authorization header and never printed. Exit 3 if any request failed.
"""

from __future__ import annotations

import argparse
import http.client
import json
import queue
import ssl
import sys
import threading
import time
import urllib.parse

TIMEOUT_SECONDS = 300


def _connect(url: str, cafile: str | None) -> tuple[http.client.HTTPConnection, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        context = ssl.create_default_context(cafile=cafile)
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            parts.hostname, parts.port or 443, timeout=TIMEOUT_SECONDS, context=context
        )
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=TIMEOUT_SECONDS)
    return conn, parts.path or "/"


def _has_text(chunk: dict) -> bool:
    for choice in chunk.get("choices") or []:
        delta = choice.get("delta") or {}
        if delta.get("content") or delta.get("reasoning_content"):
            return True
    return False


def one_request(url: str, cafile: str | None, key: str | None, body: dict) -> dict:
    """Sends one streamed chat and times it. Times are seconds from sending the request."""
    result: dict = {
        "ttft": None,
        "latency": None,
        "tbt": [],
        "completion_tokens": 0,
        "decode_time": None,
        "ok": False,
        "error": None,
    }
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    start = time.perf_counter()
    first = last = None
    usage = None
    done = False
    conn = None
    try:
        conn, path = _connect(url, cafile)
        conn.request("POST", path, body=json.dumps(body), headers=headers)
        resp = conn.getresponse()
        if resp.status != 200:
            detail = resp.read(200).decode("utf-8", "replace").strip()
            result["error"] = f"HTTP {resp.status}: {detail}"
            result["latency"] = time.perf_counter() - start
            return result
        while True:
            raw = resp.readline()
            if not raw:
                break
            line = raw.strip()
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                done = True
                break
            chunk = json.loads(data)
            if chunk.get("usage"):
                usage = chunk["usage"]
            if _has_text(chunk):
                now = time.perf_counter()
                if first is None:
                    first = now
                else:
                    result["tbt"].append(now - last)
                last = now
    except (OSError, ValueError, http.client.HTTPException) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            conn.close()
    end = time.perf_counter()
    result["latency"] = end - start
    if first is not None:
        result["ttft"] = first - start
        result["decode_time"] = last - first
    if result["error"]:
        return result
    tokens = (usage or {}).get("completion_tokens") or 0
    result["completion_tokens"] = tokens
    if not done:
        result["error"] = "stream ended without [DONE]"
    elif usage is None:
        result["error"] = "no usage in the stream"
    elif tokens <= 0 or first is None:
        result["error"] = "no tokens in the answer"
    else:
        result["ok"] = True
    return result


def run(args: argparse.Namespace) -> int:
    key = sys.stdin.readline().strip() if args.key_stdin else None
    prompts = [json.loads(line) for line in open(args.prompts, encoding="utf-8") if line.strip()]
    jobs: queue.Queue[int] = queue.Queue()
    for i in range(args.requests):
        jobs.put(i)
    lock = threading.Lock()
    failed = 0

    def worker() -> None:
        nonlocal failed
        while True:
            try:
                i = jobs.get_nowait()
            except queue.Empty:
                return
            prompt = prompts[i % len(prompts)]
            body = {
                "model": args.model,
                "messages": [{"role": "user", "content": prompt["prompt"]}],
                "temperature": 0,
                "max_tokens": args.max_tokens,
                "stream": True,
                "stream_options": {"include_usage": True},
                "chat_template_kwargs": {"enable_thinking": False},
            }
            result = one_request(args.url, args.cafile, key, body)
            line = {
                "type": "request",
                "version": args.version,
                "path": args.path,
                "users": args.users,
                "repeat": args.repeat,
                "request": i,
                "prompt_id": prompt["id"],
                **result,
            }
            with lock:
                if not result["ok"]:
                    failed += 1
                print(json.dumps(line), flush=True)

    started = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(args.users)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - started
    print(
        json.dumps(
            {
                "type": "repeat",
                "version": args.version,
                "path": args.path,
                "users": args.users,
                "repeat": args.repeat,
                "wall": wall,
            }
        ),
        flush=True,
    )
    return 3 if failed else 0


def props(args: argparse.Namespace) -> int:
    conn, _ = _connect(args.url, None)
    try:
        conn.request("GET", "/props")
        resp = conn.getresponse()
        data = json.loads(resp.read())
    finally:
        conn.close()
    print(json.dumps({"total_slots": data.get("total_slots")}))
    return 0


def ready(args: argparse.Namespace) -> int:
    key = sys.stdin.readline().strip() if args.key_stdin else None
    body = {
        "model": args.model,
        "messages": [{"role": "user", "content": "Say OK."}],
        "temperature": 0,
        "max_tokens": 1,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    deadline = time.monotonic() + args.timeout
    while True:
        tried = time.monotonic()
        if one_request(args.url, args.cafile, key, body)["ok"]:
            return 0
        if tried + 1 >= deadline:
            return 1
        time.sleep(max(0.0, 1 - (time.monotonic() - tried)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--url", required=True)
    r.add_argument("--path", required=True, choices=("gateway", "direct"))
    r.add_argument("--model", required=True)
    r.add_argument("--version", required=True)
    r.add_argument("--users", required=True, type=int)
    r.add_argument("--repeat", required=True, type=int)
    r.add_argument("--requests", required=True, type=int)
    r.add_argument("--max-tokens", required=True, type=int)
    r.add_argument("--prompts", required=True)
    r.add_argument("--cafile")
    r.add_argument("--key-stdin", action="store_true")
    p = sub.add_parser("props")
    p.add_argument("--url", required=True)
    w = sub.add_parser("ready")
    w.add_argument("--url", required=True)
    w.add_argument("--model", required=True)
    w.add_argument("--timeout", required=True, type=float)
    w.add_argument("--cafile")
    w.add_argument("--key-stdin", action="store_true")
    args = parser.parse_args()
    return {"run": run, "props": props, "ready": ready}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
