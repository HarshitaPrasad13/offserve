#!/usr/bin/env bash
# Checks `./dev.sh up --no-build` (rules 1-8 of "Add dev.sh up --no-build"), and Phase 3 step 7
# rule 16: both kinds of `up` make Prometheus reload its config and alert rules.
# Runs a copy of dev.sh in a scratch folder. `docker` and `curl` are replaced by stand-ins that
# only record their arguments, so nothing starts, nothing is downloaded, and the real .env is
# never touched. Only `docker compose ... config` is passed to the real Docker (it reads the
# Compose file and needs no network).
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

ALL_IMAGES=(
  grafana/grafana:13.4.0
  offserve-controlplane:latest
  offserve-gateway:latest
  offserve-migrate:latest
  postgres:17.11-bookworm
  prom/prometheus:v3.17.0
)

mkdir -p "$TMP/bin" "$TMP/run"
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
# Stand-in for docker: records every call in docker.log.
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" config "*) exec "$REAL_DOCKER" "\$@" ;;
  *" image inspect "*)
    for missing in \${MISSING_IMAGES:-}; do
      [[ "\${@: -1}" == "\$missing" ]] && exit 1
    done
    exit 0 ;;
  *" run "*) echo 988 ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/curl"
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"
# The Compose file's build folders are found next to it, as in the real project.
ln -s "$ROOT/deploy" "$ROOT/gateway" "$ROOT/controlplane" "$TMP/run/"

# fresh_env: a scratch .env (settings) and secrets/ with dummy values, without a Grafana
# password (rule 2). Secrets are files since Phase 5 step 5.
fresh_env() {
  printf 'MODELS_DIR=%s\n' "$TMP" >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
  rm -rf "$TMP/run/secrets"
  mkdir -m 700 "$TMP/run/secrets"
  for name in postgres_password gateway_db_password controlplane_db_password admin_token \
    routes_token metrics_token; do
    (umask 077; printf 'dummy-%s-%s' "$name" "$(printf 'a%.0s' {1..32})" >"$TMP/run/secrets/$name")
  done
}

# devsh ARGS...: runs the scratch dev.sh; sets OUT, ERR and CODE, and fills docker.log.
devsh() {
  : >"$TMP/docker.log"
  CODE=0
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" ./dev.sh "$@") >"$TMP/out" 2>"$TMP/err" || CODE=$?
  OUT="$(cat "$TMP/out")"
  ERR="$(cat "$TMP/err")"
}

# The "compose ... up" call and the "run" call that dev.sh made, if any.
up_call() { grep -E '^compose .* up( |$)' "$TMP/docker.log" || true; }
# Line numbers in docker.log of the up call and of the reload signal sent to Prometheus.
up_line() { grep -nE '^compose .* up( |$)' "$TMP/docker.log" | cut -d: -f1 | head -1 || true; }
hup_line() { grep -nE '^compose .* kill -s SIGHUP prometheus$' "$TMP/docker.log" | cut -d: -f1 | head -1 || true; }
# check_reload NAME: Prometheus got exactly one SIGHUP, after the stack was started.
check_reload() {
  local up hup count
  up="$(up_line)"
  hup="$(hup_line)"
  count="$(grep -cE ' kill -s SIGHUP prometheus$' "$TMP/docker.log" || true)"
  if [[ -n "$up" && -n "$hup" && "$hup" -gt "$up" && "$count" == 1 ]]; then
    pass "step 7 rule 16: $1 makes Prometheus reload its config and alert rules"
  else
    fail "step 7 rule 16: $1 makes Prometheus reload its config and alert rules (up line ${up:-none}, SIGHUP line ${hup:-none}, $count signals)"
  fi
}
run_call() { grep -E '^run ' "$TMP/docker.log" || true; }

# ---- up --no-build, all images present ----
fresh_env
devsh up --no-build

if [[ "$CODE" == 0 && "$(up_call)" == *" up -d --no-build --pull never"* ]]; then
  pass "rule 1: compose starts the stack with --no-build --pull never"
else
  fail "rule 1: compose starts the stack with --no-build --pull never (exit $CODE; up call: $(up_call))"
fi
if grep -qE -- '(^| )(build|pull|--build)( |$)' "$TMP/docker.log"; then
  fail "rule 1: no build and no pull is asked for"
else
  pass "rule 1: no build and no pull is asked for"
fi

if [[ "$(run_call)" == *"--pull never"* ]]; then
  pass "rule 8: the Docker-group lookup uses --pull never"
else
  fail "rule 8: the Docker-group lookup uses --pull never (run call: $(run_call))"
fi
missing_checks=()
for image in "${ALL_IMAGES[@]}"; do
  grep -qx "image inspect $image" "$TMP/docker.log" || missing_checks+=("$image")
done
if ((${#missing_checks[@]} == 0)); then
  pass "rule 8: all six images are checked"
else
  fail "rule 8: all six images are checked (not checked: ${missing_checks[*]})"
fi

if [[ "$OUT" == *"Added a random secrets/grafana_admin_password"* && "$OUT" == *"offserve is up."* &&
  "$OUT" == *"Grafana:              https://127.0.0.1:3000"* ]]; then
  pass "rule 2: same password step, wait and addresses as ./dev.sh up"
else
  fail "rule 2: same password step, wait and addresses as ./dev.sh up"
fi

check_reload "./dev.sh up --no-build"

# ---- up --no-build, an image missing ----
for missing in prom/prometheus:v3.17.0 offserve-gateway:latest postgres:17.11-bookworm; do
  fresh_env
  MISSING_IMAGES="$missing" devsh up --no-build
  expected="error: image $missing is not on this machine; run ./dev.sh up once with internet first"
  if [[ "$CODE" == 1 && "$ERR" == *"$expected"* && -z "$(up_call)" && -z "$(run_call)" ]]; then
    pass "rule 3: missing $missing: error, exit 1, nothing started"
    grep -q 'SIGHUP' "$TMP/docker.log" && fail "step 7 rule 16: no reload when nothing was started"
  else
    fail "rule 3: missing $missing: error, exit 1, nothing started (exit $CODE; stderr: $ERR)"
  fi
done

# ---- plain up is unchanged ----
fresh_env
devsh up
if [[ "$CODE" == 0 && "$(up_call)" == *" up -d --build"* && "$(up_call)" != *"--pull never"* ]]; then
  pass "rule 4: plain ./dev.sh up still builds"
else
  fail "rule 4: plain ./dev.sh up still builds (exit $CODE; up call: $(up_call))"
fi
check_reload "plain ./dev.sh up"

# ---- unknown option ----
fresh_env
devsh up --fast
if [[ "$CODE" == 1 && "$ERR" == *"Usage: ./dev.sh <command>"* && ! -s "$TMP/docker.log" &&
  ! -e "$TMP/run/secrets/grafana_admin_password" ]]; then
  pass "rule 5: unknown option prints usage to stderr, exit 1, nothing starts"
else
  fail "rule 5: unknown option prints usage to stderr, exit 1, nothing starts (exit $CODE)"
fi

# ---- help ----
devsh help
if [[ "$OUT" =~ (^|$'\n')"  up --no-build "+[a-z] ]]; then
  pass "rule 6: ./dev.sh help lists up --no-build"
else
  fail "rule 6: ./dev.sh help lists up --no-build"
fi

# ---- known limits ----
if grep -q 'A rebuild needs internet' docs/known-limits.md &&
  grep -q 'dev.sh up --no-build' docs/known-limits.md; then
  pass "rule 7: docs/known-limits.md explains the offline start"
else
  fail "rule 7: docs/known-limits.md explains the offline start"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
