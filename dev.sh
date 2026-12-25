#!/usr/bin/env bash
# Dev helper for the offserve stack (Docker Compose).
set -euo pipefail

cd "$(dirname "$0")"

# HTTPS only (Phase 5 step 6), with certificates from the local CA in certs/. The ports and the
# Compose project come from .env (load_settings; Phase 6 step 4): an install made from the
# offline bundle sets them, and your dev install keeps these defaults.
PROJECT=offserve
GATEWAY_URL="https://localhost:8000"
PROMETHEUS_URL="https://127.0.0.1:9090"
GRAFANA_URL="https://127.0.0.1:3000"
OFFSERVE_VERSION=latest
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

# HTTPS with a local CA (Phase 5 step 6). The CA's key is secrets/ca.key and its certificate
# certs/ca.crt. Each service below has a key, secrets/NAME_tls.key, and a certificate signed by
# the CA, certs/NAME.crt. certs/ holds nothing secret (git ignores it all the same).
TLS_SERVICES=(gateway controlplane prometheus grafana)
CA_DAYS=1826
LEAF_DAYS=365
# up renews a certificate with fewer days left than this, and warns about the CA below
# CA_WARN_DAYS.
RENEW_DAYS=30
CA_WARN_DAYS=180
# Set by ensure_tls: the services whose certificate it replaced, and why.
RENEWED=()
declare -A RENEW_REASON=()
# TLS_EXTRA_NAMES from .env (read_extra_names): more names for the certificates.
EXTRA_NAMES=()

# The image and secret scan (Phase 5 step 6). Trivy, pinned by its digest; its vulnerability
# database lives in the volume PROJECT_trivy-cache (or the folder TRIVY_CACHE_DIR, for CI).
TRIVY_IMAGE="aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
TRIVY_DB_REPOSITORY="ghcr.io/aquasecurity/trivy-db:2"
DB_WARN_DAYS=7
# Ours (a fixable CRITICAL or HIGH blocks), then the others we run (only reported), when
# they are on this machine.
SCAN_OURS=(offserve-gateway offserve-controlplane offserve-migrate) # :OFFSERVE_VERSION
SCAN_THIRD_PARTY=(postgres:17.11-bookworm prom/prometheus:v3.17.0 grafana/grafana:13.4.0
  ghcr.io/ggml-org/llama.cpp:server-b11977 python:3.12.16-slim-bookworm vllm/vllm-openai:v0.33.0)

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
  rotate tls      new TLS keys and certificates (same CA) for gateway, controlplane,
                  prometheus and grafana, and restart them
  rotate ca       a new local CA and new certificates; import certs/ca.crt again
                  wherever you trusted the old one
  rotate all      the seven secrets, then tls, one after the other (never the CA)
  certs           show the local CA and each certificate: names and expiry dates
  scan            scan our images, the other images we run and the git files (in an
                  install folder: its program files) (offline; exits 1 if something blocks)
  scan --update-db
                  download the scanner and its vulnerability database first (internet)
  bundle --version X.Y.Z [--out DIR] [--plan] [--no-trivy] [--allow-dirty]
                  build the offline bundle offserve-X.Y.Z.tar (in ~/offserve-bundles) from
                  the current commit; never downloads; --plan only shows what goes in
  bundle --fetch-wheels
                  download the CLI's Python wheels once (internet), checked against cli/uv.lock
  bundle --fetch-cosign
                  download cosign, the signing tool, once (internet), checked against its SHA-256
  signing-key init
                  make the key that signs bundles (asks for its password), in ~/.offserve-signing
  signing-key rotate
                  replace a leaked or lost signing key; bundles it signed are refused from then on
  sign BUNDLE [--resign]
                  sign a bundle (asks for the key's password) and write its verifier,
                  offserve-X.verify.sh, next to it; --resign replaces an existing signature

Secrets (files in secrets/): ${SECRETS[*]}
EOF
}

compose() {
  DOCKER_GID="${DOCKER_GID:-$(docker_socket_group)}" OFFSERVE_GIT_COMMIT="$(git_commit_stamp)" \
    docker compose -p "$PROJECT" -f deploy/compose/compose.yaml --env-file .env "$@"
}

