#!/usr/bin/env bash
# Checks the installer (Phase 6 step 4) offline, without a Docker daemon or the internet:
#   - rules 3 to 5: what Compose makes of deploy/compose/compose.yaml for install `offserve` (your
#     dev install: names, images and ports exactly as before) and for another project
#     (`docker compose config` only reads the file; it needs no daemon);
#   - rule 6: ./dev.sh uses the project from .env, and `down` removes only that install's models;
#   - rules 7, 9, 10, 17, 26: the installer's refusals, with a stand-in `docker` on PATH. Each
#     refusal must come before any change: no folder made, nothing loaded, run or started.
# Installing, upgrading, rolling back and uninstalling for real are checked by install-live.sh.
set -euo pipefail

cd "$(dirname "$0")/../.."
SRC="$PWD"
FAILED=0
TMP="$(mktemp -d)"
trap 'chmod -R u+rwX "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT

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
REAL_DOCKER="$(command -v docker || true)"

# ---- rules 3 to 5: Compose's view of the stack ----
# cfg ENV_LINES...: the compose file as Compose resolves it, as JSON, for these .env lines.
cfg() {
  printf '%s\n' "MODELS_DIR=/srv/models" "DOCKER_GID=999" "$@" >"$TMP/cfg.env"
  local project
  project="$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "$TMP/cfg.env")"
  "$REAL_DOCKER" compose -p "${project:-offserve}" -f deploy/compose/compose.yaml \
    --env-file "$TMP/cfg.env" config --format json 2>/dev/null || echo '{}'
}
# q JSON EXPR: evaluate a Python expression on the config `c`.
q() { python3 -c 'import json, sys; c = json.loads(sys.argv[1]); print(eval(sys.argv[2]))' "$1" "$2" 2>&1; }
PORTS='{s: sorted((p.get("host_ip", ""), p["published"], p["target"]) for p in c["services"][s].get("ports", [])) for s in ("gateway", "controlplane", "prometheus", "grafana")}'
if [[ -z "$REAL_DOCKER" ]]; then
  fail "rules 3 to 5: docker compose is needed for these checks"
else
  DEV="$(cfg)"
  check "rule 3: your install keeps its network names" \
    "['offserve_backend', 'offserve_default', 'offserve_models']" \
    "$(q "$DEV" 'sorted(n["name"] for n in c["networks"].values())')"
  check "rule 1: your control plane is install offserve and starts models on offserve_models" \
    "('offserve', 'offserve_models')" \
    "$(q "$DEV" '(c["services"]["controlplane"]["environment"]["CONTROLPLANE_INSTALL_ID"], c["services"]["controlplane"]["environment"]["CONTROLPLANE_DOCKER_NETWORK"])')"
  check "rule 4: your install keeps using the :latest images that ./dev.sh up builds" \
    "['offserve-controlplane:latest', 'offserve-gateway:latest', 'offserve-migrate:latest']" \
    "$(q "$DEV" 'sorted(c["services"][s]["image"] for s in ("gateway", "controlplane", "migrate"))')"
  check "rule 5: your install keeps its ports (gateway on all interfaces, the rest on 127.0.0.1)" \
    "{'gateway': [('', '8000', 8000)], 'controlplane': [('127.0.0.1', '8080', 8080)], 'prometheus': [('127.0.0.1', '9090', 9090)], 'grafana': [('127.0.0.1', '3000', 3000)]}" \
    "$(q "$DEV" "$PORTS")"
  TEST="$(cfg COMPOSE_PROJECT_NAME=offserve-t OFFSERVE_VERSION=1.0.0-rc.2 GATEWAY_PORT=18000 \
    GATEWAY_LISTEN=127.0.0.1 CONTROLPLANE_PORT=18080 PROMETHEUS_PORT=18090 GRAFANA_PORT=18030)"
  check "rule 3: another project gets its own networks" \
    "['offserve-t_backend', 'offserve-t_default', 'offserve-t_models']" \
    "$(q "$TEST" 'sorted(n["name"] for n in c["networks"].values())')"
  check "rule 3: ... and its own volumes" yes \
    "$(q "$TEST" '"yes" if c["volumes"] and all(v["name"].startswith("offserve-t_") for v in c["volumes"].values()) else c["volumes"]')"
  check "rule 1: its control plane is install offserve-t, starting models on offserve-t_models" \
    "('offserve-t', 'offserve-t_models')" \
    "$(q "$TEST" '(c["services"]["controlplane"]["environment"]["CONTROLPLANE_INSTALL_ID"], c["services"]["controlplane"]["environment"]["CONTROLPLANE_DOCKER_NETWORK"])')"
  check "rule 4: an install uses only its bundle's version tags" \
    "['offserve-controlplane:1.0.0-rc.2', 'offserve-gateway:1.0.0-rc.2', 'offserve-migrate:1.0.0-rc.2']" \
    "$(q "$TEST" 'sorted(c["services"][s]["image"] for s in ("gateway", "controlplane", "migrate"))')"
  check "rule 5: the test install's ports, all on 127.0.0.1" \
    "{'gateway': [('127.0.0.1', '18000', 8000)], 'controlplane': [('127.0.0.1', '18080', 8080)], 'prometheus': [('127.0.0.1', '18090', 9090)], 'grafana': [('127.0.0.1', '18030', 3000)]}" \
    "$(q "$TEST" "$PORTS")"
  check "rule 3: no container name is fixed (Compose names them after the project)" "[]" \
    "$(q "$TEST" '[s for s in c["services"] if "container_name" in c["services"][s]]')"
