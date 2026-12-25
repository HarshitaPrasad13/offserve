#!/usr/bin/env bash
# Checks the scripts and docs of named users (Phase 5 step 1): rules 27, 28 and 30 to 32.
# Runs a copy of dev.sh with stand-ins for docker and curl, so nothing starts and the real .env,
# the real login file and the running stack are never touched.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
FAILED=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
PASSWORD="a long test password"

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

mkdir -p "$TMP/bin" "$TMP/run" "$TMP/config"
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
# Stand-in for docker: records every call, and what "compose exec" gets on its stdin.
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" exec "*) cat >"$TMP/stdin"; exit "\${EXEC_CODE:-0}" ;;
  *" run "*) echo 988 ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/curl"
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"
printf 'MODELS_DIR=%s\nCONTROLPLANE_PORT=8099\n' "$TMP" >"$TMP/run/.env"
chmod 600 "$TMP/run/.env"
# The secrets are files since Phase 5 step 5; the admin token is a's, to check it is never printed.
mkdir -m 700 "$TMP/run/secrets"
for name in postgres_password gateway_db_password controlplane_db_password admin_token routes_token \
  metrics_token grafana_admin_password; do
  (umask 077; printf 'a%.0s' {1..48} >"$TMP/run/secrets/$name")
done

# devsh INPUT ARGS...: runs the scratch dev.sh with INPUT on stdin; sets OUT, ERR and CODE.
devsh() {
  local input="$1"
  shift
  : >"$TMP/docker.log"
  rm -f "$TMP/stdin"
  CODE=0
  (cd "$TMP/run" && printf '%s' "$input" | PATH="$TMP/bin:$PATH" ./dev.sh "$@") \
    >"$TMP/out" 2>"$TMP/err" || CODE=$?
  OUT="$(cat "$TMP/out")"
  ERR="$(cat "$TMP/err")"
}

# ---- rule 27: what ./dev.sh up prints ----
devsh "" up
# HTTPS with the local CA since Phase 5 step 6 (rule 10).
setup="export PLATFORM_URL=\"https://127.0.0.1:8099\" PLATFORM_CA_FILE=\"$TMP/run/certs/ca.crt\"; alias platform='uv run --project cli platform'"
if [[ "$CODE" == 0 && "$OUT" == *"$setup"* ]]; then
  pass "rule 27: up prints the one-line terminal setup"
else
  fail "rule 27: up prints the one-line terminal setup (exit $CODE)"
fi
if [[ "$OUT" == *"platform admin init"* && "$OUT" == *"platform login"* &&
  "$OUT" != *"export PLATFORM_ADMIN_TOKEN"* ]]; then
  pass "rule 27: up prints admin init and login, not a permanent admin token"
else
  fail "rule 27: up prints admin init and login, not a permanent admin token"
fi
if [[ "$OUT$ERR" == *aaaaaaaa* ]]; then
  fail "rule 27: the admin token itself is not printed"
else
  pass "rule 27: the admin token itself is not printed"
fi

# ---- rule 28: smoke.sh without a login ----
code=0
if [[ -f .env ]]; then
  XDG_CONFIG_HOME="$TMP/config" tests/e2e/smoke.sh >"$TMP/smoke" 2>&1 || code=$?
else # a fresh checkout (CI) has no .env; a dummy one is enough to reach the login check
  mkdir "$TMP/copy"
  cp -r cli tests "$TMP/copy/"
  cp "$TMP/run/.env" "$TMP/copy/.env"
  cp -r "$TMP/run/secrets" "$TMP/copy/"
  XDG_CONFIG_HOME="$TMP/config" "$TMP/copy/tests/e2e/smoke.sh" >"$TMP/smoke" 2>&1 || code=$?
fi
if [[ "$code" == 1 ]] && grep -q 'run platform login first' "$TMP/smoke" &&
  ! grep -q PASS "$TMP/smoke"; then
  pass "rule 28: smoke.sh stops with 'run platform login first'"
else
  fail "rule 28: smoke.sh stops with 'run platform login first' (exit $code)"
fi
if grep -nE 'export .*PLATFORM_ADMIN_TOKEN|^PLATFORM_ADMIN_TOKEN=[^ ]*"\$\(.*\)"$' tests/e2e/smoke.sh docs/phase-1.md docs/phase-2.md; then
  fail "rule 28: no script or guide exports the admin token"
else
  pass "rule 28: no script or guide exports the admin token"
fi

# ---- rules 30 to 32: ./dev.sh reset-admin ----
devsh "$PASSWORD"$'\n' reset-admin asha --password-stdin
if [[ "$CODE" == 0 && "$(cat "$TMP/stdin" 2>/dev/null)" == "$PASSWORD" ]] &&
  grep -qE 'compose .* exec -T( -e [^ ]+)* controlplane .*reset_admin asha$' "$TMP/docker.log"; then
  pass "rule 30: reset-admin hands the password to the control plane container"
else
  fail "rule 30: reset-admin hands the password to the control plane container (exit $CODE)"
fi
if grep -qF "$PASSWORD" "$TMP/docker.log" "$TMP/out" "$TMP/err"; then
  fail "rule 30: the password is never an argument and never printed"
else
  pass "rule 30: the password is never an argument and never printed"
fi
EXEC_CODE=1 devsh "$PASSWORD"$'\n' reset-admin ghost --password-stdin
if [[ "$CODE" == 1 ]]; then
  pass "rule 31: a refusal gives exit code 1"
else
  fail "rule 31: a refusal gives exit code 1 (exit $CODE)"
fi
devsh "" reset-admin
if [[ "$CODE" == 1 && "$ERR" == *"Usage: ./dev.sh"* && ! -s "$TMP/docker.log" ]]; then
  pass "rule 31: reset-admin without a name prints usage"
else
  fail "rule 31: reset-admin without a name prints usage (exit $CODE)"
fi
devsh "" help
if [[ "$OUT" == *"reset-admin NAME"* ]]; then
  pass "rule 32: help lists reset-admin"
else
  fail "rule 32: help lists reset-admin"
fi

cd "$ROOT"
if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
