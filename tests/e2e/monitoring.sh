#!/usr/bin/env bash
# Checks the running monitoring stack (Phase 3 step 2 rules 2, 4-8 and 12). Needs ./dev.sh up.
# It stops the gateway for about half a minute (rule 7), then starts it again.
set -euo pipefail

cd "$(dirname "$0")/../.."

GATEWAY="${OFFSERVE_GATEWAY_URL:-http://localhost:8000}"
PROM="http://127.0.0.1:9090"
FAILED=0

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

container() {
  docker ps -aq --filter label=com.docker.compose.project=offserve \
    --filter "label=com.docker.compose.service=$1"
}

# query PROMQL: the first result's value, or "none".
query() {
  curl -fs --max-time 5 "$PROM/api/v1/query" --data-urlencode "query=$1" | python3 -c '
import json, sys
result = json.load(sys.stdin)["data"]["result"]
print(result[0]["value"][1] if result else "none")' 2>/dev/null || echo "none"
}

# wait_for NAME SECONDS EXPECTED COMMAND...: run COMMAND every 2 s until it prints EXPECTED.
wait_for() {
  local name="$1" seconds="$2" expected="$3" got=""
  shift 3
  local start=$SECONDS
  while ((SECONDS - start < seconds)); do
    got="$("$@")"
    if [[ "$got" == "$expected" ]]; then
      pass "$name (after $((SECONDS - start)) s)"
      return
    fi
    sleep 2
  done
  fail "$name (expected $expected within $seconds s, got $got)"
}

gateway_counter() {
  curl -fs --max-time 3 "$GATEWAY/metrics" | awk '$1 == "gateway_requests_total" { print $2 + 0 }'
}

if [[ -z "$(container prometheus)" ]]; then
  echo "FAIL  no prometheus container; run ./dev.sh up first"
  exit 1
fi

# Rule 2: reachable on 127.0.0.1:9090, published nowhere else.
check "rule 2: Prometheus answers on 127.0.0.1:9090" "200" \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$PROM/-/ready" || true)"
check "rule 2: port 9090 is published on 127.0.0.1 only" "127.0.0.1:9090" \
  "$(docker port "$(container prometheus)" 9090/tcp | sort -u | paste -sd,)"

# Rule 12: the Docker health check reports healthy.
check "rule 12: the container is healthy" "healthy" \
  "$(docker inspect -f '{{.State.Health.Status}}' "$(container prometheus)")"

# Rules 4 and 8: exactly one target, the gateway, every 15 s.
targets="$(curl -fs --max-time 5 "$PROM/api/v1/targets?state=active" | python3 -c '
import json, sys
targets = json.load(sys.stdin)["data"]["activeTargets"]
print(";".join(" ".join((t["labels"]["job"], t["scrapeUrl"], t["scrapeInterval"])) for t in targets))')"
check "rules 4 and 8: only the gateway is scraped, at /metrics every 15 s" \
  "gateway http://gateway:8000/metrics 15s" "$targets"

# Rule 5: the target is UP.
wait_for "rule 5: up{job=\"gateway\"} is 1" 35 1 query 'up{job="gateway"}'

# Rule 6: Prometheus has the gateway's counter, within one scrape.
for _ in 1 2 3; do curl -s -o /dev/null "$GATEWAY/v1/models"; done # 401s, still counted
expected="$(gateway_counter)"
wait_for "rule 6: gateway_requests_total matches /metrics" 20 "$expected" \
  query 'gateway_requests_total{job="gateway"}'

# Rule 7: gateway stopped -> DOWN (0), Prometheus keeps running; gateway back -> UP (1).
gateway_id="$(container gateway)"
docker stop "$gateway_id" >/dev/null
trap 'docker start "$gateway_id" >/dev/null' EXIT
wait_for "rule 7: gateway stopped, up{job=\"gateway\"} is 0" 40 0 query 'up{job="gateway"}'
check "rule 7: Prometheus keeps running while the gateway is down" "200" \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$PROM/-/ready" || true)"
docker start "$gateway_id" >/dev/null
trap - EXIT
wait_for "rule 7: gateway back, up{job=\"gateway\"} is 1" 60 1 query 'up{job="gateway"}'

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
