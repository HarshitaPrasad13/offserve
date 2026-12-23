#!/usr/bin/env bash
# Checks the scripts, Compose file, Prometheus config and docs of the internal tokens (Phase 5
# step 3): rules 1, 4, 5, 7, 10, 11, 12 (the file part), 15, 17, 18 and 19. Runs a copy of
# dev.sh with stand-ins for docker and curl, so nothing starts and the real .env is never
# touched. `docker compose ... config` goes to the real Docker (no network), and the token
# writer is run once in a throwaway volume with the Prometheus image already on this machine.
# Never prints a token.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
REAL_DOCKER="$(command -v docker)"
PROM_IMAGE="prom/prometheus:v3.17.0"
PROM_YML="deploy/compose/prometheus/prometheus.yml"
SECRET_PATH="/run/secrets/metrics_token"
FAILED=0
TMP="$(mktemp -d)"
VOLUME="offserve-check-promsecrets-$$"
trap '"$REAL_DOCKER" volume rm -f "$VOLUME" >/dev/null 2>&1 || true; rm -rf "$TMP"' EXIT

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
value() { grep "^$1=" "$TMP/run/.env" | cut -d= -f2- || true; }

# ---- rules 1 and 17: an old .env gets both tokens from ./dev.sh up, once ----
old_env
devsh up
for name in ROUTES_TOKEN METRICS_TOKEN; do
  token="$(value "$name" || true)"
  if [[ "$CODE" == 0 && "$token" =~ ^[0-9a-f]{48}$ && "$(grep -c "^$name=" "$TMP/run/.env")" == 1 ]]; then
    pass "rules 1 and 17: up adds a random $name to an old .env"
  else
    fail "rules 1 and 17: up adds a random $name to an old .env (exit $CODE)"
  fi
  if [[ "$OUT" == *"Added a random $name to .env"* && -n "$token" && "$OUT" != *"$token"* ]]; then
    pass "rule 1: up says it added $name, without printing it"
  else
    fail "rule 1: up says it added $name, without printing it"
  fi
done
if [[ "$(value ROUTES_TOKEN)" != "$(value METRICS_TOKEN)" ]]; then
  pass "rule 1: the two tokens are different"
else
  fail "rule 1: the two tokens are different"
fi
if [[ "$(stat -c %a "$TMP/run/.env")" == 600 ]] && grep -q '^ADMIN_TOKEN=aaaa' "$TMP/run/.env"; then
  pass "rule 17: .env keeps mode 600 and its other values"
else
  fail "rule 17: .env keeps mode 600 and its other values"
fi
before="$(value ROUTES_TOKEN) $(value METRICS_TOKEN)"
devsh up
if [[ "$(value ROUTES_TOKEN) $(value METRICS_TOKEN)" == "$before" && "$OUT" != *"Added a random"* ]]; then
  pass "rule 1: a second up keeps the same tokens"
else
  fail "rule 1: a second up keeps the same tokens"
fi
rm "$TMP/run/.env"
devsh init
if [[ "$CODE" == 0 && "$(value ROUTES_TOKEN || true)" =~ ^[0-9a-f]{48}$ &&
  "$(value METRICS_TOKEN || true)" =~ ^[0-9a-f]{48}$ && "$OUT" != *"$(value METRICS_TOKEN)"* ]]; then
  pass "rule 1: init writes both tokens, without printing them"
else
  fail "rule 1: init writes both tokens, without printing them (exit $CODE)"
fi

# ---- rules 4, 5, 7, 11 and 18: the Compose file ----
config() {
  env -i PATH="$PATH" HOME="$HOME" POSTGRES_PASSWORD=pgpw GATEWAY_DB_PASSWORD=gw ADMIN_TOKEN=x \
    CONTROLPLANE_DB_PASSWORD=cp MODELS_DIR=/tmp DOCKER_GID=0 GRAFANA_ADMIN_PASSWORD=g "$@" \
    "$REAL_DOCKER" compose -p offserve -f "$ROOT/deploy/compose/compose.yaml" --env-file /dev/null \
    config --format json 2>&1
}
JSON="$(config ROUTES_TOKEN=routes-token-value METRICS_TOKEN=metrics-token-value || true)"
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

