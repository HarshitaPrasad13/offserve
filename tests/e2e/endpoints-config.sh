#!/usr/bin/env bash
# Checks the scripts, Compose file, Prometheus config and docs of the internal tokens (Phase 5
# step 3): rules 1, 4, 5, 7, 10, 11, 12 (the file part), 15, 17, 18 and 19. Runs a copy of
# dev.sh with stand-ins for docker and curl, so nothing starts and the real .env is never
# touched. `docker compose ... config` goes to the real Docker (no network). Since Phase 5 step 5
# the tokens are files in secrets/, and the secrets service (run for real by
# tests/e2e/hardening-config.sh) replaces the prometheus-token writer. Never prints a token.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
REAL_DOCKER="$(command -v docker)"
PROM_IMAGE="prom/prometheus:v3.17.0"
PROM_YML="deploy/compose/prometheus/prometheus.yml"
SECRET_PATH="/run/secrets/metrics_token"
FAILED=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

mkdir -p "$TMP/bin" "$TMP/run"
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" run "*) echo 988 ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/curl"
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"

# An .env as it was before Phase 5 step 3: no ROUTES_TOKEN, no METRICS_TOKEN.
old_env() {
  printf 'POSTGRES_PASSWORD=x\nGATEWAY_DB_PASSWORD=x\nCONTROLPLANE_DB_PASSWORD=c\nADMIN_TOKEN=%s\nGRAFANA_ADMIN_PASSWORD=g\nMODELS_DIR=%s\n' \
    "$(printf 'a%.0s' {1..32})" "$TMP" >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
}
devsh() {
  CODE=0
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" ./dev.sh "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
value() { cat "$TMP/run/secrets/$1" 2>/dev/null || true; }

# ---- rules 1 and 17: an old install gets both tokens from ./dev.sh up, once ----
# Since Phase 5 step 5 the tokens are files in secrets/ (an old .env's secrets move there).
old_env
devsh up
for name in routes_token metrics_token; do
  token="$(value "$name")"
  if [[ "$CODE" == 0 && "$token" =~ ^[0-9a-f]{48}$ && "$(stat -c %a "$TMP/run/secrets/$name")" == 600 ]]; then
    pass "rules 1 and 17: up adds a random secrets/$name to an old install"
  else
    fail "rules 1 and 17: up adds a random secrets/$name to an old install (exit $CODE)"
  fi
  if [[ "$OUT" == *"Added a random secrets/$name"* && -n "$token" && "$OUT" != *"$token"* ]]; then
    pass "rule 1: up says it added $name, without printing it"
  else
    fail "rule 1: up says it added $name, without printing it"
  fi
done
if [[ "$(value routes_token)" != "$(value metrics_token)" ]]; then
  pass "rule 1: the two tokens are different"
else
  fail "rule 1: the two tokens are different"
fi
if [[ "$(stat -c %a "$TMP/run/.env")" == 600 && "$(value admin_token)" == aaaa* ]]; then
  pass "rule 17: .env keeps mode 600; the other secrets keep their values"
else
  fail "rule 17: .env keeps mode 600; the other secrets keep their values"
fi
before="$(value routes_token) $(value metrics_token)"
devsh up
if [[ "$(value routes_token) $(value metrics_token)" == "$before" && "$OUT" != *"Added a random"* ]]; then
  pass "rule 1: a second up keeps the same tokens"
else
  fail "rule 1: a second up keeps the same tokens"
fi
rm -r "$TMP/run/.env" "$TMP/run/secrets"
devsh init
if [[ "$CODE" == 0 && "$(value routes_token)" =~ ^[0-9a-f]{48}$ &&
  "$(value metrics_token)" =~ ^[0-9a-f]{48}$ && "$OUT" != *"$(value metrics_token)"* ]]; then
  pass "rule 1: init writes both tokens, without printing them"
else
  fail "rule 1: init writes both tokens, without printing them (exit $CODE)"
fi

# ---- rules 4, 5, 7, 11 and 18: the Compose file ----
JSON="$(env -i PATH="$PATH" HOME="$HOME" MODELS_DIR=/tmp DOCKER_GID=0 \
  "$REAL_DOCKER" compose -p offserve -f "$ROOT/deploy/compose/compose.yaml" --env-file /dev/null \
  config --format json 2>&1 || true)"
# service NAME EXPRESSION: a value from one service, as JSON.
service() {
  python3 -c '
import json, sys
try:
    s = json.loads(sys.argv[1])["services"].get(sys.argv[2], {})
    print(json.dumps(eval(sys.argv[3], {"s": s})))
except Exception as exc:
    print("error:", type(exc).__name__)' "$JSON" "$1" "$2"
}
env_of() { service "$1" "[s.get(\"environment\", {}).get(k) for k in $2]"; }

check "rule 5: the gateway reads the routes token from its file" '["/run/secrets/routes_token"]' \
  "$(env_of gateway '["GATEWAY_ROUTES_TOKEN_FILE"]')"
check "rule 5: the control plane reads the routes token from its file" '["/run/secrets/routes_token"]' \
  "$(env_of controlplane '["CONTROLPLANE_ROUTES_TOKEN_FILE"]')"
check "rule 7: the gateway reads the metrics token from its file" '["/run/secrets/metrics_token"]' \
  "$(env_of gateway '["GATEWAY_METRICS_TOKEN_FILE"]')"
check "rules 7 and 13: the control plane reads the metrics token from its file" '["/run/secrets/metrics_token"]' \
  "$(env_of controlplane '["CONTROLPLANE_METRICS_TOKEN_FILE"]')"
# A missing token file stops the secrets service with "missing secrets/NAME; run ./dev.sh up"
# (tests/e2e/hardening-config.sh), and every service waits for it.
for name in gateway controlplane prometheus; do
  check "rule 4: $name starts only after its token files are copied" '"service_completed_successfully"' \
    "$(service "$name" 's.get("depends_on", {}).get("secrets", {}).get("condition")')"
done

# Rule 11's prometheus-token service became the secrets service (Phase 5 step 5), which gives
# every service its own copies; tests/e2e/hardening-config.sh runs it for real.
check "rule 11: the old prometheus-token service is gone" '{}' "$(service prometheus-token 's')"
check "rule 11: the secrets service uses the Prometheus image already used" "\"$PROM_IMAGE\"" \
  "$(service secrets 's.get("image")')"
check "rule 11: the secrets service runs once, as root, with no network" '["0", "no", "none"]' \
  "$(service secrets '[str(s.get("user")), s.get("restart"), s.get("network_mode")]')"
check "rule 11: Prometheus mounts its own secrets volume read-only at /run/secrets" \
  '[["secrets-prometheus", "/run/secrets", true]]' \
  "$(service prometheus '[[v.get("source"), v["target"], v.get("read_only", False)] for v in s.get("volumes", []) if v["target"] == "/run/secrets"]')"
check "rule 11: Prometheus itself gets no token in its environment" '[]' \
  "$(service prometheus 'sorted(s.get("environment") or {})')"

images="$(env -i PATH="$PATH" HOME="$HOME" MODELS_DIR=/tmp DOCKER_GID=0 "$REAL_DOCKER" compose \
  -p offserve -f "$ROOT/deploy/compose/compose.yaml" --env-file /dev/null config --images 2>/dev/null |
  grep -v '^offserve-' | sort -u | paste -sd' ' || true)"
