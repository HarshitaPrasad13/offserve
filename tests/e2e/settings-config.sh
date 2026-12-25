#!/usr/bin/env bash
# Checks the ".env settings" rules (Phase 7): the settings a site may change in .env reach the
# control plane and the gateway, internal wiring stays fixed, ./dev.sh warns about unknown
# names and stops early on a wrong value, a new .env lists the settings, and the docs say so.
#
#   tests/e2e/settings-config.sh
#
# Offline and safe: only `docker compose ... config` goes to the real Docker (it reads the
# Compose file and starts nothing). ./dev.sh runs as a copy in a scratch folder, with `docker`
# and `curl` replaced by stand-ins, so nothing starts and the real .env is never touched.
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
check() { # NAME EXPECTED ACTUAL
  if [[ "$2" == "$3" ]]; then pass "$1"; else fail "$1 (expected '$2', got '$3')"; fi
}
has() { # NAME TEXT PATTERN (extended regex, any line)
  if grep -qE -- "$3" <<<"$2"; then pass "$1"; else fail "$1 (no line matching '$3')"; fi
}
hasnt() { # NAME TEXT PATTERN
  if grep -qE -- "$3" <<<"$2"; then fail "$1 (a line matches '$3')"; else pass "$1"; fi
}

# The agreed lists (rule 1, and the user's answer for the gateway), not read from the code.
CONTROLPLANE_SETTINGS=(GPU_MEMORY_GB CPU_MEMORY_GB GPU_SHARE_LIMIT DEFAULT_GPU_SHARE
  DEFAULT_MAX_MODEL_LEN GPU_OVERHEAD_GB CPU_OVERHEAD_GB LLAMACPP_CACHE_RAM_MB EVAL_GATE_MARGIN
  DRAIN_TIMEOUT_SECONDS ALLOW_FAKE_ENGINE DEFAULT_BURST DEFAULT_REFILL_PER_SECOND)
GATEWAY_SETTINGS=(ROUTES_REFRESH_SECONDS NOT_READY_RETRY_AFTER_SECONDS DEFAULT_MAX_TOKENS
  MAX_TOKENS_CAP MAX_BODY_BYTES KEY_REFRESH_SECONDS CONNECT_TIMEOUT READ_TIMEOUT)
TEMPLATE=deploy/settings.env.example

# cfg ENV_LINES...: the Compose file as Compose resolves it, as JSON, for these .env lines.
cfg() {
  printf '%s\n' "MODELS_DIR=/srv/models" "DOCKER_GID=999" "$@" >"$TMP/cfg.env"
  "$REAL_DOCKER" compose -p offserve -f deploy/compose/compose.yaml --env-file "$TMP/cfg.env" \
    config --format json 2>/dev/null || echo '{}'
}
# envof JSON SERVICE NAME: that service's value for NAME, or <absent>.
envof() {
  python3 -c 'import json, sys
c = json.loads(sys.argv[1])
env = c.get("services", {}).get(sys.argv[2], {}).get("environment", {}) or {}
v = env.get(sys.argv[3], "<absent>")
print("<absent>" if v is None else v)' "$1" "$2" "$3"
}

# ---- rule 1: each setting in .env reaches its service ----
lines=()
for name in "${CONTROLPLANE_SETTINGS[@]}"; do lines+=("CONTROLPLANE_$name=7"); done
for name in "${GATEWAY_SETTINGS[@]}"; do lines+=("GATEWAY_$name=7"); done
SET="$(cfg "${lines[@]}")"
for name in "${CONTROLPLANE_SETTINGS[@]}"; do
  check "rule 1: CONTROLPLANE_$name in .env reaches the control plane" 7 "$(envof "$SET" controlplane "CONTROLPLANE_$name")"
done
for name in "${GATEWAY_SETTINGS[@]}"; do
  check "rule 1: GATEWAY_$name in .env reaches the gateway" 7 "$(envof "$SET" gateway "GATEWAY_$name")"
done

# ---- rule 2: a setting left out of .env reaches the service empty (the app keeps its default) ----
UNSET="$(cfg)"
for name in "${CONTROLPLANE_SETTINGS[@]}"; do
  check "rule 2: CONTROLPLANE_$name left out of .env is passed empty" "" "$(envof "$UNSET" controlplane "CONTROLPLANE_$name")"