# load_settings: the project, ports and image version from .env, when there is one. Unset,
# they are your dev install's: project offserve, ports 8000, 9090 and 3000, images :latest.
load_settings() {
  local value
  if [[ ! -f .env ]]; then
    SCAN_OURS=("${SCAN_OURS[@]/%/:$OFFSERVE_VERSION}")
    return 0
  fi
  value="$(env_value COMPOSE_PROJECT_NAME)"
  PROJECT="${value:-offserve}"
  value="$(env_value GATEWAY_PORT)"
  GATEWAY_URL="https://localhost:${value:-8000}"
  value="$(env_value PROMETHEUS_PORT)"
  PROMETHEUS_URL="https://127.0.0.1:${value:-9090}"
  value="$(env_value GRAFANA_PORT)"
  GRAFANA_URL="https://127.0.0.1:${value:-3000}"
  value="$(env_value OFFSERVE_VERSION)"
  OFFSERVE_VERSION="${value:-latest}"
  SCAN_OURS=("${SCAN_OURS[@]/%/:$OFFSERVE_VERSION}")
}

# project_models: this install's model containers (Phase 6 step 4 rule 1): labelled with its
# project, or, for project offserve, from before that label.
project_models() {
  docker ps -a --filter "label=$MODEL_LABEL" --format '{{.ID}} {{.Label "offserve.install"}}' |
    awk -v project="$PROJECT" '$2 == project || ($2 == "" && project == "offserve") { print $1 }'
}

# The commit our images are built from (Phase 6 step 2), stamped on them as the label
# offserve.git-commit: ./dev.sh bundle packs them only if it is the current commit. "-dirty"
# when the gateway/ or controlplane/ folders (the images' sources) have uncommitted changes.
git_commit_stamp() {
  local commit
  commit="$(git rev-parse HEAD 2>/dev/null)" || {
    echo unknown
    return
  }
  if [[ -n "$(git status --porcelain --untracked-files=all -- gateway controlplane 2>/dev/null)" ]]; then
    commit="$commit-dirty"
  fi
  echo "$commit"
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
  # The settings a site may change, all commented out (Phase 7, ".env settings" rule 8).
  if [[ -f deploy/settings.env.example ]]; then
    { echo; cat deploy/settings.env.example; } >>.env
  fi
  echo "Created .env (MODELS_DIR=$HOME/models; edit it if your model folder is elsewhere)."
  echo "Created secrets/ with ${#SECRETS[@]} random secrets (read one with: cat secrets/NAME)."
  ensure_tls
}

# ---- settings in .env (Phase 7, ".env settings" rules 4 and 5) ----
# The names offserve reads from .env: the settings listed in deploy/settings.env.example, and
# the ports and listen address that Compose itself uses.
known_settings() {
  echo CONTROLPLANE_PORT GATEWAY_PORT GATEWAY_LISTEN
  sed -nE 's/^# ((CONTROLPLANE|GATEWAY)_[A-Z0-9_]+)=.*/\1/p' deploy/settings.env.example 2>/dev/null || true
}

