#!/usr/bin/env bash
# The installer's live check (Phase 6 step 4, rules 27 to 30), on this machine's real Docker, in
# a test install that is kept apart from your dev install: folder ~/offserve-test-install, project
# offserve-t, ports 18000/18080/18090/18030 on 127.0.0.1, its own secrets, CA, models, volumes and
# networks. Two parts (run with --help for the options and an example):
#
#   tests/e2e/install-live.sh offline --from OLD --to NEW --admin NAME [--bundles DIR] [--wifi-on]
#       with Wi-Fi OFF (proves none of it needs the internet): snapshot of your install; install
#       OLD (NAME as first admin); chat with the deployed model with a new team's key; upgrade to
#       NEW and check that users, teams, the key, models, the audit chain and the .env settings were
#       kept; roll back to OLD and check again; upgrade to NEW again; revoke the key; compare your
#       install with the snapshot. --wifi-on is for the rehearsal before signing (docs/signing.md):
#       it skips only the Wi-Fi-off check, and says so in the first and last lines.
#   tests/e2e/install-live.sh finish --admin NAME
#       with Wi-Fi ON: deploys and undeploys qwen3-0.6b-gguf:2 and :3 once each (zero-outbound
#       needs them stopped; checks for 1.5 GiB of free memory first, and stops if there is less),
#       then the zero-outbound test against offserve-t (it needs Wi-Fi on, so an attempt to go out
#       could be seen), then uninstall (data kept), then uninstall --purge; compare your install
#       with the snapshot again. The installed version (NEW) is read from the test install.
#
# Needs: the signed bundles and verifiers DIR/offserve-{OLD,NEW}.{tar,verify.sh} (DIR is
# ~/offserve-bundles unless --bundles); ~/.offserve-test/NAME.pw (never printed); a Python 3.12
# (uv's is found offline); your stack running with a control plane from the current commit
# (./dev.sh up), so that it already keeps to its own model containers (rule 1).
#
# The snapshot of your install (rule 28) is kept between the two parts in
# ~/.offserve-test/install-live-snapshot.json (mode 600). For secrets/ it holds only each file's
# name, size, change time and inode, never anything derived from the contents; certs/ (nothing
# secret) are compared by SHA-256. It is deleted when `finish` passes.
set -euo pipefail

# ---- the options (rules agreed 2026-12-24; checked by tests/e2e/install-live-args-check.sh) ----
usage() {
  cat <<'EOF'
usage: tests/e2e/install-live.sh offline --from VERSION --to VERSION --admin NAME [--bundles DIR] [--wifi-on]
       tests/e2e/install-live.sh finish --admin NAME
EOF
}
help() {
  usage
  cat <<'EOF'

  offline     with Wi-Fi off: install --from, upgrade to --to, roll back, upgrade again
  finish      with Wi-Fi on: zero-outbound test and scan, uninstall, purge

  --from VERSION   the version to install first (its signed bundle must be in --bundles)
  --to VERSION     the version to upgrade to (its signed bundle must be in --bundles)
  --admin NAME     the temporary admin; its password is in ~/.offserve-test/NAME.pw
  --bundles DIR    where offserve-VERSION.tar and offserve-VERSION.verify.sh are
                   (default: ~/offserve-bundles)
  --wifi-on        rehearsal only: skip the Wi-Fi-off check (docs/signing.md)

Example (the v1.0.0 release; give your own values):
  tests/e2e/install-live.sh offline --from 1.0.0-rc.7 --to 1.0.0 --admin claude-temp10
  tests/e2e/install-live.sh finish --admin claude-temp10
EOF
}
bad_usage() {
  echo "error: $1" >&2
  usage >&2
  exit 2
}
bad_value() {
  echo "error: $1" >&2
  exit 2
}
SEMVER='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
case "${1:-}" in
  -h | --help)
    help
    exit 0
    ;;
  offline | finish) PART="$1" && shift ;;
  "") bad_usage "give the part to run: offline or finish" ;;
  *) bad_usage "the first word must be offline or finish, not $1" ;;
