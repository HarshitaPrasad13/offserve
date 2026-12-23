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

usage() {
  cat <<EOF
Usage: ./dev.sh <command>

  init            create .env with random secrets (never overwrites)
  up              build and start the stack, wait until it is ready
  up --no-build   start from images already on this machine (no build, no internet)
  down            stop the stack and its model containers (data volume is kept)
  logs [service]  follow logs (all services, or one)
  reset-admin NAME [--password-stdin]
                  set a new password for an admin who forgot theirs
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
    echo "No .env found. Run ./dev.sh init first (or copy .env.example to .env)." >&2
    exit 1
  fi
}

cmd_init() {
  if [[ -e .env ]]; then
    echo ".env already exists; not overwriting it." >&2
    exit 1
  fi
  umask 077
  cat >.env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
GATEWAY_DB_PASSWORD=$(openssl rand -hex 24)
CONTROLPLANE_DB_PASSWORD=$(openssl rand -hex 24)
ADMIN_TOKEN=$(openssl rand -hex 24)
ROUTES_TOKEN=$(openssl rand -hex 24)
METRICS_TOKEN=$(openssl rand -hex 24)
GRAFANA_ADMIN_PASSWORD=$(openssl rand -hex 24)
MODELS_DIR=$HOME/models
EOF
  echo "Created .env (MODELS_DIR=$HOME/models; edit it if your model folder is elsewhere)."
}

# .env files made by older versions lack newer secrets: add a random one for each. They are
# never printed. GRAFANA_ADMIN_PASSWORD came with Grafana (Phase 3); CONTROLPLANE_DB_PASSWORD
# with the control plane's own database user (Phase 5 step 2), which the migrate service then
# creates with it on the existing database. ROUTES_TOKEN and METRICS_TOKEN came with the
# tokens for the route list and the /metrics pages (Phase 5 step 3).
ensure_secret() {
  local name="$1"
  if grep -q "^$name=" .env; then
    return
  fi
  # Start on a new line if the file does not end with one.
  if [[ -s .env && -n "$(tail -c 1 .env)" ]]; then
    echo >>.env
  fi
  echo "$name=$(openssl rand -hex 24)" >>.env
  echo "Added a random $name to .env (read it with: grep $name .env)."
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
  ensure_secret GRAFANA_ADMIN_PASSWORD
  ensure_secret CONTROLPLANE_DB_PASSWORD
  ensure_secret ROUTES_TOKEN
  ensure_secret METRICS_TOKEN
  if ((NO_BUILD)); then
    require_images
    compose up -d --no-build --pull never
  else
    compose up -d --build
  fi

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
                        password: grep GRAFANA_ADMIN_PASSWORD .env)

Use the CLI:
  export PLATFORM_URL="$controlplane_url"; alias platform='uv run --project cli platform'

The first time only, create the first admin (asks for a username and a password):
  PLATFORM_ADMIN_TOKEN="\$(grep '^ADMIN_TOKEN=' .env | cut -d= -f2-)" platform admin init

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

case "${1:-}" in
  init) cmd_init ;;
  up) shift; cmd_up "$@" ;;
  down) cmd_down ;;
  logs) shift; cmd_logs "$@" ;;
  reset-admin) shift; cmd_reset_admin "$@" ;;
  -h | --help | help | "") usage ;;
  *)
    usage >&2
    exit 1
    ;;
esac
