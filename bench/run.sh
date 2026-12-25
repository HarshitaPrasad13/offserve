#!/usr/bin/env bash
# CPU benchmark of qwen3-0.6b-gguf (Phase 7 step 1). What it measures and how to read the
# numbers: docs/benchmarks.md. Needs the stack up (`./dev.sh up`) and an admin's `platform login`.
#
# For each version, one at a time: deploy it, send 2 warm-up requests per path, then for each
# number of parallel users run the repeats through the gateway and directly to the model server,
# then undeploy it. The versions that were ready before are deployed again at the end.
#
# Test hooks (tests/e2e/bench-config.sh): BENCH_MEMINFO (instead of /proc/meminfo),
# BENCH_REPORTS_DIR (instead of reports/), BENCH_SAMPLE_SECONDS (memory sample interval).
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$PWD"

MODEL=qwen3-0.6b-gguf
VERSIONS=(1 2 3)
USERS=(1 2 4 8 16)
REPEATS=3
REQUESTS=16
MAX_TOKENS=128
TEAM=bench
TEAM_BURST=64
TEAM_REFILL=64
CLIENT_IMAGE=python:3.12.16-slim-bookworm
MIN_FREE_KIB=$((1536 * 1024)) # 1.5 GiB
READY_SECONDS=30
MEMINFO="${BENCH_MEMINFO:-/proc/meminfo}"
REPORTS="${BENCH_REPORTS_DIR:-$ROOT/reports}"
SAMPLE_SECONDS="${BENCH_SAMPLE_SECONDS:-1}"

usage() {
  cat <<EOF
Usage: bench/run.sh [options]

Benchmarks $MODEL on this machine, one version at a time, through the gateway and directly
to the model server. Writes reports/bench-<UTC time>.jsonl (one line per request) and .md.

Options (lists are comma-separated):
  --versions LIST    model versions to measure (default: 1,2,3)
  --users LIST       numbers of parallel users (default: 1,2,4,8,16)
  --repeats N        repeats of each measurement (default: 3)
  --requests N       requests per repeat (default: 16)
  --max-tokens N     longest answer, in tokens (default: 128)
  --help             show this help

Needs the stack up and an admin login (platform login). Stops with exit 1 if less than
1.5 GiB of memory is free before a version or a user level.
EOF
}

bad_usage() {
  echo "error: $1" >&2
  echo "Run bench/run.sh --help for the options." >&2
  exit 2
}

# positive NAME VALUE: refuses anything but a whole number above 0.
positive() {
  [[ "$2" =~ ^[1-9][0-9]*$ ]] || bad_usage "$1 must be a whole number above 0, got '$2'"
}

# list NAME VALUE: splits a comma-separated list of positive numbers into LIST.
list() {
  local item
  [[ -n "$2" ]] || bad_usage "$1 needs a value"
  IFS=, read -r -a LIST <<<"$2"
  [[ ${#LIST[@]} -gt 0 ]] || bad_usage "$1 needs a value"
  for item in "${LIST[@]}"; do positive "$1" "$item"; done
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --help | -h)
      usage
      exit 0
      ;;
    --versions | --users | --repeats | --requests | --max-tokens)
      [[ $# -ge 2 ]] || bad_usage "$1 needs a value"
      case "$1" in
        --versions) list "$1" "$2" && VERSIONS=("${LIST[@]}") ;;
        --users) list "$1" "$2" && USERS=("${LIST[@]}") ;;
        --repeats) positive "$1" "$2" && REPEATS="$2" ;;
        --requests) positive "$1" "$2" && REQUESTS="$2" ;;
        --max-tokens) positive "$1" "$2" && MAX_TOKENS="$2" ;;
      esac
      shift 2
      ;;
    *) bad_usage "unknown option '$1'" ;;
  esac
done

# --- Settings, as dev.sh reads them ------------------------------------------------------------

env_value() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- || true; }
PROJECT="$(env_value COMPOSE_PROJECT_NAME)"
PROJECT="${PROJECT:-offserve}"
CONTROLPLANE_PORT="$(env_value CONTROLPLANE_PORT)"
export PLATFORM_URL="${PLATFORM_URL:-https://127.0.0.1:${CONTROLPLANE_PORT:-8080}}"
export PLATFORM_CA_FILE="${PLATFORM_CA_FILE:-$ROOT/certs/ca.crt}"
NETWORK="${PROJECT}_models"
GATEWAY_URL="https://gateway:8000/v1/chat/completions"
CLIENT_NAME="bench-client-$$"

