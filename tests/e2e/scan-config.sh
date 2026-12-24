#!/usr/bin/env bash
# Checks the image and secret scan (Phase 5 step 6, rules 26 to 33, and the CI scan job)
# without Trivy or the internet. The decisions (what blocks, what is only reported, the
# exceptions file) run the real deploy/scan/evaluate.py on made-up Trivy reports. How
# ./dev.sh scan calls Docker runs a copy of dev.sh in a scratch git folder with a stand-in for
# docker that logs each call and answers with those made-up reports.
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
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

TRIVY="aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
OURS=(offserve-gateway:latest offserve-controlplane:latest offserve-migrate:latest)
THIRD=(postgres:17.11-bookworm prom/prometheus:v3.17.0 grafana/grafana:13.4.0
  ghcr.io/ggml-org/llama.cpp:server-b11977 python:3.12.16-slim-bookworm vllm/vllm-openai:v0.33.0)
EVAL="$ROOT/deploy/scan/evaluate.py"
mkdir -p "$TMP/fx"

# vuln ID SEVERITY FIXED: one finding in Trivy's JSON form.
vuln() {
  printf '{"VulnerabilityID": "%s", "PkgName": "libdemo", "InstalledVersion": "1.0", "FixedVersion": "%s", "Severity": "%s"}' "$1" "$3" "$2"
}
SECRET='{"RuleID": "aws-access-key-id", "Category": "AWS", "Severity": "CRITICAL", "Title": "AWS Access Key ID", "StartLine": 3, "EndLine": 3, "Match": "AWS_ACCESS_KEY_ID=********************", "Code": {"Lines": [{"Number": 3, "Content": "AWS_ACCESS_KEY_ID=AKIAREALVALUEFROMCODE1"}]}}'
# report FILE VULNS SECRETS: a Trivy report with one result.
report() {
  printf '{"SchemaVersion": 2, "ArtifactName": "x", "Results": [{"Target": "x (debian 12.15)", "Class": "os-pkgs", "Vulnerabilities": [%s]}, {"Target": "/app/settings.env", "Class": "secret", "Secrets": [%s]}]}' "$2" "$3" >"$1"
}
report "$TMP/fx/clean.json" "" ""
report "$TMP/fx/high-fixed.json" "$(vuln CVE-2026-0001 HIGH 1.1)" ""
report "$TMP/fx/critical-fixed.json" "$(vuln CVE-2026-0002 CRITICAL 1.1)" ""
report "$TMP/fx/high-nofix.json" "$(vuln CVE-2026-0003 HIGH "")" ""
report "$TMP/fx/critical-nofix.json" "$(vuln CVE-2026-0004 CRITICAL "")" ""
report "$TMP/fx/medium-fixed.json" "$(vuln CVE-2026-0005 MEDIUM 1.1)" ""
report "$TMP/fx/secret.json" "" "$SECRET"
report "$TMP/fx/mixed.json" "$(vuln CVE-2026-0001 HIGH 1.1),$(vuln CVE-2026-0003 HIGH ""),$(vuln CVE-2026-0005 MEDIUM 1.1),$(vuln CVE-2026-0006 LOW "")" ""

# evaluate KIND FIXTURE: runs the decision on one target; sets CODE and OUT.
evaluate() {
  CODE=0
  OUT="$(python3 "$EVAL" report --out "$TMP/report.json" --target "$1" demo-image "$TMP/fx/$2.json" 2>&1)" || CODE=$?
}

# ---- rule 31: what blocks (exit 1) and what is only reported ----
for case in "ours high-fixed 1" "ours critical-fixed 1" "ours high-nofix 0" "ours critical-nofix 0" \
  "ours medium-fixed 0" "ours clean 0" "ours secret 1" "git secret 1" \
  "third-party critical-fixed 0" "third-party high-fixed 0" "third-party secret 0"; do
  read -r kind fixture want <<<"$case"
  evaluate "$kind" "$fixture"
  check "rule 31: $fixture in a target of kind $kind: exit $want" "$want" "$CODE"
