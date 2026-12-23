#!/usr/bin/env bash
# Dev helper for the offserve stack (Docker Compose).
set -euo pipefail

cd "$(dirname "$0")"

GATEWAY_URL="http://localhost:8000"
PROMETHEUS_URL="http://127.0.0.1:9090"
GRAFANA_URL="http://127.0.0.1:3000"
WAIT_SECONDS=180
# Every model container the control plane starts carries this label.
MODEL_LABEL="offserve.managed=true"
# Set by `up --no-build`: use only images already on this machine, never contact a registry.
NO_BUILD=0
# The secrets, one file each in secrets/ (Phase 5 step 5), in the order `rotate all` changes
# them: database passwords first, Grafana last. Before step 5 each was a line in .env, named
# in capitals (postgres_password was POSTGRES_PASSWORD).
SECRETS=(postgres_password gateway_db_password controlplane_db_password admin_token
  routes_token metrics_token grafana_admin_password)
# The database user whose password each database secret is.
declare -A DB_ROLE=([postgres_password]=offserve [gateway_db_password]=offserve_gateway
  [controlplane_db_password]=offserve_controlplane)

usage() {
  cat <<EOF
Usage: ./dev.sh <command>

  init            create .env (settings) and secrets/ (random secrets); never overwrites
  up              build and start the stack, wait until it is ready
  up --no-build   start from images already on this machine (no build, no internet)
  down            stop the stack and its model containers (data volume is kept)
  logs [service]  follow logs (all services, or one)
  reset-admin NAME [--password-stdin]
                  set a new password for an admin who forgot theirs
  rotate NAME     give one secret a new random value and restart what uses it
  rotate all      the same for all seven, one after the other

Secrets (files in secrets/): ${SECRETS[*]}
EOF
}

compose() {
  DOCKER_GID="${DOCKER_GID:-$(docker_socket_group)}" \
    docker compose -p offserve -f deploy/compose/compose.yaml --env-file .env "$@"
}

# The group that owns the Docker socket as containers see it. The control plane runs as a
# normal user and needs this group to start model containers. The number differs between
# machines (Docker Desktop, native Linux), so it is looked up instead of written down.
docker_socket_group() {
  local pull=()
  if ((NO_BUILD)); then pull=(--pull never); fi
  docker run --rm "${pull[@]}" -v /var/run/docker.sock:/var/run/docker.sock \
    postgres:17.11-bookworm stat -c %g /var/run/docker.sock
}

require_env() {
  if [[ ! -f .env ]]; then
    echo "No .env found. Run ./dev.sh init first." >&2
    exit 1
  fi
}

# ---- secrets (Phase 5 step 5) ----
# Never printed, never on a command line: values only pass through shell variables and
# printf (built into bash), and reach containers as files or on stdin.

random_secret() { openssl rand -hex 24; }

# write_secret FILE VALUE: secrets/FILE, mode 600, no newline. Written to a new file first,
# then moved into place, so a stop half way never leaves half a secret.
write_secret() {
  (
    umask 077
    mkdir -p secrets
    printf '%s' "$2" >"secrets/.$1.tmp"
    mv -f "secrets/.$1.tmp" "secrets/$1"
  )
}

cmd_init() {
  if [[ -e .env ]]; then
    echo ".env already exists; not overwriting it." >&2
    exit 1
  fi
  if [[ -e secrets ]]; then
    echo "secrets/ already exists; not overwriting it." >&2
    exit 1
  fi
  umask 077
  mkdir secrets
  local name
  for name in "${SECRETS[@]}"; do
    write_secret "$name" "$(random_secret)"
  done
  cat >.env <<EOF
# Settings only. The secrets are files in secrets/ (never commit either).
MODELS_DIR=$HOME/models
EOF
  echo "Created .env (MODELS_DIR=$HOME/models; edit it if your model folder is elsewhere)."
  echo "Created secrets/ with ${#SECRETS[@]} random secrets (read one with: cat secrets/NAME)."
}