platform() { uv run -q --project cli platform "$@"; }
say() { echo "== $*"; }
die() {
  echo "error: $*" >&2
  exit 1
}

# --- Memory ------------------------------------------------------------------------------------

mem_kib() { awk -v k="$1:" '$1 == k { print $2; exit }' "$MEMINFO"; }
avail_mib() { awk -v k="$(mem_kib MemAvailable)" 'BEGIN { printf "%.1f\n", k / 1024 }'; }

# check_memory: stops the run (exit 1) below 1.5 GiB free (rule 10).
check_memory() {
  local kib
  kib="$(mem_kib MemAvailable)"
  if [[ -z "$kib" ]] || ((kib < MIN_FREE_KIB)); then
    awk -v k="${kib:-0}" 'BEGIN { printf "stopped: only %.2f GiB free (need 1.5 GiB)\n",
      int(k * 100 / 1048576) / 100 }'
    exit 1
  fi
}

# Memory samples of the version being measured: docker stats of its container, and MemAvailable.
sample_once() {
  docker stats --no-stream --format '{{.MemUsage}}' "$CONTAINER" 2>/dev/null |
    awk '{ print $1 }' >>"$TMP/stats" || true
  avail_mib >>"$TMP/avail"
}
start_sampler() {
  : >"$TMP/stats"
  : >"$TMP/avail"
  sample_once
  (
    while true; do
      sleep "$SAMPLE_SECONDS"
      sample_once
    done
  ) &
  SAMPLER_PID=$!
}
stop_sampler() {
  if [[ -n "${SAMPLER_PID:-}" ]]; then
    kill "$SAMPLER_PID" 2>/dev/null || true
    wait "$SAMPLER_PID" 2>/dev/null || true
    SAMPLER_PID=""
  fi
}
# write_memory VERSION: one "memory" line in the raw data (rule 8).
write_memory() {
  python3 -I - "$1" "$AVAIL_BEFORE" "$AVAIL_IDLE" "$TMP/stats" "$TMP/avail" >>"$RAW" <<'EOF'
import json, re, sys
version, before, idle, stats, avail = sys.argv[1:]
units = {"B": 1 / 2**20, "KiB": 1 / 1024, "kB": 1 / 1024, "MiB": 1, "MB": 1, "GiB": 1024, "GB": 1024}
peak = None
for line in open(stats):
    m = re.match(r"([0-9.]+)([A-Za-z]+)", line.strip())
    if m and m[2] in units:
        mib = float(m[1]) * units[m[2]]
        peak = mib if peak is None else max(peak, mib)
lows = [float(x) for x in open(avail) if x.strip()]
print(json.dumps({"type": "memory", "version": version, "container_peak_mib": peak,
                  "avail_before_mib": float(before) if before else None,
                  "avail_idle_mib": float(idle) if idle else None,
                  "avail_min_mib": min(lows) if lows else None}))
EOF
}

# --- The raw data ------------------------------------------------------------------------------

META_WRITTEN=""
write_meta() {
  [[ -z "$META_WRITTEN" ]] || return 0
  META_WRITTEN=1
  local cpu cores threads dirty=false
  cpu="$(grep -m1 '^model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ *//')"
  cores="$(lscpu 2>/dev/null | awk -F: '/^Core\(s\) per socket/ { c = $2 } /^Socket\(s\)/ { s = $2 }
    END { if (c && s) print c * s; else print 0 }')"
  threads="$(nproc)"
  [[ -z "$(git status --porcelain 2>/dev/null)" ]] || dirty=true
  python3 -I - "$STARTED" "${cpu:-unknown}" "$cores" "$threads" "$(mem_kib MemTotal)" \
    "$(uname -r)" "$(docker version --format '{{.Server.Version}}' 2>/dev/null || echo unknown)" \
    "${IMAGE:-unknown}" "$(git rev-parse --short HEAD 2>/dev/null || echo unknown)" "$dirty" \
    "$(IFS=,; echo "${USERS[*]}")" "$REPEATS" "$REQUESTS" "$MAX_TOKENS" "$MODEL" >>"$RAW" <<'EOF'
import json, sys
(started, cpu, cores, threads, mem_kib, kernel, docker, image, commit, dirty, users, repeats,
 requests, max_tokens, model) = sys.argv[1:]
print(json.dumps({"type": "meta", "started": started, "cpu": cpu, "cores": int(cores),
                  "threads": int(threads), "mem_total_gib": round(int(mem_kib or 0) / 2**20, 2),
                  "kernel": kernel, "docker": docker, "llamacpp_image": image, "commit": commit,
                  "dirty": dirty == "true", "users": [int(u) for u in users.split(",")],
                  "repeats": int(repeats), "requests": int(requests),
                  "max_tokens": int(max_tokens), "model": model}))
EOF
}

