#!/usr/bin/env bash
# Checks `./dev.sh up --no-build` (rules 1-8 of "Add dev.sh up --no-build").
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

# fresh_env: a scratch .env with dummy values, without a Grafana password (rule 2).
fresh_env() {
  printf 'POSTGRES_PASSWORD=x\nGATEWAY_DB_PASSWORD=x\nADMIN_TOKEN=%s\nMODELS_DIR=%s\n' \
    "$(printf 'a%.0s' {1..32})" "$TMP" >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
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

if [[ "$OUT" == *"Added a random GRAFANA_ADMIN_PASSWORD to .env"* && "$OUT" == *"offserve is up."* &&
  "$OUT" == *"Grafana:              http://127.0.0.1:3000"* ]]; then
  pass "rule 2: same password step, wait and addresses as ./dev.sh up"
else
  fail "rule 2: same password step, wait and addresses as ./dev.sh up"
fi

# ---- up --no-build, an image missing ----
for missing in prom/prometheus:v3.17.0 offserve-gateway:latest postgres:17.11-bookworm; do
  fresh_env
  MISSING_IMAGES="$missing" devsh up --no-build
  expected="error: image $missing is not on this machine; run ./dev.sh up once with internet first"
  if [[ "$CODE" == 1 && "$ERR" == *"$expected"* && -z "$(up_call)" && -z "$(run_call)" ]]; then
    pass "rule 3: missing $missing: error, exit 1, nothing started"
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

# ---- unknown option ----
fresh_env
devsh up --fast
if [[ "$CODE" == 1 && "$ERR" == *"Usage: ./dev.sh <command>"* && ! -s "$TMP/docker.log" ]] &&
  ! grep -q GRAFANA_ADMIN_PASSWORD "$TMP/run/.env"; then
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