fi

# ---- the stand-in docker ----
LOG="$TMP/docker.log"
mkdir -p "$TMP/bin"
cat >"$TMP/bin/docker" <<'EOF'
#!/usr/bin/env python3
"""Answers the questions the installer and dev.sh ask; logs every call (one JSON list a line).
FAKE_* variables say what this machine has."""
import json, os, sys

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
env = os.environ.get
in_use = [p for p in env("FAKE_PROJECTS", "").split(",") if p]
joined = " ".join(args)
if args[:1] == ["version"] or args[:1] == ["info"]:
    sys.exit(1 if env("FAKE_DOCKER_DOWN") else 0)
if args[:2] == ["compose", "version"]:
    if env("FAKE_NO_COMPOSE"):
        print("docker: 'compose' is not a docker command.", file=sys.stderr)
        sys.exit(1)
    print(f"Docker Compose version {env('FAKE_COMPOSE_VERSION', 'v2.40.0')}")
elif args[:1] == ["ps"]:
    if "{{.Ports}}" in joined:
        print(env("FAKE_PORTS", ""))
    elif "offserve.install" in joined and "--format" in args:
        print(env("FAKE_MODELS", "").replace(";", "\n"))
    else:
        for project in in_use:
            if f"com.docker.compose.project={project}" in joined or f"offserve.install={project}" in joined:
                print(f"c0ffee{abs(hash(project)) % 1000:03d}")
elif args[:2] in (["volume", "ls"], ["network", "ls"]):
    for project in in_use:
        print(f"{project}_{'pgdata' if args[0] == 'volume' else 'backend'}")
elif args[:2] == ["image", "inspect"]:
    images = json.load(open(env("FAKE_IMAGES"))) if env("FAKE_IMAGES") else {}
    ref = args[-1]
    if ref not in images:
        print(f"Error: No such image: {ref}", file=sys.stderr)
        sys.exit(1)
    print(images[ref])
elif args[:1] == ["run"] and "stat" in args:
    print("999")
EOF
chmod +x "$TMP/bin/docker"
printf '#!/bin/sh\necho 3.12\n' >"$TMP/bin/python-3.12"
printf '#!/bin/sh\necho 3.11\n' >"$TMP/bin/python-3.11"
chmod +x "$TMP/bin/python-3.12" "$TMP/bin/python-3.11"
calls() { wc -l <"$LOG"; }
# changed_calls: the logged calls that would change something (anything but questions).
changed_calls() {
  python3 - "$LOG" <<'EOF'
import json, sys
asks = (["version"], ["info"], ["compose", "version"], ["ps"], ["volume", "ls"], ["network", "ls"],
        ["image", "inspect"])
for line in open(sys.argv[1]):
    args = json.loads(line)
    if not any(args[: len(a)] == a for a in asks) and not (args[:1] == ["run"] and "stat" in args):
        print(" ".join(args)[:80])
EOF
}

# ---- rule 6: dev.sh follows .env's project ----
R="$TMP/repo"
mkdir -p "$R"
cp "$SRC/dev.sh" "$R/"
mkdir -p "$R/deploy/compose" && cp "$SRC/deploy/compose/compose.yaml" "$R/deploy/compose/"
# devsh ENV_LINES... -- ARGS...: run ./dev.sh ARGS with this .env and the stand-in; OUTPUT, CODE.
devsh() {
  local lines=()
  while [[ "$1" != -- ]]; do lines+=("$1"); shift; done
  shift
  printf '%s\n' "MODELS_DIR=$TMP/models" "${lines[@]}" >"$R/.env"
  : >"$LOG"
  CODE=0
  OUTPUT="$(cd "$R" && PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" ./dev.sh "$@" 2>&1)" || CODE=$?
}
export FAKE_MODELS="aaa offserve-t;bbb offserve;ccc "
devsh COMPOSE_PROJECT_NAME=offserve-t -- down
check "rule 6: ./dev.sh down runs (exit 0)" 0 "$CODE"
has "rule 6: compose runs as project offserve-t" "$(cat "$LOG")" '"compose", "-p", "offserve-t"'
lacks "rule 6: ... and never as project offserve" "$(cat "$LOG")" '"-p", "offserve"(,|\])'
check "rule 6: down removes only offserve-t's model containers" '["rm", "-f", "aaa"]' \
  "$(grep '"rm"' "$LOG" || echo none)"