check "rule 5: the gateway gets ROUTES_TOKEN" '["routes-token-value"]' \
  "$(env_of gateway '["GATEWAY_ROUTES_TOKEN"]')"
check "rule 5: the control plane gets ROUTES_TOKEN" '["routes-token-value"]' \
  "$(env_of controlplane '["CONTROLPLANE_ROUTES_TOKEN"]')"
check "rule 7: the gateway gets METRICS_TOKEN" '["metrics-token-value"]' \
  "$(env_of gateway '["GATEWAY_METRICS_TOKEN"]')"
check "rules 7 and 13: the control plane gets METRICS_TOKEN" '["metrics-token-value"]' \
  "$(env_of controlplane '["CONTROLPLANE_METRICS_TOKEN"]')"
for name in ROUTES_TOKEN METRICS_TOKEN; do
  other="ROUTES_TOKEN=r"
  [[ "$name" == ROUTES_TOKEN ]] && other="METRICS_TOKEN=m"
  if [[ "$(config "$other")" == *"set $name in .env (./dev.sh up adds it)"* ]]; then
    pass "rule 4: Compose stops with a clear message when $name is missing"
  else
    fail "rule 4: Compose stops with a clear message when $name is missing"
  fi
done

check "rule 11: prometheus-token uses the Prometheus image already used" "\"$PROM_IMAGE\"" \
  "$(service prometheus-token 's.get("image")')"
check "rule 11: prometheus-token runs once, as root" '["0", "no"]' \
  "$(service prometheus-token '[str(s.get("user")), s.get("restart")]')"
check "rule 11: prometheus-token writes only into the promsecrets volume (no host file)" \
  '[["volume", "promsecrets", false]]' \
  "$(service prometheus-token '[[v["type"], v.get("source"), v.get("read_only", False)] for v in s.get("volumes", [])]')"
check "rule 11: prometheus-token gets METRICS_TOKEN as an environment variable" \
  '["metrics-token-value"]' "$(env_of prometheus-token '["METRICS_TOKEN"]')"
check "rule 11: prometheus-token has no network" '"none"' \
  "$(service prometheus-token 's.get("network_mode")')"
check "rule 11: Prometheus mounts the token volume read-only at /run/secrets" \
  '[["promsecrets", "/run/secrets", true]]' \
  "$(service prometheus '[[v.get("source"), v["target"], v.get("read_only", False)] for v in s.get("volumes", []) if v.get("source") == "promsecrets"]')"
check "rule 11: Prometheus starts only after the token is written" \
  '"service_completed_successfully"' \
  "$(service prometheus 's.get("depends_on", {}).get("prometheus-token", {}).get("condition")')"
check "rule 11: Prometheus itself does not get the token as an environment variable" '[]' \
  "$(service prometheus '[k for k, v in s.get("environment", {}).items() if "metrics-token-value" in str(v)]')"
if [[ "$JSON" == *'"promsecrets"'* && "$(service prometheus-token 's.get("command")')" != *"metrics-token-value"* &&
  "$(service prometheus-token 's.get("entrypoint")')" != *"metrics-token-value"* ]]; then
  pass "rules 3 and 11: the token is not part of the writer's command line"
else
  fail "rules 3 and 11: the token is not part of the writer's command line"
fi

images="$(env -i PATH="$PATH" HOME="$HOME" POSTGRES_PASSWORD=x GATEWAY_DB_PASSWORD=x ADMIN_TOKEN=x \
  CONTROLPLANE_DB_PASSWORD=x MODELS_DIR=/tmp DOCKER_GID=0 GRAFANA_ADMIN_PASSWORD=g ROUTES_TOKEN=r \
  METRICS_TOKEN=m "$REAL_DOCKER" compose -p offserve -f "$ROOT/deploy/compose/compose.yaml" \
  --env-file /dev/null config --images 2>/dev/null | grep -v '^offserve-' | sort -u | paste -sd' ' || true)"
