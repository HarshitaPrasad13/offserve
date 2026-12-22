#!/usr/bin/env bash
# Checks the monitoring setup in the Compose file and config files, without starting anything.
# Phase 3 step 2 rules 1-3 and 9-13, and 15. Needs Docker and the prom/prometheus image.
set -euo pipefail

cd "$(dirname "$0")/../.."

PROM_IMAGE="prom/prometheus:v3.17.0"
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

# The Compose file as Docker reads it, with dummy values for the required settings.
CONFIG="$(
  POSTGRES_PASSWORD=x GATEWAY_DB_PASSWORD=x ADMIN_TOKEN=x MODELS_DIR=/tmp DOCKER_GID=0 \
    docker compose -p offserve -f deploy/compose/compose.yaml --env-file /dev/null \
    config --format json
)"

# prom FIELD-EXPRESSION: a value from the prometheus service, as JSON.
prom() {
  python3 -c '
import json, sys
services = json.loads(sys.argv[1])["services"]
s = services.get("prometheus", {})
print(json.dumps(eval(sys.argv[2], {"s": s})))' "$CONFIG" "$1"
}

check "rule 1: prometheus uses the pinned image" "\"$PROM_IMAGE\"" "$(prom 's.get("image")')"

check "rule 2: port 9090 is published on 127.0.0.1 only" \
  '[["127.0.0.1", "9090", 9090]]' \
  "$(prom '[[p.get("host_ip"), p.get("published"), p.get("target")] for p in s.get("ports", [])]')"

check "rule 3: the config file from the repo is mounted read-only" \
  '[["/etc/prometheus/prometheus.yml", true]]' \
  "$(prom '[[v["target"], v.get("read_only", False)] for v in s.get("volumes", []) if v["type"] == "bind"]')"
case "$(prom '[v["source"] for v in s.get("volumes", []) if v["type"] == "bind"]')" in
  *deploy/compose/prometheus/prometheus.yml*) pass "rule 3: the mounted file is deploy/compose/prometheus/prometheus.yml" ;;
  *) fail "rule 3: the mounted file is deploy/compose/prometheus/prometheus.yml" ;;
esac
if [[ -f deploy/compose/prometheus/prometheus.yml ]] &&
  docker run --rm -v "$PWD/deploy/compose/prometheus:/cfg:ro" --entrypoint promtool \
    "$PROM_IMAGE" check config /cfg/prometheus.yml >/dev/null 2>&1; then
  pass "rule 3: promtool accepts the config file"
else
  fail "rule 3: promtool accepts the config file"
fi

check "rule 9: data is kept in the promdata volume" \
  '[["promdata", "/prometheus"]]' \
  "$(prom '[[v["source"], v["target"]] for v in s.get("volumes", []) if v["type"] == "volume"]')"

check "rule 10: data older than 7 days is deleted, storage capped at 1 GB" \
  '[true, true]' \
  "$(prom '["--storage.tsdb.retention.time=7d" in (s.get("command") or []), "--storage.tsdb.retention.size=1GB" in (s.get("command") or [])]')"

check "rule 11: memory is capped at 256 MiB" '"268435456"' \
  "$(prom 'str(s.get("mem_limit") or s.get("deploy", {}).get("resources", {}).get("limits", {}).get("memory"))')"

case "$(prom '" ".join(s.get("healthcheck", {}).get("test", []))')" in
  *"/-/ready"*) pass "rule 12: the health check asks /-/ready" ;;
  *) fail "rule 12: the health check asks /-/ready" ;;
esac
if grep -q 'PROMETHEUS_URL="http://127.0.0.1:9090"' dev.sh && grep -q 'PROMETHEUS_URL/-/ready' dev.sh; then
  pass "rule 12: ./dev.sh up waits for Prometheus"
else
  fail "rule 12: ./dev.sh up waits for Prometheus"
fi

check "rule 13: it restarts unless stopped" '"unless-stopped"' "$(prom 's.get("restart")')"

if grep -q "\`$PROM_IMAGE\`" docs/inventory.md; then
  pass "rule 15: docs/inventory.md lists $PROM_IMAGE"
else
  fail "rule 15: docs/inventory.md lists $PROM_IMAGE"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
