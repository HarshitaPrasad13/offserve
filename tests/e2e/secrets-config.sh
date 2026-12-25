#!/usr/bin/env bash
# Checks dev.sh's secret files (Phase 5 step 5): init, the one-command upgrade from .env, the
# permission check, rotation and interrupted runs (rules 1 to 4, 9, 10, 12 to 16 and 25), and
# that git ignores secrets/. Runs a copy of dev.sh in a scratch folder with stand-ins for docker
# and curl, so nothing starts and the real .env and secrets/ are never touched. Never prints a
# secret: the stand-ins write what they get into files, and only checks read them.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
FAILED=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

SECRETS=(postgres_password gateway_db_password controlplane_db_password admin_token routes_token
  metrics_token grafana_admin_password)
OLD_NAMES=(POSTGRES_PASSWORD GATEWAY_DB_PASSWORD CONTROLPLANE_DB_PASSWORD ADMIN_TOKEN ROUTES_TOKEN
  METRICS_TOKEN GRAFANA_ADMIN_PASSWORD)

mkdir -p "$TMP/bin" "$TMP/run"
# Stand-in for docker: logs its arguments (one call per line); keeps stdin of the password hash
# and psql calls in files; PSQL_FAIL=1 makes psql fail; POSTGRES_DOWN=1 says Postgres is not up.
# The database login check accepts only the password in the file "accepted".
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" controlplane.core.scram "*)
    cat >>"$TMP/scram-stdin"; echo >>"$TMP/scram-stdin"
    echo 'SCRAM-SHA-256\$4096:c2FsdA==\$c3RvcmVk:c2VydmVy' ;;
  *" postgres psql "*)
    cat >>"$TMP/psql-stdin"
    [[ "\${PSQL_FAIL:-0}" == 1 ]] && exit 1 ;;
  *" controlplane.core.db_login "*)
    [[ "\$(cat)" == "\$(cat "$TMP/accepted" 2>/dev/null)" ]] || exit 1 ;;
  *" ps "*"postgres"*) [[ "\${POSTGRES_DOWN:-0}" == 1 ]] || echo 0123456789ab ;;
  *" run --rm "*"postgres:17"*) echo 988 ;;
esac
exit 0
EOF
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/curl"
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"

