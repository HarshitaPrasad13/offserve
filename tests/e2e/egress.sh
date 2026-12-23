#!/usr/bin/env bash
# Checks the running stack's egress block (Phase 5 step 4, rules 13 and 14): with the internet
# reachable from a normal network, no running model container can reach it, this machine,
# Postgres, Prometheus or Grafana, yet the gateway still reaches the models. Needs ./dev.sh up,
# Wi-Fi on, and at least one model deployed. The probes run in a throwaway container that shares
# each model container's network, using the gateway's own image (already here, never pulled).
# Prints no secrets: it uses none.
set -euo pipefail

cd "$(dirname "$0")/../.."
MODEL_NETWORK="offserve_models"
FAILED=0

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

container() {
  docker ps -q --filter label=com.docker.compose.project=offserve \
    --filter "label=com.docker.compose.service=$1"
}

# Prints {"target": "open" or the error} for each target: HOST:PORT (a TCP connection),
# lookup:HOST (a name lookup) or https://... (an HTTPS GET trusting only the local CA, mounted
# at /etc/offserve/certs/ca.crt (Phase 5 step 6); "open" means status 200).
PROBE='
import json, socket, ssl, sys, urllib.request
def check(target):
    try:
        if target.startswith("lookup:"):
            socket.getaddrinfo(target[7:], 443)
        elif target.startswith("https://"):
            context = ssl.create_default_context(cafile="/etc/offserve/certs/ca.crt")
            status = urllib.request.urlopen(target, timeout=4, context=context).status
            return "open" if status == 200 else f"status {status}"
        else:
            host, port = target.rsplit(":", 1)
            socket.create_connection((host, int(port)), timeout=4).close()
        return "open"
    except Exception as exc:
        return type(exc).__name__
print(json.dumps({t: check(t) for t in sys.argv[1:]}))'

# result JSON TARGET: one target's answer from a probe's output.
result() { python3 -c 'import json, sys; print(json.loads(sys.argv[1]).get(sys.argv[2], "missing"))' "$1" "$2"; }

gateway="$(container gateway)"
if [[ -z "$gateway" ]]; then
  echo "FAIL  the gateway is not running; run ./dev.sh up first"
  exit 1
fi
GATEWAY_IMAGE="$(docker inspect -f '{{.Config.Image}}' "$gateway")"

# ---- rule 13: the internet is reachable from a normal network, or nothing is proven ----
seen="$(docker exec "$gateway" python -c "$PROBE" 1.1.1.1:443 lookup:example.com 2>/dev/null || echo '{}')"
if [[ "$(result "$seen" 1.1.1.1:443) $(result "$seen" lookup:example.com)" == "open open" ]]; then
  pass "rule 13: the internet is reachable from the gateway's normal network (Wi-Fi is on)"
else
  echo "FAIL: no internet here, so the block cannot be proven; turn Wi-Fi on"
  exit 1
fi

# ---- rule 14: every running model container ----
models="$(docker ps -q --filter label=offserve.managed=true)"
if [[ -z "$models" ]]; then
  echo "FAIL  no model container is running; deploy a model first"
  exit 1
fi
blocked_targets=(1.1.1.1:443 8.8.8.8:53 lookup:example.com host.docker.internal:80
  host.docker.internal:8000 postgres:5432 prometheus:9090 grafana:3000)
for id in $models; do
  name="$(docker inspect -f '{{.Name}}' "$id" | tr -d /)"
  networks="$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$id" | xargs)"
  if [[ "$networks" == "$MODEL_NETWORK" ]]; then
    pass "rule 14: $name is on $MODEL_NETWORK only"
  else
    fail "rule 14: $name is on $MODEL_NETWORK only (on: $networks)"
  fi
  out="$(docker run --rm --pull never --network "container:$id" --entrypoint python \
    -v "$PWD/certs/ca.crt:/etc/offserve/certs/ca.crt:ro" \
    "$GATEWAY_IMAGE" -c "$PROBE" "${blocked_targets[@]}" https://gateway:8000/healthz 2>&1 || echo '{}')"
  for target in "${blocked_targets[@]}"; do
    answer="$(result "$out" "$target")"
    if [[ "$answer" != "open" && "$answer" != "missing" ]]; then
      pass "rule 14: $name cannot reach $target ($answer)"
    else
      fail "rule 14: $name cannot reach $target (got: $answer)"
    fi
  done
  answer="$(result "$out" https://gateway:8000/healthz)"
  if [[ "$answer" == "open" ]]; then
    pass "rule 14: $name reaches the gateway (/healthz is 200)"
  else
    fail "rule 14: $name reaches the gateway (/healthz is 200) (got: $answer)"
  fi
done

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
