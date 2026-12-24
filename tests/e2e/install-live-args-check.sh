#!/usr/bin/env bash
# Checks the options of tests/e2e/install-live.sh offline: no Docker, no install, no network.
# It runs the real script with a stand-in HOME (so no snapshot, password or install of yours is
# touched), a stand-in `getent` that always succeeds (as if Wi-Fi were on) and a stand-in `docker`
# that always fails, so every run stops at an early check. The rules (agreed 2026-12-24, before
# the v1.0.0 release):
#   1. offline needs --from, --to and --admin; one missing: exit 2, an error and the usage line,
#      before any snapshot, install or report file;
#   2. finish takes only --admin (the to-version is read from the test install);
#   3. --help / -h prints the usage with today's values as examples only, exit 0;
#   4. a version that is not SemVer, or an admin that is not a plain name: exit 2;
#   5. the early checks use the given values (bundles, the admin's password file);
#   6. an unknown option, a missing value or an extra word: exit 2 with the usage line;
#   8. --bundles DIR (default ~/offserve-bundles) is where the bundles and verifiers are;
#   9. offline --wifi-on skips only the Wi-Fi-off check and says so in its first line.
# (Rule 2's version read, rule 7 and the last line of rule 9 are checked by the live rehearsal.)
set -euo pipefail

cd "$(dirname "$0")/../.."
SCRIPT="$PWD/tests/e2e/install-live.sh"
FAILED=0
TMP="$(mktemp -d)"
# reports/ is git-ignored, so a fresh checkout (CI) has none until the script makes it.
report_files() { ls reports/install-live-* 2>/dev/null || true; }
REPORTS_BEFORE="$(report_files | sort)"
clean_reports() { # removes only the report files these runs made
  comm -13 <(printf '%s\n' "$REPORTS_BEFORE") <(report_files | sort) |
    while read -r f; do [[ -n "$f" ]] && rm -f "$f"; done
}
cleanup() {
  clean_reports
  rm -rf "$TMP"
}
trap cleanup EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}
has() {
  if grep -qE -- "$3" <<<"$2"; then pass "$1"; else fail "$1 (no line matches: $3)"; fi
}
lacks() {
  if grep -qE -- "$3" <<<"$2"; then fail "$1 (a line matches: $3)"; else pass "$1"; fi
}

H="$TMP/home"
mkdir -p "$H" "$TMP/bin" "$TMP/empty"
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/getent"
printf '#!/bin/sh\nexit 1\n' >"$TMP/bin/docker"
chmod +x "$TMP/bin/getent" "$TMP/bin/docker"

OUT=""
CODE=0
run() { # ARGS... : runs the script; sets OUT (stdout and stderr) and CODE
  CODE=0
  OUT="$(cd "$TMP" && HOME="$H" PATH="$TMP/bin:$PATH" timeout 60 "$SCRIPT" "$@" 2>&1)" || CODE=$?
}
# reports_before: how many report files there are, after removing those of earlier runs here
# (two runs in the same second would share one report name and hide a new file); reports_now:
# how many there are now.
reports_before() {
  clean_reports
  report_files | wc -l
}
reports_now() { report_files | wc -l; }
USAGE='^usage: tests/e2e/install-live.sh offline --from VERSION --to VERSION --admin NAME'
GOOD=(--from 1.0.0-rc.7 --to 1.0.0 --admin claude-temp10)