devsh -- down
check "rule 6: with no project in .env, down removes install offserve's models (labelled or from before the label)" \
  '["rm", "-f", "bbb", "ccc"]' "$(grep '"rm"' "$LOG" || echo none)"
has "rule 6: with no project in .env, compose runs as project offserve (as before)" "$(cat "$LOG")" '"compose", "-p", "offserve"(,|\])'
unset FAKE_MODELS

# ---- a verified bundle, unpacked, as the verifier hands it to the installer ----
T="$TMP/unpacked/offserve-9.9.9"
mkdir -p "$T/repo/deploy/install" "$T/models/m" "$T/bin" "$T/images" "$T/trivy"
cp "$SRC/deploy/install/install.sh" "$SRC/deploy/install/install.py" "$T/repo/deploy/install/" 2>/dev/null || true
cp "$SRC/dev.sh" "$T/repo/"
printf 'weights\n' >"$T/models/m/one.gguf"
printf '#!/bin/sh\n' >"$T/bin/platform"
: >"$T/images/images.tar.gz"
write_bundle() { # VERSION
  cat >"$T/bundle.json" <<EOF
{"version": "$1",
 "images": [
  {"ref": "example/db:1", "id": "sha256:aaaa", "own": false, "archive": "images/images.tar.gz"},
  {"ref": "offserve-gateway:$1", "id": "sha256:bbbb", "own": true, "archive": "images/images.tar.gz"}],
 "trivy": {"included": false, "image": null, "digest": null, "db_updated_at": null}}
EOF
  printf '[{"name": "m", "version": 1, "file": "m/one.gguf", "size": 8, "sha256": "%s", "license": "apache-2.0"}]\n' \
    "$(sha256sum "$T/models/m/one.gguf" | cut -d' ' -f1)" >"$T/models/models.json"
}
write_bundle 9.9.9
printf '{"example/db:1": "sha256:aaaa"}\n' >"$TMP/images-ok.json"
printf '{"example/db:1": "sha256:aaaa", "offserve-gateway:9.9.9": "sha256:0ther"}\n' >"$TMP/images-clash.json"
D="$TMP/install"
# installer ARGS...: runs the bundle's installer as the verifier does; OUTPUT, CODE.
installer() {
  : >"$LOG"
  CODE=0
  OUTPUT="$(PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" FAKE_IMAGES="${FAKE_IMAGES:-$TMP/images-ok.json}" \
    bash "$T/repo/deploy/install/install.sh" "$@" 2>&1 </dev/null)" || CODE=$?
}
GOOD=(--project offserve-t --gateway-port 18000 --controlplane-port 18080 --prometheus-port 18090
  --grafana-port 18030 --listen 127.0.0.1 --python "$TMP/bin/python-3.12" --admin claude-temp8
  --password-stdin --deploy m:1)
# refused NAME PATTERN ARGS...: the installer exits 2 with a message matching PATTERN, and
# changes nothing: no install folder, no change through docker.
refused() {
  local name="$1" pattern="$2"
  shift 2
  installer "$@"
  check "$name: refused (exit 2)" 2 "$CODE"
  has "$name: the message says why" "$OUTPUT" "$pattern"
  check "$name: nothing changed (no folder; docker only asked questions)" "no|" \
    "$([[ -e "$D" ]] && echo yes || echo no)|$(changed_calls | tr '\n' ' ')"
}

# rule 9: the prechecks
refused "rule 9: a bad project name" "project" install --bundle "$T" --dir "$D" "${GOOD[@]}" --project 'Bad Name'
refused "rule 9: two services on one port" "port" install --bundle "$T" --dir "$D" "${GOOD[@]}" --grafana-port 18000
refused "rule 14: --password-stdin without --admin" "--admin" install --bundle "$T" --dir "$D" \
  --project offserve-t --python "$TMP/bin/python-3.12" --password-stdin
refused "rule 14: --deploy of a model not in the bundle" "not in the bundle" install --bundle "$T" \
  --dir "$D" "${GOOD[@]}" --deploy other:1
