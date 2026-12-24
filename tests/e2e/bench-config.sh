#!/usr/bin/env bash
# Checks the CPU benchmark (Phase 7 step 1, rules 1 to 16) without a stack, a model or a network:
# - bench/client.py against a small fake streaming server on 127.0.0.1;
# - bench/summarize.py on hand-made raw data with known answers;
# - bench/run.sh with stand-ins for `uv` (the platform CLI) and `docker`, a fake /proc/meminfo
#   and a temporary reports folder, so nothing is deployed and no key is ever real.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
FAILED=0
TMP="$(mktemp -d)"
SERVER_PID=""
cleanup() {
  [[ -n "$SERVER_PID" ]] && kill "$SERVER_PID" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
# check NAME COMMAND...: PASS if the command succeeds.
check() {
  local name="$1"
  shift
  if "$@" >/dev/null 2>&1; then pass "$name"; else fail "$name"; fi
}

for f in bench/run.sh bench/client.py bench/summarize.py bench/prompts.jsonl; do
  if [[ ! -f "$f" ]]; then
    fail "rule 1: $f exists"
  fi
done
if [[ "$FAILED" != 0 ]]; then
  echo "bench files missing; the other checks cannot run"
  exit 1
fi

# --- Part A: bench/client.py against a fake streaming server ---------------------------------

cat >"$TMP/fake_server.py" <<'EOF'
"""Fake OpenAI-style streaming server: 50 ms to the first token, then 5 tokens 20 ms apart.
Logs each request (body, Authorization header) and the most requests it had at once."""
import json, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = sys.argv[1]
lock = threading.Lock()
state = {"inflight": 0, "max": 0, "flaky": 0}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/props":
            body = json.dumps({"total_slots": 4}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.end_headers(); self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        with lock:
            state["inflight"] += 1
            state["max"] = max(state["max"], state["inflight"])
            with open(LOG, "a") as f:
                f.write(json.dumps({"body": body, "auth": self.headers.get("Authorization"),
                                    "max_inflight": state["max"]}) + "\n")
        try:
            text = body["messages"][-1]["content"]
            if body.get("model") == "flaky":
                with lock:
                    state["flaky"] += 1
                    if state["flaky"] <= 2:
                        self.send_response(502); self.end_headers(); self.wfile.write(b"no route"); return
            if "FAIL" in text:
                self.send_response(500); self.end_headers(); self.wfile.write(b"boom"); return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            def send(obj):
                self.wfile.write(b"data: " + json.dumps(obj).encode() + b"\n\n"); self.wfile.flush()
            send({"choices": [{"delta": {"role": "assistant"}}]})
            time.sleep(0.05)
            for i in range(5):
                if i: time.sleep(0.02)
                send({"choices": [{"delta": {"content": f"t{i} "}}]})
            send({"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 5}})
            self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()
        finally:
            with lock:
                state["inflight"] -= 1

srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
print(srv.server_address[1], flush=True)
srv.serve_forever()
EOF

python3 -I "$TMP/fake_server.py" "$TMP/server.log" >"$TMP/port" &
SERVER_PID=$!
for _ in $(seq 50); do [[ -s "$TMP/port" ]] && break; sleep 0.1; done
PORT="$(cat "$TMP/port")"
URL="http://127.0.0.1:$PORT"
TEST_KEY="sk-os-benchtestkey-0123456789"

# client ARGS...: runs bench/client.py run with a fake key on stdin; sets CODE.
client() {
  CODE=0
  printf '%s\n' "$TEST_KEY" | python3 -I bench/client.py run "$@" >"$TMP/client.out" \
    2>"$TMP/client.err" || CODE=$?
}

: >"$TMP/server.log"
client --url "$URL/v1/chat/completions" --path gateway --model qwen3-0.6b-gguf --version 1 \
  --users 2 --repeat 1 --requests 16 --max-tokens 16 --prompts bench/prompts.jsonl --key-stdin

check "rule 4: bench/prompts.jsonl holds 8 fixed prompts with unique ids" python3 -I -c '
import json, sys
rows = [json.loads(l) for l in open("bench/prompts.jsonl") if l.strip()]
assert len(rows) == 8 and len({r["id"] for r in rows}) == 8 and all(r["prompt"] for r in rows)'

check "rule 4: each request: temperature 0, max_tokens, streamed with usage, thinking off, the model" \
  python3 -I -c '
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
assert len(rows) == 16
for r in rows:
    b = r["body"]
    assert b["temperature"] == 0 and b["max_tokens"] == 16 and b["stream"] is True
    assert b["stream_options"] == {"include_usage": True}
    assert b["chat_template_kwargs"] == {"enable_thinking": False}
    assert b["model"] == "qwen3-0.6b-gguf"' "$TMP/server.log"

check "rule 4: 16 requests use each of the 8 prompts twice" python3 -I -c '
import collections, json, sys
seen = collections.Counter(json.loads(l)["body"]["messages"][-1]["content"] for l in open(sys.argv[1]))
prompts = [json.loads(l)["prompt"] for l in open("bench/prompts.jsonl") if l.strip()]
assert sorted(seen.values()) == [2] * 8 and set(seen) == set(prompts)' "$TMP/server.log"

check "rule 1: N users means exactly N requests at once, never more" python3 -I -c '
import json, sys
print(max(json.loads(l)["max_inflight"] for l in open(sys.argv[1])))
assert max(json.loads(l)["max_inflight"] for l in open(sys.argv[1])) == 2' "$TMP/server.log"

check "rule 2: one line per request with TTFT, latency, gaps between tokens, tokens, decode time" \
  python3 -I -c '
import json, sys
lines = [json.loads(l) for l in open(sys.argv[1])]
reqs = [l for l in lines if l["type"] == "request"]
assert len(reqs) == 16
for r in reqs:
    assert r["ok"] is True and r["version"] == "1" and r["path"] == "gateway"
    assert r["users"] == 2 and r["repeat"] == 1
    assert 0.045 <= r["ttft"] < 1 and r["latency"] >= r["ttft"]
    assert len(r["tbt"]) == 4 and all(0.015 <= g < 0.5 for g in r["tbt"])
    assert r["completion_tokens"] == 5 and r["decode_time"] > 0.05
reps = [l for l in lines if l["type"] == "repeat"]
assert len(reps) == 1 and reps[0]["wall"] > 0' "$TMP/client.out"

check "rule 11: the key from stdin is sent as a Bearer token to the gateway" python3 -I -c '
import json, sys
assert all(json.loads(l)["auth"] == "Bearer " + sys.argv[2] for l in open(sys.argv[1]))' \
  "$TMP/server.log" "$TEST_KEY"
if grep -qF "$TEST_KEY" "$TMP/client.out" "$TMP/client.err"; then
  fail "rule 11: the client never prints the key"
else
  pass "rule 11: the client never prints the key"
fi
check "rule 7: a run with no failures exits 0" test "$CODE" = 0

: >"$TMP/server.log"
client --url "$URL/v1/chat/completions" --path direct --model qwen3-0.6b-gguf --version 1 \
  --users 1 --repeat 1 --requests 2 --max-tokens 16 --prompts bench/prompts.jsonl
check "rule 6: the direct path sends no key" python3 -I -c '
import json, sys
assert all(json.loads(l)["auth"] is None for l in open(sys.argv[1]))' "$TMP/server.log"

printf '%s\n' '{"id": "ok", "prompt": "hello"}' '{"id": "bad", "prompt": "FAIL now"}' \
  >"$TMP/prompts-fail.jsonl"
client --url "$URL/v1/chat/completions" --path direct --model qwen3-0.6b-gguf --version 1 \
  --users 1 --repeat 1 --requests 2 --max-tokens 16 --prompts "$TMP/prompts-fail.jsonl"
check "rule 7: an HTTP error is a failed request with its reason, and the client exits 3" \
  python3 -I -c '
import json, sys
reqs = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["type"] == "request"]
bad = [r for r in reqs if not r["ok"]]
assert len(reqs) == 2 and len(bad) == 1 and "HTTP 500" in bad[0]["error"]
assert sys.argv[2] == "3"' "$TMP/client.out" "$CODE"

# Rule 17: waiting until the gateway serves the model.
: >"$TMP/server.log"
CODE=0
START=$SECONDS
printf '%s\n' "$TEST_KEY" | python3 -I bench/client.py ready --url "$URL/v1/chat/completions" \
  --model flaky --timeout 30 --key-stdin >"$TMP/ready.out" 2>&1 || CODE=$?
check "rule 17: ready retries about once a second until a chat succeeds (502, 502, then OK)" \
  bash -c "[[ '$CODE' == 0 && \$(wc -l <'$TMP/server.log') == 3 && $((SECONDS - START)) -ge 2 ]]"
check "rule 17: the readiness chat is one token long, with the key" python3 -I -c '
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
assert all(r["body"]["max_tokens"] == 1 and r["auth"] == "Bearer " + sys.argv[2] for r in rows)' \
  "$TMP/server.log" "$TEST_KEY"
if grep -qF "$TEST_KEY" "$TMP/ready.out"; then
  fail "rule 17: ready never prints the key"
else
  pass "rule 17: ready never prints the key"
fi
CODE=0
START=$SECONDS
python3 -I bench/client.py ready --url "http://127.0.0.1:1/v1/chat/completions" --model m \
  --timeout 2 </dev/null >"$TMP/ready.out" 2>&1 || CODE=$?
check "rule 17: ready gives up after its time limit with exit 1" \
  bash -c "[[ '$CODE' == 1 && $((SECONDS - START)) -le 5 ]]"

CODE=0
python3 -I bench/client.py props --url "$URL" >"$TMP/props.out" 2>&1 || CODE=$?
check "rule 12: client props reads llama.cpp's slot count" grep -q '"total_slots": 4' "$TMP/props.out"

# --- Part B: bench/summarize.py on known data ------------------------------------------------

python3 -I - "$TMP/raw.jsonl" <<'EOF'
import json, sys
out = open(sys.argv[1], "w")
w = lambda o: out.write(json.dumps(o) + "\n")
w({"type": "meta", "started": "2026-12-24T10:00:00Z", "cpu": "Test CPU 9000", "cores": 4,
   "threads": 8, "mem_total_gib": 7.6, "kernel": "6.0-test", "docker": "29.0.0",
   "llamacpp_image": "ghcr.io/ggml-org/llama.cpp:server-b11977", "commit": "abc1234",
   "dirty": True, "users": [2], "repeats": 2, "requests": 10, "max_tokens": 128,
   "model": "qwen3-0.6b-gguf"})
w({"type": "version", "version": "1", "file": "Qwen3-0.6B-Q8_0.gguf", "sha256": "f" * 64,
   "slots": 4})
i = 0
for path, base in (("gateway", 0.0), ("direct", -0.003)):
    for rep, wall in ((1, 20.0), (2, 25.0)):
        for k in range(10):
            i += 1
            n = (rep - 1) * 10 + k + 1        # 1..20 over both repeats
            w({"type": "request", "version": "1", "path": path, "users": 2, "repeat": rep,
               "ttft": n / 1000 + base, "latency": float(n), "tbt": [n / 1000],
               "completion_tokens": 10, "decode_time": 9 / (n), "ok": True, "error": None})
        w({"type": "repeat", "version": "1", "path": path, "users": 2, "repeat": rep,
           "wall": wall})
w({"type": "request", "version": "1", "path": "direct", "users": 2, "repeat": 2, "ttft": None,
   "latency": 0.5, "tbt": [], "completion_tokens": 0, "decode_time": None, "ok": False,
   "error": "HTTP 500"})
w({"type": "memory", "version": "1", "container_peak_mib": 301.5, "avail_before_mib": 5000.0,
   "avail_idle_mib": 4300.0, "avail_min_mib": 4100.0})
EOF
python3 -I bench/summarize.py "$TMP/raw.jsonl" >"$TMP/summary.md"
row() { grep -E "^\| $1 +\| $2 +\|" "$TMP/summary.md" || true; }
GW="$(row gateway 2)"
DI="$(row direct 2)"
# Columns: path | users | ok/failed | TTFT p50 | TTFT p95 | TBT p50 | TBT p95 | latency p50 |
# latency p95 | tokens/s per request (median) | throughput | spread p50 latency | spread throughput
cell() { awk -F'|' -v c="$2" '{gsub(/^ +| +$/, "", $c); print $c}' <<<"$1"; }
check "rule 3: TTFT p50/p95 by nearest rank over both repeats (10.0 / 19.0 ms)" \
  test "$(cell "$GW" 5) $(cell "$GW" 6)" = "10.0 19.0"
check "rule 2: TBT p50/p95 in ms" test "$(cell "$GW" 7) $(cell "$GW" 8)" = "10.0 19.0"
check "rule 3: latency p50/p95 in s (10.00 / 19.00)" test "$(cell "$GW" 9) $(cell "$GW" 10)" = "10.00 19.00"
check "rule 2: median tokens/s per request ((tokens - 1) / decode time, nearest rank)" \
  test "$(cell "$GW" 11)" = "10.0"
check "rule 2: throughput = all tokens / all wall time (200 / 45 s = 4.4)" test "$(cell "$GW" 12)" = "4.4"
check "rule 3: spread of the per-repeat p50 latency (5.00-15.00 s)" test "$(cell "$GW" 13)" = "5.00-15.00"
check "rule 3: spread of the per-repeat throughput (4.0-5.0)" test "$(cell "$GW" 14)" = "4.0-5.0"
check "rule 7: failures are shown per row (20 ok, 0 failed / 20 ok, 1 failed)" \
  test "$(cell "$GW" 4)/$(cell "$DI" 4)" = "20 / 0/20 / 1"
check "rule 2: a gateway-minus-direct line shows the gateway's extra TTFT p50 (+3.0 ms)" \
  grep -qE '^\| 2 +\| \+3\.0 +\|' "$TMP/summary.md"
for want in "CPU only, no GPU" "Test CPU 9000" "4 cores, 8 threads" "7.6 GiB" "6.0-test" \
  "29.0.0" "llama.cpp:server-b11977" "abc1234 (with uncommitted changes)" "Qwen3-0.6B-Q8_0.gguf" \
  "$(printf 'f%.0s' $(seq 64))" "slots: 4"; do
  check "rule 12: the report header shows \"$want\"" grep -qF -- "$want" "$TMP/summary.md"
done
check "rule 8: memory: container peak and WSL2 available before, idle and lowest" \
  grep -qE '301\.5 MiB.*5000 MiB.*4300 MiB.*4100 MiB' "$TMP/summary.md"

# --- Part C: bench/run.sh with stand-ins ------------------------------------------------------

mkdir -p "$TMP/bin" "$TMP/reports"
cat >"$TMP/bin/uv" <<EOF
#!/usr/bin/env bash
# Stand-in for "uv run -q --project cli platform ARGS".
shift 5
echo "\$*" >>"$TMP/platform.log"
case "\$*" in
  "users list") exit 0 ;;
  status) printf '%s\n' "MODEL  VERSION  ENGINE  STATE  TRAFFIC  RESTARTS  SINCE  REASON" \
    "qwen3-0.6b-gguf  1  llamacpp  \${STUB_V1_STATE:-ready}  -  0  1h  -" \
    "qwen3-0.6b-gguf  2  llamacpp  stopped  -  0  1h  -" \
    "qwen3-0.6b-gguf  3  llamacpp  stopped  -  0  1h  -" \
    "other-model  1  llamacpp  ready  -  0  1h  -" ;;
  "teams list") printf '%s\n' "NAME  BURST  REFILL/S  ACTIVE KEYS  CREATED" \
    "demo  50  2  1  2026-12-22" ;;
  "teams create"*) echo "created team bench" ;;
  "keys create"*) echo "$TEST_KEY"; echo "id:     key-42" >&2 ;;
  "keys revoke"*) echo "revoked key-42" ;;
  "model show"*) v="\${3##*:}"
    printf '%s\n' "qwen3-0.6b-gguf:\$v" "  files:" \
      "    \$(printf 'a%.0s' \$(seq 64))  Qwen3-v\$v.gguf (1 MB)" ;;
  "deploy qwen3-0.6b-gguf:"*) [[ "\$*" == *":\${STUB_DEPLOY_FAIL:-none} "* ]] && exit 1
    echo "ready" ;;
  "undeploy"*) echo "stopped" ;;
  *) echo "unexpected: \$*" >&2; exit 1 ;;