done
for name in "${GATEWAY_SETTINGS[@]}"; do
  check "rule 2: GATEWAY_$name left out of .env is passed empty" "" "$(envof "$UNSET" gateway "GATEWAY_$name")"
done
# Only the site settings vary with .env: every other variable is the same with and without them.
others() { # JSON SERVICE PREFIX
  python3 -c 'import json, sys
c = json.loads(sys.argv[1]); env = c["services"][sys.argv[2]].get("environment", {})
keep = set(sys.argv[4].split())
print(sorted((k, v) for k, v in env.items() if k.removeprefix(sys.argv[3]) not in keep))' \
    "$1" "$2" "$3" "$4"
}
check "rule 2: the control plane's other variables do not change with the settings" \
  "$(others "$UNSET" controlplane CONTROLPLANE_ "${CONTROLPLANE_SETTINGS[*]}")" \
  "$(others "$SET" controlplane CONTROLPLANE_ "${CONTROLPLANE_SETTINGS[*]}")"
check "rule 2: the gateway's other variables do not change with the settings" \
  "$(others "$UNSET" gateway GATEWAY_ "${GATEWAY_SETTINGS[*]}")" \
  "$(others "$SET" gateway GATEWAY_ "${GATEWAY_SETTINGS[*]}")"

# ---- rule 3: internal wiring cannot be set from .env ----
WIRED="$(cfg CONTROLPLANE_DATABASE_URL=postgresql://evil@x/db CONTROLPLANE_ADMIN_TOKEN=x \
  CONTROLPLANE_DOCKER_NETWORK=bridge CONTROLPLANE_INSTALL_ID=other CONTROLPLANE_GATEWAY_URL=https://x \
  CONTROLPLANE_CA_FILE=/x CONTROLPLANE_HOST_MODELS_DIR=/x CONTROLPLANE_MODELS_DIR=/x \
  CONTROLPLANE_VLLM_IMAGE=x CONTROLPLANE_LLAMACPP_IMAGE=x CONTROLPLANE_FAKE_ENGINE_IMAGE=x \
  CONTROLPLANE_RECONCILE_INTERVAL_SECONDS=0 GATEWAY_DATABASE_URL=postgresql://evil@x/db \
  GATEWAY_CONTROLPLANE_URL=https://x GATEWAY_CA_FILE=/x GATEWAY_ROUTES_TOKEN=x GATEWAY_METRICS_TOKEN=x)"
for name in DATABASE_URL ADMIN_TOKEN DOCKER_NETWORK INSTALL_ID GATEWAY_URL CA_FILE HOST_MODELS_DIR \
  MODELS_DIR VLLM_IMAGE LLAMACPP_IMAGE FAKE_ENGINE_IMAGE RECONCILE_INTERVAL_SECONDS; do
  check "rule 3: CONTROLPLANE_$name in .env changes nothing" \
    "$(envof "$UNSET" controlplane "CONTROLPLANE_$name")" "$(envof "$WIRED" controlplane "CONTROLPLANE_$name")"
done
for name in DATABASE_URL CONTROLPLANE_URL CA_FILE ROUTES_TOKEN METRICS_TOKEN; do
  check "rule 3: GATEWAY_$name in .env changes nothing" \
    "$(envof "$UNSET" gateway "GATEWAY_$name")" "$(envof "$WIRED" gateway "GATEWAY_$name")"
done

# ---- rule 9: a changed value makes Compose recreate the service ----
hash_of() { # SERVICE ENV_LINES...
  local service="$1"
  shift
  printf '%s\n' "MODELS_DIR=/srv/models" "DOCKER_GID=999" "$@" >"$TMP/hash.env"
  "$REAL_DOCKER" compose -p offserve -f deploy/compose/compose.yaml --env-file "$TMP/hash.env" \
    config --hash "$service" 2>/dev/null | awk '{print $2}'
}
a="$(hash_of controlplane CONTROLPLANE_GPU_MEMORY_GB=4)"
b="$(hash_of controlplane CONTROLPLANE_GPU_MEMORY_GB=24)"
if [[ -n "$a" && "$a" != "$b" ]]; then pass "rule 9: a changed control plane setting changes its config (Compose recreates it)"; else fail "rule 9: a changed control plane setting changes its config ($a / $b)"; fi
a="$(hash_of gateway GATEWAY_READ_TIMEOUT=120)"
b="$(hash_of gateway GATEWAY_READ_TIMEOUT=300)"
if [[ -n "$a" && "$a" != "$b" ]]; then pass "rule 9: a changed gateway setting changes its config (Compose recreates it)"; else fail "rule 9: a changed gateway setting changes its config ($a / $b)"; fi

