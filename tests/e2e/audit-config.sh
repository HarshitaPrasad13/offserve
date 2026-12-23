#!/usr/bin/env bash
# Checks the scripts, Compose file and docs of the audit log (Phase 5 step 2): rules 11, 12 and
# 19. Runs a copy of dev.sh with stand-ins for docker and curl, so nothing starts and the real
# .env is never touched. Only `docker compose ... config` goes to the real Docker (no network).
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
REAL_DOCKER="$(command -v docker)"
FAILED=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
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

# An .env as it was before Phase 5 step 2: no CONTROLPLANE_DB_PASSWORD.
old_env() {
  printf 'POSTGRES_PASSWORD=x\nGATEWAY_DB_PASSWORD=x\nADMIN_TOKEN=%s\nGRAFANA_ADMIN_PASSWORD=g\nMODELS_DIR=%s\n' \
    "$(printf 'a%.0s' {1..32})" "$TMP" >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
}
devsh() {
  CODE=0
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" ./dev.sh "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
value() { grep "^CONTROLPLANE_DB_PASSWORD=" "$TMP/run/.env" | cut -d= -f2-; }

# ---- rule 12: an old .env gets a password, once ----
old_env
devsh up
first="$(value || true)"
if [[ "$CODE" == 0 && "$first" =~ ^[0-9a-f]{48}$ && "$(grep -c '^CONTROLPLANE_DB_PASSWORD=' "$TMP/run/.env")" == 1 ]]; then
  pass "rule 12: up adds a random CONTROLPLANE_DB_PASSWORD to an old .env"
else
  fail "rule 12: up adds a random CONTROLPLANE_DB_PASSWORD to an old .env (exit $CODE)"
fi
if [[ "$OUT" == *"Added a random CONTROLPLANE_DB_PASSWORD to .env"* && -n "$first" && "$OUT" != *"$first"* ]]; then
  pass "rule 12: up says so, without printing the password"
else
  fail "rule 12: up says so, without printing the password"
fi
if [[ "$(stat -c %a "$TMP/run/.env")" == 600 ]] && grep -q '^ADMIN_TOKEN=aaaa' "$TMP/run/.env"; then
  pass "rule 12: .env keeps mode 600 and its other values"
else
  fail "rule 12: .env keeps mode 600 and its other values"
fi
devsh up
if [[ "$(value)" == "$first" && "$OUT" != *"Added a random CONTROLPLANE_DB_PASSWORD"* ]]; then
  pass "rule 12: a second up keeps the same password"
else
  fail "rule 12: a second up keeps the same password"
fi
rm "$TMP/run/.env"
devsh init
if [[ "$CODE" == 0 && "$(value || true)" =~ ^[0-9a-f]{48}$ ]]; then
  pass "rule 12: init writes a random CONTROLPLANE_DB_PASSWORD"
else
  fail "rule 12: init writes a random CONTROLPLANE_DB_PASSWORD (exit $CODE)"
fi

# ---- rule 11: the control plane connects as its own limited user ----
config() {
  env -i PATH="$PATH" HOME="$HOME" POSTGRES_PASSWORD=pgpw GATEWAY_DB_PASSWORD=gw ADMIN_TOKEN=x ROUTES_TOKEN=x METRICS_TOKEN=x \
    MODELS_DIR=/tmp DOCKER_GID=0 GRAFANA_ADMIN_PASSWORD=g "$@" \
    "$REAL_DOCKER" compose -p offserve -f "$ROOT/deploy/compose/compose.yaml" --env-file /dev/null \
    config --format json 2>&1
}
json="$(config CONTROLPLANE_DB_PASSWORD=cppw)"
url="$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["services"]["controlplane"]["environment"]["CONTROLPLANE_DATABASE_URL"])' <<<"$json" 2>/dev/null || true)"
migrate="$(python3 -c 'import json,sys; e=json.loads(sys.stdin.read())["services"]["migrate"]["environment"]; print(e["CONTROLPLANE_APP_DB_PASSWORD"], e["CONTROLPLANE_DATABASE_URL"].split("//")[1].split(":")[0])' <<<"$json" 2>/dev/null || true)"
if [[ "$url" == "postgresql+asyncpg://offserve_controlplane:cppw@postgres:5432/offserve" ]]; then
  pass "rule 11: the control plane connects as offserve_controlplane"
else
  fail "rule 11: the control plane connects as offserve_controlplane (got user ${url%%:cppw*})"
fi
if [[ "$migrate" == "cppw offserve" ]]; then
  pass "rule 12: migrate (the database owner) gets the password to create the user"
else
  fail "rule 12: migrate (the database owner) gets the password to create the user"
fi
if [[ "$(config)" == *"set CONTROLPLANE_DB_PASSWORD in .env"* ]]; then
  pass "rule 12: Compose stops with a clear message when the password is missing"
else
  fail "rule 12: Compose stops with a clear message when the password is missing"
fi

# ---- rule 19: known limits ----
for phrase in "newest entries" "grows" "owner" "CONTROLPLANE_DB_PASSWORD"; do
  if grep -i -q "$phrase" <(sed -n '/[Aa]udit/p' docs/known-limits.md); then
    pass "rule 19: known limits on the audit log mention \"$phrase\""
  else
    fail "rule 19: known limits on the audit log mention \"$phrase\""
  fi
done

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