devsh() {
  : >"$TMP/docker.log"
  rm -f "$TMP/scram-stdin" "$TMP/psql-stdin"
  CODE=0
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" ./dev.sh "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
file() { cat "$TMP/run/secrets/$1" 2>/dev/null || true; }
mode() { stat -c %a "$TMP/run/$1" 2>/dev/null || echo none; }
fingerprint() { (cd "$TMP/run" && { cat .env secrets/* 2>/dev/null || true; } | sha256sum); }
# leaked VALUE...: true if any value is in the output or in a docker command line.
leaked() {
  local value
  for value in "$@"; do
    [[ -n "$value" ]] || continue
    if [[ "$OUT" == *"$value"* ]] || grep -qF -- "$value" "$TMP/docker.log"; then return 0; fi
  done
  return 1
}
all_values() { for s in "${SECRETS[@]}"; do file "$s"; echo; done; }
# line N PATTERN: the number of the first docker.log line matching PATTERN, or 0.
line() {
  local n
  n="$({ grep -nE -- "$1" "$TMP/docker.log" || true; } | head -1 | cut -d: -f1)"
  echo "${n:-0}"
}

# An .env as it was before step 5: every secret in it, plus the settings.
old_env() {
  rm -rf "$TMP/run/secrets"
  {
    for i in "${!OLD_NAMES[@]}"; do echo "${OLD_NAMES[$i]}=old-${SECRETS[$i]}-$(printf 'v%.0s' {1..20})"; done
    echo "MODELS_DIR=$TMP"
    echo "CONTROLPLANE_ALLOW_FAKE_ENGINE=false"
  } >"$TMP/run/.env"
  chmod 600 "$TMP/run/.env"
}
# A step 5 install: settings in .env, secrets in files.
new_install() {
  rm -rf "$TMP/run/secrets" "$TMP/run/.env"
  (cd "$TMP/run" && PATH="$TMP/bin:$PATH" ./dev.sh init >/dev/null 2>&1) || true
}

# ---- rules 1 and 2: init ----
rm -f "$TMP/run/.env"
devsh init
names_in_env="$(grep -cE "^($(IFS='|'; echo "${OLD_NAMES[*]}"))=" "$TMP/run/.env" || true)"
ok=1
for s in "${SECRETS[@]}"; do
  [[ "$(file "$s")" =~ ^[0-9a-f]{48}$ && "$(mode "secrets/$s")" == 600 ]] || ok=0
done
if [[ "$CODE" == 0 && "$names_in_env" == 0 && "$ok" == 1 && "$(mode secrets)" == 700 ]] &&
  grep -q '^MODELS_DIR=' "$TMP/run/.env"; then
  pass "rules 1 and 2: init writes settings to .env and 7 random secret files (folder 700, files 600)"
else
  fail "rules 1 and 2: init writes settings to .env and 7 random secret files (exit $CODE)"
fi
if [[ -s "$TMP/run/secrets/admin_token" && "$(tail -c 1 "$TMP/run/secrets/admin_token" | od -An -c | tr -d ' ')" != '\n' ]]; then
  pass "rule 1: one value per file, with no newline"
else
  fail "rule 1: one value per file, with no newline"
fi
mapfile -t values < <(all_values)
if leaked "${values[@]}"; then fail "rule 2: init prints no secret"; else pass "rule 2: init prints no secret"; fi
before="$(fingerprint)"
devsh init
CODE1=$CODE
after_env="$(fingerprint)"
mv "$TMP/run/.env" "$TMP/env.kept"
devsh init
rm -f "$TMP/run/.env"
mv "$TMP/env.kept" "$TMP/run/.env"
if [[ "$CODE1" == 1 && "$after_env" == "$before" && "$CODE" == 1 && "$(fingerprint)" == "$before" &&
  "$OUT" == *"secrets/ already exists; not overwriting it."* ]]; then
  pass "rule 2: init never overwrites .env or secrets/"
else
  fail "rule 2: init never overwrites .env or secrets/ (exit $CODE1 and $CODE)"
fi

# ---- rule 9: the one-command upgrade from an old .env ----
old_env
devsh up
moved=1
for i in "${!OLD_NAMES[@]}"; do
  [[ "$(file "${SECRETS[$i]}")" == "old-${SECRETS[$i]}-$(printf 'v%.0s' {1..20})" ]] || moved=0
  grep -q "^${OLD_NAMES[$i]}=" "$TMP/run/.env" && moved=0
done
if [[ "$CODE" == 0 && "$moved" == 1 ]]; then
  pass "rule 9: up moves each secret, unchanged, into its file and out of .env"
else
  fail "rule 9: up moves each secret, unchanged, into its file and out of .env (exit $CODE)"
fi
if [[ "$OUT" == *"Moved 7 secrets from .env to secrets/ (values unchanged)"* ]]; then
  pass "rule 9: up says so"
else
  fail "rule 9: up says so"
fi
if grep -q "^MODELS_DIR=$TMP\$" "$TMP/run/.env" && grep -q '^CONTROLPLANE_ALLOW_FAKE_ENGINE=false$' "$TMP/run/.env" &&
  [[ "$(mode .env) $(mode secrets) $(mode secrets/admin_token)" == "600 700 600" ]]; then
  pass "rule 9: .env keeps its settings; folder 700, files 600"
else
  fail "rule 9: .env keeps its settings; folder 700, files 600"
fi
mapfile -t values < <(all_values)
if leaked "${values[@]}"; then fail "rule 9: no secret is printed or passed to docker"; else pass "rule 9: no secret is printed or passed to docker"; fi
# certs/ (Phase 5 step 6) holds certificates, nothing secret.
if ls -A "$TMP/run" | grep -qvE '^(\.env|dev\.sh|secrets|certs)$'; then
  fail "rule 10: no other copy of a secret is made (found: $(ls -A "$TMP/run" | xargs))"
else
  pass "rule 10: no other copy of a secret is made"
fi
devsh up
if [[ "$CODE" == 0 && "$OUT" != *"Moved"* ]]; then pass "rule 9: a second up moves nothing"; else fail "rule 9: a second up moves nothing"; fi

# ---- rule 10: an interrupted move is finished; a conflict changes nothing ----
old_env
mkdir -m 700 "$TMP/run/secrets"
(umask 077; printf '%s' "old-admin_token-$(printf 'v%.0s' {1..20})" >"$TMP/run/secrets/admin_token")
devsh up
if [[ "$CODE" == 0 && "$OUT" == *"Moved 7 secrets"* ]] && ! grep -q '^ADMIN_TOKEN=' "$TMP/run/.env"; then
  pass "rule 10: a move that stopped half way is finished by the next up"
else
  fail "rule 10: a move that stopped half way is finished by the next up (exit $CODE)"
fi
old_env
mkdir -m 700 "$TMP/run/secrets"
(umask 077; printf 'a-different-admin-token-value-xxxxxxxxxxxxxx' >"$TMP/run/secrets/admin_token")
before="$(fingerprint)"
devsh up
if [[ "$CODE" == 1 && "$OUT" == *"ADMIN_TOKEN in .env differs from secrets/admin_token; keep one and delete the other"* &&
  "$(fingerprint)" == "$before" && "$(line ' up -d')" == 0 ]]; then
  pass "rule 10: different values in .env and a file stop up and change nothing"
else
  fail "rule 10: different values in .env and a file stop up and change nothing (exit $CODE)"
fi

# ---- rule 3: permissions ----
new_install
chmod 640 "$TMP/run/secrets/admin_token" 2>/dev/null || true
devsh up
if [[ "$CODE" == 1 && "$OUT" == *"secrets/admin_token can be read by other users; run chmod 600 secrets/admin_token"* && "$(line ' up -d')" == 0 ]]; then
  pass "rule 3: a file others can read stops up"
else
  fail "rule 3: a file others can read stops up (exit $CODE)"
fi
chmod 600 "$TMP/run/secrets/admin_token" 2>/dev/null || true
chmod 750 "$TMP/run/secrets" 2>/dev/null || true
devsh up
if [[ "$CODE" == 1 && "$OUT" == *"secrets/ can be read by other users; run chmod 700 secrets"* ]]; then
  pass "rule 3: a folder others can open stops up"
else
  fail "rule 3: a folder others can open stops up (exit $CODE)"
fi
chmod 700 "$TMP/run/secrets" 2>/dev/null || true

# ---- rule 4: missing files ----
for s in admin_token routes_token metrics_token grafana_admin_password; do
  new_install
  rm -f "$TMP/run/secrets/$s"
  devsh up
  if [[ "$CODE" == 0 && "$(file "$s")" =~ ^[0-9a-f]{48}$ && "$OUT" == *"Added a random secrets/$s (read it with: cat secrets/$s)"* ]] &&
    ! leaked "$(file "$s")"; then
    pass "rule 4: a missing $s is added with a random value, not printed"
  else
    fail "rule 4: a missing $s is added with a random value, not printed (exit $CODE)"
  fi
done
for s in postgres_password gateway_db_password controlplane_db_password; do
  new_install
  rm -f "$TMP/run/secrets/$s"
  devsh up
  if [[ "$CODE" == 1 && ! -e "$TMP/run/secrets/$s" && "$(line ' up -d')" == 0 &&
    "$OUT" == *"secrets/$s is missing; restore it, or set a new one with ./dev.sh rotate $s"* ]]; then
    pass "rule 4: a missing $s is never made up; up stops"
  else
    fail "rule 4: a missing $s is never made up; up stops (exit $CODE)"
  fi
done

# ---- rule 25 and rule 11: what up prints and removes ----
new_install
devsh up
if [[ "$OUT" == *"platform admin init --admin-token-file secrets/admin_token"* &&
  "$OUT" == *"cat secrets/grafana_admin_password"* &&
  "$OUT" == *"export PLATFORM_URL=\"https://127.0.0.1:8080\" PLATFORM_CA_FILE=\"$TMP/run/certs/ca.crt\"; alias platform='uv run --project cli platform'"* &&
  "$OUT" != *"grep "*".env"* ]]; then
  pass "rule 25: up prints the new hints and the same one-line setup"
else
  fail "rule 25: up prints the new hints and the same one-line setup"
fi
if [[ "$(line ' up -d .*--remove-orphans')" != 0 && "$(line 'volume rm .*offserve_promsecrets')" != 0 ]]; then
  pass "rule 11: up removes the old prometheus-token container and its volume"
else
  fail "rule 11: up removes the old prometheus-token container and its volume"
fi

# ---- rules 12 to 16: rotate ----
declare -A ROLE=([postgres_password]=offserve [gateway_db_password]=offserve_gateway
  [controlplane_db_password]=offserve_controlplane)
declare -A RESTARTS=([postgres_password]="nothing to restart" [gateway_db_password]="restarted gateway"
  [controlplane_db_password]="restarted controlplane" [admin_token]="restarted controlplane"
  [routes_token]="restarted gateway and controlplane" [metrics_token]="restarted gateway and controlplane"
  [grafana_admin_password]="restarted grafana")
for s in "${SECRETS[@]}"; do
  new_install
  old="$(file "$s")"
  devsh rotate "$s"
  new="$(file "$s")"
  if [[ "$CODE" == 0 && "$new" =~ ^[0-9a-f]{48}$ && "$new" != "$old" && ! -e "$TMP/run/secrets/$s.new" &&
    "$(mode "secrets/$s")" == 600 && "$OUT" == *"Rotated $s; ${RESTARTS[$s]}"* ]]; then
    pass "rules 12 and 13: rotate $s sets a new value and says: ${RESTARTS[$s]}"
  else
    fail "rules 12 and 13: rotate $s sets a new value and says: ${RESTARTS[$s]} (exit $CODE)"
  fi
  if leaked "$new" "$old"; then fail "rule 12: rotate $s prints no value and puts none on a command line"; else pass "rule 12: rotate $s prints no value and puts none on a command line"; fi
  audit="$(line "run --rm --no-deps -T -e OFFSERVE_ROTATED_BY=[^ ]+ controlplane python -m controlplane.features.audit.rotation $s\$")"
  refresh="$(line 'run --rm --no-deps secrets')"
  if [[ -n "${ROLE[$s]:-}" ]]; then
    psql="$(line 'exec -T postgres psql')"
    scram="$(line 'controlplane.core.scram')"
    if [[ "$(cat "$TMP/scram-stdin" 2>/dev/null)" == "$new" ]] &&
      grep -q "ALTER ROLE ${ROLE[$s]} PASSWORD 'SCRAM-SHA-256\\\$" "$TMP/psql-stdin" &&
      grep -q "log_statement = 'none'" "$TMP/psql-stdin" && ! grep -qF "$new" "$TMP/psql-stdin" 2>/dev/null; then
      pass "rule 13: rotate $s gives Postgres only a SCRAM hash, with statement logging off"
    else
      fail "rule 13: rotate $s gives Postgres only a SCRAM hash, with statement logging off"
    fi
    if ((scram > 0 && psql > scram && refresh > psql && audit > refresh)); then
      pass "rule 13: rotate $s changes the database first, then the copies, then records it"
    else
      fail "rule 13: rotate $s changes the database first, then the copies, then records it (lines $scram $psql $refresh $audit)"
    fi
  else
    if [[ ! -e "$TMP/psql-stdin" ]] && ((refresh > 0 && audit > refresh)); then
      pass "rules 13 and 16: rotate $s refreshes the copies, restarts, then records it"
    else
      fail "rules 13 and 16: rotate $s refreshes the copies, restarts, then records it"
    fi
  fi
done
new_install
devsh rotate grafana_admin_password
if [[ "$(line 'up -d --no-deps --force-recreate grafana')" != 0 ]]; then
  pass "rule 13: rotating the Grafana password recreates Grafana"
else
  fail "rule 13: rotating the Grafana password recreates Grafana"
fi
new_install
devsh rotate routes_token
if [[ "$(line 'restart gateway controlplane$')" != 0 ]]; then
  pass "rule 13: routes_token restarts the gateway and the control plane together"
else
  fail "rule 13: routes_token restarts the gateway and the control plane together"
fi

# rule 15: a failed database change keeps the old value and changes nothing else.
new_install
old="$(file gateway_db_password)"
PSQL_FAIL=1 devsh rotate gateway_db_password
if [[ "$CODE" == 1 && "$(file gateway_db_password)" == "$old" && ! -e "$TMP/run/secrets/gateway_db_password.new" &&
  "$OUT" == *"could not change the database password of offserve_gateway; nothing was changed"* &&
  "$(line 'restart')" == 0 && "$(line 'run --rm --no-deps secrets')" == 0 ]]; then
  pass "rule 15: a failed rotation keeps the old value, restarts nothing, exits 1"
else
  fail "rule 15: a failed rotation keeps the old value, restarts nothing, exits 1 (exit $CODE)"
fi

# rule 15: after an interrupted rotation, up keeps whichever value the database accepts.
interrupted='an-interrupted-new-value-xxxxxxxxxxxxxxxxxxxxxx'
new_install
old="$(file gateway_db_password)"
(umask 077; mkdir -p "$TMP/run/secrets"; printf '%s' "$interrupted" >"$TMP/run/secrets/gateway_db_password.new")
printf '%s' "$old" >"$TMP/accepted"
devsh up
if [[ "$CODE" == 0 && "$(file gateway_db_password)" == "$old" && ! -e "$TMP/run/secrets/gateway_db_password.new" &&
  ! -e "$TMP/psql-stdin" &&
  "$OUT" == *"Finished an interrupted rotation of gateway_db_password: kept the value in secrets/gateway_db_password, which the database accepts"* &&
  "$(line 'restart gateway')" != 0 ]]; then
  pass "rule 15: the database still has the old value: up keeps it and drops the new one"
else
  fail "rule 15: the database still has the old value: up keeps it and drops the new one (exit $CODE)"
fi
new_install
(umask 077; printf '%s' "$interrupted" >"$TMP/run/secrets/gateway_db_password.new")
printf '%s' "$interrupted" >"$TMP/accepted"
devsh up
if [[ "$CODE" == 0 && "$(file gateway_db_password)" == "$interrupted" && "$(mode secrets/gateway_db_password)" == 600 &&
  ! -e "$TMP/run/secrets/gateway_db_password.new" && ! -e "$TMP/psql-stdin" &&
  "$OUT" == *"Finished an interrupted rotation of gateway_db_password: kept the new value, which the database accepts"* &&
  "$(line 'restart gateway')" != 0 ]]; then
  pass "rule 15: the database already has the new value: up finishes the rotation"
else
  fail "rule 15: the database already has the new value: up finishes the rotation (exit $CODE)"
fi
new_install
before="$(fingerprint)"
(umask 077; printf '%s' "$interrupted" >"$TMP/run/secrets/gateway_db_password.new")
printf 'neither' >"$TMP/accepted"
devsh up
if [[ "$CODE" == 1 && -e "$TMP/run/secrets/gateway_db_password.new" && "$(line ' up -d')" == 0 &&
  "$OUT" == *"the database accepts neither secrets/gateway_db_password nor secrets/gateway_db_password.new"* ]]; then
  pass "rule 15: if the database accepts neither value, up stops and changes nothing"
else
  fail "rule 15: if the database accepts neither value, up stops and changes nothing (exit $CODE)"
fi
rm -f "$TMP/accepted"
new_install
(umask 077; mkdir -p "$TMP/run/secrets"; printf 'an-interrupted-new-value-xxxxxxxxxxxxxxxxxxxxxx' >"$TMP/run/secrets/routes_token.new")
old="$(file routes_token)"
devsh rotate routes_token
if [[ "$CODE" == 0 && "$OUT" == *"Finished an interrupted rotation of routes_token"* && "$OUT" == *"Rotated routes_token"* &&
  "$(file routes_token)" != "$old" && ! -e "$TMP/run/secrets/routes_token.new" ]]; then
  pass "rule 15: rotate finishes an interrupted rotation first, then rotates"
else
  fail "rule 15: rotate finishes an interrupted rotation first, then rotates (exit $CODE)"
fi

# rule 13: Postgres is started on its own if it is not running.
new_install
POSTGRES_DOWN=1 devsh rotate postgres_password
if [[ "$(line 'up -d --no-deps --wait postgres')" != 0 && "$(line 'up -d --no-deps --wait postgres')" -lt "$(line 'exec -T postgres psql')" ]]; then
  pass "rule 13: a database password can be rotated with the stack down (Postgres starts alone)"
else
  fail "rule 13: a database password can be rotated with the stack down (Postgres starts alone)"
fi

# rule 12: rotate all, in order; unknown names.
new_install
devsh rotate all
order="$({ grep -o 'Rotated [a-z_]*' "$TMP/out" || true; } | cut -d' ' -f2 | paste -sd' ')"
# Phase 5 step 6 rule 20: then the TLS keys and certificates.
if [[ "$CODE" == 0 && "$order" == "${SECRETS[*]} tls" ]]; then
  pass "rule 12: rotate all does all seven, database passwords first and Grafana last"
else
  fail "rule 12: rotate all does all seven, database passwords first and Grafana last (got: $order)"
fi
devsh rotate not_a_secret
if [[ "$CODE" == 1 && "$OUT" == *"unknown secret not_a_secret"* && "$OUT" == *"admin_token"* ]]; then
  pass "rule 12: an unknown name is refused, with the list of names"
else
  fail "rule 12: an unknown name is refused, with the list of names"
fi

# ---- your addition: git ignores secrets/ ----
ignored=1
for path in secrets/admin_token secrets/admin_token.new secrets/anything; do
  git -C "$ROOT" check-ignore -q "$path" || ignored=0
done
if ((ignored)); then pass "addition: git ignores everything in secrets/"; else fail "addition: git ignores everything in secrets/"; fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