refused "rule 14: --deploy with --no-deploy" "deploy" install --bundle "$T" --dir "$D" "${GOOD[@]}" \
  --deploy m:1 --no-deploy
mkdir -p "$D" && printf 'mine\n' >"$D/notes.txt"
installer install --bundle "$T" --dir "$D" "${GOOD[@]}"
check "rule 9: a folder that is not empty is refused (exit 2)" 2 "$CODE"
has "rule 9: ... the message says it is not empty" "$OUTPUT" "not empty"
check "rule 9: ... and the folder is left as it was" "notes.txt" "$(ls -A "$D")"
rm -rf "$D"
FAKE_DOCKER_DOWN=1 refused "rule 9: Docker not running" "Docker" install --bundle "$T" --dir "$D" "${GOOD[@]}"
FAKE_PROJECTS=offserve-t refused "rule 9: a project already in use" "offserve-t.*in use" \
  install --bundle "$T" --dir "$D" "${GOOD[@]}"
FAKE_PROJECTS=offserve refused "rule 9: project offserve when your dev install runs" "offserve.*in use" \
  install --bundle "$T" --dir "$D" "${GOOD[@]}" --project offserve
FAKE_PORTS="127.0.0.1:18080->8080/tcp" refused "rule 9: a port Docker already publishes" "18080" \
  install --bundle "$T" --dir "$D" "${GOOD[@]}"
# (SO_REUSEADDR, so a run straight after another, whose connections on 18030 are still closing, works.)
python3 -c 'import socket, time; s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 18030)); s.listen(); time.sleep(30)' &
LISTENER=$!
sleep 0.5
refused "rule 9: a port another program listens on" "18030" install --bundle "$T" --dir "$D" "${GOOD[@]}"
kill "$LISTENER" 2>/dev/null || true
wait "$LISTENER" 2>/dev/null || true
refused "rule 9: no Python 3.12 for the CLI" "3\.12" install --bundle "$T" --dir "$D" "${GOOD[@]}" \
  --python "$TMP/bin/python-3.11"
# rule 9 (bug fix): a port whose last connections are still closing (TIME_WAIT, about a minute,
# for example just after another install was removed) is free: Docker can listen on it. Here
# 18030 had one connection, closed first by its server, which (like Docker's port proxy) set
# SO_REUSEADDR; the next check (Python) stops it.
python3 -c '
import socket
server = socket.socket(); server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", 18030)); server.listen()
client = socket.create_connection(("127.0.0.1", 18030))
conn, _ = server.accept(); conn.close(); client.recv(1); client.close(); server.close()'
refused "rule 9: a port just freed (connections still closing) counts as free" "3\.12" \
  install --bundle "$T" --dir "$D" "${GOOD[@]}" --python "$TMP/bin/python-3.11"
# rule 9 (bug fix): "Compose v2" means the docker compose plugin, version 2 or newer (this
# machine has v5.8.1); only its absence or a version before 2 is refused.
FAKE_COMPOSE_VERSION=v5.8.1 refused "rule 9: Compose v5.8.1 passes the Docker check (the next check, Python, stops it)" \
  "3\.12" install --bundle "$T" --dir "$D" "${GOOD[@]}" --python "$TMP/bin/python-3.11"
FAKE_COMPOSE_VERSION=2.40.0 refused "rule 9: a version without the v passes the Docker check too" \
  "3\.12" install --bundle "$T" --dir "$D" "${GOOD[@]}" --python "$TMP/bin/python-3.11"
FAKE_NO_COMPOSE=1 refused "rule 9: no docker compose plugin" "Compose v2" install --bundle "$T" --dir "$D" "${GOOD[@]}"
FAKE_COMPOSE_VERSION=v1.29.2 refused "rule 9: Compose older than v2" "Compose v2" install --bundle "$T" --dir "$D" "${GOOD[@]}"
# rule 10: a tag here that names another image stops the install before anything is loaded.
FAKE_IMAGES="$TMP/images-clash.json" refused "rule 10: a tag here pointing to a different image" \
  "offserve-gateway:9\.9\.9" install --bundle "$T" --dir "$D" "${GOOD[@]}"
has "rule 10: ... the message says nothing was loaded" "$OUTPUT" "nothing (was|is) loaded|loaded nothing"