done
evaluate ours mixed
if [[ "$OUT" == *"CVE-2026-0001"*"HIGH"*"libdemo 1.0 (fixed in 1.1)"* && "$OUT" != *"CVE-2026-0003"* && "$OUT" != *"CVE-2026-0005"* ]]; then
  pass "rule 31: only the blocking finding is listed by name; the others are counted"
else
  fail "rule 31: only the blocking finding is listed by name; the others are counted"
fi
evaluate git secret
if [[ "$OUT" == *"aws-access-key-id"*"/app/settings.env"*"3"* && "$OUT" != *AKIAREALVALUE* ]]; then
  pass "rules 31 and 33: a secret is named by its rule, file and line; its value is never shown"
else
  fail "rules 31 and 33: a secret is named by its rule, file and line; its value is never shown"
fi

# ---- rule 33: the table and the JSON report ----
CODE=0
OUT="$(python3 "$EVAL" report --out "$TMP/report.json" --database-date 2026-12-23T07:13:21Z \
  --target ours offserve-gateway:latest "$TMP/fx/mixed.json" \
  --target third-party postgres:17.11-bookworm "$TMP/fx/critical-fixed.json" \
  --target git "git-tracked files" "$TMP/fx/clean.json" \
  --skipped vllm/vllm-openai:v0.33.0 2>&1)" || CODE=$?
header="$(grep -E '^TARGET' <<<"$OUT" || true)"
if [[ "$header" == *CRITICAL*HIGH*MEDIUM*LOW*SECRETS*RESULT* ]] &&
  grep -qE '^offserve-gateway:latest +ours +0 +2 +1 +1 +0 +blocks' <<<"$OUT" &&
  grep -qE '^postgres:17.11-bookworm +third-party +1 +0 +0 +0 +0 +report only' <<<"$OUT" &&
  grep -qE '^git-tracked files +git +0 +0 +0 +0 +0 +ok' <<<"$OUT" &&
  grep -qE '^vllm/vllm-openai:v0.33.0 +third-party .*skipped \(not on this machine\)' <<<"$OUT"; then
  pass "rule 33: a summary table, one line per image (counts by severity, secrets, result)"
else
  fail "rule 33: a summary table, one line per image (counts by severity, secrets, result)"
  echo "$OUT" | head -12 | sed 's/^/      /'
fi
if [[ "$OUT" == *"1 finding blocks"* && "$OUT" == *"$TMP/report.json"* ]]; then
  pass "rule 33: the last lines say how many findings block and where the report is"
else
  fail "rule 33: the last lines say how many findings block and where the report is"
fi
check "rule 33: the JSON report lists every target, its result, and the database date" \
  '["2026-12-23T07:13:21Z", [["offserve-gateway:latest", "ours", "blocks"], ["postgres:17.11-bookworm", "third-party", "report only"], ["git-tracked files", "git", "ok"], ["vllm/vllm-openai:v0.33.0", "third-party", "skipped"]], 1]' \
  "$(python3 -c '
import json, sys
r = json.load(open(sys.argv[1]))
print(json.dumps([r["database_updated_at"], [[t["name"], t["kind"], t["result"]] for t in r["targets"]], len(r["blocking"])]))' "$TMP/report.json" 2>&1 || true)"
python3 "$EVAL" report --out "$TMP/report2.json" --target git files "$TMP/fx/secret.json" >/dev/null 2>&1 || true
if [[ -s "$TMP/report2.json" ]] && ! grep -q AKIAREALVALUE "$TMP/report2.json" && grep -q 'aws-access-key-id' "$TMP/report2.json"; then
  pass "rule 33: secrets are masked in the JSON report too"
else
  fail "rule 33: secrets are masked in the JSON report too"
fi

# ---- rule 32: the exceptions file ----
today=2026-12-23
ignore_check() {
  printf '%s\n' "$1" >"$TMP/ignore.yaml"
  CODE=0
  OUT="$(python3 "$EVAL" check-ignore "$TMP/ignore.yaml" --today "$today" 2>&1)" || CODE=$?
}
ignore_check 'vulnerabilities:
  - id: CVE-2026-0001
    statement: Not reachable; the gateway never parses TIFF files.
    expired_at: 2027-03-23'