# --- The client --------------------------------------------------------------------------------

# client ARGS...: runs bench/client.py in a throwaway container on the model network (rule 6).
client() {
  docker run --rm -i --name "$CLIENT_NAME" --network "$NETWORK" --pull never --read-only \
    --cap-drop ALL --security-opt no-new-privileges:true --user 10001 \
    -v "$ROOT/bench:/bench:ro" -v "$PLATFORM_CA_FILE:/ca.crt:ro" \
    "$CLIENT_IMAGE" python -I /bench/client.py "$@"
}

# measure PATH USERS REPEAT REQUESTS: one run of the client; prints its JSON lines. Exit 3 means
# some requests failed (they are in the output); anything else non-zero means the client broke.
measure() {
  local path="$1" users="$2" repeat="$3" requests="$4"
  local args=(run --path "$path")
  if [[ "$path" == gateway ]]; then
    args+=(--url "$GATEWAY_URL")
  else
    args+=(--url "http://$CONTAINER:8080/v1/chat/completions")
  fi
  args+=(--model "$MODEL" --version "$VERSION" --users "$users" --repeat "$repeat"
    --requests "$requests" --max-tokens "$MAX_TOKENS" --prompts /bench/prompts.jsonl)
  if [[ "$path" == gateway ]]; then
    # The key goes in on standard input only: printf is a shell builtin, so it is never in a
    # command's arguments, the environment or a file (rule 11).
    printf '%s\n' "$KEY" | client "${args[@]}" --cafile /ca.crt --key-stdin
  else
    client "${args[@]}" </dev/null
  fi
}

# --- Cleanup: always revoke the key, undeploy, restore, write the report -----------------------

TMP="$(mktemp -d)"
KEY=""
KEY_ID=""
CURRENT=""
READY_BEFORE=()
SAMPLER_PID=""
FAILURES=0
RAW=""
AVAIL_BEFORE=""
AVAIL_IDLE=""