# rule 17: upgrades
mkdir -p "$D"
state() { # VERSION PROJECT
  printf '{"project": "%s", "version": "%s", "ports": {"gateway": 18000, "controlplane": 18080, "prometheus": 18090, "grafana": 18030}, "listen": "127.0.0.1", "python": "%s", "program_files": [], "history": []}\n' \
    "$2" "$1" "$TMP/bin/python-3.12" >"$D/.offserve-install.json"
}
upgrade_refused() { # NAME PATTERN ARGS...
  local name="$1" pattern="$2" before
  shift 2
  before="$(cat "$D/.offserve-install.json")"
  installer install --bundle "$T" --dir "$D" "$@"
  check "$name: refused (exit 2)" 2 "$CODE"
  has "$name: the message says why" "$OUTPUT" "$pattern"
  check "$name: nothing changed (state file kept; docker only asked questions)" "same|" \
    "$([[ "$(cat "$D/.offserve-install.json")" == "$before" ]] && echo same || echo changed)|$(changed_calls | tr '\n' ' ')"
}
state 9.9.9 offserve-t
upgrade_refused "rule 17: the same version" "already" --admin claude-temp8 --password-stdin
state 9.9.10 offserve-t
upgrade_refused "rule 17: an older version (9.9.9 < 9.9.10)" "older" --admin claude-temp8 --password-stdin
write_bundle 1.0.0-rc.2
state 1.0.0-rc.10 offserve-t
upgrade_refused "rule 17: SemVer order (1.0.0-rc.2 < 1.0.0-rc.10)" "older" --admin claude-temp8 --password-stdin
write_bundle 1.0.0
state 1.0.0-rc.3 offserve-t
upgrade_refused "rule 17: another --project than the install's" "offserve-t" --project other --admin claude-temp8 --password-stdin
upgrade_refused "rule 17: another port than the install's" "port" --gateway-port 19000 --admin claude-temp8 --password-stdin
upgrade_refused "rule 18: a newer version, but the install is not running and healthy" "healthy" \
  --admin claude-temp8 --password-stdin
rm -rf "$D"

# rules 23 and 26: rollback and uninstall need an install made by the installer.
mkdir -p "$TMP/devrepo" && cp "$SRC/dev.sh" "$TMP/devrepo/" && printf 'x\n' >"$TMP/devrepo/.env"
for action in uninstall "uninstall --purge --yes offserve" rollback; do
  # shellcheck disable=SC2086  # the action's words
  installer $action "$TMP/devrepo"
  check "rule 26: $action of a folder the installer did not make is refused (exit 2)" 2 "$CODE"
  has "rule 26: ... the message says it is not an install" "$OUTPUT" "not an offserve install"
  check "rule 26: ... and nothing changed" ".env dev.sh|" "$(LC_ALL=C ls -A "$TMP/devrepo" | tr '\n' ' ' | sed 's/ $//')|$(changed_calls | tr '\n' ' ')"
done
mkdir -p "$D"
state 9.9.9 offserve-t
installer uninstall "$D" --purge --yes other
check "rule 25: --purge with the wrong project name is refused (exit 2)" 2 "$CODE"
check "rule 25: ... and nothing changed" "yes|" "$([[ -f "$D/.offserve-install.json" ]] && echo yes || echo no)|$(changed_calls | tr '\n' ' ')"
installer rollback "$D" --admin claude-temp8 --password-stdin
check "rule 23: rollback with no upgrade to undo is refused (exit 2)" 2 "$CODE"
has "rule 23: ... the message says there is no backup" "$OUTPUT" "no (earlier )?upgrade|no backup"
rm -rf "$D"

# ---- rule 23 (amended): a rollback waits for the models that were ready before the upgrade ----
# A stand-in install folder that an upgrade from 9.9.9 to 9.9.10 left behind: its dev.sh and CLI
# are stand-ins, and a small HTTPS server with a test CA answers its four health checks.
RB="$TMP/rollback"
# (Python 3.13 and newer check certificates strictly, so the test CA has the usual extensions.)
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=test-ca \
  -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign,cRLSign -keyout "$TMP/rb-ca.key" -out "$TMP/rb-ca.crt" 2>/dev/null
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj /CN=localhost \
  -keyout "$TMP/rb-tls.key" -out "$TMP/rb-tls.csr" 2>/dev/null