check "rule 32: an exception with a reason that ends within 90 days is accepted" "0" "$CODE"
ignore_check 'vulnerabilities:
  - id: CVE-2026-0001
    expired_at: 2027-01-23'
if [[ "$CODE" == 1 && "$OUT" == *"CVE-2026-0001 has no statement"* ]]; then
  pass "rule 32: an exception without a reason is refused"
else
  fail "rule 32: an exception without a reason is refused (exit $CODE)"
fi
ignore_check 'secrets:
  - id: aws-access-key-id
    statement: A documented fake key.'
if [[ "$CODE" == 1 && "$OUT" == *"aws-access-key-id has no expired_at"* ]]; then
  pass "rule 32: an exception without an end date is refused"
else
  fail "rule 32: an exception without an end date is refused (exit $CODE)"
fi
ignore_check 'vulnerabilities:
  - id: CVE-2026-0001
    statement: Not reachable.
    expired_at: 2027-03-24'
if [[ "$CODE" == 1 && "$OUT" == *"CVE-2026-0001 ends on 2027-03-24, more than 90 days ahead (at most 2027-03-23)"* ]]; then
  pass "rule 32: an exception ending more than 90 days ahead is refused"
else
  fail "rule 32: an exception ending more than 90 days ahead is refused (exit $CODE)"
fi
ignore_check 'vulnerabilities:
  - id: CVE-2026-0001
    statement: "  "
    expired_at: 2027-01-01'
check "rule 32: a blank reason counts as none" "1" "$CODE"
CODE=0
python3 "$EVAL" check-ignore "$ROOT/.trivyignore.yaml" >/dev/null 2>&1 || CODE=$?
check "rule 32: the project's .trivyignore.yaml passes the check" "0" "$CODE"

# ---- rules 26 to 30: how ./dev.sh scan runs Trivy ----
R="$TMP/run"
mkdir -p "$TMP/bin" "$R/deploy/scan"
cp dev.sh "$R/"
cp deploy/scan/evaluate.py "$R/deploy/scan/" 2>/dev/null || true
cp .trivyignore.yaml "$R/" 2>/dev/null || printf 'vulnerabilities: []\n' >"$R/.trivyignore.yaml"
(cd "$R" && git init -q && git add dev.sh deploy .trivyignore.yaml)
printf 'MODELS_DIR=/tmp\n' >"$R/.env"
mkdir -m 700 "$R/secrets" && printf 'not-in-git' >"$R/secrets/admin_token"
# Stand-in for docker. Images on "this machine": the lines of $TMP/present. `save` writes a
# file and notes its folder's mode and the image; a scan of a saved image answers with
# $TMP/fx/<image>.json if there is one (the name with / and : turned into _), else a clean
# report; a scan of the git files lists what it was given. DB_DATE sets the database date
# ("none": no database).
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$TMP/docker.log"
args=" \$* "
case "\$args" in
  *" image inspect "*)
    grep -qxF -- "\${@: -1}" "$TMP/present" 2>/dev/null || exit 1 ;;
  *" save -o "*)
    out="\${3}"; image="\${4}"
    stat -c %a "\$(dirname "\$out")" >>"$TMP/save-modes"
    dirname "\$out" >>"$TMP/save-dirs"
    echo "\$image" >"$TMP/last-saved"
    : >"\$out" ;;
  *" version --format json "*)
    if [[ "\${DB_DATE:-}" == none ]]; then echo '{"Version":"0.77.0"}'
    else echo "{\"Version\":\"0.77.0\",\"VulnerabilityDB\":{\"Version\":2,\"UpdatedAt\":\"\${DB_DATE:-\$(date -u +%Y-%m-%dT%H:%M:%SZ)}\"}}"; fi ;;
  *" image --input "*)
    name="\$(tr '/:' '__' <"$TMP/last-saved")"
    cat "$TMP/fx/\$name.json" 2>/dev/null || cat "$TMP/fx/clean.json" ;;
  *" fs "*)
    src="\$(sed -n 's/.* -v \([^ ]*\):\/scan:ro .*/\1/p' <<<"\$args")"
    (cd "\$src/src" && find . -type f | sort) >"$TMP/git-files"
    cat "$TMP/fx/git.json" 2>/dev/null || cat "$TMP/fx/clean.json" ;;