# ---- rule 1: all three are needed by offline ----
for missing in --from --to --admin; do
  args=()
  for ((i = 0; i < ${#GOOD[@]}; i += 2)); do
    [[ "${GOOD[i]}" == "$missing" ]] || args+=("${GOOD[i]}" "${GOOD[i + 1]}")
  done
  before="$(reports_before)"
  run offline "${args[@]}" --wifi-on --bundles "$TMP/empty"
  check "rule 1: offline without $missing exits 2" 2 "$CODE"
  has "rule 1: ... with the error" "$OUT" '^error: offline needs --from, --to and --admin$'
  has "rule 1: ... and the usage line" "$OUT" "$USAGE"
  check "rule 1: ... and writes no report file" "$before" "$(reports_now)"
  check "rule 1: ... and takes no snapshot" no "$([[ -e "$H/.offserve-test/install-live-snapshot.json" ]] && echo yes || echo no)"
done
run offline
check "rule 1: offline with no options exits 2 (no built-in versions)" 2 "$CODE"
has "rule 1: ... with the error" "$OUT" '^error: offline needs --from, --to and --admin$'

# ---- rule 2: finish takes only --admin ----
run finish
check "rule 2: finish without --admin exits 2" 2 "$CODE"
has "rule 2: ... with the error" "$OUT" '^error: finish needs --admin$'
for opt in --from --to --bundles; do
  run finish --admin claude-temp10 "$opt" 1.0.0
  check "rule 2: finish refuses $opt (exit 2)" 2 "$CODE"
  has "rule 2: ... naming it" "$OUT" "^error: $opt is not an option of finish$"
done
run finish --admin claude-temp10 --wifi-on
check "rule 2: finish refuses --wifi-on (exit 2)" 2 "$CODE"
run finish --admin claude-temp10
check "rule 2: finish --admin NAME (no --to) gets past the options to its first check" 2 "$CODE"
has "rule 2: ... which is the snapshot" "$OUT" '^error: no snapshot'

# ---- rule 3: --help ----
for h in --help -h; do
  run "$h"
  check "rule 3: $h exits 0" 0 "$CODE"
  has "rule 3: $h shows the usage" "$OUT" "$USAGE"
  has "rule 3: $h shows the offline example" "$OUT" \
    'tests/e2e/install-live.sh offline --from 1\.0\.0-rc\.7 --to 1\.0\.0 --admin claude-temp10$'
  has "rule 3: $h shows the finish example" "$OUT" 'tests/e2e/install-live.sh finish --admin claude-temp10$'
done
run offline --help
check "rule 3: offline --help exits 0 too" 0 "$CODE"

# ---- rule 4: versions and the admin's name ----
for bad in 1.0 v1.0.0 1.0.0- 1.0.0-rc..7 "1.0.0 rc"; do
  before="$(reports_before)"
  run offline --from "$bad" --to 1.0.0 --admin claude-temp10 --wifi-on --bundles "$TMP/empty"
  check "rule 4: --from '$bad' exits 2" 2 "$CODE"
  has "rule 4: ... with the error" "$OUT" '^error: --from must be a version like 1\.0\.0-rc\.7$'
  check "rule 4: ... and writes no report file" "$before" "$(reports_now)"
done
run offline --from 1.0.0-rc.7 --to 1.0 --admin claude-temp10 --wifi-on --bundles "$TMP/empty"
check "rule 4: --to '1.0' exits 2" 2 "$CODE"
has "rule 4: ... with the error" "$OUT" '^error: --to must be a version like 1\.0\.0-rc\.7$'
for bad in "../x" "a b" "x/y" '$(id)' ""; do
  run offline --from 1.0.0-rc.7 --to 1.0.0 --admin "$bad" --wifi-on --bundles "$TMP/empty"
  check "rule 4: --admin '$bad' exits 2" 2 "$CODE"
  has "rule 4: ... with the error" "$OUT" '^error: --admin must be a plain name \(letters, digits, - and _\)$'
done
run finish --admin "../x"
check "rule 4: finish --admin '../x' exits 2" 2 "$CODE"
has "rule 4: ... with the error" "$OUT" '^error: --admin must be a plain name'

# ---- rules 5 and 8: the early checks use the given values ----
B="$TMP/bundles"
mkdir -p "$B"
run offline "${GOOD[@]}" --wifi-on --bundles "$B"
check "rule 5: a missing from-bundle exits 2" 2 "$CODE"
has "rule 5: ... naming it in --bundles" "$OUT" "^error: missing $B/offserve-1\.0\.0-rc\.7\.tar or its verifier"
touch "$B/offserve-1.0.0-rc.7.tar" "$B/offserve-1.0.0-rc.7.verify.sh"
run offline "${GOOD[@]}" --wifi-on --bundles "$B"
has "rule 5: then the missing to-bundle is named" "$OUT" "^error: missing $B/offserve-1\.0\.0\.tar or its verifier"
touch "$B/offserve-1.0.0.tar" "$B/offserve-1.0.0.verify.sh"
run offline "${GOOD[@]}" --wifi-on --bundles "$B"
has "rule 5: then the given admin's password file is named" "$OUT" "^error: no password file $H/\.offserve-test/claude-temp10\.pw"
mkdir -p "$H/.offserve-test"
touch "$H/.offserve-test/claude-temp10.pw"
run offline "${GOOD[@]}" --wifi-on --bundles "$B"
has "rule 5: with all of them, it goes on to the next check (the running control plane)" "$OUT" '^error: your control plane runs commit'
run offline --from 2.0.0 --to 2.1.0-beta.1 --admin other_admin-2 --wifi-on --bundles "$B"
has "rule 5: other values are used as given" "$OUT" "^error: missing $B/offserve-2\.0\.0\.tar or its verifier"
mkdir -p "$TMP/rel/b"
CODE=0
OUT="$(cd "$TMP/rel" && HOME="$H" PATH="$TMP/bin:$PATH" timeout 60 "$SCRIPT" offline "${GOOD[@]}" --wifi-on --bundles b 2>&1)" || CODE=$?
has "rule 8: a relative --bundles is taken from where you run the script" "$OUT" "^error: missing $TMP/rel/b/offserve-1\.0\.0-rc\.7\.tar"
run offline "${GOOD[@]}" --wifi-on
has "rule 8: without --bundles it is ~/offserve-bundles" "$OUT" "^error: missing $H/offserve-bundles/offserve-1\.0\.0-rc\.7\.tar"

# ---- rule 6: unknown options, missing values, extra words ----
for args in "offline --frm 1.0.0" "offline ${GOOD[*]} extra" "offline ${GOOD[*]} --to" "offline ${GOOD[*]} --bundles" \
  "" "install ${GOOD[*]}" "${GOOD[*]}"; do
  before="$(reports_before)"
  read -ra a <<<"$args"
  run "${a[@]}"
  check "rule 6: '$args' exits 2" 2 "$CODE"
  has "rule 6: ... with the usage line" "$OUT" "$USAGE"
  check "rule 6: ... and writes no report file" "$before" "$(reports_now)"
done
run offline "${GOOD[@]}" --to
has "rule 6: a missing value is named" "$OUT" '^error: --to needs a value$'
run offline --frm 1.0.0
has "rule 6: an unknown option is named" "$OUT" '^error: unknown option --frm$'

# ---- rule 9: --wifi-on skips only the Wi-Fi-off check, and says so first ----
run offline "${GOOD[@]}" --bundles "$TMP/empty"
check "rule 9: without --wifi-on, the Wi-Fi-off check still runs (exit 2)" 2 "$CODE"
has "rule 9: ... and refuses with Wi-Fi on" "$OUT" '^error: the internet is reachable'
lacks "rule 9: ... and says nothing of a rehearsal" "$OUT" 'REHEARSAL'
run offline "${GOOD[@]}" --wifi-on --bundles "$TMP/empty"
check "rule 9: with --wifi-on, the first line says it is a rehearsal" "REHEARSAL: Wi-Fi is not checked" "$(head -n 1 <<<"$OUT")"
lacks "rule 9: ... and the Wi-Fi-off check is skipped" "$OUT" 'internet is reachable'
has "rule 9: ... but the other checks still run" "$OUT" '^error: missing .*offserve-1\.0\.0-rc\.7\.tar'

if ((FAILED)); then
  echo "install-live-args-check: FAILED"
  exit 1
fi
echo "install-live-args-check: all checks passed"