openssl x509 -req -in "$TMP/rb-tls.csr" -CA "$TMP/rb-ca.crt" -CAkey "$TMP/rb-ca.key" -CAcreateserial -days 1 \
  -extfile <(printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nauthorityKeyIdentifier=keyid\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n') \
  -out "$TMP/rb-tls.crt" 2>/dev/null
python3 - "$TMP/rb-tls.crt" "$TMP/rb-tls.key" <<'EOF' &
import http.server, ssl, sys, threading
class Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *args): pass
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(sys.argv[1], sys.argv[2])
servers = [http.server.ThreadingHTTPServer(("127.0.0.1", port), Ok) for port in (18100, 18101, 18102, 18103)]
for server in servers:
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
threading.Event().wait(600)
EOF
HEALTH=$!
# make_rollback_folder: a fresh copy of the folder (a rollback changes it).
make_rollback_folder() {
  chmod -R u+rwX "$RB" 2>/dev/null || true
  rm -rf "$RB"
  mkdir -p "$RB/bin" "$RB/certs" "$RB/backups/9.9.9-x"
  printf '#!/bin/sh\nexit 0\n' >"$RB/dev.sh"
  cat >"$RB/bin/platform" <<'EOF'
#!/usr/bin/env python3
"""Stand-in CLI: login works, the audit chain is intact, and `status` shows m:1 ready from the
FAKE_READY_AFTER-th call on (never, if 0)."""
import os, sys
args = sys.argv[1:]
if args[:2] == ["audit", "verify"]:
    print("ok: 5 entries, chain intact, last hash abc")
elif args[:1] == ["status"]:
    counter = os.environ["FAKE_STATUS_COUNT"]
    calls = int(open(counter).read() or 0) + 1 if os.path.exists(counter) else 1
    open(counter, "w").write(str(calls))
    after = int(os.environ.get("FAKE_READY_AFTER", "1"))
    state = "ready" if after and calls >= after else "starting"
    print("MODEL VERSION ENGINE STATE")
    print(f"m 1 llama.cpp {state}")
EOF
  chmod +x "$RB/dev.sh" "$RB/bin/platform"
  cp "$TMP/rb-ca.crt" "$RB/certs/ca.crt"
  printf 'COMPOSE_PROJECT_NAME=offserve-t\nOFFSERVE_VERSION=9.9.10\n' >"$RB/.env"
  local ports='{"gateway": 18100, "controlplane": 18101, "prometheus": 18102, "grafana": 18103}'
  local common='"project": "offserve-t", "ports": '"$ports"', "python": "python3", "program_files": ["dev.sh", "bin/platform"], "status": "installed"'
  printf '{"version": "9.9.9", %s, "history": []}\n' "$common" >"$RB/backups/9.9.9-x/.offserve-install.json"
  printf 'COMPOSE_PROJECT_NAME=offserve-t\nOFFSERVE_VERSION=9.9.9\nCONTROLPLANE_GPU_MEMORY_GB=24\nGATEWAY_READ_TIMEOUT=300\n' >"$RB/backups/9.9.9-x/.env"
  printf 'dump\n' >"$RB/backups/9.9.9-x/db.dump"
  tar -cf "$RB/backups/9.9.9-x/program.tar" -C "$RB" dev.sh bin/platform
  printf '{"version": "9.9.10", "previous_version": "9.9.9", "last_backup": "%s", "ready_before": ["m:1"], %s, "history": []}\n' \
    "$RB/backups/9.9.9-x" "$common" >"$RB/.offserve-install.json"
  rm -f "$TMP/status-count"
}
# rollback_run ARGS...: install.sh rollback RB ARGS (password "pw" on stdin); OUTPUT, CODE.
rollback_run() {
  : >"$LOG"
  CODE=0
  OUTPUT="$(PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" FAKE_STATUS_COUNT="$TMP/status-count" \
    bash "$T/repo/deploy/install/install.sh" rollback "$RB" "$@" 2>&1 <<<"pw")" || CODE=$?
}
make_rollback_folder
FAKE_READY_AFTER=2 rollback_run --admin claude-temp8 --password-stdin
check "rule 23: a rollback whose model comes back ends well (exit 0)" 0 "$CODE"
check "settings rule 7: a rollback restores the .env from before the upgrade, settings included" \
  "$(cat "$RB/backups/9.9.9-x/.env")" "$(cat "$RB/.env")"
has "rule 23: ... after waiting for the model that was ready before the upgrade" "$OUTPUT" '^Ready again: m:1$'
check "rule 23: ... and says \"Rolled back\" only after that" "Ready again: m:1|Rolled back" \
  "$(grep -E '^(Ready again|Rolled back)' <<<"$OUTPUT" | sed 's/^\(Rolled back\).*/\1/' | paste -sd'|')"
check "rule 23: ... it asked for the status more than once (it waited)" yes \
  "$([[ "$(cat "$TMP/status-count" 2>/dev/null || echo 0)" -ge 2 ]] && echo yes || echo no)"