check "rule 18: no new images" "grafana/grafana:13.4.0 postgres:17.11-bookworm $PROM_IMAGE" "$images"

# ---- rules 11 and 12: the token writer, run for real in a throwaway volume ----
# The writer's own entrypoint and command from the Compose file, run as Compose would run them
# (`config` prints "$$" escaped; Compose passes it on as "$").
mapfile -t writer < <(python3 -c '
import json, sys
s = json.loads(sys.argv[1])["services"]["prometheus-token"]
for part in (s.get("entrypoint") or []) + (s.get("command") or []): print(part.replace("$$", "$"))' "$JSON" 2>/dev/null || true)
target="$(service prometheus-token '[v["target"] for v in s.get("volumes", [])][0]' | tr -d '"')"
write_token() {
  ((${#writer[@]} > 0)) && [[ -n "$target" ]] || return 1
  "$REAL_DOCKER" run --rm --pull never --network none --user 0 -e METRICS_TOKEN="$1" \
    -v "$VOLUME:$target" --entrypoint "${writer[0]}" "$PROM_IMAGE" "${writer[@]:1}" >/dev/null 2>&1
}
# read_as USER COMMAND: run COMMAND in the Prometheus image with the volume mounted as Prometheus does.
read_as() {
  "$REAL_DOCKER" run --rm --pull never --network none --user "$1" \
    -v "$VOLUME:/run/secrets:ro" --entrypoint /bin/sh "$PROM_IMAGE" -c "$2" 2>/dev/null || true
}
first_token="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
second_token="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
if ((${#writer[@]} > 0)) && [[ -n "$target" ]] && write_token "$first_token"; then
  pass "rule 11: the token writer runs and exits 0"
else
  fail "rule 11: the token writer runs and exits 0"
fi
check "rule 11: the file belongs to nobody (65534) with mode 400" "65534:65534 400" \
  "$(read_as 65534 "stat -c '%u:%g %a' $SECRET_PATH")"
if [[ "$(read_as 65534 "cat $SECRET_PATH")" == "$first_token" ]]; then
  pass "rule 11: Prometheus's user reads exactly the token (no newline)"
else
  fail "rule 11: Prometheus's user reads exactly the token (no newline)"
fi
if [[ -z "$(read_as 1000 "cat $SECRET_PATH")" ]]; then
  pass "rule 11: another user cannot read the file"
else
  fail "rule 11: another user cannot read the file"
fi
write_token "$second_token" || true
if [[ "$(read_as 65534 "cat $SECRET_PATH")" == "$second_token" ]]; then
  pass "rule 12: running the writer again (the next ./dev.sh up) puts in a changed token"
else
  fail "rule 12: running the writer again (the next ./dev.sh up) puts in a changed token"
fi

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
# Against this machine's real tokens too, if there is an .env (values are never printed).
leaked=0
if [[ -f .env ]]; then
  for name in ROUTES_TOKEN METRICS_TOKEN ADMIN_TOKEN; do
    token="$(grep "^$name=" .env | cut -d= -f2- || true)"
    if [[ -n "$token" ]] && grep -rqF -- "$token" deploy/compose/prometheus; then leaked=1; fi
  done
fi
if ((leaked)); then
  fail "rule 10: no token from .env is in the Prometheus config folder"
else
  pass "rule 10: no token from .env is in the Prometheus config folder"
fi

# ---- rule 15: monitoring.sh sends METRICS_TOKEN from .env, in a header file, not on the command line ----
if grep -q "^METRICS_TOKEN=\|'\^METRICS_TOKEN='" tests/e2e/monitoring.sh &&
  grep -q -- '-H @' tests/e2e/monitoring.sh && ! grep -qE 'Bearer \$' tests/e2e/monitoring.sh; then
  pass "rule 15: monitoring.sh reads METRICS_TOKEN from .env and sends it from a file"
else
  fail "rule 15: monitoring.sh reads METRICS_TOKEN from .env and sends it from a file"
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