check "rule 18: no new images" "grafana/grafana:13.4.0 postgres:17.11-bookworm $PROM_IMAGE" "$images"

# ---- rule 10: prometheus.yml names only the file ----
jobs="$(grep -c 'job_name:' "$PROM_YML" || true)"
files="$(grep -cE "^ *credentials_file: $SECRET_PATH\$" "$PROM_YML" || true)"
check "rule 10: both scrape jobs read the token from $SECRET_PATH" "2 2" "$jobs $files"
check "rule 10: the token is sent as a Bearer token" "2" \
  "$(grep -cE '^ *authorization:' "$PROM_YML" || true)"
if grep -qE '^ *(credentials|bearer_token|password):' "$PROM_YML"; then
  fail "rule 10: prometheus.yml holds no token, password or credentials value"
else
  pass "rule 10: prometheus.yml holds no token, password or credentials value"
fi
# Against this machine's real tokens too, if there are any (values are never printed).
leaked=0
for name in routes_token metrics_token admin_token; do
  token="$(cat "secrets/$name" 2>/dev/null || true)"
  if [[ -n "$token" ]] && grep -rqF -- "$token" deploy/compose/prometheus; then leaked=1; fi
done
if ((leaked)); then
  fail "rule 10: no token from secrets/ is in the Prometheus config folder"
else
  pass "rule 10: no token from secrets/ is in the Prometheus config folder"
fi

# ---- rule 15: monitoring.sh sends the metrics token from secrets/, in a header file, not on the command line ----
if grep -q 'secrets/metrics_token' tests/e2e/monitoring.sh &&
  grep -q -- '-H @' tests/e2e/monitoring.sh && ! grep -qE 'Bearer \$' tests/e2e/monitoring.sh; then
  pass "rule 15: monitoring.sh reads secrets/metrics_token and sends it from a file"
else
  fail "rule 15: monitoring.sh reads secrets/metrics_token and sends it from a file"
fi

# ---- rule 19: known limits ----
fixed() { grep -E "^- \*\*Fixed in Phase 5: $1" docs/known-limits.md >/dev/null; }
for subject in "the route list had no password" "\`/metrics\` was open on the gateway port" \
  "the control plane's \`/metrics\` was open"; do
  if fixed "$subject"; then
    pass "rule 19: known limits mark \"$subject\" fixed"
  else
    fail "rule 19: known limits mark \"$subject\" fixed"
  fi
done
for phrase in "docker inspect" "one metrics token" "Prometheus has no login"; do
  if grep -i -q "$phrase" docs/known-limits.md; then
    pass "rule 19: known limits mention \"$phrase\""
  else
    fail "rule 19: known limits mention \"$phrase\""
  fi
done

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