make_rollback_folder
FAKE_READY_AFTER=0 OFFSERVE_READY_MINUTES=0.05 rollback_run --admin claude-temp8 --password-stdin
check "rule 23: a model that is not ready in time fails the rollback (exit 1)" 1 "$CODE"
has "rule 23: ... the message names the model" "$OUTPUT" 'not ready.*m:1'
lacks "rule 23: ... and it never says \"Rolled back\"" "$OUTPUT" '^Rolled back'
make_rollback_folder
FAKE_READY_AFTER=0 rollback_run
check "rule 23: a rollback without --admin ends (exit 0)" 0 "$CODE"
has "rule 23: ... and says clearly that the models were not checked" "$OUTPUT" '[Mm]odels were not checked'
kill "$HEALTH" 2>/dev/null || true
wait "$HEALTH" 2>/dev/null || true

# ---- rule 7: the verifier installs only a bundle that passed every check ----
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$TMP/sign.key" 2>/dev/null
openssl pkey -in "$TMP/sign.key" -pubout -out "$TMP/sign.pub" 2>/dev/null
python3 - "$SRC/bundle/verify-template.sh" "$TMP/sign.pub" "$TMP/verify.sh" <<'EOF'
import sys
text = open(sys.argv[1]).read()
text = text.replace("@@TRUSTED_KEY@@", open(sys.argv[2]).read().strip()).replace("@@REVOKED_KEYS@@", "")
open(sys.argv[3], "w").write(text)
EOF
write_bundle 9.9.9
# A config file a service reads as its own user (Prometheus reads prometheus.yml as nobody).
mkdir -p "$T/repo/deploy/compose/prometheus"
printf 'global: {}\n' >"$T/repo/deploy/compose/prometheus/prometheus.yml"
(cd "$T" && find . -type f ! -name MANIFEST ! -name MANIFEST.sigstore.json | sed 's|^\./||' | LC_ALL=C sort |
  xargs -d '\n' sha256sum) >"$TMP/MANIFEST" && mv "$TMP/MANIFEST" "$T/MANIFEST"
python3 - "$T/MANIFEST" "$TMP/sign.key" "$T/MANIFEST.sigstore.json" <<'EOF'
import base64, hashlib, json, subprocess, sys
data = open(sys.argv[1], "rb").read()
sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", sys.argv[2], sys.argv[1]], check=True, capture_output=True).stdout
json.dump({"messageSignature": {"messageDigest": {"algorithm": "SHA2_256", "digest": base64.b64encode(hashlib.sha256(data).digest()).decode()}, "signature": base64.b64encode(sig).decode()}}, open(sys.argv[3], "w"))
EOF
tar -cf "$TMP/good.tar" -C "$TMP/unpacked" offserve-9.9.9
printf 'changed\n' >"$T/models/m/one.gguf"
tar -cf "$TMP/bad.tar" -C "$TMP/unpacked" offserve-9.9.9
# vinstall TAR ARGS...: bash verify.sh --install DIR ARGS TAR, from an empty folder; OUTPUT, CODE.
vinstall() {
  local tar="$1"
  shift
  : >"$LOG"
  CODE=0
  OUTPUT="$(cd "$TMP" && PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" FAKE_IMAGES="$TMP/images-ok.json" \
    bash "$TMP/verify.sh" --install "$D" "$@" "$tar" 2>&1 </dev/null)" || CODE=$?
}
vinstall "$TMP/bad.tar" "${GOOD[@]}"
check "rule 7: a bundle that fails verification is not installed (exit 1)" 1 "$CODE"
has "rule 7: ... the verifier says why" "$OUTPUT" "^Not verified: changed files"
check "rule 7: ... and the installer never ran (no folder, docker never asked)" "no 0" \
  "$([[ -e "$D" ]] && echo yes || echo no) $(calls)"
FAKE_PORTS="127.0.0.1:18000->8000/tcp" vinstall "$TMP/good.tar" "${GOOD[@]}"
has "rule 7: a verified bundle is handed to its installer" "$OUTPUT" "^Verified: offserve-9.9.9"
check "rule 7: ... whose refusal is the verifier's exit code (2)" 2 "$CODE"
has "rule 7: ... (here: the gateway port is taken)" "$OUTPUT" "18000"
check "rule 7: ... and the verifier's temporary folder is gone" "" "$(ls -A "$TMP" | grep '^\.offserve-verify' || true)"
# rule 11 (bug fix): the verifier unpacks with umask 077 (its folder is private), but the
# installed program and model files get normal modes, so the services' own users can read them:
# folders 755, files 644, programs 755. (The install then stops at loading the stand-in images.)
CODE=0
OUTPUT="$(cd "$TMP" && PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" FAKE_IMAGES="$TMP/images-ok.json" \
  bash "$TMP/verify.sh" --install "$D" "${GOOD[@]}" "$TMP/good.tar" 2>&1 <<<"a-long-test-password")" || CODE=$?