# env_value NAME: NAME's value in .env (its first line), without surrounding quotes.
env_value() {
  local value
  value="$(grep -m1 "^$1=" .env | cut -d= -f2-)"
  if [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]]; then
    value="${BASH_REMATCH[1]}"
  fi
  printf '%s' "$value"
}

# The one-command upgrade (rules 9 and 10): an .env from before step 5 has the secrets in
# it. Each moves, unchanged, into its file, and its line leaves .env. Safe to stop half way:
# a file already there with the same value is kept, and the next run finishes the move. A
# file with a different value stops it before anything changes.
move_env_secrets() {
  local name old found=() conflict=0 pattern=""
  for name in "${SECRETS[@]}"; do
    old="${name^^}"
    grep -q "^$old=" .env || continue
    found+=("$name")
    pattern+="${pattern:+|}$old"
    if [[ -e "secrets/$name" && "$(cat "secrets/$name")" != "$(env_value "$old")" ]]; then
      echo "error: $old in .env differs from secrets/$name; keep one and delete the other" >&2
      conflict=1
    fi
  done
  ((${#found[@]})) || return 0
  ((conflict == 0)) || exit 1
  for name in "${found[@]}"; do
    [[ -e "secrets/$name" ]] || write_secret "$name" "$(env_value "${name^^}")"
  done
  # Read back before any line leaves .env.
  for name in "${found[@]}"; do
    if [[ "$(cat "secrets/$name" 2>/dev/null)" != "$(env_value "${name^^}")" ]]; then
      echo "error: could not write secrets/$name; .env is unchanged" >&2
      exit 1
    fi
  done
  # An .env from before Phase 5 step 2 has no CONTROLPLANE_DB_PASSWORD: its database user does
  # not exist yet, and the migrate service creates it with this new random password.
  if [[ " ${found[*]} " != *" controlplane_db_password "* && ! -e secrets/controlplane_db_password ]]; then
    write_secret controlplane_db_password "$(random_secret)"
    echo "Added a random secrets/controlplane_db_password (read it with: cat secrets/controlplane_db_password)."
  fi
  (
    umask 077
    grep -vE "^($pattern)=" .env >.env.tmp || true
    mv -f .env.tmp .env
  )
  echo "Moved ${#found[@]} secrets from .env to secrets/ (values unchanged)."
}

# Rule 3: secrets/ and every file in it are for your user alone.
check_permissions() {
  local file
  [[ -d secrets ]] || return 0
  if (($(stat -c '0%a' secrets) & 077)); then
    echo "error: secrets/ can be read by other users; run chmod 700 secrets" >&2
    exit 1
  fi
  for file in secrets/* secrets/.[!.]*; do
    [[ -f "$file" ]] || continue
    if (($(stat -c '0%a' "$file") & 077)); then
      echo "error: $file can be read by other users; run chmod 600 $file" >&2
      exit 1
    fi
  done
}

# Rule 4: a missing token or Grafana password is made up (nothing else knows it yet). A
# missing database password is not: the database still has the old one. Names given as
# arguments are skipped (rotate is about to set them).
ensure_secret_files() {
  local name missing=0 skip=" $* "
  for name in "${!DB_ROLE[@]}"; do
    [[ "$skip" == *" $name "* || -s "secrets/$name" ]] && continue
    echo "error: secrets/$name is missing; restore it, or set a new one with ./dev.sh rotate $name" >&2
    missing=1
  done
  ((missing == 0)) || exit 1
  for name in admin_token routes_token metrics_token grafana_admin_password; do
    [[ "$skip" == *" $name "* || -s "secrets/$name" ]] && continue
    write_secret "$name" "$(random_secret)"
    echo "Added a random secrets/$name (read it with: cat secrets/$name)."
  done
}

# compose without its progress lines ("Container ... Started"), for the steps of rotate.
qcompose() { compose --progress quiet "$@"; }

# Copies each service's own secrets into its volume (the one-shot secrets service).
refresh_copies() {
  if ! qcompose run --rm --no-deps secrets >/dev/null; then
    echo "error: could not copy the secrets for the services; check the message above" >&2
    exit 1
  fi
}

# Postgres must run for a database password change (and for the audit record).
ensure_postgres() {
  if [[ -z "$(qcompose ps -q --status running postgres)" ]]; then
    refresh_copies
    qcompose up -d --no-deps --wait postgres >/dev/null
  fi
}

# db_accepts NAME FILE: whether the database accepts the password in FILE for NAME's user
# (checked from the control plane image, the password on stdin).
db_accepts() {
  qcompose run --rm --no-deps -T migrate python -m controlplane.core.db_login "${DB_ROLE[$1]}" \
    <"$2" >/dev/null 2>&1
}

# set_db_password NAME FILE: the database user of NAME gets the password in FILE. Postgres is
# given only a SCRAM hash of it, made in the control plane image from stdin, over its local
# socket, with statement logging off for this session.
set_db_password() {
  local verifier
  verifier="$(qcompose run --rm --no-deps -T migrate python -m controlplane.core.scram <"$2")" || return 1
  [[ "$verifier" == SCRAM-SHA-256\$* ]] || return 1
  printf "SET log_statement = 'none';\nALTER ROLE %s PASSWORD '%s';\n" "${DB_ROLE[$1]}" "$verifier" |
    qcompose exec -T postgres psql -v ON_ERROR_STOP=1 -q -U offserve -d offserve >/dev/null
}

# restart_for NAME: restarts what reads NAME, and says what in RESTARTED. Prometheus reads
# its token file at each scrape, so it needs no restart.
restart_for() {
  case "$1" in
    postgres_password) RESTARTED="nothing to restart" ;;
    gateway_db_password) qcompose restart gateway >/dev/null && RESTARTED="restarted gateway" ;;
    controlplane_db_password | admin_token)
      qcompose restart controlplane >/dev/null && RESTARTED="restarted controlplane"
      ;;
    routes_token | metrics_token)
      qcompose restart gateway controlplane >/dev/null && RESTARTED="restarted gateway and controlplane"
      ;;
    # Grafana sets its admin password only when it creates its database: a new container.
    grafana_admin_password)
      qcompose up -d --no-deps --force-recreate grafana >/dev/null 2>&1 && RESTARTED="restarted grafana"
      ;;
  esac
}

# Rule 15: a rotation stopped half way left secrets/NAME.new. For a database password, the
# value the database accepts is kept (the new one, or the one in secrets/NAME). Then the
# services are brought in line with secrets/NAME, and NAME.new goes last.
finish_interrupted_rotations() {
  local name kept
  for name in "${SECRETS[@]}"; do
    [[ -e "secrets/$name.new" ]] || continue
    kept="the services use the value in secrets/$name"
    if [[ -n "${DB_ROLE[$name]:-}" ]]; then
      ensure_postgres
      if db_accepts "$name" "secrets/$name.new"; then
        write_secret "$name" "$(cat "secrets/$name.new")"
        kept="kept the new value, which the database accepts"
      elif db_accepts "$name" "secrets/$name"; then
        kept="kept the value in secrets/$name, which the database accepts"
      else
        echo "error: the database accepts neither secrets/$name nor secrets/$name.new for ${DB_ROLE[$name]}; restore the right one, or set a new one with ./dev.sh rotate $name" >&2
        exit 1
      fi
    fi
    refresh_copies
    restart_for "$name"
    rm -f "secrets/$name.new"
    echo "Finished an interrupted rotation of $name: $kept"
  done
}

# Before an offline start: every image the Compose file uses must already be here. Stops at
# the first missing one, before anything starts.
require_images() {
  local images image
  # DOCKER_GID is not needed to list the images; a dummy skips the lookup.
  images="$(DOCKER_GID=0 compose config --images | sort -u)"
  for image in $images; do
    # Images built by Compose have no tag in the list; Docker tags them "latest".
    [[ "${image##*/}" == *:* ]] || image="$image:latest"
    if ! docker image inspect "$image" >/dev/null 2>&1; then
      echo "error: image $image is not on this machine; run ./dev.sh up once with internet first" >&2
      exit 1
    fi
  done
}

cmd_up() {
  while (($#)); do
    case "$1" in
      --no-build) NO_BUILD=1 ;;
      *)
        usage >&2
        exit 1
        ;;
    esac
    shift
  done
  require_env
  move_env_secrets
  check_permissions
  ensure_secret_files
  if ((NO_BUILD)); then
    require_images
  fi
  if compgen -G "secrets/*.new" >/dev/null; then
    finish_interrupted_rotations
  fi
  # --remove-orphans: the prometheus-token service of Phase 5 step 3 is gone (rule 11).
  if ((NO_BUILD)); then
    compose up -d --no-build --pull never --remove-orphans
  else
    compose up -d --build --remove-orphans
  fi
  # Its volume, which held a copy of the metrics token, is not used any more.
  docker volume rm offserve_promsecrets >/dev/null 2>&1 || true

  local port controlplane_url
  port="$(grep '^CONTROLPLANE_PORT=' .env | cut -d= -f2- || true)"
  controlplane_url="http://127.0.0.1:${port:-8080}"

  echo "Waiting for the gateway, the control plane, Prometheus and Grafana (up to $((WAIT_SECONDS / 60)) min)..."
  local start=$SECONDS gateway controlplane prometheus grafana
  while true; do
    gateway="starting"
    controlplane="starting"
    prometheus="starting"
    grafana="starting"
    curl -fs -o /dev/null --max-time 3 "$GATEWAY_URL/healthz" && gateway="ok"
    curl -fs -o /dev/null --max-time 3 "$controlplane_url/healthz" && controlplane="ok"
    curl -fs -o /dev/null --max-time 3 "$PROMETHEUS_URL/-/ready" && prometheus="ok"
    curl -fs -o /dev/null --max-time 3 "$GRAFANA_URL/api/health" && grafana="ok"
    if [[ "$gateway" == "ok" && "$controlplane" == "ok" && "$prometheus" == "ok" &&
      "$grafana" == "ok" ]]; then
      break
    fi
    if ((SECONDS - start >= WAIT_SECONDS)); then
      echo "Timed out: gateway=$gateway controlplane=$controlplane prometheus=$prometheus grafana=$grafana. Check ./dev.sh logs" >&2
      exit 1
    fi
    echo "  $((SECONDS - start))s: gateway=$gateway controlplane=$controlplane prometheus=$prometheus grafana=$grafana"
    sleep 5
  done

  # Prometheus reads its config and alert rules only when it starts or is told to reload. A
  # container that `up` did not recreate would keep the old ones, so tell it every time.
  if ! compose kill -s SIGHUP prometheus >/dev/null 2>&1; then
    echo "error: could not tell Prometheus to reload its config; check ./dev.sh logs prometheus" >&2
    exit 1
  fi

  cat <<EOF

offserve is up.
  Gateway (OpenAI API): $GATEWAY_URL/v1
  Control plane:        $controlplane_url
  Prometheus:           $PROMETHEUS_URL (this machine only)
  Grafana:              $GRAFANA_URL (this machine only; user admin,
                        password: cat secrets/grafana_admin_password)

Use the CLI:
  export PLATFORM_URL="$controlplane_url"; alias platform='uv run --project cli platform'

The first time only, create the first admin (asks for a username and a password):
  platform admin init --admin-token-file secrets/admin_token

Log in (lasts 12 hours):
  platform login

Register a model from your models folder, then deploy it (models you deployed
before start again by themselves):
  platform model add qwen3-0.6b --name qwen3-0.6b --version 1 --license apache-2.0
  platform deploy qwen3-0.6b:1 --wait

Create a team and an API key for it:
  platform teams create demo
  platform keys create --team demo

Then try it:
  OFFSERVE_API_KEY=<key> uv run examples/chat.py
EOF
}

cmd_down() {
  require_env
  # Stop the control plane first, or it would start the model containers again at once.
  compose stop controlplane
  local models
  models="$(docker ps -aq --filter "label=$MODEL_LABEL")"
  if [[ -n "$models" ]]; then
    echo "Removing model containers..."
    # shellcheck disable=SC2086  # one container ID per word
    docker rm -f $models >/dev/null
  fi
  compose down
}

cmd_logs() {
  require_env
  compose logs -f "$@"
}

# For an admin who forgot their password. The new password goes to the control plane container
# on stdin, never as an argument, and is changed straight in the database.
cmd_reset_admin() {
  local name="" from_stdin=0 password again
  while (($#)); do
    case "$1" in
      --password-stdin) from_stdin=1 ;;
      -*) name="" && break ;;
      *) name="$1" ;;
    esac
    shift
  done
  if [[ -z "$name" ]]; then
    usage >&2
    exit 1
  fi
  require_env
  if ((from_stdin)); then
    IFS= read -r password || [[ -n "$password" ]] || true
  else
    read -rsp "New password for $name (15 to 128 characters): " password
    echo >&2
    read -rsp "Again: " again
    echo >&2
    if [[ "$password" != "$again" ]]; then
      echo "error: the two passwords are different" >&2
      exit 1
    fi
  fi
  # DOCKER_GID is not needed to reach a running container; a dummy skips the lookup.
  # OFFSERVE_RESET_BY: who ran this, for the audit log.
  printf '%s\n' "$password" | DOCKER_GID=0 compose exec -T -e OFFSERVE_RESET_BY="$(id -un)" controlplane \
    python -m controlplane.features.users.reset_admin "$name"
}

# Rules 12 to 16: a new random value for one secret (or all), with no lockout. The new value
# goes to secrets/NAME.new first. A database password is changed in the database next (if
# that fails, NAME.new is deleted and nothing has changed); then the file, the services'
# copies, the restarts, and last the audit record. NAME.new is deleted only when all is done.
cmd_rotate() {
  local names=() name audit_failed=0
  if (($# != 1)); then
    usage >&2
    exit 1
  fi
  if [[ "$1" == all ]]; then
    names=("${SECRETS[@]}")
  elif [[ " ${SECRETS[*]} " == *" $1 "* ]]; then
    names=("$1")
  else
    echo "error: unknown secret $1 (one of: ${SECRETS[*]}, or all)" >&2
    exit 1
  fi
  require_env
  move_env_secrets
  check_permissions
  ensure_secret_files "${names[@]}"
  DOCKER_GID="${DOCKER_GID:-$(docker_socket_group)}"
  export DOCKER_GID
  finish_interrupted_rotations
  for name in "${names[@]}"; do
    write_secret "$name.new" "$(random_secret)"
    if [[ -n "${DB_ROLE[$name]:-}" ]]; then
      ensure_postgres
      if ! set_db_password "$name" "secrets/$name.new"; then
        rm -f "secrets/$name.new"
        echo "error: could not change the database password of ${DB_ROLE[$name]}; nothing was changed" >&2
        exit 1
      fi
    fi
    write_secret "$name" "$(cat "secrets/$name.new")"
    refresh_copies
    restart_for "$name"
    rm -f "secrets/$name.new"
    echo "Rotated $name; $RESTARTED"
    # Rule 16: who did it (their login name on this machine), and which secret; never the value.
    ensure_postgres
    if ! qcompose run --rm --no-deps -T -e OFFSERVE_ROTATED_BY="$(id -un)" controlplane \
      python -m controlplane.features.audit.rotation "$name" >/dev/null; then
      echo "warning: the rotation of $name could not be recorded in the audit log" >&2
      audit_failed=1
    fi
  done
  ((audit_failed == 0)) || exit 1
}

case "${1:-}" in
  init) cmd_init ;;
  up) shift; cmd_up "$@" ;;
  down) cmd_down ;;
  logs) shift; cmd_logs "$@" ;;
  reset-admin) shift; cmd_reset_admin "$@" ;;
  rotate) shift; cmd_rotate "$@" ;;
  -h | --help | help | "") usage ;;
  *)
    usage >&2
    exit 1
    ;;
esac