cleanup() {
  local code=$?
  set +e
  trap - INT TERM
  stop_sampler
  docker rm -f "$CLIENT_NAME" >/dev/null 2>&1
  if [[ -n "$KEY_ID" ]]; then
    platform keys revoke "$KEY_ID" >/dev/null 2>&1 || echo "warning: could not revoke key $KEY_ID; revoke it with: platform keys revoke $KEY_ID" >&2
  fi
  KEY=""
  if [[ -n "$CURRENT" ]]; then
    [[ -s "$TMP/avail" ]] && write_memory "$CURRENT" 2>/dev/null
    say "undeploying $MODEL:$CURRENT"
    platform undeploy "$MODEL:$CURRENT" --wait >/dev/null 2>&1 || echo "warning: could not undeploy $MODEL:$CURRENT" >&2
  fi
  local v
  for v in "${READY_BEFORE[@]}"; do
    say "deploying $MODEL:$v again (it was ready before the benchmark)"
    platform deploy "$MODEL:$v" --wait >/dev/null 2>&1 || echo "warning: could not deploy $MODEL:$v again; run: platform deploy $MODEL:$v --wait" >&2
  done
  if [[ -n "$RAW" && -s "$RAW" ]]; then
    write_meta
    python3 -I "$ROOT/bench/summarize.py" "$RAW" >"${RAW%.jsonl}.md"
    say "raw data: $RAW"
    say "report:   ${RAW%.jsonl}.md"
  fi
  rm -rf "$TMP"
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# --- Before changing anything ------------------------------------------------------------------

platform users list >/dev/null 2>&1 || die "run platform login first (as an admin)"

declare -A FILE SHA
for v in "${VERSIONS[@]}"; do
  show="$(platform model show "$MODEL:$v" 2>"$TMP/err")" || die "$MODEL:$v: $(cat "$TMP/err")"
  line="$(grep -E '^ +[0-9a-f]{64} ' <<<"$show" | head -1)"
  [[ -n "$line" ]] || die "$MODEL:$v: no model file listed by platform model show"
  SHA[$v]="$(awk '{ print $1 }' <<<"$line")"
  FILE[$v]="$(awk '{ print $2 }' <<<"$line")"
done

mapfile -t READY_BEFORE < <(platform status | awk -v m="$MODEL" 'NR > 1 && $1 == m && $4 == "ready" { print $2 }')

mkdir -p "$REPORTS"
STARTED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
RAW="$REPORTS/bench-$(date -u +%Y%m%d-%H%M%S).jsonl"

if ! platform teams list | awk -v t="$TEAM" 'NR > 1 && $1 == t { found = 1 } END { exit !found }'; then
  platform teams create "$TEAM" --burst "$TEAM_BURST" --refill-per-second "$TEAM_REFILL" >/dev/null
fi
KEY="$(platform keys create --team "$TEAM" 2>"$TMP/key.err")" || die "could not create a key: $(cat "$TMP/key.err")"
KEY_ID="$(awk '/^id:/ { print $2 }' "$TMP/key.err")"
[[ -n "$KEY" && -n "$KEY_ID" ]] || die "could not read the new key's id"

for v in "${READY_BEFORE[@]}"; do
  say "undeploying $MODEL:$v first, so only one version is loaded at a time"
  platform undeploy "$MODEL:$v" --wait >/dev/null
done

# --- The benchmark -----------------------------------------------------------------------------

for VERSION in "${VERSIONS[@]}"; do
  check_memory
  AVAIL_BEFORE="$(avail_mib)"
  say "deploying $MODEL:$VERSION"
  CURRENT="$VERSION"
  platform deploy "$MODEL:$VERSION" --wait >/dev/null || die "$MODEL:$VERSION did not become ready"
  CONTAINER="$PROJECT-model-$MODEL-$VERSION"
  IMAGE="$(docker inspect -f '{{.Config.Image}}' "$CONTAINER")"
  write_meta
  slots="$(client props --url "http://$CONTAINER:8080" </dev/null |
    python3 -I -c 'import json, sys; print(json.load(sys.stdin)["total_slots"])')"
  python3 -I -c 'import json, sys; print(json.dumps({"type": "version", "version": sys.argv[1],
    "file": sys.argv[2], "sha256": sys.argv[3], "slots": int(sys.argv[4]), "image": sys.argv[5]}))' \
    "$VERSION" "${FILE[$VERSION]}" "${SHA[$VERSION]}" "$slots" "$IMAGE" >>"$RAW"
  # Rule 17: the gateway re-reads its routes every 2 s and its keys every 5 s, so wait until it
  # really serves this version (not counted) before the warm-up.
  say "waiting until the gateway serves $MODEL:$VERSION"
  printf '%s\n' "$KEY" | client ready --url "$GATEWAY_URL" --model "$MODEL" \
    --timeout "$READY_SECONDS" --cafile /ca.crt --key-stdin ||
    die "the gateway did not serve $MODEL:$VERSION within $READY_SECONDS s"
  AVAIL_IDLE="$(avail_mib)"
  start_sampler

  for path in gateway direct; do
    say "version $VERSION: 2 warm-up requests via $path"
    code=0
    measure "$path" 1 0 2 >"$TMP/warmup" || code=$?
    [[ "$code" == 0 ]] || die "warm-up via $path failed: $(grep -o '"error": "[^"]*"' "$TMP/warmup" | head -1)"
  done

  for users in "${USERS[@]}"; do
    check_memory
    for ((repeat = 1; repeat <= REPEATS; repeat++)); do
      if ((repeat % 2 == 1)); then order=(gateway direct); else order=(direct gateway); fi
      for path in "${order[@]}"; do
        say "version $VERSION, $users users, repeat $repeat/$REPEATS, via $path"
        code=0
        measure "$path" "$users" "$repeat" "$REQUESTS" >>"$RAW" || code=$?
        case "$code" in
          0) ;;
          3)
            FAILURES=1
            echo "warning: some requests failed (version $VERSION, $users users, $path)" >&2
            ;;
          *) die "the benchmark client stopped with exit $code" ;;
        esac
      done
    done
  done

  stop_sampler
  write_memory "$VERSION"
  say "undeploying $MODEL:$VERSION"
  platform undeploy "$MODEL:$VERSION" --wait >/dev/null
  CURRENT=""
done

if [[ "$FAILURES" != 0 ]]; then
  echo "error: some requests failed; see the OK / failed column in the report" >&2
  exit 1
fi
