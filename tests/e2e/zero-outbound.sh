#!/usr/bin/env bash
# The zero-outbound test (Phase 6 step 1): with the whole stack running and Wi-Fi on, it proves
# that no stack container makes or tries a connection outside the stack's Docker networks during
# a set period, while it drives every feature (chats, streaming, deploy, eval, rollout,
# monitoring, audit, scan).
#
# A watcher container on Docker's host network (inside Docker Desktop's VM) reads the kernel's
# connection-tracking table every second and the DNS questions that leave the VM; it blocks
# nothing, so a program that phones home really would get through and be seen. Two probes prove
# the watcher can see: a TCP connection to 192.0.2.1:443 (RFC 5737: reaches nobody) and a lookup
# of zero-outbound-probe.example (RFC 2606: reserved). Both are left out of the verdict.
#
# Needs ./dev.sh up, Wi-Fi on, a ready version of the rollout's model, and a temporary admin whose
# password is in ~/.offserve-test/NAME.pw. It logs in with its own credentials file (your own
# login is untouched), never prints a key, password or token, revokes the key it creates, and
# leaves the stack as it found it. It never removes images or volumes. The result is also saved
# to reports/zero-outbound-<time>.txt.
set -euo pipefail

cd "$(dirname "$0")/../.."

usage() {
  cat <<'EOF'
Usage: tests/e2e/zero-outbound.sh [--minutes N] [--user NAME] [--deploy NAME:VERSION]
                                  [--rollout NAME:VERSION] [--dir INSTALL_DIR]

Runs the whole stack under a watcher and fails if any stack container tries to reach anything
outside the stack's Docker networks.

  --minutes N             how long to watch, in whole minutes (default: 10, at least 1); if the
                          steps take longer, watching goes on until they end
  --user NAME             the temporary admin; password in ~/.offserve-test/NAME.pw (default: the
                          only .pw file there)
  --deploy NAME:VERSION   a stopped version to deploy and undeploy (default: qwen3-0.6b-gguf:2)
  --rollout NAME:VERSION  a stopped version the eval gate rejects (default: qwen3-0.6b-gguf:3)
  --dir INSTALL_DIR       watch an install made from the offline bundle (Phase 6 step 4) instead
                          of this repository's stack: its project, ports, certificates, secrets,
                          CLI and ./dev.sh come from that folder
  -h, --help              show this help
EOF
}

die() {
  echo "error: $1" >&2
  exit 2
}