esac
EOF
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
# Stand-in for docker: logs arguments; "run" answers like bench/client.py would.
echo "\$*" >>"$TMP/docker.log"
case "\$1" in
  version) echo 29.10.2 ;;
  inspect) echo "ghcr.io/ggml-org/llama.cpp:server-b11977" ;;
  stats) echo "285.1MiB / 7.6GiB" ;;
  rm) exit 0 ;;
  run)
    stdin="\$(cat)"
    if [[ "\$stdin" == "$TEST_KEY" ]]; then echo key-on-stdin >>"$TMP/docker.log"; fi
    args=" \$* "
    if [[ "\$args" == *" props "* ]]; then echo '{"total_slots": 4}'; exit 0; fi
    if [[ "\$args" == *" ready "* ]]; then [[ -z "\${STUB_NOT_READY:-}" ]]; exit; fi
    get() { local a="\${args#* --\$1 }"; echo "\${a%% *}"; }
    users="\$(get users)"; rep="\$(get repeat)"; n="\$(get requests)"; path="\$(get path)"
    ver="\$(get version)"
    if [[ "\$rep" != 0 ]]; then
      runs=\$((\$(cat "$TMP/runs" 2>/dev/null || echo 0) + 1)); echo "\$runs" >"$TMP/runs"
      if [[ -n "\${STUB_LOW_AFTER:-}" && "\$runs" -ge "\$STUB_LOW_AFTER" ]]; then
        printf 'MemTotal: 8000000 kB\nMemAvailable: 1000000 kB\n' >"$TMP/meminfo"
      fi
      if [[ -n "\${STUB_SIGNAL_AT:-}" && "\$runs" -ge "\$STUB_SIGNAL_AT" ]]; then
        touch "$TMP/signal-now"; sleep 2
      fi
    fi
    ok=true; [[ -n "\${STUB_FAIL_USERS:-}" && "\$users" == "\$STUB_FAIL_USERS" ]] && ok=false
    for i in \$(seq "\$n"); do
      echo "{\"type\": \"request\", \"version\": \"\$ver\", \"path\": \"\$path\", \"users\": \$users, \"repeat\": \$rep, \"ttft\": 0.1, \"latency\": 1.0, \"tbt\": [0.02], \"completion_tokens\": 10, \"decode_time\": 0.9, \"ok\": \$ok, \"error\": null}"
    done
    echo "{\"type\": \"repeat\", \"version\": \"\$ver\", \"path\": \"\$path\", \"users\": \$users, \"repeat\": \$rep, \"wall\": 2.0}"
    [[ "\$ok" == true ]] || exit 3 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$TMP/bin/uv" "$TMP/bin/docker"