# ---- rules 8 and 10: the template ----
if [[ -f "$TEMPLATE" ]]; then
  names="$(sed -nE 's/^# ((CONTROLPLANE|GATEWAY)_[A-Z0-9_]+)=.*/\1/p' "$TEMPLATE" | sort | tr '\n' ' ')"
  want="$( (printf 'CONTROLPLANE_%s\n' "${CONTROLPLANE_SETTINGS[@]}"; printf 'GATEWAY_%s\n' "${GATEWAY_SETTINGS[@]}") | sort | tr '\n' ' ')"
  check "rule 8: the template lists exactly the agreed settings" "$want" "$names"
  hasnt "rule 8: every line of the template is a comment or empty" "$(cat "$TEMPLATE")" '^[^#]'
  hasnt "rule 10: no setting in the template is a secret" "$(tr ' ' '\n' <<<"$names")" '_TOKEN$|PASSWORD|SECRET|PRIVATE|_KEY$'
else
  fail "rule 8: the template $TEMPLATE exists"
fi

# ---- ./dev.sh with stand-ins (rules 4, 5 and 8) ----
mkdir -p "$TMP/bin" "$TMP/run"
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
# Stand-in for docker: records every call; "logs" prints FAKE_LOGS.
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" config "*) exec "$REAL_DOCKER" "\$@" ;;
  *" logs "*) [[ -n "\${FAKE_LOGS:-}" ]] && printf '%s\n' "\$FAKE_LOGS" ;;
  *" run "*) echo 988 ;;
esac
exit 0
EOF
cat >"$TMP/bin/curl" <<'EOF'
#!/bin/sh
# Stand-in for curl: every service healthy, unless FAKE_UNHEALTHY is set.
[ -n "${FAKE_UNHEALTHY:-}" ] && exit 7
exit 0
EOF
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"
ln -s "$ROOT/deploy" "$ROOT/gateway" "$ROOT/controlplane" "$TMP/run/"

fresh_env() { # ENV_LINES...
  printf '%s\n' "MODELS_DIR=$TMP" "$@" >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
  rm -rf "$TMP/run/secrets"
  mkdir -m 700 "$TMP/run/secrets"
  for name in postgres_password gateway_db_password controlplane_db_password admin_token \
    routes_token metrics_token grafana_admin_password; do
    (umask 077; printf 'dummy-%s-%s' "$name" "$(printf 'a%.0s' {1..32})" >"$TMP/run/secrets/$name")
  done
}
devsh() { # ARGS...: runs the scratch dev.sh (at most 40 s); OUT, ERR, CODE.
  : >"$TMP/docker.log"
  CODE=0
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" timeout 40 ./dev.sh "$@") >"$TMP/out" 2>"$TMP/err" || CODE=$?
  OUT="$(cat "$TMP/out")"
  ERR="$(cat "$TMP/err")"
}

fresh_env CONTROLPLANE_PORT=8080 GATEWAY_PORT=8000 GATEWAY_LISTEN=127.0.0.1 \
  CONTROLPLANE_GPU_MEMORY_GB=24 GATEWAY_READ_TIMEOUT=300 CONTROLPLANE_GPU_MEMORY=24 \
  GATEWAY_MAX_BODY=1 CONTROLPLANE_VLLM_IMAGE=x '# CONTROLPLANE_TYPO_IN_A_COMMENT=1'
devsh up --no-build
check "rule 4: ./dev.sh up goes on after the warnings (exit 0)" 0 "$CODE"
has "rule 4: a misspelt control plane name is warned about" "$ERR" \
  '^warning: \.env: CONTROLPLANE_GPU_MEMORY is not a setting offserve reads; ignored$'
