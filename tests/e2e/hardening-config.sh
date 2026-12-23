#!/usr/bin/env bash
# Checks the Compose file for secret files and locked-down containers (Phase 5 step 5): rules 5
# to 8, 17 to 19, 22 and 23, without starting the stack. `docker compose ... config` reads the
# file; the `secrets` service's own script is then run once for real, with the Prometheus image
# already on this machine (--pull never), on throwaway volumes and dummy secrets, never the real
# ones. Nothing is printed but PASS and FAIL lines.
set -euo pipefail

cd "$(dirname "$0")/../.."
FAILED=0
TMP="$(mktemp -d)"
RUN_ID="offserve-hardening-test-$$"
cleanup() {
  docker volume ls -q --filter "name=$RUN_ID" | xargs -r docker volume rm -f >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap cleanup EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

# Only settings: after step 5 the Compose file needs no secret from .env.
compose_env=(MODELS_DIR=/tmp DOCKER_GID=0)
JSON="$(env -u POSTGRES_PASSWORD -u ADMIN_TOKEN -u METRICS_TOKEN "${compose_env[@]}" \
  docker compose -p offserve -f deploy/compose/compose.yaml --env-file /dev/null config --format json 2>"$TMP/cfgerr" || cat "$TMP/cfgerr")"
# q EXPRESSION: a value from the Compose file (`c`, `s` = its services), as JSON.
q() {
  python3 -c '
import json, sys
try:
    c = json.loads(sys.argv[1])
    s = c["services"]
    def vols(name):
        return [(v.get("type"), v.get("source"), v.get("target"), bool(v.get("read_only")))
                for v in s[name].get("volumes", [])]
    print(json.dumps(eval(sys.argv[2])))
except Exception as exc:
    print("error:", type(exc).__name__, exc)' "$JSON" "$1"
}

APPS=(postgres migrate controlplane gateway prometheus grafana)
# Sorted by name. Each HTTPS service also gets its own TLS key (Phase 5 step 6 rule 6).
declare -A OWN=(
  [postgres]="postgres_password"
  [migrate]="controlplane_db_password gateway_db_password postgres_password"
  [controlplane]="admin_token controlplane_db_password controlplane_tls.key metrics_token routes_token"
  [gateway]="gateway_db_password gateway_tls.key metrics_token routes_token"
  [prometheus]="metrics_token prometheus_tls.key"
  [grafana]="grafana_admin_password grafana_tls.key"
)
declare -A UID_OF=([postgres]=999 [migrate]=10001 [controlplane]=10001 [gateway]=10001
  [prometheus]=65534 [grafana]=472)

if [[ "$(q 'sorted(s)')" == error* ]]; then
  fail "the Compose file loads without any secret in .env (${JSON:0:200})"
fi

# ---- rule 5: no secret in any environment, command or label ----
check "rule 5: no environment variable ending in PASSWORD or TOKEN holds a value" '[]' \
  "$(q '[f"{n}.{k}" for n in s for k in (s[n].get("environment") or {}) if k.upper().endswith(("PASSWORD", "TOKEN"))]')"
check "rule 5: no database URL has a password in it" '[]' \
  "$(q '[f"{n}.{k}" for n in s for k, v in (s[n].get("environment") or {}).items() if "URL" in k and v and "@" in v and ":" in v.split("//", 1)[-1].split("@", 1)[0]]')"
check "rule 5: no label or command holds a \${...} value from .env" '[]' \
  "$(q '[n for n in s if any(w in json.dumps([s[n].get("command"), s[n].get("labels"), s[n].get("entrypoint")]) for w in ("PASSWORD=", "TOKEN="))]')"
check "rule 5: the old prometheus-token service is gone" 'false' "$(q '"prometheus-token" in s')"
declare -A FILES=(
  [postgres]='{"POSTGRES_PASSWORD_FILE": "/run/secrets/postgres_password"}'
  [migrate]='{"CONTROLPLANE_APP_DB_PASSWORD_FILE": "/run/secrets/controlplane_db_password", "CONTROLPLANE_DATABASE_PASSWORD_FILE": "/run/secrets/postgres_password", "CONTROLPLANE_GATEWAY_DB_PASSWORD_FILE": "/run/secrets/gateway_db_password"}'
  [controlplane]='{"CONTROLPLANE_ADMIN_TOKEN_FILE": "/run/secrets/admin_token", "CONTROLPLANE_DATABASE_PASSWORD_FILE": "/run/secrets/controlplane_db_password", "CONTROLPLANE_METRICS_TOKEN_FILE": "/run/secrets/metrics_token", "CONTROLPLANE_ROUTES_TOKEN_FILE": "/run/secrets/routes_token"}'
  [gateway]='{"GATEWAY_DATABASE_PASSWORD_FILE": "/run/secrets/gateway_db_password", "GATEWAY_METRICS_TOKEN_FILE": "/run/secrets/metrics_token", "GATEWAY_ROUTES_TOKEN_FILE": "/run/secrets/routes_token"}'
  [prometheus]='{}'
  [grafana]='{"GF_SECURITY_ADMIN_PASSWORD__FILE": "/run/secrets/grafana_admin_password"}'
)
for app in "${APPS[@]}"; do
  check "rule 5: $app reads its secrets from files in /run/secrets" "${FILES[$app]}" \
    "$(q "dict(sorted((k, v) for k, v in (s[\"$app\"].get(\"environment\") or {}).items() if k.endswith(\"_FILE\") and v.startswith(\"/run/secrets/\")))")"
done
check "rule 5: Prometheus still reads METRICS_TOKEN from /run/secrets/metrics_token" "2" \
  "$(grep -c 'credentials_file: /run/secrets/metrics_token' deploy/compose/prometheus/prometheus.yml || true)"

# ---- rule 6: each service gets only its own secrets, read-only ----
for app in "${APPS[@]}"; do
  check "rule 6: $app mounts only its own secrets volume, read-only, at /run/secrets" \
    "[[\"volume\", \"secrets-$app\", \"/run/secrets\", true]]" \
    "$(q "[v for v in vols(\"$app\") if v[2] == \"/run/secrets\" or (v[1] or \"\").startswith(\"secrets\") or (v[1] or \"\").endswith(\"/secrets\")]")"
  check "rule 6: $app waits for the secrets service" '"service_completed_successfully"' \
    "$(q "s[\"$app\"][\"depends_on\"][\"secrets\"][\"condition\"]")"
done

# ---- rule 7: the one-shot secrets service ----
check "rule 7: secrets uses the Prometheus image (no new image)" '"prom/prometheus:v3.17.0"' "$(q 's["secrets"]["image"]')"
check "rule 7: secrets runs as root, with no network" '["0", "none", "no"]' \
  "$(q '[s["secrets"].get("user"), s["secrets"].get("network_mode"), s["secrets"].get("restart")]')"
check "rule 7: secrets has a read-only root, drops every capability but CHOWN, DAC_OVERRIDE and FOWNER" \
  '[true, ["ALL"], ["CHOWN", "DAC_OVERRIDE", "FOWNER"], ["no-new-privileges:true"]]' \
  "$(q '[s["secrets"].get("read_only", False), s["secrets"].get("cap_drop"), sorted(s["secrets"].get("cap_add") or []), s["secrets"].get("security_opt")]')"
check "rule 7: secrets reads the secrets/ folder read-only, and Docker never creates it" \
  '[["bind", "/in", true, false]]' \
  "$(q '[[v["type"], v["target"], bool(v.get("read_only")), (v.get("bind") or {}).get("create_host_path", True)] for v in s["secrets"]["volumes"] if v["type"] == "bind" and v["source"] != "/dev/null"]')"
check "rule 7: the secrets/ folder is the one next to dev.sh" "\"$PWD/secrets\"" \
  "$(q '[v["source"] for v in s["secrets"]["volumes"] if v["type"] == "bind"][0]')"
check "step 6 rule 5: the secrets service sees an empty file in place of ca.key" \
  '[["/dev/null", "/in/ca.key", true]]' \
  "$(q '[[v["source"], v["target"], bool(v.get("read_only"))] for v in s["secrets"]["volumes"] if v["source"] == "/dev/null"]')"
check "rule 7: secrets writes into each service's volume" \
  '[["secrets-controlplane", "/out/controlplane"], ["secrets-gateway", "/out/gateway"], ["secrets-grafana", "/out/grafana"], ["secrets-migrate", "/out/migrate"], ["secrets-postgres", "/out/postgres"], ["secrets-prometheus", "/out/prometheus"]]' \
  "$(q 'sorted([v["source"], v["target"]] for v in s["secrets"]["volumes"] if v["type"] == "volume")')"
check "rule 6: no other service sees the secrets/ folder" '[]' \
  "$(q '[n for n in s if n != "secrets" and any((v[1] or "").endswith("/secrets") for v in vols(n))]')"

# ---- rules 17 to 19: users, read-only roots, no privileges ----
declare -A TMPFS=(
  [postgres]='["/tmp", "/var/run/postgresql"]'
  [migrate]='["/tmp"]'
  [controlplane]='["/tmp"]'
  [gateway]='["/tmp"]'
  [prometheus]='["/tmp"]'
  [grafana]='["/tmp", "/var/lib/grafana"]'
)
for app in "${APPS[@]}"; do
  check "rule 17: $app runs as user ${UID_OF[$app]}" "\"${UID_OF[$app]}\"" \
    "$(q "(s[\"$app\"].get(\"user\") or \"root\").split(\":\")[0]")"
  check "rule 18: $app has a read-only root, with tmpfs only where it must write" "[true, ${TMPFS[$app]}]" \
    "$(q "[s[\"$app\"].get(\"read_only\", False), sorted(t.split(\":\")[0] for t in s[\"$app\"].get(\"tmpfs\") or [])]")"
  check "rule 19: $app drops every capability and cannot gain privileges" \
    '[["ALL"], null, ["no-new-privileges:true"]]' \
    "$(q "[s[\"$app\"].get(\"cap_drop\"), s[\"$app\"].get(\"cap_add\"), s[\"$app\"].get(\"security_opt\")]")"
done
check "rule 18: Postgres's socket folder belongs to its user" '"uid=999,gid=999,mode=0755"' \
  "$(q '[t.split(":", 1)[1] for t in s["postgres"]["tmpfs"] if t.startswith("/var/run/postgresql")][0]')"
check "rule 18: Grafana's data folder belongs to its user" '"uid=472,gid=0,mode=0770"' \
  "$(q '[t.split(":", 1)[1] for t in s["grafana"]["tmpfs"] if t.startswith("/var/lib/grafana")][0]')"
check "rule 18: Grafana logs to the console only" '"console"' "$(q 's["grafana"]["environment"].get("GF_LOG_MODE")')"

# ---- rule 22: no new images ----
check "rule 22: no new images" "grafana/grafana:13.4.0 postgres:17.11-bookworm prom/prometheus:v3.17.0" \
  "$(env "${compose_env[@]}" docker compose -p offserve -f deploy/compose/compose.yaml \
    --env-file /dev/null config --images 2>/dev/null | grep -v '^offserve-' | sort -u | paste -sd' ' || true)"

# ---- rules 6 to 8: the secrets service, run for real on throwaway volumes ----
SCRIPT="$(q '[s["secrets"]["entrypoint"], s["secrets"]["command"]]')"
mkdir -m 700 "$TMP/in"
for name in postgres_password gateway_db_password controlplane_db_password admin_token routes_token \
  metrics_token grafana_admin_password gateway_tls.key controlplane_tls.key prometheus_tls.key \
  grafana_tls.key ca.key; do
  (umask 077; printf 'dummy-%s-%s' "$name" "$(printf 'x%.0s' {1..32})" >"$TMP/in/$name")
done
# run_secrets: runs the service's script as the Compose file says (user, network, root,
# capabilities), on this run's throwaway volumes. Exit code in RC, error output in ERR.
run_secrets() {
  local args=() app
  for app in "${APPS[@]}"; do args+=(-v "$RUN_ID-$app:/out/$app"); done
  RC=0
  python3 -c '
import json, subprocess, sys
entrypoint, command = json.loads(sys.argv[1])
command = [command] if isinstance(command, str) else command
# compose config keeps each $$ (a literal $ for the shell); Compose itself sends one $.
command = [part.replace("$$", "$") for part in command]
sys.exit(subprocess.call(["docker", "run", "--rm", "--pull", "never", "--user", "0", "--network", "none",
    "--read-only", "--cap-drop", "ALL", "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
    "--cap-add", "FOWNER", "--security-opt", "no-new-privileges:true",
    "-v", sys.argv[2] + ":/in:ro", "-v", "/dev/null:/in/ca.key:ro", *sys.argv[3:],
    "--entrypoint", entrypoint[0],
    "prom/prometheus:v3.17.0", *entrypoint[1:], *command]))' \
    "$SCRIPT" "$TMP/in" "${args[@]}" >/dev/null 2>"$TMP/err" || RC=$?
  ERR="$(cat "$TMP/err")"
}
# listing APP: "owner mode name" for each file in that service's volume.
listing() {
  docker run --rm --pull never --network none -v "$RUN_ID-$1:/v:ro" --entrypoint /bin/sh \
    prom/prometheus:v3.17.0 -c 'cd /v && for f in *; do [ -e "$f" ] && stat -c "%u:%g %a %n" "$f"; done' 2>/dev/null |
    paste -sd' ' || true
}
same_value() {
  docker run --rm --pull never --network none --user 0 -v "$RUN_ID-$1:/v:ro" --entrypoint /bin/cat \
    prom/prometheus:v3.17.0 "/v/$2" 2>/dev/null | cmp -s - "$TMP/in/$2"
}

if [[ "$SCRIPT" == error* ]]; then
  fail "rules 6 to 8: the secrets service has a script to run"
else
  # A name no service should have, left from an older run: it must go.
  docker run --rm --pull never --network none -v "$RUN_ID-gateway:/v" --entrypoint /bin/sh \
    prom/prometheus:v3.17.0 -c 'printf old > /v/old_secret' >/dev/null 2>&1 || true
  run_secrets
  check "rule 7: the secrets service runs with only its three capabilities" "0" "$RC"
  [[ "$RC" == 0 ]] || echo "      ${ERR:0:300}"
  for app in "${APPS[@]}"; do
    expected=""
    for name in ${OWN[$app]}; do
      g=$([[ $app == grafana ]] && echo 0 || echo "${UID_OF[$app]}")
      expected+="${expected:+ }${UID_OF[$app]}:$g 400 $name"
    done
    check "rule 6: $app gets only its own secrets, owned by its user, mode 400" "$expected" "$(listing "$app")"
  done
  same=1
  for app in "${APPS[@]}"; do for name in ${OWN[$app]}; do same_value "$app" "$name" || same=0; done; done
  check "rule 6: each copy holds the value from secrets/" 1 "$same"
  (umask 077; printf 'dummy-new-routes-token-%s' "$(printf 'y%.0s' {1..32})" >"$TMP/in/routes_token")
  run_secrets
  if [[ "$RC" == 0 ]] && same_value gateway routes_token && same_value controlplane routes_token; then
    pass "rule 13: running it again replaces the copies with the new value"
  else
    fail "rule 13: running it again replaces the copies with the new value (exit $RC)"
  fi
  for gone in admin_token grafana_admin_password; do
    mv "$TMP/in/$gone" "$TMP/kept"
    run_secrets
    mv "$TMP/kept" "$TMP/in/$gone"
    if [[ "$RC" != 0 && "$ERR" == *"missing secrets/$gone; run ./dev.sh up"* ]] && same_value controlplane admin_token; then
      pass "rule 8: a missing secrets/$gone stops the service, naming the file, and changes no copy"
    else
      fail "rule 8: a missing secrets/$gone stops the service, naming the file, and changes no copy (exit $RC)"
    fi
  done
  : >"$TMP/in/metrics_token"
  run_secrets
  if [[ "$RC" != 0 && "$ERR" == *"missing secrets/metrics_token; run ./dev.sh up"* ]]; then
    pass "rule 8: an empty file counts as missing"
  else
    fail "rule 8: an empty file counts as missing (exit $RC)"
  fi
  if grep -qF dummy- <<<"$ERR"; then fail "rule 8: no value is printed"; else pass "rule 8: no value is printed"; fi
fi

# ---- rule 23: known limits ----
if grep -qE '^- \*\*Fixed in Phase 5: secrets were in `\.env` and environment variables' docs/known-limits.md; then
  pass "rule 23: known limits mark \"secrets in .env and environment variables\" fixed"
else
  fail "rule 23: known limits mark \"secrets in .env and environment variables\" fixed"
fi
if grep -qF 'vLLM model containers still run as root; untested without a GPU' docs/known-limits.md; then
  pass "rule 23: known limits say vLLM model containers still run as root"
else
  fail "rule 23: known limits say vLLM model containers still run as root"
fi
line="$(grep -iE 'rotat' docs/known-limits.md | grep -iE 'restart' | grep -iE 'few seconds' || true)"
if [[ -n "$line" ]]; then
  pass "rule 23: known limits say a rotation restarts services and cuts chats for a few seconds"
else
  fail "rule 23: known limits say a rotation restarts services and cuts chats for a few seconds"
fi
stale="$(grep -nE '(_TOKEN|_PASSWORD)' docs/known-limits.md | grep -F '`.env`' |
  grep -vE '^[0-9]+:- \*\*Fixed in ' || true)"
check "rule 23: no known limit still says a secret is in .env" "" "${stale%%:*}"

# ---- rule 22: scripts and docs read the files ----
# Reading a value: grep '^NAME=' .env. secrets-config.sh is left out: it checks the move out of .env.
stale="$(grep -lE "grep[^|]*\^[A-Z_]*(_PASSWORD|_TOKEN)=[^|]*\.env" README.md docs/*.md tests/e2e/*.sh 2>/dev/null |
  grep -vE 'change-log.md|phase-1-and-2-verification.md|secrets-config.sh' | paste -sd' ' || true)"
check "rule 22: no doc or script reads a secret from .env" "" "$stale"
if grep -qF 'secrets/metrics_token' tests/e2e/monitoring.sh && grep -qF 'secrets/grafana_admin_password' tests/e2e/monitoring.sh; then
  pass "rule 22: monitoring.sh reads the metrics token and the Grafana password from secrets/"
else
  fail "rule 22: monitoring.sh reads the metrics token and the Grafana password from secrets/"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