# warn_unknown_settings: a warning for each CONTROLPLANE_ or GATEWAY_ line in .env that offserve
# does not read (a typo, or internal wiring that cannot be changed); ./dev.sh goes on.
warn_unknown_settings() {
  local known name
  # Without the list (an old install folder), every name would look unknown: say nothing.
  [[ -f deploy/settings.env.example ]] || return 0
  known=" $(known_settings | tr '\n' ' ') "
  while IFS= read -r name; do
    [[ "$known" == *" $name "* ]] ||
      echo "warning: .env: $name is not a setting offserve reads; ignored" >&2
  done < <(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?((CONTROLPLANE|GATEWAY)_[A-Za-z0-9_]+)=.*/\2/p' .env)
}

# settings_errors: the lines in which the control plane or the gateway refused a value from .env
# (empty while there are none).
settings_errors() {
  DOCKER_GID=0 compose logs --no-log-prefix controlplane gateway 2>/dev/null | grep -E '^error: \.env: ' |
    awk '!seen[$0]++' || true
}

# env_value NAME: NAME's value in .env (its first line), without surrounding quotes.
env_value() {
  local value
  value="$(grep -m1 "^$1=" .env | cut -d= -f2- || true)"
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

# ---- HTTPS with a local CA (Phase 5 step 6) ----
# Made here with this machine's openssl: no image, no network. A private key is never printed.

is_ipv4() {
  local part
  [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
  IFS=. read -ra parts <<<"$1"
  for part in "${parts[@]}"; do ((10#$part <= 255)) || return 1; done
}

# TLS_EXTRA_NAMES (optional, in .env): host names and IPv4 addresses, separated by commas,
# that the certificates should cover as well (to reach the stack from another machine).
read_extra_names() {
  local value entry
  EXTRA_NAMES=()
  [[ -f .env ]] || return 0
  value="$(env_value TLS_EXTRA_NAMES)"
  IFS=, read -ra entries <<<"$value"
  for entry in "${entries[@]}"; do
    entry="${entry//[[:space:]]/}"
    [[ -n "$entry" ]] || continue
    if ! is_ipv4 "$entry" &&
      ! [[ "$entry" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$ ]]; then
      echo "error: TLS_EXTRA_NAMES: \"$entry\" is not a host name or an IPv4 address" >&2
      exit 1
    fi
    EXTRA_NAMES+=("$entry")
  done
}

# The names a new CA may sign: the four services, localhost, 127.0.0.1 and TLS_EXTRA_NAMES.
ca_constraints() {
  local out="" name
  for name in "${TLS_SERVICES[@]}" localhost; do out+="${out:+,}permitted;DNS:$name"; done
  out+=",permitted;IP:127.0.0.1/255.255.255.255"
  for name in "${EXTRA_NAMES[@]}"; do
    if is_ipv4 "$name"; then
      out+=",permitted;IP:$name/255.255.255.255"
    else
      out+=",permitted;DNS:$name"
    fi
  done
  printf '%s' "$out"
}

# leaf_san SERVICE: the names its certificate covers, in openssl's form.
leaf_san() {
  local out="DNS:$1,DNS:localhost" name
  for name in "${EXTRA_NAMES[@]}"; do
    if ! is_ipv4 "$name"; then out+=",DNS:$name"; fi
  done
  out+=",IP:127.0.0.1"
  for name in "${EXTRA_NAMES[@]}"; do
    if is_ipv4 "$name"; then out+=",IP:$name"; fi
  done
  printf '%s' "$out"
}

# cert_names FILE: the names in a certificate as "DNS:x IP:y", sorted.
cert_names() {
  openssl x509 -in "$1" -noout -ext subjectAltName 2>/dev/null | tail -n +2 | tr ',' '\n' |
    sed -e 's/^ *//' -e 's/IP Address:/IP:/' | grep . | sort | paste -sd' ' || true
}

# ca_allows NAME: whether the local CA may sign a certificate for NAME.
ca_allows() {
  local wanted="DNS:$1"
  if is_ipv4 "$1"; then wanted="IP:$1/255.255.255.255"; fi
  openssl x509 -in certs/ca.crt -noout -ext nameConstraints 2>/dev/null | sed 's/^ *//' |
    grep -qxF -- "$wanted"
}

# end_date FILE and days_left FILE: when a certificate ends (YYYY-MM-DD, UTC) and how many
# days are left until then (rounded).
end_epoch() { date -u -d "$(openssl x509 -in "$1" -noout -enddate | cut -d= -f2)" +%s; }
end_date() { date -u -d "@$(end_epoch "$1")" +%F; }
days_left() { echo $((($(end_epoch "$1") - $(date -u +%s) + 43200) / 86400)); }

# tls_config FILE SAN: an openssl config for the CA and for certificates with names SAN.
tls_config() {
  cat >"$1" <<EOF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = offserve local CA
[ca_ext]
basicConstraints = critical,CA:TRUE,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
nameConstraints = critical,$(ca_constraints)
[leaf_ext]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
subjectAltName = $2
EOF
}

# new_key FILE: a new P-256 private key, mode 600.
new_key() {
  (
    umask 077
    openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$1" 2>/dev/null
  )
}

# make_ca KEY CRT: a new CA (5 years, CA-only, limited to our names).
make_ca() {
  local work
  work="$(mktemp -d)"
  tls_config "$work/openssl.cnf" "DNS:localhost"
  new_key "$1" &&
    openssl req -x509 -new -key "$1" -sha256 -days "$CA_DAYS" -config "$work/openssl.cnf" \
      -extensions ca_ext -out "$2" 2>/dev/null &&
    chmod 644 "$2"
  local code=$?
  rm -rf "$work"
  return $code
}

# make_leaf SERVICE CA_KEY CA_CRT KEY CRT: a new key and a certificate for SERVICE (1 year),
# signed by the CA, checked before it is used.
make_leaf() {
  local work code
  work="$(mktemp -d)"
  tls_config "$work/openssl.cnf" "$(leaf_san "$1")"
  new_key "$4" &&
    openssl req -new -key "$4" -subj "/CN=$1" -config "$work/openssl.cnf" -out "$work/csr" 2>/dev/null &&
    openssl x509 -req -in "$work/csr" -CA "$3" -CAkey "$2" -days "$LEAF_DAYS" -sha256 \
      -set_serial "0x$(openssl rand -hex 16)" -extfile "$work/openssl.cnf" -extensions leaf_ext \
      -out "$5" 2>/dev/null &&
    chmod 644 "$5" &&
    openssl verify -CAfile "$3" "$5" >/dev/null 2>&1
  code=$?
  rm -rf "$work"
  return $code
}

# leaf_problem SERVICE: why its key and certificate must be replaced, or nothing.
leaf_problem() {
  local key="secrets/$1_tls.key" crt="certs/$1.crt" left
  if [[ ! -s "$key" || ! -s "$crt" ]]; then
    echo "it was missing"
  elif ! openssl x509 -in "$crt" -noout -checkend $((RENEW_DAYS * 86400)) >/dev/null 2>&1; then
    left="$(days_left "$crt" 2>/dev/null || echo 0)"
    if ((left > 0)); then echo "it had $left days left"; else echo "it had expired"; fi
  elif ! openssl verify -CAfile certs/ca.crt "$crt" >/dev/null 2>&1; then
    echo "it was not signed by the local CA"
  elif [[ "$(openssl pkey -in "$key" -pubout 2>/dev/null)" != "$(openssl x509 -in "$crt" -noout -pubkey 2>/dev/null)" ]]; then
    echo "its key did not match"
  elif [[ "$(cert_names "$crt")" != "$(leaf_san "$1" | tr ',' '\n' | sort | paste -sd' ')" ]]; then
    echo "its names changed"
  fi
}

ca_key_matches() {
  [[ "$(openssl pkey -in secrets/ca.key -pubout 2>/dev/null)" == \
    "$(openssl x509 -in certs/ca.crt -noout -pubkey 2>/dev/null)" ]]
}

# remove_new_tls_files: what a rotation stopped half way left behind. What is in use stays.
remove_new_tls_files() {
  local name
  rm -f secrets/ca.key.new certs/ca.crt.new
  for name in "${TLS_SERVICES[@]}"; do rm -f "secrets/${name}_tls.key.new" "certs/$name.crt.new"; done
}

# Rules 1, 4 and 18: make the CA and certificates if they are missing; replace a certificate
# that is missing, ends within RENEW_DAYS, has the wrong names or does not match the CA or its
# key. A CA or certificate that is still good is never touched.
ensure_tls() {
  local name reason created=0 missing=()
  read_extra_names
  mkdir -p secrets certs
  chmod 700 secrets
  chmod 755 certs
  remove_new_tls_files
  if [[ ! -s secrets/ca.key || ! -s certs/ca.crt ]] || ! ca_key_matches; then
    if ! make_ca secrets/ca.key.new certs/ca.crt.new; then
      remove_new_tls_files
      echo "error: could not make the local CA (openssl failed)" >&2
      exit 1
    fi
    mv -f secrets/ca.key.new secrets/ca.key
    mv -f certs/ca.crt.new certs/ca.crt
    created=1
  else
    if ! openssl x509 -in certs/ca.crt -noout -checkend 0 >/dev/null 2>&1; then
      echo "error: the local CA expired on $(end_date certs/ca.crt); run ./dev.sh rotate ca" >&2
      exit 1
    fi
    for name in "${EXTRA_NAMES[@]}"; do
      ca_allows "$name" || missing+=("$name")
    done
    if ((${#missing[@]})); then
      local list
      list="$(printf '%s, ' "${missing[@]}")"
      echo "error: the local CA does not allow ${list%, } (from TLS_EXTRA_NAMES); run ./dev.sh rotate ca" >&2
      exit 1
    fi
  fi
  for name in "${TLS_SERVICES[@]}"; do
    reason="$(leaf_problem "$name")"
    [[ -n "$reason" ]] || continue
    if ! make_leaf "$name" secrets/ca.key certs/ca.crt "secrets/${name}_tls.key.new" "certs/$name.crt.new"; then
      remove_new_tls_files
      echo "error: could not make the TLS certificate of $name (openssl failed)" >&2
      exit 1
    fi
    mv -f "secrets/${name}_tls.key.new" "secrets/${name}_tls.key"
    mv -f "certs/$name.crt.new" "certs/$name.crt"
    RENEWED+=("$name")
    # With a new CA every certificate is new; the "Created" line below says so once.
    if ((created == 0)); then RENEW_REASON[$name]="$reason"; fi
  done
  if ((created)); then
    echo "Created a local CA and TLS certificates for gateway, controlplane, prometheus and grafana (certificates in certs/, keys in secrets/)."
  fi
  if ! openssl x509 -in certs/ca.crt -noout -checkend $((CA_WARN_DAYS * 86400)) >/dev/null 2>&1; then
    echo "warning: the local CA expires on $(end_date certs/ca.crt); run ./dev.sh rotate ca" >&2
  fi
}

# Rules 20 and 21: new keys and certificates for the four services (with a new CA if the
# argument is "ca"). Everything new is made as .new files and checked first; if anything
# fails they are deleted and nothing has changed.
rotate_certificates() {
  local name ca_key=secrets/ca.key ca_crt=certs/ca.crt ok=1
  remove_new_tls_files
  if [[ "$1" == ca ]]; then
    ca_key=secrets/ca.key.new
    ca_crt=certs/ca.crt.new
    make_ca "$ca_key" "$ca_crt" || ok=0
  fi
  for name in "${TLS_SERVICES[@]}"; do
    ((ok)) || break
    make_leaf "$name" "$ca_key" "$ca_crt" "secrets/${name}_tls.key.new" "certs/$name.crt.new" || ok=0
  done
  if ((ok == 0)); then
    remove_new_tls_files
    echo "error: could not make the new certificates; nothing was changed" >&2
    exit 1
  fi
  if [[ "$1" == ca ]]; then
    mv -f secrets/ca.key.new secrets/ca.key
    mv -f certs/ca.crt.new certs/ca.crt
  fi
  for name in "${TLS_SERVICES[@]}"; do
    mv -f "secrets/${name}_tls.key.new" "secrets/${name}_tls.key"
    mv -f "certs/$name.crt.new" "certs/$name.crt"
  done
}

# Rule 24: how to trust the CA in Windows (browsers). dev.sh never changes a trust store.
print_trust_hint() {
  if [[ -n "${WSL_DISTRO_NAME:-}" ]]; then
    local winpath="\\\\wsl\$\\${WSL_DISTRO_NAME}${PWD//\//\\}\\certs\\ca.crt"
    cat <<EOF
Trust the local CA in Windows browsers (once; in PowerShell or cmd on Windows):
  certutil -user -addstore Root "$winpath"
EOF
  else
    echo "Trust the local CA in your browser: import $PWD/certs/ca.crt as a trusted root."
  fi
}

cmd_certs() {
  local name allowed
  if [[ ! -s certs/ca.crt ]]; then
    echo "No local CA yet: ./dev.sh init or ./dev.sh up makes one." >&2
    exit 1
  fi
  allowed="$(openssl x509 -in certs/ca.crt -noout -ext nameConstraints | sed -n '/Permitted:/,$p' |
    tail -n +2 | sed -e 's/^ *//' -e 's/^DNS://' -e 's/^IP://' -e 's|/255.255.255.255$||' | paste -sd, | sed 's/,/, /g')"
  echo "local CA (certs/ca.crt): expires $(end_date certs/ca.crt) ($(days_left certs/ca.crt) days left); may sign $allowed"
  for name in "${TLS_SERVICES[@]}"; do
    if [[ ! -s "certs/$name.crt" ]]; then
      echo "$name: no certificate yet (./dev.sh up makes one)"
      continue
    fi
    echo "$name (certs/$name.crt): expires $(end_date "certs/$name.crt") ($(days_left "certs/$name.crt") days left); names $(
      openssl x509 -in "certs/$name.crt" -noout -ext subjectAltName | tail -n +2 |
        sed -e 's/^ *//' -e 's/DNS://g' -e 's/IP Address://g'
    )"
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
    # New certificates: the four HTTPS services read theirs when they start.
    tls | ca)
      qcompose restart "${TLS_SERVICES[@]}" >/dev/null &&
        RESTARTED="restarted gateway, controlplane, prometheus and grafana"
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
  warn_unknown_settings
  # An install made from the offline bundle (OFFSERVE_VERSION in .env; Phase 6 step 4) runs
  # the images it loaded and never builds: building needs the internet.
  if [[ "$OFFSERVE_VERSION" != latest ]]; then
    NO_BUILD=1
  fi
  move_env_secrets
  check_permissions
  ensure_secret_files
  ensure_tls
  if ((NO_BUILD)); then
    require_images
  fi
  if compgen -G "secrets/*.new" >/dev/null; then
    finish_interrupted_rotations
  fi
  # A service already running with a certificate that was just replaced keeps the old one
  # until it restarts. Note which container runs now; up may recreate it anyway.
  local name
  declare -A running=()
  for name in "${RENEWED[@]}"; do
    running[$name]="$(DOCKER_GID=0 compose ps -q "$name" 2>/dev/null || true)"
  done
  # --remove-orphans: the prometheus-token service of Phase 5 step 3 is gone (rule 11).
  if ((NO_BUILD)); then
    compose up -d --no-build --pull never --remove-orphans
  else
    compose up -d --build --remove-orphans
  fi
  # Its volume, which held a copy of the metrics token, is not used any more.
  docker volume rm "${PROJECT}_promsecrets" >/dev/null 2>&1 || true
  for name in "${RENEWED[@]}"; do
    if [[ -n "${running[$name]}" && "${running[$name]}" == "$(DOCKER_GID=0 compose ps -q "$name" 2>/dev/null || true)" ]]; then
      compose restart "$name" >/dev/null 2>&1 || true
    fi
    [[ -n "${running[$name]}" && -n "${RENEW_REASON[$name]:-}" ]] || continue
    echo "Renewed the TLS certificate of $name (${RENEW_REASON[$name]}); restarted $name"
  done

  local port controlplane_url cacert="$PWD/certs/ca.crt" cli
  # OFFSERVE_CLI (in .env, set by the installer): the CLI from the bundle, run by its Python.
  cli="$(env_value OFFSERVE_CLI)"
  cli="${cli:-uv run --project cli platform}"
  port="$(grep '^CONTROLPLANE_PORT=' .env | cut -d= -f2- || true)"
  controlplane_url="https://127.0.0.1:${port:-8080}"

  echo "Waiting for the gateway, the control plane, Prometheus and Grafana (up to $((WAIT_SECONDS / 60)) min)..."
  local start=$SECONDS gateway controlplane prometheus grafana errors
  while true; do
    gateway="starting"
    controlplane="starting"
    prometheus="starting"
    grafana="starting"
    # Over HTTPS, trusting only the local CA (never -k).
    curl -fs --cacert "$cacert" -o /dev/null --max-time 3 "$GATEWAY_URL/healthz" && gateway="ok"
    curl -fs --cacert "$cacert" -o /dev/null --max-time 3 "$controlplane_url/healthz" && controlplane="ok"
    curl -fs --cacert "$cacert" -o /dev/null --max-time 3 "$PROMETHEUS_URL/-/ready" && prometheus="ok"
    curl -fs --cacert "$cacert" -o /dev/null --max-time 3 "$GRAFANA_URL/api/health" && grafana="ok"
    if [[ "$gateway" == "ok" && "$controlplane" == "ok" && "$prometheus" == "ok" &&
      "$grafana" == "ok" ]]; then
      break
    fi
    # A wrong value in .env stops the control plane or the gateway at once: say so now, instead
    # of waiting for the time limit.
    errors="$(settings_errors)"
    if [[ -n "$errors" ]]; then
      printf '%s\n' "$errors" >&2
      echo "The control plane or the gateway did not start because of a setting in .env (allowed values: docs/phase-2.md). Fix it, then run ./dev.sh up again." >&2
      exit 1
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

  # The installer prints its own setup lines (an install already has its admin and model), so
  # it asks for none of these developer hints (Phase 6 step 4).
  if [[ "${OFFSERVE_QUIET_UP:-}" == 1 ]]; then
    echo "offserve is up."
    return 0
  fi
  cat <<EOF

offserve is up.
  Gateway (OpenAI API): $GATEWAY_URL/v1
  Control plane:        $controlplane_url
  Prometheus:           $PROMETHEUS_URL (this machine only)
  Grafana:              $GRAFANA_URL (this machine only; user admin,
                        password: cat secrets/grafana_admin_password)

Use the CLI (HTTPS, trusting the local CA in certs/):
  export PLATFORM_URL="$controlplane_url" PLATFORM_CA_FILE="$cacert"; alias platform='$cli'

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
  print_trust_hint
}

cmd_down() {
  require_env
  # Stop the control plane first, or it would start the model containers again at once.
  compose stop controlplane
  local models
  models="$(project_models)"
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
    names=("${SECRETS[@]}" tls)
  elif [[ " ${SECRETS[*]} tls ca " == *" $1 "* ]]; then
    names=("$1")
  else
    echo "error: unknown secret $1 (one of: ${SECRETS[*]}, tls, ca, or all)" >&2
    exit 1
  fi
  require_env
  move_env_secrets
  check_permissions
  ensure_secret_files "${names[@]}"
  # A new CA replaces everything, so it needs no working CA (and may add TLS_EXTRA_NAMES).
  if [[ "${names[*]}" == ca ]]; then
    read_extra_names
  else
    ensure_tls
  fi
  DOCKER_GID="${DOCKER_GID:-$(docker_socket_group)}"
  export DOCKER_GID
  finish_interrupted_rotations
  for name in "${names[@]}"; do
    if [[ "$name" == tls || "$name" == ca ]]; then
      rotate_certificates "$name"
      refresh_copies
      restart_for "$name"
      echo "Rotated $name; $RESTARTED"
      if [[ "$name" == ca ]]; then
        echo "The local CA is new: import certs/ca.crt again wherever you trusted the old one."
        print_trust_hint
      fi
      record_rotation "$name" || audit_failed=1
      continue
    fi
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
    record_rotation "$name" || audit_failed=1
  done
  ((audit_failed == 0)) || exit 1
}

# Rule 16: who did it (their login name on this machine), and which secret; never the value.
record_rotation() {
  ensure_postgres
  if ! qcompose run --rm --no-deps -T -e OFFSERVE_ROTATED_BY="$(id -un)" controlplane \
    python -m controlplane.features.audit.rotation "$1" >/dev/null; then
    echo "warning: the rotation of $1 could not be recorded in the audit log" >&2
    return 1
  fi
}

# ---- the image and secret scan (Phase 5 step 6, rules 26 to 33) ----
# Trivy runs offline (no network, no database update), never gets the Docker socket, and reads
# each image from a `docker save` file in a private temporary folder, mounted read-only.
cmd_scan() {
  local update=0 image n=0 updated age work
  while (($#)); do
    case "$1" in
      --update-db) update=1 ;;
      *)
        usage >&2
        exit 1
        ;;
    esac
    shift
  done
  work="$(mktemp -d)"
  chmod 700 "$work"
  # shellcheck disable=SC2064  # the folder's name is known now
  trap "rm -rf '$work'" EXIT

  # The files to scan for secrets (scan fix, 2026-12-24), worked out before any image is scanned.
  # An install folder (it has .offserve-install.json) has no git: the program files the install
  # recorded, never .env, secrets/, certs/ or backups/, and nothing outside the folder; a missing
  # one is skipped with a warning. The dev folder: the files git tracks (rule 30).
  local files_label
  if [[ -f .offserve-install.json ]]; then
    files_label="installed program files"
    if ! python3 - "$work/files.list" <<'PY'; then
import json
import os
import sys

try:
    with open(".offserve-install.json") as state:
        files = json.load(state)["program_files"]
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise ValueError
except (OSError, ValueError, KeyError, TypeError):
    sys.exit(1)
missing = 0
with open(sys.argv[1], "wb") as out:
    for rel in files:
        parts = rel.split("/")
        if rel == ".env" or parts[0] in ("secrets", "certs", "backups"):
            continue
        if rel.startswith("/") or ".." in parts:
            continue
        if not os.path.isfile(rel):
            missing += 1
            continue
        out.write(rel.encode() + b"\0")
if missing == 1:
    print("warning: 1 program file listed in .offserve-install.json is missing; it was skipped", file=sys.stderr)
elif missing:
    print(f"warning: {missing} program files listed in .offserve-install.json are missing; they were skipped", file=sys.stderr)
PY
      echo "error: not a git repository or an offserve install folder; cannot list the program files to scan" >&2
      exit 1
    fi
  elif git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    files_label="git-tracked files"
    git ls-files -z >"$work/files.list"
  else
    echo "error: not a git repository or an offserve install folder; cannot list the program files to scan" >&2
    exit 1
  fi

  # Rule 32: every exception needs a reason and an end date at most 90 days ahead.
  python3 deploy/scan/evaluate.py check-ignore .trivyignore.yaml || exit 1

  local cache="${PROJECT}_trivy-cache"
  if [[ -n "${TRIVY_CACHE_DIR:-}" ]]; then
    mkdir -p "$TRIVY_CACHE_DIR"
    cache="$(cd "$TRIVY_CACHE_DIR" && pwd)"
  fi
  if ((update)); then
    # Rules 26 and 27: the only steps that use the internet. Trivy skips the download if its
    # database is less than a day old. The files are made readable for the offline runs.
    if ! docker pull "$TRIVY_IMAGE"; then
      echo "error: could not download the Trivy image; check the internet connection" >&2
      exit 1
    fi
    echo "Updating the vulnerability database (about 155 MB to download; skipped if less than a day old)..."
    if ! docker run --rm --pull never --security-opt no-new-privileges:true -v "$cache:/cache" \
      --entrypoint /bin/sh "$TRIVY_IMAGE" -c \
      "trivy --cache-dir /cache image --download-db-only --db-repository $TRIVY_DB_REPOSITORY --no-progress --quiet && chmod -R a+rX /cache"; then
      echo "error: could not download the vulnerability database; check the internet connection" >&2
      exit 1
    fi
  fi
  if ! docker image inspect "$TRIVY_IMAGE" >/dev/null 2>&1; then
    echo "error: the Trivy image is not on this machine; run ./dev.sh scan --update-db once with internet" >&2
    exit 1
  fi
  local trivy=(docker run --rm --pull never --network none --user "$(id -u):$(id -g)" --read-only
    --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true -e HOME=/tmp
    -v "$cache:/cache:ro")

  # Rule 28: the database's date; old is only a warning, none stops.
  updated="$("${trivy[@]}" "$TRIVY_IMAGE" --cache-dir /cache version --format json 2>/dev/null |
    python3 -c 'import json, sys; print((json.load(sys.stdin).get("VulnerabilityDB") or {}).get("UpdatedAt", ""))' 2>/dev/null || true)"
  if [[ -z "$updated" ]]; then
    echo "error: no vulnerability database; run ./dev.sh scan --update-db once with internet" >&2
    exit 1
  fi
  age=$((($(date -u +%s) - $(date -u -d "$updated" +%s)) / 86400))
  echo "Vulnerability database: ${updated:0:10} ($age days old)"
  if ((age > DB_WARN_DAYS)); then
    echo "warning: the vulnerability database is $age days old; run ./dev.sh scan --update-db with internet to refresh it" >&2
  fi

  for image in "${SCAN_OURS[@]}"; do
    if ! docker image inspect "$image" >/dev/null 2>&1; then
      echo "error: image $image is not on this machine; run ./dev.sh up first" >&2
      exit 1
    fi
  done

  local scan_args=(-v "$work:/scan:ro" -v "$PWD/.trivyignore.yaml:/config/.trivyignore.yaml:ro"
    "$TRIVY_IMAGE" --cache-dir /cache)
  local common=(--skip-db-update --skip-java-db-update --offline-scan --cache-backend memory
    --ignorefile /config/.trivyignore.yaml --format json --quiet)
  local targets=() skipped=() kind
  for image in "${SCAN_OURS[@]}" "${SCAN_THIRD_PARTY[@]}"; do
    kind=third-party
    [[ " ${SCAN_OURS[*]} " == *" $image "* ]] && kind=ours
    if ! docker image inspect "$image" >/dev/null 2>&1; then
      echo "$image: skipped (not on this machine)"
      skipped+=(--skipped "$image")
      continue
    fi
    n=$((n + 1))
    echo "Scanning $image..."
    if ! docker save -o "$work/image.tar" "$image" ||
      ! "${trivy[@]}" "${scan_args[@]}" image --input /scan/image.tar --scanners vuln,secret \
        "${common[@]}" >"$work/report-$n.json"; then
      echo "error: the scan of $image failed; see the message above" >&2
      exit 1
    fi
    rm -f "$work/image.tar"
    targets+=(--target "$kind" "$image" "$work/report-$n.json")
  done

  # Rule 30 and the scan fix: the files listed above (never .env, secrets/ or anything else git
  # ignores; in an install, never .env, secrets/, certs/ or backups/).
  echo "Scanning the $files_label for secrets..."
  mkdir "$work/src"
  tar --null --ignore-failed-read -T "$work/files.list" -cf - 2>/dev/null | tar -xf - -C "$work/src"
  if ! "${trivy[@]}" "${scan_args[@]}" fs /scan/src --scanners secret "${common[@]}" >"$work/report-git.json"; then
    echo "error: the scan of the $files_label failed; see the message above" >&2
    exit 1
  fi
  targets+=(--target git "$files_label" "$work/report-git.json")

  # Rules 31 and 33: the table, the JSON report, and exit 1 if something blocks.
  mkdir -p reports
  python3 deploy/scan/evaluate.py report --out "reports/scan-$(date +%Y%m%d-%H%M).json" \
    --database-date "$updated" "${targets[@]}" "${skipped[@]}"
}

load_settings

case "${1:-}" in
  init) cmd_init ;;
  up) shift; cmd_up "$@" ;;
  down) cmd_down ;;
  logs) shift; cmd_logs "$@" ;;
  reset-admin) shift; cmd_reset_admin "$@" ;;
  rotate) shift; cmd_rotate "$@" ;;
  certs) cmd_certs ;;
  scan) shift; cmd_scan "$@" ;;
  bundle) shift; exec python3 bundle/build.py "$@" ;;
  signing-key) shift; exec python3 bundle/sign.py signing-key "$@" ;;
  sign) shift; exec python3 bundle/sign.py sign "$@" ;;
  -h | --help | help | "") usage ;;
  *)
    usage >&2
    exit 1
    ;;
esac