esac
unset OLD NEW ADMIN # never taken from the environment
BUNDLES="$HOME/offserve-bundles"
WIFI_ON=0
while (($#)); do
  case "$1" in
    -h | --help)
      help
      exit 0
      ;;
    --from | --to | --admin | --bundles)
      (($# >= 2)) || bad_usage "$1 needs a value"
      [[ "$PART" == offline || "$1" == --admin ]] || bad_usage "$1 is not an option of finish"
      case "$1" in
        --from) OLD="$2" ;;
        --to) NEW="$2" ;;
        --admin) ADMIN="$2" ;;
        --bundles) BUNDLES="$2" ;;
      esac
      shift 2
      ;;
    --wifi-on)
      [[ "$PART" == offline ]] || bad_usage "--wifi-on is not an option of finish"
      WIFI_ON=1
      shift
      ;;
    -*) bad_usage "unknown option $1" ;;
    *) bad_usage "unexpected word: $1" ;;
  esac
done
if [[ "$PART" == offline ]]; then
  [[ -v OLD && -v NEW && -v ADMIN ]] || bad_usage "offline needs --from, --to and --admin"
  [[ "$OLD" =~ $SEMVER ]] || bad_value "--from must be a version like 1.0.0-rc.7"
  [[ "$NEW" =~ $SEMVER ]] || bad_value "--to must be a version like 1.0.0-rc.7"
else
  [[ -v ADMIN ]] || bad_usage "finish needs --admin"