# bench ARGS...: runs bench/run.sh with the stand-ins; sets OUT and CODE.
bench() {
  : >"$TMP/platform.log"
  : >"$TMP/docker.log"
  rm -f "$TMP/runs" "$TMP/signal-now"
  rm -rf "$TMP/reports" && mkdir -p "$TMP/reports"
  [[ -n "${KEEP_MEMINFO:-}" ]] || printf 'MemTotal: 8000000 kB\nMemAvailable: 6000000 kB\n' >"$TMP/meminfo"
  CODE=0
  PATH="$TMP/bin:$PATH" BENCH_MEMINFO="$TMP/meminfo" BENCH_REPORTS_DIR="$TMP/reports" \
    BENCH_SAMPLE_SECONDS=0.2 bench/run.sh "$@" >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
no_key_anywhere() {
  if grep -rqF "$TEST_KEY" "$TMP/out" "$TMP/reports" "$TMP/platform.log" \
    <(grep -v '^key-on-stdin$' "$TMP/docker.log"); then
    fail "rule 11: $1: the key never shows in output, reports or any command's arguments"
  else
    pass "rule 11: $1: the key never shows in output, reports or any command's arguments"
  fi
}

# Rule 14: options.
CODE=0
bench/run.sh --help >"$TMP/help" 2>&1 || CODE=$?
check "rule 14: --help exits 0" test "$CODE" = 0
for opt in --versions --users --repeats --requests --max-tokens; do
  check "rule 14: --help lists $opt" grep -q -- "$opt" "$TMP/help"
done
for bad in "--repeats 0" "--repeats x" "--users 1,0" "--users a" "--versions 1,x" \
  "--requests -1" "--max-tokens 0" "--nope"; do
  bench $bad
  check "rule 14: '$bad' is refused with exit 2 before anything is done" \
    test "$CODE:$(wc -l <"$TMP/platform.log")" = "2:0"
done

# A full default run: 3 versions, users 1 2 4 8 16, 3 repeats.
bench
check "rule 7: a run with no failures exits 0" test "$CODE" = 0
RAW="$(ls "$TMP"/reports/bench-*.jsonl 2>/dev/null | head -1)"
MD="${RAW%.jsonl}.md"
check "rule 12: reports/bench-<UTC time>.jsonl and .md are written" \
  bash -c "[[ '$RAW' =~ /bench-[0-9]{8}-[0-9]{6}\.jsonl$ && -s '$RAW' && -s '$MD' ]]"
check "rule 1: defaults: versions 1 2 3, users 1 2 4 8 16, 3 repeats, 16 requests, 128 tokens" \
  python3 -I -c '
import collections, json, sys
lines = [json.loads(l) for l in open(sys.argv[1])]
reqs = [l for l in lines if l["type"] == "request"]
combos = collections.Counter((r["version"], r["path"], r["users"], r["repeat"]) for r in reqs)
want = {(v, p, u, r) for v in "123" for p in ("gateway", "direct") for u in (1, 2, 4, 8, 16)
        for r in (1, 2, 3)}
assert set(combos) == want and set(combos.values()) == {16}
meta = lines[0]
assert meta["type"] == "meta" and meta["max_tokens"] == 128 and meta["repeats"] == 3' "$RAW"
check "rule 5: warm-up: 2 requests per path per version (repeat 0), not in the raw data" \
  bash -c "[[ \$(grep -c -- ' --repeat 0 .*--requests 2 ' '$TMP/docker.log') == 6 ]] \
    && ! grep -q '\"repeat\": 0' '$RAW'"
check "rule 5: gateway and direct take turns going first in each repeat" python3 -I -c '
import re, sys
runs = [l for l in open(sys.argv[1]) if l.startswith("run ") and " --repeat 0 " not in l
        and " props " not in l and " ready " not in l]
order = [(re.search(r"--version (\S+)", l)[1], re.search(r"--users (\S+)", l)[1],
          int(re.search(r"--repeat (\S+)", l)[1]), re.search(r"--path (\S+)", l)[1]) for l in runs]
for i in range(0, len(order), 2):
    a, b = order[i], order[i + 1]
    assert a[:3] == b[:3]
    first = "gateway" if a[2] % 2 == 1 else "direct"
    assert a[3] == first, (a, b)' "$TMP/docker.log"
check "rule 6: the client runs in the existing python image on the models network, never pulling" \
  bash -c "! grep '^run ' '$TMP/docker.log' | grep -v -- '--network offserve_models' | grep -q . \
    && ! grep '^run ' '$TMP/docker.log' | grep -v -- '--pull never' | grep -q . \
    && grep '^run ' '$TMP/docker.log' | grep -q 'python:3.12.16-slim-bookworm'"
check "rule 6: gateway at https://gateway:8000 with the CA; model at http://<container>:8080" \
  bash -c "grep -q -- '--path gateway .*' '$TMP/docker.log' \
    && grep -- '--path gateway' '$TMP/docker.log' | grep -q 'https://gateway:8000/v1/chat/completions' \
    && grep -- '--path gateway' '$TMP/docker.log' | grep -q -- '--cafile' \
    && grep -- '--path direct' '$TMP/docker.log' | grep -q 'http://offserve-model-qwen3-0.6b-gguf-2:8080/v1/chat/completions'"
check "rule 11: the key reaches the client on stdin" grep -q '^key-on-stdin$' "$TMP/docker.log"
no_key_anywhere "full run"
check "rule 17: after each deploy, the gateway is waited on (30 s limit, with the key) before the warm-up" \
  python3 -I -c '
import sys
lines = [l for l in open(sys.argv[1]) if l.startswith("run ")]
events = ["ready" if " ready " in l else "warmup" for l in lines
          if " ready " in l or " --repeat 0 " in l]
assert events == ["ready", "warmup", "warmup"] * 3, events
assert all("--timeout 30" in l and "--key-stdin" in l and "https://gateway:8000/" in l
           for l in lines if " ready " in l)' "$TMP/docker.log"
check "rule 11: team bench is created (burst 64, refill 64/s) when missing" \
  grep -qx 'teams create bench --burst 64 --refill-per-second 64' "$TMP/platform.log"
check "rule 11: one key for team bench, revoked at the end" \
  bash -c "[[ \$(grep -c '^keys create --team bench' '$TMP/platform.log') == 1 ]] \
    && [[ \$(grep -c '^keys revoke key-42$' '$TMP/platform.log') == 1 ]]"
check "rule 9: one version loaded at a time, the ready one first undeployed, then restored" \
  python3 -I -c '
import sys
log = [l.strip() for l in open(sys.argv[1])
       if l.startswith(("deploy ", "undeploy "))]
m = "qwen3-0.6b-gguf"
want = [f"undeploy {m}:1 --wait"]
for v in "123":
    want += [f"deploy {m}:{v} --wait", f"undeploy {m}:{v} --wait"]
want += [f"deploy {m}:1 --wait"]
assert log == want, log' "$TMP/platform.log"
check "rule 9: other models are never touched" bash -c "! grep -q 'other-model' '$TMP/platform.log'"
check "rule 8: memory is sampled with docker stats on the model container" \
  grep -q '^stats --no-stream .*offserve-model-qwen3-0.6b-gguf-1' "$TMP/docker.log"
check "rule 8: a memory line per version in the raw data" python3 -I -c '
import json, sys
mem = [json.loads(l) for l in open(sys.argv[1]) if json.loads(l)["type"] == "memory"]
assert [m["version"] for m in mem] == ["1", "2", "3"]
assert all(m["container_peak_mib"] == 285.1 for m in mem)
assert all(m["avail_before_mib"] > 0 and m["avail_idle_mib"] > 0 and m["avail_min_mib"] > 0 for m in mem)' "$RAW"
check "rule 12: the raw data records commit, CPU, Docker, llama.cpp image and each file's SHA-256" \
  python3 -I -c '
import json, subprocess, sys
lines = [json.loads(l) for l in open(sys.argv[1])]
meta = lines[0]
head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
assert meta["commit"] == head and isinstance(meta["dirty"], bool)
assert meta["cpu"] and meta["threads"] > 0 and meta["docker"] == "29.10.2"
assert meta["llamacpp_image"] == "ghcr.io/ggml-org/llama.cpp:server-b11977"
vers = [l for l in lines if l["type"] == "version"]
assert [v["version"] for v in vers] == ["1", "2", "3"]
assert all(v["sha256"] == "a" * 64 and v["slots"] == 4 for v in vers)
assert vers[1]["file"] == "Qwen3-v2.gguf"' "$RAW"
check "rule 12: the .md report says CPU only, no GPU" grep -qF "CPU only, no GPU" "$MD"

# Rule 9: a version that was not ready is not deployed again at the end.
STUB_V1_STATE=stopped bench --versions 2 --users 1 --repeats 1
check "rule 9: nothing ready before: only the benchmarked version is deployed and undeployed" \
  bash -c "[[ \"\$(grep -E '^(un)?deploy ' '$TMP/platform.log' | tr '\n' ';')\" == \
    'deploy qwen3-0.6b-gguf:2 --wait;undeploy qwen3-0.6b-gguf:2 --wait;' ]]"

# Rule 7: a failed request makes the run exit 1, with the numbers still saved.
STUB_FAIL_USERS=2 bench --versions 1 --users 1,2 --repeats 1
check "rule 7: a failed request: exit 1, numbers saved, failure shown" \
  bash -c "[[ '$CODE' == 1 ]] && ls '$TMP'/reports/bench-*.md >/dev/null \
    && grep -qE '^\| gateway +\| 2 +\| 0 / 16 ' '$TMP'/reports/bench-*.md"

# Rule 10: memory below 1.5 GiB.
printf 'MemTotal: 8000000 kB\nMemAvailable: 1000000 kB\n' >"$TMP/meminfo"
KEEP_MEMINFO=1 bench --versions 2 --users 1 --repeats 1
check "rule 10: too little memory before a version: stops with exit 1 and the message" \
  bash -c "[[ '$CODE' == 1 ]] && grep -qxE 'stopped: only 0\.95 GiB free \(need 1\.5 GiB\)' '$TMP/out'"
check "rule 10: nothing benchmarked is deployed; the ready version is restored; key revoked" \
  bash -c "! grep -q 'deploy qwen3-0.6b-gguf:2' '$TMP/platform.log' \
    && [[ \$(grep -c '^deploy qwen3-0.6b-gguf:1 --wait' '$TMP/platform.log') == 1 ]] \
    && grep -qx 'keys revoke key-42' '$TMP/platform.log'"
no_key_anywhere "memory stop"

STUB_LOW_AFTER=2 bench --versions 1 --users 1,2 --repeats 1
check "rule 10: memory is checked before each user level: stops before users 2" \
  bash -c "[[ '$CODE' == 1 ]] && grep -q 'stopped: only' '$TMP/out' \
    && grep -q -- '--users 1 ' '$TMP/docker.log' && ! grep -E -- '--repeat 1 ' '$TMP/docker.log' | grep -q -- '--users 2 '"
check "rule 10: what was measured before the stop is saved" \
  bash -c "grep -q '\"users\": 1' '$TMP'/reports/bench-*.jsonl && ls '$TMP'/reports/bench-*.md >/dev/null"
check "rule 9: after a memory stop the model is undeployed and the ready one restored" \
  bash -c "[[ \"\$(grep -E '^(un)?deploy ' '$TMP/platform.log' | tr '\n' ';')\" == \
    'undeploy qwen3-0.6b-gguf:1 --wait;deploy qwen3-0.6b-gguf:1 --wait;undeploy qwen3-0.6b-gguf:1 --wait;deploy qwen3-0.6b-gguf:1 --wait;' ]]"

# Rule 9 and 11 on failure: a deploy that fails.
STUB_DEPLOY_FAIL=2 bench --versions 2 --users 1 --repeats 1
check "rule 9: a failed deploy: exit 1, the ready version restored, the key revoked" \
  bash -c "[[ '$CODE' == 1 ]] && grep -qx 'keys revoke key-42' '$TMP/platform.log' \
    && grep -qx 'deploy qwen3-0.6b-gguf:1 --wait' '$TMP/platform.log'"

# Rule 17: the gateway never serves the model.
STUB_NOT_READY=1 bench --versions 2 --users 1 --repeats 1
check "rule 17: not served within 30 s: the error, exit 1, no warm-up, cleanup done" \
  bash -c "[[ '$CODE' == 1 ]] \
    && grep -qx 'error: the gateway did not serve qwen3-0.6b-gguf:2 within 30 s' '$TMP/out' \
    && ! grep -q -- '--repeat 0 ' '$TMP/docker.log' \
    && grep -qx 'undeploy qwen3-0.6b-gguf:2 --wait' '$TMP/platform.log' \
    && grep -qx 'deploy qwen3-0.6b-gguf:1 --wait' '$TMP/platform.log' \
    && grep -qx 'keys revoke key-42' '$TMP/platform.log'"

# Rule 9 and 11 on Ctrl-C.
: >"$TMP/platform.log"
: >"$TMP/docker.log"
rm -f "$TMP/runs" "$TMP/signal-now"
printf 'MemTotal: 8000000 kB\nMemAvailable: 6000000 kB\n' >"$TMP/meminfo"
# Job control on, so the background run gets SIGINT like a Ctrl-C (otherwise it ignores it).
set -m
STUB_SIGNAL_AT=1 PATH="$TMP/bin:$PATH" BENCH_MEMINFO="$TMP/meminfo" \
  BENCH_REPORTS_DIR="$TMP/reports" BENCH_SAMPLE_SECONDS=0.2 \
  bench/run.sh --versions 2 --users 1 --repeats 1 >"$TMP/out" 2>&1 &
BPID=$!
set +m
for _ in $(seq 100); do [[ -e "$TMP/signal-now" ]] && break; sleep 0.1; done
kill -INT "$BPID" 2>/dev/null || true
CODE=0
wait "$BPID" || CODE=$?
check "rule 9/11: Ctrl-C: non-zero exit, the version undeployed, :1 restored, key revoked" \
  bash -c "[[ '$CODE' != 0 ]] && grep -qx 'undeploy qwen3-0.6b-gguf:2 --wait' '$TMP/platform.log' \
    && grep -qx 'deploy qwen3-0.6b-gguf:1 --wait' '$TMP/platform.log' \
    && grep -qx 'keys revoke key-42' '$TMP/platform.log'"

# --- Part D: docs and CI ----------------------------------------------------------------------

check "rule 13: docs/benchmarks.md says CPU only" grep -q 'CPU only' docs/benchmarks.md
# The full run's raw data and report are copied into docs/benchmarks/data/ (a tracked folder;
# reports/ is ignored by git), and docs/benchmarks.md links both copies.
LINKED="$(grep -oE 'benchmarks/data/bench-[0-9]{8}-[0-9]{6}\.jsonl' docs/benchmarks.md | head -1)"
check "rule 13: docs/benchmarks.md links the raw data in docs/benchmarks/data/, and it is there" \
  bash -c "[[ -n '$LINKED' && -s 'docs/$LINKED' && -s 'docs/${LINKED%.jsonl}.md' ]] \
    && grep -qF '${LINKED%.jsonl}.md' docs/benchmarks.md"
check "rule 13: the copied raw data holds only meta, version, request, repeat and memory lines" \
  python3 -I -c '
import json, sys
allowed = {"meta", "version", "request", "repeat", "memory"}
assert all(json.loads(l)["type"] in allowed for l in open(sys.argv[1]))' "docs/${LINKED:-missing}"
check "rule 13: docs/benchmarks.md explains how to run it" grep -q 'bench/run.sh' docs/benchmarks.md
check "rule 16: known limits: CPU-only numbers" grep -qi 'benchmark numbers are CPU-only' docs/known-limits.md
check "rule 16: known limits: llama.cpp slots cap the parallel users" grep -qi 'slots' docs/known-limits.md
check "rule 16: known limits: the gateway path includes TLS, the direct path does not" \
  grep -qi 'direct path.*plain HTTP' docs/known-limits.md
check "rule 17: known limits: chats can get 502 for about 2 s after a deploy" \
  grep -qiE 'after a deploy or redeploy.*502' docs/known-limits.md
check "rule 15: CI runs this test" grep -q 'tests/e2e/bench-config.sh' .github/workflows/ci.yaml

if [[ "$FAILED" != 0 ]]; then
  echo "SOME CHECKS FAILED"
  exit 1
fi
echo "ALL CHECKS PASSED"
