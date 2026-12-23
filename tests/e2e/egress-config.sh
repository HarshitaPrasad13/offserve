#!/usr/bin/env bash
# Checks the networks in the Compose file and the docs for the egress block (Phase 5 step 4):
# rules 1 to 5, 9 and 10, without starting anything. Only `docker compose ... config` goes to
# the real Docker (no network). tests/e2e/egress.sh checks the running stack.
set -euo pipefail

cd "$(dirname "$0")/../.."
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

compose_env=(POSTGRES_PASSWORD=x GATEWAY_DB_PASSWORD=x CONTROLPLANE_DB_PASSWORD=x ADMIN_TOKEN=x
  ROUTES_TOKEN=x METRICS_TOKEN=x MODELS_DIR=/tmp DOCKER_GID=0 GRAFANA_ADMIN_PASSWORD=x)
JSON="$(env "${compose_env[@]}" docker compose -p offserve -f deploy/compose/compose.yaml \
  --env-file /dev/null config --format json)"
# q EXPRESSION: a value from the Compose file (`c`), as JSON. `nets(s)`: a service's networks.
q() {
  python3 -c '
import json, sys
c = json.loads(sys.argv[1])
def nets(service):
    s = c["services"][service]
    return sorted(s.get("networks") or ({} if s.get("network_mode") else {"default": None}))
try:
    print(json.dumps(eval(sys.argv[2])))
except Exception as exc:
    print("error:", type(exc).__name__, exc)' "$JSON" "$1"
}

# ---- rule 1: the model network is internal ----
check "rule 1: the models network is offserve_models and internal" '["offserve_models", true]' \
  "$(q '[c["networks"]["models"]["name"], c["networks"]["models"].get("internal", False)]')"
check "rule 3: the backend network is offserve_backend and internal" '["offserve_backend", true]' \
  "$(q '[c["networks"]["backend"]["name"], c["networks"]["backend"].get("internal", False)]')"
check "rule 5: the default network (published ports) is not internal" 'false' \
  "$(q 'c["networks"]["default"].get("internal", False)')"

# ---- rule 2: models start on offserve_models; the gateway and control plane reach them ----
check "rule 2: the control plane starts model containers on offserve_models" '"offserve_models"' \
  "$(q 'c["services"]["controlplane"]["environment"]["CONTROLPLANE_DOCKER_NETWORK"]')"
check "rules 2 and 4: only the gateway and the control plane join the models network" \
  '["controlplane", "gateway"]' \
  "$(q 'sorted(name for name in c["services"] if "models" in nets(name))')"

# ---- rule 3: Postgres and migrate are on the backend network only ----
check "rule 3: postgres is on the backend network only" '["backend"]' "$(q 'nets("postgres")')"
check "rule 3: migrate is on the backend network only" '["backend"]' "$(q 'nets("migrate")')"
check "rules 3 and 4: only postgres, migrate, the gateway and the control plane join backend" \
  '["controlplane", "gateway", "migrate", "postgres"]' \
  "$(q 'sorted(name for name in c["services"] if "backend" in nets(name))')"

# ---- rule 5: the four published services keep their ports and a normal network ----
for service in gateway controlplane; do
  check "rule 5: $service is on the default, backend and models networks" \
    '["backend", "default", "models"]' "$(q "nets(\"$service\")")"
done
for service in prometheus grafana; do
  check "rule 5: $service is on the default network only" '["default"]' "$(q "nets(\"$service\")")"
done
ports='[[s, p.get("host_ip", ""), p["published"], p["target"]] for s in ("gateway", "controlplane", "prometheus", "grafana") for p in c["services"][s].get("ports", [])]'
check "rule 5: the published ports are unchanged" \
  '[["gateway", "", "8000", 8000], ["controlplane", "127.0.0.1", "8080", 8080], ["prometheus", "127.0.0.1", "9090", 9090], ["grafana", "127.0.0.1", "3000", 3000]]' \
  "$(q "$ports")"
check "rule 5: no other service publishes a port" '[]' \
  "$(q '[s for s in c["services"] if s not in ("gateway", "controlplane", "prometheus", "grafana") and c["services"][s].get("ports")]')"

# ---- rule 9: no new images ----
check "rule 9: no new images" "grafana/grafana:13.4.0 postgres:17.11-bookworm prom/prometheus:v3.17.0" \
  "$(env "${compose_env[@]}" docker compose -p offserve -f deploy/compose/compose.yaml \
    --env-file /dev/null config --images | grep -v '^offserve-' | sort -u | paste -sd' ')"

# ---- rule 10: known limits ----
if grep -qE '^- \*\*Fixed in Phase 5: model containers could reach the internet' docs/known-limits.md; then
  pass "rule 10: known limits mark \"model containers could reach the internet\" fixed"
else
  fail "rule 10: known limits mark \"model containers could reach the internet\" fixed"
fi
line="$(grep -iE 'published services can (still )?reach the internet' docs/known-limits.md || true)"
if [[ -n "$line" && "$line" == *"forwarder"* ]]; then
  pass "rule 10: known limits say the four published services can reach the internet, and name the forwarder fix"
else
  fail "rule 10: known limits say the four published services can reach the internet, and name the forwarder fix"
fi
if grep -iE 'full control of Docker' docs/known-limits.md | grep -qi 'any network'; then
  pass "rule 10: the Docker socket limit says a container could still be started on any network"
else
  fail "rule 10: the Docker socket limit says a container could still be started on any network"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