esac
exit 0
EOF
chmod +x "$TMP/bin/docker"
scan() {
  : >"$TMP/docker.log"
  rm -f "$TMP/save-modes" "$TMP/save-dirs" "$TMP/git-files"
  CODE=0
  (cd "$R" && PATH="$TMP/bin:$PATH" ./dev.sh scan "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
present() { printf '%s\n' "$@" >"$TMP/present"; }
line() {
  local n
  n="$({ grep -nE -- "$1" "$TMP/docker.log" || true; } | head -1 | cut -d: -f1)"
  echo "${n:-0}"
}
trivy_runs() { grep -F -- "$TRIVY" "$TMP/docker.log" | grep -E '(^| )run ' || true; }

present "$TRIVY" "${OURS[@]}" "${THIRD[@]:0:5}"
scan
if [[ "$CODE" == 0 && "$(line '(^| )pull ')" == 0 ]] && ! trivy_runs | grep -q -- '--download-db-only'; then
  pass "rule 26: a plain scan downloads nothing (no pull, no database update)"
else
  fail "rule 26: a plain scan downloads nothing (no pull, no database update) (exit $CODE)"
fi
runs="$(trivy_runs | wc -l)"
offline="$(trivy_runs | grep -- '--pull never' | grep -c -- '--network none' || true)"
check "rule 28: every Trivy run of a scan has no network and never pulls" "$runs" "$offline"
scans="$(trivy_runs | grep -E ' (image --input|fs) ' || true)"
if [[ -n "$scans" ]] && ! grep -vq -- '--skip-db-update' <<<"$scans" && ! grep -vq -- '--offline-scan' <<<"$scans"; then
  pass "rule 28: each scan uses --skip-db-update and --offline-scan"
else
  fail "rule 28: each scan uses --skip-db-update and --offline-scan"
fi
if trivy_runs | grep -q 'docker.sock'; then
  fail "rule 29: Trivy never gets the Docker socket"
else
  pass "rule 29: Trivy never gets the Docker socket"
fi
if [[ "$(sort -u "$TMP/save-modes" 2>/dev/null | paste -sd' ')" == 700 ]] &&
  ! grep -E ' (image --input|fs) ' "$TMP/docker.log" | grep -vqE -- '-v [^ ]+:/scan:ro '; then
  pass "rule 29: images are saved into a mode-700 folder, mounted read-only"
else
  fail "rule 29: images are saved into a mode-700 folder, mounted read-only"
fi
left=0
while read -r d; do [[ -e "$d" ]] && left=1; done <"$TMP/save-dirs" 2>/dev/null || true
check "rule 29: the saved images are deleted after the scan" "0" "$left"
saved="$(grep -oE '(^| )save -o [^ ]+ [^ ]+' "$TMP/docker.log" | awk '{print $NF}' | paste -sd' ' || true)"
check "rule 30: our 3 images and the third-party images on this machine are scanned" \
  "${OURS[*]} ${THIRD[*]:0:5}" "$saved"
if [[ "$OUT" == *"vllm/vllm-openai:v0.33.0"*"skipped (not on this machine)"* ]]; then
  pass "rule 30: vLLM, not on this machine, is skipped and said so"
else
  fail "rule 30: vLLM, not on this machine, is skipped and said so"
fi
if grep -qx './dev.sh' "$TMP/git-files" 2>/dev/null && grep -qx './deploy/scan/evaluate.py' "$TMP/git-files" &&
  ! grep -qE '^\./(\.env|secrets/)' "$TMP/git-files"; then
  pass "rule 30: the secret scan of git files gets the tracked files only (not .env, not secrets/)"
else
  fail "rule 30: the secret scan of git files gets the tracked files only (not .env, not secrets/)"
fi
if grep -E ' fs ' "$TMP/docker.log" | grep -q -- '--scanners secret'; then
  pass "rule 30: git files are scanned for secrets"
else
  fail "rule 30: git files are scanned for secrets"
fi
if grep -E ' image --input ' "$TMP/docker.log" | grep -q -- '--scanners vuln,secret'; then
  pass "rule 30: images are scanned for vulnerabilities and secrets"
else
  fail "rule 30: images are scanned for vulnerabilities and secrets"
fi
if grep -E ' (image --input|fs) ' "$TMP/docker.log" | grep -vq -- '--ignorefile /config/.trivyignore.yaml'; then
  fail "rule 32: Trivy reads the exceptions in .trivyignore.yaml"
else
  pass "rule 32: Trivy reads the exceptions in .trivyignore.yaml"
fi
if grep -q -- "-v offserve_trivy-cache:/cache:ro" "$TMP/docker.log"; then
  pass "rule 27: the scan reads the database from the volume offserve_trivy-cache, read-only"
else
  fail "rule 27: the scan reads the database from the volume offserve_trivy-cache, read-only"
fi
reports=("$R"/reports/scan-*.json)
if [[ -f "${reports[0]}" && "$(basename "${reports[0]}")" =~ ^scan-[0-9]{8}-[0-9]{4}\.json$ ]] &&
  git -C "$ROOT" check-ignore -q reports/scan-20261223-0915.json; then
  pass "rule 33: the report is saved as reports/scan-YYYYMMDD-HHMM.json, ignored by git"
else
  fail "rule 33: the report is saved as reports/scan-YYYYMMDD-HHMM.json, ignored by git"
fi
if [[ "$OUT" == *"Vulnerability database: $(date -u +%F) (0 days old)"* && "$OUT" != *"warning"* ]]; then
  pass "rule 28: the scan prints the database date"
else
  fail "rule 28: the scan prints the database date"
fi

# rule 28: an old database warns but does not block; no database stops.
DB_DATE="$(date -u -d '10 days ago' +%Y-%m-%dT%H:%M:%SZ)" scan
if [[ "$CODE" == 0 && "$OUT" == *"warning: the vulnerability database is 10 days old; run ./dev.sh scan --update-db with internet to refresh it"* &&
  "$(line '(^| )save ')" != 0 ]]; then
  pass "rule 28: a database older than 7 days gives a warning, and the scan still runs"
else
  fail "rule 28: a database older than 7 days gives a warning, and the scan still runs (exit $CODE)"
fi
DB_DATE=none scan
if [[ "$CODE" == 1 && "$OUT" == *"no vulnerability database; run ./dev.sh scan --update-db once with internet"* && "$(line '(^| )save ')" == 0 ]]; then
  pass "rule 28: with no database the scan stops before scanning anything"
else
  fail "rule 28: with no database the scan stops before scanning anything (exit $CODE)"
fi
present "${OURS[@]}"
scan
if [[ "$CODE" == 1 && "$OUT" == *"the Trivy image is not on this machine; run ./dev.sh scan --update-db once with internet"* &&
  "$(line '(^| )pull ')" == 0 ]]; then
  pass "rule 26: without the Trivy image, a plain scan stops and says how to get it"
else
  fail "rule 26: without the Trivy image, a plain scan stops and says how to get it (exit $CODE)"
fi
present "$TRIVY" offserve-gateway:latest offserve-controlplane:latest
scan
if [[ "$CODE" == 1 && "$OUT" == *"image offserve-migrate:latest is not on this machine; run ./dev.sh up first"* && "$(line '(^| )save ')" == 0 ]]; then
  pass "rule 30: a missing image of ours stops the scan"
else
  fail "rule 30: a missing image of ours stops the scan (exit $CODE)"
fi

# rule 27: --update-db pulls the pinned image and downloads the database, then scans offline.
present "$TRIVY" "${OURS[@]}"
scan --update-db
pull="$(line "(^| )pull $TRIVY\$")"
download="$(line "run .*-v offserve_trivy-cache:/cache .*$TRIVY .*--download-db-only .*--db-repository ghcr.io/aquasecurity/trivy-db:2")"
first_scan="$(line ' image --input ')"
if [[ "$CODE" == 0 ]] && ((pull > 0 && download > pull && first_scan > download)); then
  pass "rules 26 and 27: --update-db pulls the pinned Trivy image, downloads the database into offserve_trivy-cache, then scans"
else
  fail "rules 26 and 27: --update-db pulls the pinned Trivy image, downloads the database into offserve_trivy-cache, then scans ($pull $download $first_scan)"
fi
if [[ "$(grep -c -- '--network none' <<<"$(sed -n "${download}p" "$TMP/docker.log")")" == 0 ]]; then
  pass "rule 27: only the database download uses the network"
else
  fail "rule 27: only the database download uses the network"
fi
TRIVY_CACHE_DIR="$TMP/cache" scan
if grep -q -- "-v $TMP/cache:/cache:ro" "$TMP/docker.log" && ! grep -q offserve_trivy-cache "$TMP/docker.log"; then
  pass "CI: TRIVY_CACHE_DIR puts the database in a folder (for the CI cache) instead of the volume"
else
  fail "CI: TRIVY_CACHE_DIR puts the database in a folder (for the CI cache) instead of the volume"
fi

# rule 31 through dev.sh: a blocking finding fails the scan; a bad exceptions file stops it first.
cp "$TMP/fx/high-fixed.json" "$TMP/fx/offserve-gateway_latest.json"
cp "$TMP/fx/critical-fixed.json" "$TMP/fx/postgres_17.11-bookworm.json"
present "$TRIVY" "${OURS[@]}" postgres:17.11-bookworm
scan
if [[ "$CODE" == 1 && "$OUT" == *"CVE-2026-0001"* && "$OUT" == *"1 finding blocks"* ]]; then
  pass "rule 31: ./dev.sh scan exits 1 when a finding blocks, and names it"
else
  fail "rule 31: ./dev.sh scan exits 1 when a finding blocks, and names it (exit $CODE)"
fi
rm -f "$TMP/fx/offserve-gateway_latest.json"
scan
check "rule 31: a fixable CRITICAL in a third-party image is only reported (exit 0)" "0" "$CODE"
cp "$TMP/fx/secret.json" "$TMP/fx/git.json"
scan
check "rule 31: a secret in the git files blocks" "1" "$CODE"
rm -f "$TMP/fx/git.json"
printf 'vulnerabilities:\n  - id: CVE-2026-0001\n    expired_at: 2027-01-01\n' >"$R/.trivyignore.yaml"
scan
if [[ "$CODE" == 1 && "$OUT" == *"has no statement"* && "$(line '(^| )save ')" == 0 ]]; then
  pass "rule 32: a bad exceptions file stops the scan before anything is scanned"
else
  fail "rule 32: a bad exceptions file stops the scan before anything is scanned (exit $CODE)"
fi
cp .trivyignore.yaml "$R/"
check "scan fix rule 5: in the dev folder the secret scan is still of the git-tracked files" yes \
  "$(scan >/dev/null; grep -qE '^git-tracked files +git ' <<<"$OUT" && echo yes || echo no)"

# ---- the scan fix (2026-12-24): ./dev.sh scan in an install folder, which has no git ----
# A stand-in install folder: no .git, an .offserve-install.json listing its program files.
# It also lists files that must never be scanned (rule 2) and one that is missing (rule 3).
I="$TMP/install"
mkdir -p "$I/deploy/scan" "$I/gateway" "$I/bin" "$I/certs" "$I/backups/9.9.8-20261224" "$I/models"
cp dev.sh "$I/"
cp deploy/scan/evaluate.py "$I/deploy/scan/"
cp .trivyignore.yaml "$I/"
printf 'print("hi")\n' >"$I/gateway/app.py"
printf 'zip\n' >"$I/bin/platform"
printf 'COMPOSE_PROJECT_NAME=offserve-t\nOFFSERVE_VERSION=9.9.9\nMODELS_DIR=%s/models\n' "$I" >"$I/.env"
mkdir -m 700 "$I/secrets" && printf 'secret' >"$I/secrets/admin_token"
printf 'cert\n' >"$I/certs/ca.crt"
printf 'dump\n' >"$I/backups/9.9.8-20261224/db.dump"
printf 'not a program file\n' >"$I/notes.txt"
cat >"$I/.offserve-install.json" <<'EOF'
{"version": "9.9.9", "project": "offserve-t", "program_files": [".env", ".trivyignore.yaml",
 "backups/9.9.8-20261224/db.dump", "bin/platform", "certs/ca.crt", "deploy/scan/evaluate.py",
 "dev.sh", "gateway/app.py", "gone/removed.py", "secrets/admin_token"]}
EOF
INSTALL_OURS=(offserve-gateway:9.9.9 offserve-controlplane:9.9.9 offserve-migrate:9.9.9)
iscan() { # like scan, in the install folder (or $2 if given) with the folder argument first
  local folder="$1"
  shift
  : >"$TMP/docker.log"
  rm -f "$TMP/save-modes" "$TMP/save-dirs" "$TMP/git-files"
  CODE=0
  (cd "$folder" && PATH="$TMP/bin:$PATH" ./dev.sh scan "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
present "$TRIVY" "${INSTALL_OURS[@]}" "${THIRD[@]:0:5}"
iscan "$I"
check "scan fix rule 1: in an install folder the scan succeeds (exit 0)" 0 "$CODE"
if grep -q 'not a git repository' <<<"$OUT"; then
  fail "scan fix rule 1: ... and never runs git (it said: not a git repository)"
else
  pass "scan fix rule 1: ... and never runs git"
fi
check "scan fix rule 1: the secret scan gets exactly the recorded program files that are there" \
  "./.trivyignore.yaml ./bin/platform ./deploy/scan/evaluate.py ./dev.sh ./gateway/app.py" \
  "$(paste -sd' ' "$TMP/git-files" 2>/dev/null || echo none)"
if grep -qE '^installed program files +git ' <<<"$OUT" && ! grep -q 'git-tracked files' <<<"$OUT"; then
  pass "scan fix rule 1: the report calls them \"installed program files\""
else
  fail "scan fix rule 1: the report calls them \"installed program files\""
fi
check "scan fix rule 1: the install's own images (:9.9.9) are scanned first" \
  "${INSTALL_OURS[*]} ${THIRD[*]:0:5}" \
  "$(grep -oE '(^| )save -o [^ ]+ [^ ]+' "$TMP/docker.log" | awk '{print $NF}' | paste -sd' ' || true)"
if grep -qE '^\./(\.env|secrets/|certs/|backups/)' "$TMP/git-files" 2>/dev/null; then
  fail "scan fix rule 2: .env, secrets/, certs/ and backups/ are never scanned, even if listed"
else
  pass "scan fix rule 2: .env, secrets/, certs/ and backups/ are never scanned, even if listed"
fi
check "scan fix rule 2: a file that is not a recorded program file is not scanned" no \
  "$(grep -qx './notes.txt' "$TMP/git-files" 2>/dev/null && echo yes || echo no)"
if grep -qx 'warning: 1 program file listed in .offserve-install.json is missing; it was skipped' <<<"$OUT"; then
  pass "scan fix rule 3: a missing program file is skipped with one warning line"
else
  fail "scan fix rule 3: a missing program file is skipped with one warning line"
fi
cp "$TMP/fx/secret.json" "$TMP/fx/git.json"
iscan "$I"
check "scan fix rule 4: a secret in the installed program files blocks (exit 1)" 1 "$CODE"
rm -f "$TMP/fx/git.json"
NOWHERE="$TMP/nowhere"
mkdir -p "$NOWHERE/deploy/scan"
cp dev.sh "$NOWHERE/"
cp deploy/scan/evaluate.py "$NOWHERE/deploy/scan/"
cp .trivyignore.yaml "$NOWHERE/"
present "$TRIVY" "${OURS[@]}"
iscan "$NOWHERE"
if [[ "$CODE" == 1 && "$OUT" == *"error: not a git repository or an offserve install folder; cannot list the program files to scan"* &&
  "$(line '(^| )save ')" == 0 ]]; then
  pass "scan fix rule 6: a folder with neither git nor an install record stops before any image is scanned"
else
  fail "scan fix rule 6: a folder with neither git nor an install record stops before any image is scanned (exit $CODE)"
fi
printf '{"version": "9.9.9", "program_' >"$NOWHERE/.offserve-install.json"
iscan "$NOWHERE"
if [[ "$CODE" == 1 && "$OUT" == *"error: not a git repository or an offserve install folder; cannot list the program files to scan"* &&
  "$(line '(^| )save ')" == 0 ]]; then
  pass "scan fix rule 6: an unreadable .offserve-install.json stops it the same way"
else
  fail "scan fix rule 6: an unreadable .offserve-install.json stops it the same way (exit $CODE)"
fi
check "scan fix rule 9: known-limits says the scan blocks on the installed program files too" yes \
  "$(grep -E '^- \*\*The scan blocks only on our own images' docs/known-limits.md | grep -q 'installed program files' && echo yes || echo no)"

check "rule 33: the scan adds no metrics (no Prometheus or service change)" "" \
  "$(grep -lE 'trivy|scan_' deploy/compose/prometheus/*.yml gateway/src controlplane/src -r 2>/dev/null | paste -sd' ' || true)"

# ---- the pinned image and the docs ----
if grep -qF "TRIVY_IMAGE=\"$TRIVY\"" dev.sh; then
  pass "rule 26: dev.sh pins aquasec/trivy:0.77.0 by its digest"
else
  fail "rule 26: dev.sh pins aquasec/trivy:0.77.0 by its digest"
fi
if grep -qF 'aquasec/trivy:0.77.0' docs/inventory.md && grep -qF 'sha256:6c905f47039c' docs/inventory.md &&
  grep -qF 'offserve_trivy-cache' docs/inventory.md; then
  pass "Q1: docs/inventory.md records the Trivy image and its database"
else
  fail "Q1: docs/inventory.md records the Trivy image and its database"
fi

# ---- your Q3: the CI scan job ----
CI=.github/workflows/ci.yaml
ci() {
  python3 -c '
import json, sys, yaml
c = yaml.safe_load(open(sys.argv[1]))
on = c.get("on", c.get(True))
job = c["jobs"].get("scan") or {}
steps = job.get("steps", [])
runs = "\n".join(s.get("run", "") for s in steps)
uses = [s.get("uses", "") for s in steps]
cache = [s for s in steps if s.get("uses", "").startswith("actions/cache@")]
print(json.dumps(eval(sys.argv[2])))' "$CI" "$1" 2>/dev/null || echo error
}
check "Q3: CI runs on a weekly schedule as well" "true" "$(ci 'any(len(x["cron"].split()) == 5 and x["cron"].split()[4] != "*" for x in on.get("schedule", []))')"
check "Q3: the scan job builds our 3 images" "true" \
  "$(ci 'all(n in runs for n in ("-t offserve-gateway:latest", "-t offserve-controlplane:latest", "-t offserve-migrate:latest"))')"
check "Q3: the scan job caches the Trivy database, keyed by date" "true" \
  "$(ci 'len(cache) == 1 and ("date" in json.dumps(cache[0]).lower() or "today" in json.dumps(cache[0]))')"
check "Q3: the scan job runs ./dev.sh scan --update-db with the cache folder (blocking on rule 31)" "true" \
  "$(ci '"./dev.sh scan --update-db" in runs and any("TRIVY_CACHE_DIR" in json.dumps(s) for s in steps) and not any(s.get("continue-on-error") for s in steps) and not job.get("continue-on-error")')"
if grep -qF 'tests/e2e/scan-config.sh' "$CI" && grep -qF 'tests/e2e/tls-config.sh' "$CI"; then
  pass "CI runs scan-config.sh and tls-config.sh"
else
  fail "CI runs scan-config.sh and tls-config.sh"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