has "rule 11: the verified bundle's files were copied" "$OUTPUT" "^Verified: offserve-9.9.9"
check "rule 11: program folders, config files and programs get normal modes (755, 644, 755)" \
  "755 755 644 755 755" \
  "$(stat -c %a "$D/deploy" "$D/deploy/compose/prometheus" "$D/deploy/compose/prometheus/prometheus.yml" \
    "$D/dev.sh" "$D/deploy/install/install.sh" 2>/dev/null | paste -sd' ')"
check "rule 11: model folders and files too (755, 755, 644)" "755 755 644" \
  "$(stat -c %a "$D/models" "$D/models/m" "$D/models/m/one.gguf" 2>/dev/null | paste -sd' ')"
check "rule 11: secrets/ stays private (700)" 700 "$(stat -c %a "$D/secrets" 2>/dev/null || echo none)"
rm -rf "$D"
vinstall "$TMP/good.tar" --colour blue
check "rule 7: an option the installer does not know cannot be checked (exit 2)" 2 "$CODE"

# ---- ".env settings" rules 7 and 8 (Phase 7): the .env the installer writes and upgrades ----
# The installer's own steps, run on a scratch folder: a new install's .env (rule 8), then the
# upgrade's change to it (rule 7), after a site has set two settings.
ENVD="$TMP/envcheck"
ENVFILE="$ENVD/.env"
mkdir -p "$ENVD/deploy"
cp "$SRC/deploy/settings.env.example" "$ENVD/deploy/" 2>/dev/null || true
python3 -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import install
ports = {"gateway": 18000, "controlplane": 18080, "prometheus": 18090, "grafana": 18030}
install.write_env(Path(sys.argv[2]), {"project": "offserve-t", "version": "9.9.9", "ports": ports,
                                      "listen": None, "python": sys.argv[3]})' \
  "$SRC/deploy/install" "$ENVD" "$TMP/bin/python-3.12" >"$TMP/envcheck.out" 2>&1 || true
template_lines() { grep -E '^# (CONTROLPLANE|GATEWAY)_' "$SRC/deploy/settings.env.example" 2>/dev/null || true; }
if [[ -f "$ENVFILE" && -n "$(template_lines)" ]] && grep -qxFf <(template_lines) "$ENVFILE" &&
  [[ "$(grep -cE '^# (CONTROLPLANE|GATEWAY)_' "$ENVFILE")" == "$(template_lines | grep -c .)" ]]; then
  pass "settings rule 8: a new install's .env has the commented list of settings"
else
  fail "settings rule 8: a new install's .env has the commented list of settings"
fi
lacks "settings rule 8: ... and sets none of them (only the ports)" \
  "$(grep -vE '^(CONTROLPLANE_PORT|GATEWAY_PORT|GATEWAY_LISTEN)=' "$ENVFILE" 2>/dev/null || true)" \
  '^(CONTROLPLANE|GATEWAY)_'
printf '%s\n' "CONTROLPLANE_GPU_MEMORY_GB=24" "GATEWAY_READ_TIMEOUT=300" "# a site's own note" >>"$ENVFILE"
before="$(grep -v '^OFFSERVE_VERSION=' "$ENVFILE" || true)"
python3 -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import install; install.set_env_version(Path(sys.argv[2]), "9.9.10")' \
  "$SRC/deploy/install" "$ENVD" 2>/dev/null || true
check "settings rule 7: an upgrade changes OFFSERVE_VERSION in .env ..." "OFFSERVE_VERSION=9.9.10" \
  "$(grep '^OFFSERVE_VERSION=' "$ENVFILE" || true)"
check "settings rule 7: ... and keeps every other line, the settings included" "$before" \
  "$(grep -v '^OFFSERVE_VERSION=' "$ENVFILE" || true)"

# ---- rules 31 and 32 ----
check "rule 31: CI runs this test" yes \
  "$(grep -q 'tests/e2e/install-config.sh' .github/workflows/ci.yaml && echo yes || echo no)"
for limit in "A rebuild needs internet" "Golden datasets are read from the repository folder"; do
  check "rule 32: known limits mark \"$limit\" as fixed" yes \
    "$(grep -qiE "^- \*\*Fixed in Phase 6: $limit" docs/known-limits.md && echo yes || echo no)"
done
check "known limits: the upgrade test with no database change is written down" yes \
  "$(grep -qE '^- \*\*The upgrade test does not cover a real database change\.\*\*.*no database migration changed' \
    docs/known-limits.md && echo yes || echo no)"

if [[ "$FAILED" -ne 0 ]]; then
  echo "install-config: FAILED"
  exit 1
fi
echo "install-config: all checks passed"