has "rule 4: a misspelt gateway name is warned about" "$ERR" \
  '^warning: \.env: GATEWAY_MAX_BODY is not a setting offserve reads; ignored$'
has "rule 4: a fixed internal setting is warned about" "$ERR" \
  '^warning: \.env: CONTROLPLANE_VLLM_IMAGE is not a setting offserve reads; ignored$'
hasnt "rule 4: no warning for a real setting, the ports, the listen address or a comment" "$ERR" \
  'warning: \.env: (CONTROLPLANE_GPU_MEMORY_GB|GATEWAY_READ_TIMEOUT|CONTROLPLANE_PORT|GATEWAY_PORT|GATEWAY_LISTEN|CONTROLPLANE_TYPO_IN_A_COMMENT) '

fresh_env CONTROLPLANE_GPU_MEMORY_GB=0
started=$SECONDS
FAKE_UNHEALTHY=1 FAKE_LOGS="error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0" devsh up --no-build
took=$((SECONDS - started))
check "rule 5: a wrong value makes ./dev.sh up exit 1" 1 "$CODE"
has "rule 5: ... showing the control plane's line" "$ERR" \
  '^error: \.env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0$'
if ((took < 30)); then pass "rule 5: ... at once, without waiting for the timeout (${took}s)"; else fail "rule 5: ... at once, without waiting for the timeout (${took}s)"; fi

fresh_env GATEWAY_MAX_BODY_BYTES=lots
FAKE_UNHEALTHY=1 FAKE_LOGS="error: .env: GATEWAY_MAX_BODY_BYTES must be a whole number" devsh up --no-build
check "rule 5: a wrong gateway value makes ./dev.sh up exit 1" 1 "$CODE"
has "rule 5: ... showing the gateway's line" "$ERR" '^error: \.env: GATEWAY_MAX_BODY_BYTES must be a whole number$'

rm -rf "$TMP/run/.env" "$TMP/run/secrets"
(cd "$TMP/run" && PATH="$TMP/bin:$PATH" HOME="$TMP/home" ./dev.sh init) >/dev/null 2>&1 || true
if [[ -f "$TMP/run/.env" && -f "$TEMPLATE" ]]; then
  check "rule 8: ./dev.sh init writes the commented list of settings into the new .env" yes \
    "$(grep -qxFf <(grep -E '^# (CONTROLPLANE|GATEWAY)_' "$TEMPLATE") "$TMP/run/.env" &&
      [[ "$(grep -cE '^# (CONTROLPLANE|GATEWAY)_' "$TMP/run/.env")" == "$(grep -cE '^# (CONTROLPLANE|GATEWAY)_' "$TEMPLATE")" ]] &&
      echo yes || echo no)"
  hasnt "rule 8: ... and sets none of them" "$(cat "$TMP/run/.env")" '^(CONTROLPLANE|GATEWAY)_'
else
  fail "rule 8: ./dev.sh init writes the commented list of settings into the new .env"
fi

# ---- rule 13: the docs ----
has "rule 13: docs/phase-2.md says the settings go in .env" "$(cat docs/phase-2.md)" 'settings\.env\.example'
has "rule 13: docs/phase-2.md has a range column" "$(cat docs/phase-2.md)" '^\| Setting \| Default \| Range \|'
has "rule 13: docs/install.md explains changing a setting" "$(cat docs/install.md)" 'settings\.env\.example'
has "rule 13: the known limit is marked fixed" "$(cat docs/known-limits.md)" 'Fixed in Phase 7: most control plane settings could not be changed from `\.env`'
hasnt "rule 13: the README no longer lists it as a limit" "$(cat README.md)" 'cannot be\s+changed from `\.env` yet|can not be changed from `\.env`'
has "rule 13: the GPU runbook marks the to-do done" "$(cat docs/gpu-runbook.md)" 'Settings from `\.env`\.\*\* Done'
has "rule 11: CI runs this check" "$(cat .github/workflows/ci.yaml)" 'tests/e2e/settings-config\.sh'

if ((FAILED)); then
  echo "SOME CHECKS FAILED"
  exit 1
fi
echo "ALL CHECKS PASSED"