MINUTES=10
TEST_USER=""
DEPLOY="qwen3-0.6b-gguf:2"
ROLLOUT="qwen3-0.6b-gguf:3"
PROJECT="${OFFSERVE_PROJECT:-offserve}"
STACK_DIR="$PWD"
while (($#)); do
  case "$1" in
    --dir)
      [[ -d "${2-}" ]] || die "--dir needs an install folder"
      STACK_DIR="$(cd "$2" && pwd)"
      shift 2
      ;;
    --minutes)
      MINUTES="${2-}"
      shift $(($# >= 2 ? 2 : 1))
      ;;
    --user)
      TEST_USER="${2-}"
      shift $(($# >= 2 ? 2 : 1))
      ;;
    --deploy)
      DEPLOY="${2-}"
      shift $(($# >= 2 ? 2 : 1))
      ;;
    --rollout)
      ROLLOUT="${2-}"
      shift $(($# >= 2 ? 2 : 1))
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      die "unknown option: $1"
      ;;
  esac
done
if ! [[ "$MINUTES" =~ ^[0-9]+$ ]] || ((10#$MINUTES < 1)); then
  die "--minutes must be a whole number, at least 1"
fi
MINUTES=$((10#$MINUTES))
# stack_env NAME: NAME's value in the stack's .env (empty if unset).
stack_env() { sed -n "s/^$1=//p" "$STACK_DIR/.env" 2>/dev/null | head -n 1 | sed 's/^"\(.*\)"$/\1/'; }
if [[ "$STACK_DIR" != "$PWD" ]]; then
  PROJECT="$(stack_env COMPOSE_PROJECT_NAME)"
  PROJECT="${PROJECT:-offserve}"
fi
MODEL="${ROLLOUT%%:*}"

# ---- rule 11: the stack must be running ----
container() {
  docker ps -q --filter "label=com.docker.compose.project=$PROJECT" \
    --filter "label=com.docker.compose.service=$1" 2>/dev/null || true
}
if [[ -z "$(container gateway)" || -z "$(container controlplane)" ]]; then
  die "the stack ($PROJECT) is not running; run ./dev.sh up first"
fi

# ---- rule 11: Wi-Fi must be on, or a failure would not show (looked up from Ubuntu only) ----
if ! timeout 10 getent hosts example.com >/dev/null 2>&1; then
  die "no internet here (example.com does not resolve); turn Wi-Fi on, otherwise a failure would not show"
fi

# ---- rule 12: the temporary admin, logged in with a credentials file of its own ----
if [[ -z "$TEST_USER" ]]; then
  shopt -s nullglob
  pw_files=("$HOME"/.offserve-test/*.pw)
  shopt -u nullglob
  ((${#pw_files[@]} == 1)) ||
    die "give --user NAME (found ${#pw_files[@]} password files in ~/.offserve-test/, expected 1)"
  TEST_USER="$(basename "${pw_files[0]}" .pw)"
fi
PW_FILE="$HOME/.offserve-test/$TEST_USER.pw"
[[ -r "$PW_FILE" ]] || die "no password file for $TEST_USER: ~/.offserve-test/$TEST_USER.pw"

TMP="$(mktemp -d)"
WATCHER="$PROJECT-zero-outbound-watch"
PROBE="$PROJECT-zero-outbound-probe"
FAILED=0
KEY=""
KEY_ID=""
LOGGED_IN=0
DEPLOYED_BY_US=0
ROLLOUT_STARTED=0
MAP_PID=""

CONTROLPLANE_PORT="$(stack_env CONTROLPLANE_PORT)"
export PLATFORM_URL="https://127.0.0.1:${CONTROLPLANE_PORT:-8080}"
export PLATFORM_CA_FILE="$STACK_DIR/certs/ca.crt"
export XDG_CONFIG_HOME="$TMP/config"
export UV_OFFLINE=1
GATEWAY_PORT="$(stack_env GATEWAY_PORT)"
PROMETHEUS_PORT="$(stack_env PROMETHEUS_PORT)"
GRAFANA_PORT="$(stack_env GRAFANA_PORT)"
GATEWAY="https://localhost:${GATEWAY_PORT:-8000}"
PROM="https://127.0.0.1:${PROMETHEUS_PORT:-9090}"
GRAFANA="https://127.0.0.1:${GRAFANA_PORT:-3000}"
curl() { command curl --cacert "$PLATFORM_CA_FILE" "$@"; }
# An install's own CLI (OFFSERVE_CLI in its .env: its Python 3.12 and bin/platform), or uv's.
read -ra CLI <<<"$(stack_env OFFSERVE_CLI)"
platform() {
  if ((${#CLI[@]})); then "${CLI[@]}" "$@"; else uv run -q --project cli platform "$@"; fi
}

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}
# step NAME COMMAND...: runs COMMAND (output in $TMP/step.log); PASS, or FAIL with its last line.
step() {
  local name="$1"
  shift
  if "$@" >"$TMP/step.log" 2>&1; then
    pass "$name"
  else
    fail "$name ($(grep -v '^\s*$' "$TMP/step.log" | tail -1))"
  fi
}

# Undoes everything the test started, even after a failure (rules 12 and 13).
cleanup() {
  set +e
  rm -f "$TMP/watching"
  [[ -n "$MAP_PID" ]] && wait "$MAP_PID" 2>/dev/null
  docker rm -f "$WATCHER" "$PROBE" >/dev/null 2>&1
  if ((ROLLOUT_STARTED)) && platform rollout status "$MODEL" 2>/dev/null | grep -qE '(canary|finishing)'; then
    platform rollback "$MODEL" >/dev/null 2>&1
  fi
  if ((DEPLOYED_BY_US)); then platform undeploy "$DEPLOY" --wait >/dev/null 2>&1; fi
  if [[ -n "$KEY_ID" ]]; then platform keys revoke "$KEY_ID" >/dev/null 2>&1; fi
  if ((LOGGED_IN)); then platform logout >/dev/null 2>&1; fi
  rm -rf "$TMP"
}
trap cleanup EXIT

if ! platform login "$TEST_USER" --password-stdin <"$PW_FILE" >/dev/null 2>"$TMP/login.err"; then
  die "login as $TEST_USER failed: $(tail -1 "$TMP/login.err")"
fi
LOGGED_IN=1

# ---- rule 11: a ready version of the model, and the two stopped versions to use ----
platform status >"$TMP/status-before" 2>&1 || die "platform status failed: $(tail -1 "$TMP/status-before")"
# state NAME:VERSION: its state in `platform status` (MODEL VERSION ENGINE STATE ...), or "none".
state() { awk -v m="${1%%:*}" -v v="${1##*:}" '$1 == m && $2 == v {print $4; f=1} END {if (!f) print "none"}' "$2"; }
BASE="$(awk -v m="$MODEL" '$1 == m && $4 == "ready" {print m ":" $2; exit}' "$TMP/status-before")"
[[ -n "$BASE" ]] || die "$MODEL has no ready version; run platform deploy $MODEL:VERSION --wait first"
for v in "$DEPLOY" "$ROLLOUT"; do
  [[ "$(state "$v" "$TMP/status-before")" == "stopped" ]] ||
    die "$v must be registered and stopped (it is: $(state "$v" "$TMP/status-before"))"
done
# What rule 13 compares at the end: every deployment's state and traffic, and the split.
snapshot_state() {
  platform status | awk 'NR > 1 {print $1, $2, $4, $5}'
  platform traffic show "$MODEL" 2>&1 | awk '{print $1, $2, $3}'
}
snapshot_state >"$TMP/state-before"

# ---- rule 3: the stack's networks ----
echo '[' >"$TMP/networks.json"
subnet_args=()
sep=""
for net in default models backend; do
  name="${PROJECT}_$net"
  info="$(docker network inspect "$name" --format '{{range .IPAM.Config}}{{.Subnet}} {{.Gateway}}{{end}}' 2>/dev/null)" ||
    die "network $name not found; run ./dev.sh up first"
  read -r subnet gw <<<"$info"
  subnet_args+=(--subnet "$subnet")
  printf '%s{"name": "%s", "subnet": "%s", "gateway": "%s"}\n' "$sep" "$name" "$subnet" "$gw" >>"$TMP/networks.json"
  sep=","
done
echo ']' >>"$TMP/networks.json"

# ---- rule 6: the watcher ----
docker rm -f "$WATCHER" "$PROBE" >/dev/null 2>&1 || true
WATCH_IMAGE="python:3.12.16-slim-bookworm"
docker run -d --name "$WATCHER" --pull never --network host \
  --cap-drop ALL --cap-add NET_ADMIN --cap-add NET_RAW --read-only \
  --security-opt no-new-privileges --memory 64m \
  -v "$PWD/tests/e2e/zero_outbound.py:/zero_outbound.py:ro" \
  "$WATCH_IMAGE" python /zero_outbound.py watch "${subnet_args[@]}" \
  --seconds $((MINUTES * 60 + 1800)) >/dev/null
# (The logs go to a file first: `docker logs | grep -q` fails under pipefail when grep stops early.)
for _ in $(seq 1 40); do
  docker logs "$WATCHER" >"$TMP/watch-start.log" 2>&1 || true
  grep -qE '"kind": "(ready|error)"' "$TMP/watch-start.log" && break
  sleep 0.5
done
if ! grep -q '"kind": "ready"' "$TMP/watch-start.log"; then
  fail "rule 6: the watcher started ($(grep -E '"kind": "error"' "$TMP/watch-start.log" | tail -1))"
  exit 1
fi
START="$(date +%s)"
END=$((START + MINUTES * 60))
check "rule 6: the watcher: host network, only NET_ADMIN and NET_RAW, read-only, $WATCH_IMAGE" \
  "host [ALL] [NET_ADMIN NET_RAW] true $WATCH_IMAGE" \
  "$(docker inspect "$WATCHER" --format '{{.HostConfig.NetworkMode}} {{.HostConfig.CapDrop}} {{.HostConfig.CapAdd}} {{.HostConfig.ReadonlyRootfs}} {{.Config.Image}}' |
    sed -E 's/CAP_//g')"
echo "Watching from $(date -d "@$START" +%H:%M:%S) to at least $(date -d "@$END" +%H:%M:%S) ($MINUTES minutes)."

# ---- rules 3 and 10: which container had which address, every 2 seconds ----
snapshot_containers() {
  local ids
  ids="$(docker ps -q)"
  [[ -n "$ids" ]] || return 0
  # shellcheck disable=SC2086
  docker inspect $ids --format \
    '{{.Name}}|{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "offserve.managed"}}|{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' 2>/dev/null |
    python3 -c '
import json, sys, time
project, now = sys.argv[1], round(time.time(), 3)
for line in sys.stdin:
    name, compose, managed, ips = line.rstrip("\n").split("|", 3)
    name = name.lstrip("/")
    if name == sys.argv[2]:
        continue  # the watcher itself
    stack = compose == project or (managed == "true" and name.startswith(project + "-model-"))
    for ip in ips.split() or [""]:
        print(json.dumps({"t": now, "ip": ip, "name": name, "stack": stack}))' "$PROJECT" "$WATCHER"
}
touch "$TMP/watching"
(
  while [[ -e "$TMP/watching" ]]; do
    snapshot_containers >>"$TMP/containers.jsonl" 2>/dev/null || true
    sleep 2
  done
) &
MAP_PID=$!

# ---- rule 8: the two probes ----
GATEWAY_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$(container gateway)")"
docker run -d --name "$PROBE" --pull never --network "${PROJECT}_default" --cap-drop ALL --read-only \
  --entrypoint python "$GATEWAY_IMAGE" -c '
import socket, time
time.sleep(4)
try:
    socket.create_connection(("192.0.2.1", 443), timeout=3).close()
except OSError:
    pass
try:
    socket.getaddrinfo("zero-outbound-probe.example", 443)
except OSError:
    pass
time.sleep(4)' >/dev/null
PROBE_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$PROBE")"

# ---- rule 7: drive the whole stack ----
# Chats, normal and streamed, with a key of a new team (rule 12: the key is never printed and is
# sent from a header file, never on a command line).
TEAM="zero-outbound-$START"
if platform teams create "$TEAM" >/dev/null 2>"$TMP/team.err" &&
  KEY="$(platform keys create --team "$TEAM" 2>"$TMP/key.err")"; then
  KEY_ID="$(awk '/^id:/ {print $2}' "$TMP/key.err")"
  (
    umask 077
    printf 'Authorization: Bearer %s\n' "$KEY" >"$TMP/key-header"
  )
  body() {
    printf '{"model": "%s", "messages": [{"role": "user", "content": "Say hello in five words"}], "max_tokens": 16, "stream": %s, "chat_template_kwargs": {"enable_thinking": false}}' "$MODEL" "$1"
  }
  # The gateway reloads keys every 5 seconds: a new key answers 401 until then.
  code=000
  for _ in $(seq 1 15); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 60 -H @"$TMP/key-header" \
      -H 'Content-Type: application/json' -d "$(body false)" "$GATEWAY/v1/chat/completions")" || true
    [[ "$code" == 401 ]] || break
    sleep 1
  done
  check "rule 7: a normal chat is answered (200)" 200 "$code"
  curl -sN --max-time 60 -H @"$TMP/key-header" -H 'Content-Type: application/json' \
    -d "$(body true)" "$GATEWAY/v1/chat/completions" >"$TMP/stream.txt" 2>/dev/null || true
  if grep -q '^data: \[DONE\]' "$TMP/stream.txt"; then
    pass "rule 7: a streamed chat ends with [DONE]"
  else
    fail "rule 7: a streamed chat ends with [DONE]"
  fi
else
  fail "rule 7: a team and key for the chats ($(tail -1 "$TMP/key.err" "$TMP/team.err" 2>/dev/null | grep -v '^==' | grep . | tail -1))"
fi

DEPLOYED_BY_US=1
step "rule 7: deploy $DEPLOY until ready" platform deploy "$DEPLOY" --wait --timeout 5m
step "rule 7: undeploy $DEPLOY until stopped" platform undeploy "$DEPLOY" --wait
DEPLOYED_BY_US=0

step "rule 7: an eval run of $BASE" platform eval run "$BASE" --wait

ROLLOUT_STARTED=1
platform rollout "$ROLLOUT" --wait >"$TMP/rollout.log" 2>&1 || true
if grep -q "failed the eval gate" "$TMP/rollout.log"; then
  pass "rule 7: the rollout of $ROLLOUT is stopped by the eval gate"
else
  fail "rule 7: the rollout of $ROLLOUT is stopped by the eval gate ($(grep . "$TMP/rollout.log" | tail -1))"
fi
# The rejected version drains and stops (rule 13 needs it stopped again).
for _ in $(seq 1 45); do
  platform status >"$TMP/status-now" 2>/dev/null || true
  [[ "$(state "$ROLLOUT" "$TMP/status-now")" == "stopped" ]] && break
  sleep 2
done

# Monitoring, read-only (never tests/e2e/monitoring.sh: it may run once per 5 minutes).
(
  umask 077
  printf 'Authorization: Bearer %s\n' "$(cat "$STACK_DIR/secrets/metrics_token" 2>/dev/null || true)" >"$TMP/metrics-header"
  printf 'machine 127.0.0.1 login admin password %s\n' "$(cat "$STACK_DIR/secrets/grafana_admin_password" 2>/dev/null || true)" >"$TMP/netrc"
)
check "rule 7: Prometheus answers a query" success \
  "$(curl -s --max-time 10 "$PROM/api/v1/query" --data-urlencode 'query=up' |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["status"])' 2>/dev/null || echo none)"
check "rule 7: Grafana serves the offserve dashboard" 200 \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 --netrc-file "$TMP/netrc" "$GRAFANA/api/dashboards/uid/offserve")"
check "rule 7: Grafana reaches its Prometheus data source" OK \
  "$(curl -s --max-time 10 --netrc-file "$TMP/netrc" "$GRAFANA/api/datasources/uid/prometheus/health" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["status"])' 2>/dev/null || echo none)"
check "rule 7: the gateway's /metrics answers with the metrics token" 200 \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H @"$TMP/metrics-header" "$GATEWAY/metrics")"

step "rule 7: platform audit verify" platform audit verify
step "rule 7: ./dev.sh scan (offline)" "$STACK_DIR/dev.sh" scan

# ---- rule 2: wait out the period, then stop watching ----
now="$(date +%s)"
if ((now < END)); then
  echo "Steps done; idle until $(date -d "@$END" +%H:%M:%S)."
  sleep $((END - now))
fi
docker stop -t 15 "$WATCHER" >/dev/null
docker logs "$WATCHER" >"$TMP/events.jsonl" 2>&1
STOP="$(date +%s)"
rm -f "$TMP/watching"
wait "$MAP_PID" 2>/dev/null || true
MAP_PID=""
WATCHED_MINUTES="$(python3 -c "import sys; m = (int(sys.argv[2]) - int(sys.argv[1])) / 60; print(int(m) if m == int(m) or m < int(sys.argv[3]) + 0.5 else round(m, 1))" "$START" "$STOP" "$MINUTES")"
grep -q '"kind": "end"' "$TMP/events.jsonl" || fail "rule 2: the watcher ran until the end of the period"

# ---- rules 4, 5, 8, 9 and 10: the verdict ----
mkdir -p reports
REPORT="reports/zero-outbound-$(date -d "@$START" +%Y%m%d-%H%M%S).txt"
if ! python3 tests/e2e/zero_outbound.py report --events "$TMP/events.jsonl" \
  --containers "$TMP/containers.jsonl" --networks "$TMP/networks.json" --start "$START" \
  --end "$STOP" --minutes "$WATCHED_MINUTES" --probe-ip "$PROBE_IP" \
  --probe-name zero-outbound-probe.example --out "$REPORT"; then
  FAILED=1
fi

# ---- rule 12: the key is revoked; the report holds no key or password ----
if [[ -n "$KEY_ID" ]]; then
  step "rule 12: the test's API key is revoked" platform keys revoke "$KEY_ID"
  KEY_ID=""
fi
secret_hits=0
for value in "$KEY" "$(cat "$PW_FILE")"; do
  [[ -n "$value" ]] && grep -qF -- "$value" "$REPORT" && secret_hits=$((secret_hits + 1))
done
check "rule 12: the report holds no key or password" 0 "$secret_hits"

# ---- rule 13: the stack as the test found it ----
docker rm -f "$WATCHER" "$PROBE" >/dev/null 2>&1 || true
check "rule 13: the watcher and probe containers are removed" "" \
  "$(docker ps -aq --filter "name=^$WATCHER$" --filter "name=^$PROBE$")"
snapshot_state >"$TMP/state-after"
if diff -q "$TMP/state-before" "$TMP/state-after" >/dev/null; then
  pass "rule 13: every deployment's state and the traffic split are as before"
else
  fail "rule 13: every deployment's state and the traffic split are as before ($(diff "$TMP/state-before" "$TMP/state-after" | grep '^[<>]' | head -3 | paste -sd ' '))"
fi

echo "Report: $REPORT"
if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
