#!/usr/bin/env bash
# Checks the scripts, Compose file and docs of the audit log (Phase 5 step 2): rules 11, 12 and
# 19. Runs a copy of dev.sh with stand-ins for docker and curl, so nothing starts and the real
# .env is never touched. Only `docker compose ... config` goes to the real Docker (no network).
# Since Phase 5 step 5 the password is the file secrets/controlplane_db_password, not a line in
# .env: rule 12 is checked on the file.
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
value() { cat "$TMP/run/secrets/controlplane_db_password" 2>/dev/null || true; }

# ---- rule 12: an old .env gets a password, once ----
old_env
devsh up
first="$(value)"
if [[ "$CODE" == 0 && "$first" =~ ^[0-9a-f]{48}$ && "$(stat -c %a "$TMP/run/secrets/controlplane_db_password")" == 600 ]]; then
  pass "rule 12: up adds a random secrets/controlplane_db_password to an old install"
else
  fail "rule 12: up adds a random secrets/controlplane_db_password to an old install (exit $CODE)"
fi
if [[ "$OUT" == *"Added a random secrets/controlplane_db_password"* && -n "$first" && "$OUT" != *"$first"* ]]; then
  pass "rule 12: up says so, without printing the password"
else
  fail "rule 12: up says so, without printing the password"
fi
if [[ "$(stat -c %a "$TMP/run/.env")" == 600 && "$(cat "$TMP/run/secrets/admin_token")" == aaaa* ]] &&
  grep -q "^MODELS_DIR=$TMP\$" "$TMP/run/.env"; then
  pass "rule 12: .env keeps mode 600 and its settings; the other secrets keep their values"
else
  fail "rule 12: .env keeps mode 600 and its settings; the other secrets keep their values"
fi
devsh up
if [[ "$(value)" == "$first" && "$OUT" != *"Added a random secrets/controlplane_db_password"* ]]; then
  pass "rule 12: a second up keeps the same password"
else
  fail "rule 12: a second up keeps the same password"
fi
rm -r "$TMP/run/.env" "$TMP/run/secrets"
devsh init
if [[ "$CODE" == 0 && "$(value)" =~ ^[0-9a-f]{48}$ ]]; then
  pass "rule 12: init writes a random secrets/controlplane_db_password"
else
  fail "rule 12: init writes a random secrets/controlplane_db_password (exit $CODE)"
fi

# ---- rule 11: the control plane connects as its own limited user ----
json="$(env -i PATH="$PATH" HOME="$HOME" MODELS_DIR=/tmp DOCKER_GID=0 \
  "$REAL_DOCKER" compose -p offserve -f "$ROOT/deploy/compose/compose.yaml" --env-file /dev/null \
  config --format json 2>&1)"
# env SERVICE: that service's environment, as JSON.
env_of() { python3 -c 'import json,sys; print(json.dumps(json.loads(sys.stdin.read())["services"][sys.argv[1]]["environment"]))' "$1" <<<"$json" 2>/dev/null || true; }
cp_env="$(env_of controlplane)"
migrate_env="$(env_of migrate)"
if [[ "$cp_env" == *'"CONTROLPLANE_DATABASE_URL": "postgresql+asyncpg://offserve_controlplane@postgres:5432/offserve"'* &&
  "$cp_env" == *'"CONTROLPLANE_DATABASE_PASSWORD_FILE": "/run/secrets/controlplane_db_password"'* ]]; then
  pass "rule 11: the control plane connects as offserve_controlplane"
else
  fail "rule 11: the control plane connects as offserve_controlplane"
fi
if [[ "$migrate_env" == *'"CONTROLPLANE_APP_DB_PASSWORD_FILE": "/run/secrets/controlplane_db_password"'* &&
  "$migrate_env" == *'"CONTROLPLANE_DATABASE_URL": "postgresql+asyncpg://offserve@postgres:5432/offserve"'* ]]; then
  pass "rule 12: migrate (the database owner) gets the password to create the user"
else
  fail "rule 12: migrate (the database owner) gets the password to create the user"
fi
# A missing password file stops the secrets service with "missing secrets/NAME; run ./dev.sh
# up" (tests/e2e/hardening-config.sh), and both wait for it.
deps="$(python3 -c 'import json,sys; s=json.loads(sys.stdin.read())["services"]; print(s["migrate"]["depends_on"]["secrets"]["condition"], s["controlplane"]["depends_on"]["secrets"]["condition"])' <<<"$json" 2>/dev/null || true)"
if [[ "$deps" == "service_completed_successfully service_completed_successfully" ]]; then
  pass "rule 12: migrate and the control plane start only after the password is copied"
else
  fail "rule 12: migrate and the control plane start only after the password is copied"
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