fi
[[ "$ADMIN" =~ ^[A-Za-z0-9_-]+$ ]] || bad_value "--admin must be a plain name (letters, digits, - and _)"
[[ "$BUNDLES" == /* ]] || BUNDLES="$PWD/$BUNDLES"

cd "$(dirname "$0")/../.."
SRC="$PWD"
D="$HOME/offserve-test-install"
P=offserve-t
PW="$HOME/.offserve-test/$ADMIN.pw"
SNAP="$HOME/.offserve-test/install-live-snapshot.json"
PORTS=(--project "$P" --gateway-port 18000 --controlplane-port 18080 --prometheus-port 18090
  --grafana-port 18030 --listen 127.0.0.1)
FAILED=0
TMP="$(mktemp -d)"
chmod 700 "$TMP"
KEY_ID=""
LOGGED_IN=0
REPORT="$SRC/reports/install-live-$PART-$(date +%Y%m%d-%H%M%S).txt"
mkdir -p "$SRC/reports"
exec > >(tee "$REPORT") 2>&1

die() {
  echo "error: $1" >&2
  exit 2
}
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
export PLATFORM_URL=https://127.0.0.1:18080 PLATFORM_CA_FILE="$D/certs/ca.crt" XDG_CONFIG_HOME="$TMP/config"
platform() {
  local cli
  read -ra cli <<<"$(sed -n 's/^OFFSERVE_CLI="\(.*\)"$/\1/p' "$D/.env" 2>/dev/null)"
  # No install (no .env): fail, rather than run "$@" itself (platform login would call login()).
  if ((${#cli[@]} == 0)); then
    echo "no CLI: $D/.env has no OFFSERVE_CLI" >&2
    return 1
  fi
  "${cli[@]}" "$@"
}
cleanup() {
  if [[ -n "$KEY_ID" ]]; then platform keys revoke "$KEY_ID" >/dev/null 2>&1 || true; fi
  if ((LOGGED_IN)); then platform logout >/dev/null 2>&1 || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT

# ---- rule 28: your install, as it is ----
snapshot() {
  python3 - "$SRC" <<'EOF'
import json, os, subprocess, sys
from pathlib import Path
import hashlib

def out(*args):
    return subprocess.run(args, capture_output=True, text=True).stdout.split()

def inspect(ids, fmt):
    if not ids:
        return []
    return subprocess.run(["docker", "inspect", "--format", fmt, *ids], capture_output=True, text=True).stdout.splitlines()

repo = Path(sys.argv[1])
fmt = '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.State.Status}} {{index .Config.Labels "offserve.install"}}'
stack = inspect(out("docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=offserve"), fmt)
models = [line for line in inspect(out("docker", "ps", "-aq", "--filter", "label=offserve.managed=true"), fmt)
          if len(line.split()) == 4 or line.split()[4] == "offserve"]
volumes = sorted(v for v in out("docker", "volume", "ls", "--format", "{{.Name}}") if v.startswith("offserve_"))
networks = inspect([n for n in out("docker", "network", "ls", "--format", "{{.Name}}") if n.startswith("offserve_")],
                   "{{.Name}} {{.Id}}")
images = {}
for line in subprocess.run(["docker", "image", "ls", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}"],
                           capture_output=True, text=True).stdout.splitlines():
    ref, image_id = line.split()
    if not ref.endswith(":<none>"):
        images[ref] = image_id
files = {}
for name in ("secrets", "certs", ".env"):
    base = repo / name
    for path in ([base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []):
        if path.is_file():
            st = path.stat()
            files[str(path.relative_to(repo))] = (
                hashlib.sha256(path.read_bytes()).hexdigest() if name == "certs"
                else [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]
            )
print(json.dumps({"stack": sorted(stack), "models": sorted(models), "volumes": volumes,
                  "networks": sorted(networks), "images": images, "files": files}))
EOF
}
compare_snapshot() {
  local now
  now="$(snapshot)"
  python3 - "$SNAP" "$now" <<'EOF'
import json, sys
before, after = json.load(open(sys.argv[1])), json.loads(sys.argv[2])
bad = []
for key in ("stack", "models", "volumes", "networks", "files"):
    if before[key] != after[key]:
        bad.append(key)
moved = [ref for ref, image_id in before["images"].items() if after["images"].get(ref) != image_id]
if moved:
    bad.append("image tags " + ", ".join(moved))
print("unchanged" if not bad else "changed: " + "; ".join(bad))
EOF
}
user_check() { # NAME
  check "rule 28: $1: your install is unchanged (containers, models, volumes, networks, image tags, secrets/, certs/)" \
    unchanged "$(compare_snapshot)"
}

# ---- the test install's own state ----
chat() { # prints the HTTP status of one short chat with the test team's key
  # A new key reaches the gateway within 5 s (its key refresh), so a 401 is retried for 15 s.
  local code tries=0
  while true; do
    code="$(command curl -s -o "$TMP/chat.json" -w '%{http_code}' --max-time 300 --cacert "$D/certs/ca.crt" \
      -H @"$TMP/key-header" -H 'Content-Type: application/json' \
      -d '{"model": "qwen3-0.6b-gguf", "messages": [{"role": "user", "content": "Say hi."}], "max_tokens": 8}' \
      https://localhost:18000/v1/chat/completions || echo 000)"
    if [[ "$code" != 401 ]] || ((++tries > 5)); then break; fi
    sleep 3
  done
  echo "$code"
}
login() {
  platform login "$ADMIN" --password-stdin <"$PW" >/dev/null && LOGGED_IN=1
}
# ".env settings" rule 7: .env kept line for line (only OFFSERVE_VERSION changes), and the running
# services use the settings in it.
settings_checks() { # LABEL
  check "settings rule 7: $1: .env holds the same lines (version aside)" \
    "$ENV_BEFORE" "$(grep -v '^OFFSERVE_VERSION=' "$D/.env")"
  check "settings rule 7: $1: the gateway runs with GATEWAY_READ_TIMEOUT=150 from .env" yes \
    "$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' \
      "$(docker ps -q --filter label=com.docker.compose.project=$P --filter label=com.docker.compose.service=gateway)" 2>/dev/null |
      grep -qx 'GATEWAY_READ_TIMEOUT=150' && echo yes || echo no)"
  local team="live-burst-$((++SETTINGS_TEAMS))"
  platform teams create "$team" >/dev/null 2>&1 || true
  has "settings rule 7: $1: a new team gets the default burst 33 from .env" \
    "$(platform teams list 2>&1)" "^$team +33 "
}
SETTINGS_TEAMS=0

data_checks() { # LABEL
  if login; then pass "$1: $ADMIN can log in"; else fail "$1: $ADMIN can log in"; fi
  has "$1: the audit chain is intact" "$(platform audit verify 2>&1)" '^ok: [0-9]+ entries, chain intact'
  has "$1: the test team is still there" "$(platform teams list 2>&1)" '^live-team '
  check "$1: all three models are registered" 3 "$(platform model list 2>/dev/null | tail -n +2 | grep -c . || true)"
  has "$1: qwen3-0.6b-gguf:1 is ready" "$(platform status 2>&1)" '^qwen3-0\.6b-gguf +1 +[^ ]+ +ready'
  check "$1: the team's API key still works (chat answers 200)" 200 "$(chat)"
}
installed_version() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' "$D/.offserve-install.json" 2>/dev/null || echo none; }
secrets_sum() { (cd "$D" && find secrets certs -type f -exec sha256sum {} + | sort | sha256sum | cut -c1-64); }

if [[ "$PART" == offline ]]; then
  # ---- prerequisites ----
  if ((WIFI_ON)); then
    echo "REHEARSAL: Wi-Fi is not checked"
  elif timeout 10 getent hosts example.com >/dev/null 2>&1; then
    die "the internet is reachable (example.com resolves); turn Wi-Fi OFF for this part"
  fi
  for v in "$OLD" "$NEW"; do
    [[ -f "$BUNDLES/offserve-$v.tar" && -f "$BUNDLES/offserve-$v.verify.sh" ]] ||
      die "missing $BUNDLES/offserve-$v.tar or its verifier; build and sign it first"
  done
  [[ -r "$PW" ]] || die "no password file $PW"
  [[ ! -e "$D" ]] || die "$D already exists; remove it first (it is the test install's folder)"
  head="$(git -C "$SRC" rev-parse HEAD)"
  running="$(docker inspect --format '{{index .Config.Labels "offserve.git-commit"}}' offserve-controlplane-1 2>/dev/null || echo none)"
  [[ "$running" == "$head" ]] ||
    die "your control plane runs commit $running, not $head; run ./dev.sh up first (it must have rule 1's fix)"
  PY="$(UV_OFFLINE=1 uv python find 3.12 2>/dev/null)" || die "no Python 3.12 found (uv python find 3.12)"
  snapshot >"$SNAP"
  chmod 600 "$SNAP"
  echo "Snapshot of your install taken ($SNAP)."

  # ---- rules 7 to 16: install OLD ----
  echo "== install $OLD (this takes a few minutes) =="
  code=0
  bash "$BUNDLES/offserve-$OLD.verify.sh" --install "$D" "${PORTS[@]}" --python "$PY" --admin "$ADMIN" \
    --password-stdin "$BUNDLES/offserve-$OLD.tar" <"$PW" >"$TMP/install.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/install.out"
  check "rule 7: the install verified and ran (exit 0)" 0 "$code"
  has "rule 15: it ends with the setup lines" "$(cat "$TMP/install.out")" "^Installed offserve $OLD in $D \\(project $P\\)"
  lacks "rule 15: dev.sh's developer setup text is not shown" "$(cat "$TMP/install.out")" 'The first time only|platform admin init'
  has "rule 12: it printed the Trivy database's date" "$(cat "$TMP/install.out")" '^Trivy database: [0-9]{4}-[0-9]{2}-[0-9]{2}'
  check "rule 11: the install's version is $OLD" "$OLD" "$(installed_version)"
  check "rule 11: secrets/ is 700 and its files 600" "700 600" \
    "$(stat -c %a "$D/secrets") $(find "$D/secrets" -type f -printf '%m\n' | sort -u | tr '\n' ' ' | sed 's/ $//')"
  check "rule 27: the test install has its own CA, not yours" yes \
    "$([[ "$(sha256sum <"$D/certs/ca.crt")" != "$(sha256sum <"$SRC/certs/ca.crt")" ]] && echo yes || echo no)"
  check "rule 27: its five services run as project offserve-t" 5 \
    "$(docker ps -q --filter label=com.docker.compose.project=$P | wc -l)"
  model="$(docker ps -q --filter label=offserve.install=$P --filter label=offserve.managed=true)"
  check "rule 2: its model container is offserve-t-model-qwen3-0.6b-gguf-1" "/offserve-t-model-qwen3-0.6b-gguf-1" \
    "$(docker inspect --format '{{.Name}}' $model 2>/dev/null || echo none)"
  check "rule 27: ... on offserve-t_models only" "offserve-t_models" \
    "$(docker inspect --format '{{range $n, $_ := .NetworkSettings.Networks}}{{$n}} {{end}}' $model 2>/dev/null | xargs)"
  check "rule 27: its gateway listens on 127.0.0.1:18000 only" "127.0.0.1:18000->8000/tcp" \
    "$(docker ps --filter label=com.docker.compose.project=$P --filter label=com.docker.compose.service=gateway --format '{{.Ports}}')"
  user_check "after the install"

  # ---- rule 29: a team, a key, a chat ----
  if login; then pass "rule 14: $ADMIN (the first admin) can log in"; else fail "rule 14: $ADMIN can log in"; fi
  platform teams create live-team >/dev/null 2>&1 || true
  # The key goes straight into a header file (mode 600, deleted at the end); never printed.
  KEY="$(platform keys create --team live-team 2>"$TMP/key.err" || true)"
  KEY_ID="$(sed -n 's/^id: *//p' "$TMP/key.err")"
  printf 'Authorization: Bearer %s\n' "$KEY" >"$TMP/key-header"
  unset KEY
  data_checks "after the install"
  BEFORE_SECRETS="$(secrets_sum)"

  # ".env settings" rule 7 (Phase 7): settings a site wrote in .env survive the upgrade, the
  # rollback and the second upgrade, and the new version uses them.
  printf '%s\n' "CONTROLPLANE_DEFAULT_BURST=33" "GATEWAY_READ_TIMEOUT=150" >>"$D/.env"
  ENV_BEFORE="$(grep -v '^OFFSERVE_VERSION=' "$D/.env")"

  # ---- rules 17 to 22: upgrade to NEW ----
  echo "== upgrade to $NEW =="
  code=0
  bash "$BUNDLES/offserve-$NEW.verify.sh" --install "$D" --admin "$ADMIN" --password-stdin \
    "$BUNDLES/offserve-$NEW.tar" <"$PW" >"$TMP/upgrade.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/upgrade.out"
  check "rule 20: the upgrade ran (exit 0)" 0 "$code"
  lacks "rule 15: ... nor during the upgrade" "$(cat "$TMP/upgrade.out")" 'The first time only|platform admin init'
  has "rule 22: it says what was kept" "$(cat "$TMP/upgrade.out")" "^Upgraded offserve $OLD -> $NEW"
  check "rule 20: the install's version is $NEW" "$NEW" "$(installed_version)"
  check "rule 20: .env names the new images" "OFFSERVE_VERSION=$NEW" "$(grep '^OFFSERVE_VERSION=' "$D/.env")"
  check "rule 20: secrets/ and certs/ (the CA too) are unchanged" "$BEFORE_SECRETS" "$(secrets_sum)"
  backup="$(ls -d "$D"/backups/"$OLD"-* 2>/dev/null | head -n 1)"
  check "rule 19: a backup folder (700) with the database dump (600)" "700 600" \
    "$(stat -c %a "$backup" 2>/dev/null) $(stat -c %a "$backup/db.dump" 2>/dev/null)"
  check "rule 20: the containers run the $NEW images" "offserve-gateway:$NEW" \
    "$(docker inspect --format '{{.Config.Image}}' "$(docker ps -q --filter label=com.docker.compose.project=$P --filter label=com.docker.compose.service=gateway)" 2>/dev/null)"
  data_checks "after the upgrade"
  user_check "after the upgrade"
  settings_checks "after the upgrade"

  # ---- rule 23: roll back, then upgrade again ----
  echo "== rollback to $OLD =="
  code=0
  "$D/deploy/install/install.sh" rollback "$D" --admin "$ADMIN" --password-stdin <"$PW" >"$TMP/rollback.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/rollback.out"
  check "rule 23: the rollback ran (exit 0)" 0 "$code"
  has "rule 23: it waited until the model ready before the upgrade was ready again" \
    "$(cat "$TMP/rollback.out")" '^Ready again: qwen3-0\.6b-gguf:1$'
  check "rule 23: the install's version is $OLD again" "$OLD" "$(installed_version)"
  check "rule 23: the containers run the $OLD images" "offserve-gateway:$OLD" \
    "$(docker inspect --format '{{.Config.Image}}' "$(docker ps -q --filter label=com.docker.compose.project=$P --filter label=com.docker.compose.service=gateway)" 2>/dev/null)"
  LOGGED_IN=0
  data_checks "after the rollback"
  check "settings rule 7: after the rollback, .env holds the same lines (version aside)" \
    "$ENV_BEFORE" "$(grep -v '^OFFSERVE_VERSION=' "$D/.env")"
  echo "== upgrade to $NEW again =="
  code=0
  bash "$BUNDLES/offserve-$NEW.verify.sh" --install "$D" --admin "$ADMIN" --password-stdin \
    "$BUNDLES/offserve-$NEW.tar" <"$PW" >"$TMP/upgrade2.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/upgrade2.out"
  check "rule 20: the second upgrade ran (exit 0)" 0 "$code"
  LOGGED_IN=0
  data_checks "after the second upgrade"
  settings_checks "after the second upgrade"

  # ---- the end of the offline part ----
  if [[ -n "$KEY_ID" ]] && platform keys revoke "$KEY_ID" >/dev/null 2>&1; then
    pass "the test team's key is revoked"
    KEY_ID=""
  else
    fail "the test team's key is revoked"
  fi
  user_check "at the end of the offline part"
else
  [[ -f "$SNAP" ]] || die "no snapshot ($SNAP); run the offline part first"
  [[ -d "$D" ]] || die "no test install in $D"
  NEW="$(installed_version)" # rule 2: the version the offline part ended on
  # zero-outbound.sh needs qwen3-0.6b-gguf:2 and :3 registered and stopped; a fresh install only
  # registers them. Each is deployed once and undeployed, if free memory allows (1.5 GiB). If this
  # stops, so does the finish part: the test install is kept, for a look and a rerun.
  echo "== get the test install ready for the zero-outbound test =="
  login || die "$ADMIN cannot log in to the test install"
  code=0
  tests/e2e/install-live-prepare.sh stopped "$D" qwen3-0.6b-gguf:2 qwen3-0.6b-gguf:3 || code=$?
  if ((code == 0)); then
    tests/e2e/install-live-prepare.sh memory "the zero-outbound test" || code=$?
  fi
  if ((code)); then
    echo "install-live finish: stopped before the zero-outbound test; the test install is kept in $D (report: $REPORT)"
    exit "$code"
  fi
  echo "== zero-outbound test against $P (10 minutes) =="
  code=0
  tests/e2e/zero-outbound.sh --dir "$D" --user "$ADMIN" >"$TMP/zero.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/zero.out"
  check "rule 30: the zero-outbound test passes against the test install (exit 0)" 0 "$code"

  echo "== uninstall (data kept) =="
  code=0
  "$D/deploy/install/install.sh" uninstall "$D" >"$TMP/uninstall.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/uninstall.out"
  check "rule 24: uninstall ran (exit 0)" 0 "$code"
  check "rule 24: no container of offserve-t is left (models included)" "0 0" \
    "$(docker ps -aq --filter label=com.docker.compose.project=$P | wc -l) $(docker ps -aq --filter label=offserve.install=$P | wc -l)"
  check "rule 24: its volumes and folder are kept" "yes yes" \
    "$(docker volume ls -q | grep -q "^${P}_pgdata$" && echo yes || echo no) $([[ -d "$D" ]] && echo yes || echo no)"
  echo "== uninstall --purge =="
  code=0
  "$D/deploy/install/install.sh" uninstall "$D" --purge --yes "$P" >"$TMP/purge.out" 2>&1 || code=$?
  sed 's/^/  | /' "$TMP/purge.out"
  check "rule 25: purge ran (exit 0)" 0 "$code"
  check "rule 25: no volume, network or folder of offserve-t is left" "0 0 no" \
    "$(docker volume ls -q | grep -c "^${P}_" || true) $(docker network ls --format '{{.Name}}' | grep -c "^${P}_" || true) $([[ -e "$D" ]] && echo yes || echo no)"
  check "rule 25: the images are still here (offserve-gateway:$NEW)" yes \
    "$(docker image inspect "offserve-gateway:$NEW" >/dev/null 2>&1 && echo yes || echo no)"
  user_check "at the end"
  ((FAILED)) || rm -f "$SNAP"
fi

REHEARSAL=""
((WIFI_ON)) && REHEARSAL=" (rehearsal, Wi-Fi on)"
if ((FAILED)); then
  echo "install-live $PART: FAILED (report: $REPORT)$REHEARSAL"
  exit 1
fi
echo "install-live $PART: all checks passed (report: $REPORT)$REHEARSAL"
