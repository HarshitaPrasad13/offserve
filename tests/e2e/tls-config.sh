#!/usr/bin/env bash
# Checks HTTPS with a local CA (Phase 5 step 6) without starting the stack.
#
# The first part runs a copy of dev.sh in a scratch folder with stand-ins for docker and curl
# and the real openssl, so certificates are really made and checked but nothing starts and the
# real secrets/ and certs/ are never touched (rules 1 to 4, 10, 13, 18 to 21, 23 and 24). The
# second part reads the Compose file and the Prometheus and Grafana config (rules 5 to 9, 15
# and 16) and searches every git file for a way to turn certificate checks off (rule 17). Never
# prints a private key: only checks read them.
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
# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

SERVICES=(gateway controlplane prometheus grafana)

mkdir -p "$TMP/bin" "$TMP/run"
# Stand-in for docker: logs its arguments (one call per line). `compose ps -q` gives the same
# container each time (so a running service is not recreated by up). The password hash and
# psql calls of rotate succeed.
cat >"$TMP/bin/docker" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$TMP/docker.log"
case " \$* " in
  *" controlplane.core.scram "*) cat >/dev/null; echo 'SCRAM-SHA-256\$4096:c2FsdA==\$c3RvcmVk:c2VydmVy' ;;
  *" postgres psql "*) cat >/dev/null ;;
  *" ps -q "*) echo 0123456789ab ;;
  *" run --rm "*"postgres:17"*) echo 988 ;;
esac
exit 0
EOF
# Stand-in for curl: logs its arguments, says every service is ready.
cat >"$TMP/bin/curl" <<EOF
#!/usr/bin/env bash
echo "\$*" >>"$TMP/curl.log"
exit 0
EOF
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"
R="$TMP/run"

devsh() {
  : >"$TMP/docker.log"
  : >"$TMP/curl.log"
  CODE=0
  (cd "$R" && PATH="$TMP/bin:$PATH" WSL_DISTRO_NAME="${DISTRO:-}" ./dev.sh "$@") >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}
mode() { stat -c %a "$R/$1" 2>/dev/null || echo none; }
# line PATTERN: the number of the first docker.log line matching PATTERN, or 0.
line() {
  local n
  n="$({ grep -nE -- "$1" "$TMP/docker.log" || true; } | head -1 | cut -d: -f1)"
  echo "${n:-0}"
}
fresh() {
  rm -rf "$R/secrets" "$R/certs" "$R/.env"
  (cd "$R" && PATH="$TMP/bin:$PATH" ./dev.sh init >/dev/null 2>&1) || true
}
# A step 5 install: settings in .env, the 7 secrets in files, no certificates yet.
step5_install() {
  fresh
  rm -rf "$R/certs" "$R/secrets/ca.key" "$R"/secrets/*_tls.key
}
fp() { openssl x509 -in "$R/certs/$1.crt" -noout -fingerprint -sha256 2>/dev/null || echo none; }
keyfp() { sha256sum "$R/secrets/$1" 2>/dev/null | cut -c1-64 || echo none; }
# lifetime FILE: whole days between the certificate's start and end.
lifetime() {
  local start end
  start="$(openssl x509 -in "$1" -noout -startdate | cut -d= -f2)"
  end="$(openssl x509 -in "$1" -noout -enddate | cut -d= -f2)"
  echo $((($(date -d "$end" +%s) - $(date -d "$start" +%s)) / 86400))
}
# names FILE: the certificate's names, sorted, as "DNS:x IP:y".
names() {
  openssl x509 -in "$1" -noout -ext subjectAltName 2>/dev/null | tail -n +2 | tr ',' '\n' |
    sed -e 's/^ *//' -e 's/IP Address:/IP:/' | grep . | sort | paste -sd' ' || true
}
# allowed FILE: the names a CA may sign, sorted.
allowed() {
  openssl x509 -in "$1" -noout -ext nameConstraints 2>/dev/null | sed -n '/Permitted:/,$p' |
    tail -n +2 | sed 's/^ *//' | grep . | sort | paste -sd' ' || true
}
verifies() { openssl verify -CAfile "$R/certs/ca.crt" "$R/certs/$1.crt" >/dev/null 2>&1; }
key_matches() {
  [[ "$(openssl pkey -in "$R/secrets/$1_tls.key" -pubout 2>/dev/null)" == \
    "$(openssl x509 -in "$R/certs/$1.crt" -noout -pubkey 2>/dev/null)" ]]
}
# issue SERVICE DAYS SAN [CAKEY CACRT]: replaces a service's key and certificate with one
# that lasts DAYS days and has the names SAN, signed by the local CA (or the one given).
issue() {
  local ca_key="${4:-$R/secrets/ca.key}" ca_crt="${5:-$R/certs/ca.crt}"
  printf 'subjectAltName=%s\nextendedKeyUsage=serverAuth\n' "$3" >"$TMP/ext"
  (
    umask 077
    mkdir -p "$R/secrets" "$R/certs"
    openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$R/secrets/$1_tls.key" 2>/dev/null &&
      openssl req -new -key "$R/secrets/$1_tls.key" -subj "/CN=$1" -out "$TMP/csr" 2>/dev/null &&
      openssl x509 -req -in "$TMP/csr" -CA "$ca_crt" -CAkey "$ca_key" -days "$2" -sha256 \
        -set_serial "0x$(openssl rand -hex 8)" -extfile "$TMP/ext" -out "$R/certs/$1.crt" 2>/dev/null
  ) || true
  chmod 644 "$R/certs/$1.crt" 2>/dev/null || true
}
# leaked: true if a private key is in the output or in a docker or curl command line.
leaked() {
  local key
  [[ "$OUT" == *"PRIVATE KEY"* ]] && return 0
  for key in "$R"/secrets/*.key; do
    [[ -f "$key" ]] || continue
    grep -v -- '-----' "$key" | while read -r part; do
      [[ -n "$part" ]] || continue
      if [[ "$OUT" == *"$part"* ]] || grep -qF -- "$part" "$TMP/docker.log" "$TMP/curl.log"; then echo leak; fi
    done | grep -q leak && return 0
  done
  return 1
}

STANDARD="DNS:controlplane DNS:gateway DNS:grafana DNS:localhost DNS:prometheus IP:127.0.0.1/255.255.255.255"

# ---- rule 1: init makes the CA and the certificates, offline, with the host's openssl ----
rm -rf "$R/secrets" "$R/certs" "$R/.env"
devsh init
modes="$(mode secrets/ca.key) $(mode certs/ca.crt)"
for s in "${SERVICES[@]}"; do modes+=" $(mode "secrets/${s}_tls.key") $(mode "certs/$s.crt")"; done
check "rule 1: init makes secrets/ca.key and 4 keys (600), certs/ca.crt and 4 certificates (644)" \
  "0 600 644 600 644 600 644 600 644 600 644" "$CODE $modes"
if [[ "$OUT" == *"Created a local CA and TLS certificates for gateway, controlplane, prometheus and grafana"* ]]; then
  pass "rule 1: init says it made them"
else
  fail "rule 1: init says it made them"
fi
check "rule 1: init needs no docker (no image, no network)" "0" "$(wc -l <"$TMP/docker.log")"
if leaked; then fail "rule 1: no private key is printed"; else pass "rule 1: no private key is printed"; fi
if [[ "$(mode certs)" == 755 && "$(mode secrets)" == 700 ]]; then
  pass "rule 1: certs/ can be read by everyone (it holds no secret); secrets/ stays 700"
else
  fail "rule 1: certs/ can be read by everyone (it holds no secret); secrets/ stays 700 ($(mode certs) $(mode secrets))"
fi

# ---- rule 2: algorithm, lifetimes, CA-only ----
CA_TEXT="$(openssl x509 -in "$R/certs/ca.crt" -noout -text 2>/dev/null || true)"
if [[ "$CA_TEXT" == *"ASN1 OID: prime256v1"* && "$CA_TEXT" == *"ecdsa-with-SHA256"* ]] &&
  [[ "$(openssl pkey -in "$R/secrets/ca.key" -noout -text 2>/dev/null | grep -c prime256v1)" -ge 1 ]]; then
  pass "rule 2: the CA is ECDSA P-256 with SHA-256"
else
  fail "rule 2: the CA is ECDSA P-256 with SHA-256"
fi
check "rule 2: the CA lasts 1826 days" "1826" "$(lifetime "$R/certs/ca.crt" 2>/dev/null || echo none)"
basic="$(openssl x509 -in "$R/certs/ca.crt" -noout -ext basicConstraints,keyUsage 2>/dev/null | sed 's/^ *//' | paste -sd'|' || true)"
check "rule 2: the CA is a CA only (pathlen 0), signing certificates and nothing else" \
  "X509v3 Basic Constraints: critical|CA:TRUE, pathlen:0|X509v3 Key Usage: critical|Certificate Sign, CRL Sign" "$basic"
for s in "${SERVICES[@]}"; do
  text="$(openssl x509 -in "$R/certs/$s.crt" -noout -text 2>/dev/null || true)"
  if [[ "$(lifetime "$R/certs/$s.crt" 2>/dev/null || echo 0)" == 365 && "$text" == *"ASN1 OID: prime256v1"* &&
    "$text" == *"ecdsa-with-SHA256"* && "$text" == *"CA:FALSE"* && "$text" == *"TLS Web Server Authentication"* ]] &&
    verifies "$s" && key_matches "$s"; then
    pass "rule 2: $s's certificate lasts 365 days, P-256, not a CA, for servers, signed by the CA"
  else
    fail "rule 2: $s's certificate lasts 365 days, P-256, not a CA, for servers, signed by the CA"
  fi
done

# ---- rule 3: the CA can sign only our names ----
check "rule 3: the CA may sign only gateway, controlplane, prometheus, grafana, localhost and 127.0.0.1" \
  "$STANDARD" "$(allowed "$R/certs/ca.crt")"
if openssl x509 -in "$R/certs/ca.crt" -noout -ext nameConstraints 2>/dev/null | grep -q 'critical'; then
  pass "rule 3: the name limit is marked critical (software that does not know it refuses the CA)"
else
  fail "rule 3: the name limit is marked critical (software that does not know it refuses the CA)"
fi
cp -p "$R/certs/grafana.crt" "$TMP/grafana.crt.kept" 2>/dev/null || true
cp -p "$R/secrets/grafana_tls.key" "$TMP/grafana_tls.key.kept" 2>/dev/null || true
issue grafana 30 "DNS:example.com"
if { openssl verify -CAfile "$R/certs/ca.crt" "$R/certs/grafana.crt" 2>&1 || true; } | grep -q 'permitted subtree violation'; then
  pass "rule 3: a certificate the CA signs for another name (example.com) is refused"
else
  fail "rule 3: a certificate the CA signs for another name (example.com) is refused"
fi
cp -p "$TMP/grafana.crt.kept" "$R/certs/grafana.crt" 2>/dev/null || true
cp -p "$TMP/grafana_tls.key.kept" "$R/secrets/grafana_tls.key" 2>/dev/null || true

# ---- rule 4: the names of each certificate; TLS_EXTRA_NAMES ----
for s in "${SERVICES[@]}"; do
  check "rule 4: $s's certificate covers $s, localhost and 127.0.0.1" \
    "$(printf '%s\n' "DNS:$s" DNS:localhost IP:127.0.0.1 | sort | paste -sd' ')" "$(names "$R/certs/$s.crt")"
done
echo 'TLS_EXTRA_NAMES=myhost,192.168.1.20' >>"$R/.env"
before="$(fp ca)"
devsh up
if [[ "$CODE" == 1 && "$OUT" == *"the local CA does not allow myhost, 192.168.1.20 (from TLS_EXTRA_NAMES); run ./dev.sh rotate ca"* &&
  "$(line ' up -d')" == 0 && "$(fp ca)" == "$before" ]]; then
  pass "rule 4: new TLS_EXTRA_NAMES stop up until ./dev.sh rotate ca (nothing started, CA unchanged)"
else
  fail "rule 4: new TLS_EXTRA_NAMES stop up until ./dev.sh rotate ca (exit $CODE)"
fi
devsh rotate ca
check "rule 4: after rotate ca, the CA also allows myhost and 192.168.1.20" \
  "DNS:controlplane DNS:gateway DNS:grafana DNS:localhost DNS:myhost DNS:prometheus IP:127.0.0.1/255.255.255.255 IP:192.168.1.20/255.255.255.255" \
  "$(allowed "$R/certs/ca.crt")"
check "rule 4: and the gateway's certificate covers them" \
  "DNS:gateway DNS:localhost DNS:myhost IP:127.0.0.1 IP:192.168.1.20" "$(names "$R/certs/gateway.crt")"
sed -i 's/^TLS_EXTRA_NAMES=.*/TLS_EXTRA_NAMES=bad_name!/' "$R/.env"
devsh up
if [[ "$CODE" == 1 && "$OUT" == *'TLS_EXTRA_NAMES: "bad_name!" is not a host name or an IPv4 address'* && "$(line ' up -d')" == 0 ]]; then
  pass "rule 4: a TLS_EXTRA_NAMES entry that is not a name or an IPv4 address is refused"
else
  fail "rule 4: a TLS_EXTRA_NAMES entry that is not a name or an IPv4 address is refused (exit $CODE)"
fi
sed -i '/^TLS_EXTRA_NAMES=/d' "$R/.env"

# ---- rules 1 and 23: never overwritten; one up upgrades a step 5 install ----
fresh
before="$(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key)"
devsh up
after="$(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key)"
if [[ "$CODE" == 0 && "$after" == "$before" && "$OUT" != *"Renewed"* && "$(line ' restart ')" == 0 ]]; then
  pass "rule 1: up never replaces a CA or certificate that is still good, and restarts nothing"
else
  fail "rule 1: up never replaces a CA or certificate that is still good, and restarts nothing (exit $CODE)"
fi
devsh init
check "rule 1: init on an install changes nothing" "1 $before" "$CODE $(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key)"
step5_install
secrets_before="$(cd "$R/secrets" && cat postgres_password admin_token grafana_admin_password | sha256sum)"
devsh up
ok=1
for s in "${SERVICES[@]}"; do verifies "$s" && key_matches "$s" || ok=0; done
if [[ "$CODE" == 0 && "$ok" == 1 && "$OUT" == *"Created a local CA and TLS certificates"* &&
  "$(cd "$R/secrets" && cat postgres_password admin_token grafana_admin_password | sha256sum)" == "$secrets_before" ]]; then
  pass "rule 23: one up upgrades a step 5 install: CA and certificates made, the 7 secrets kept"
else
  fail "rule 23: one up upgrades a step 5 install: CA and certificates made, the 7 secrets kept (exit $CODE)"
fi
if (($(line ' up -d') > 0)) && [[ "$(line 'pull')" == 0 ]]; then
  pass "rule 23: the CA and certificates are made before anything starts, with no download"
else
  fail "rule 23: the CA and certificates are made before anything starts, with no download"
fi

# ---- rules 10, 13 and 24: what up prints and how it waits ----
fresh
DISTRO=Ubuntu devsh up
setup="export PLATFORM_URL=\"https://127.0.0.1:8080\" PLATFORM_CA_FILE=\"$R/certs/ca.crt\"; alias platform='uv run --project cli platform'"
if [[ "$OUT" == *"$setup"* ]]; then
  pass "rule 10: up prints the new one-line setup, with the real path of certs/ca.crt"
else
  fail "rule 10: up prints the new one-line setup, with the real path of certs/ca.crt"
fi
if [[ "$OUT" == *"Gateway (OpenAI API): https://localhost:8000/v1"* && "$OUT" == *"Control plane:        https://127.0.0.1:8080"* &&
  "$OUT" == *"Prometheus:           https://127.0.0.1:9090"* && "$OUT" == *"Grafana:              https://127.0.0.1:3000"* ]]; then
  pass "rule 8: up prints the https addresses"
else
  fail "rule 8: up prints the https addresses"
fi
winpath="\\\\wsl\$\\Ubuntu${R//\//\\}\\certs\\ca.crt"
if [[ "$OUT" == *"certutil -user -addstore Root \"$winpath\""* ]]; then
  pass "rule 24: up prints the Windows command to trust the CA (certutil, current user's Root store)"
else
  fail "rule 24: up prints the Windows command to trust the CA (expected: certutil -user -addstore Root \"$winpath\")"
fi
waits="$(grep -cE -- "--cacert $R/certs/ca.crt .*https://(localhost:8000/healthz|127\.0\.0\.1:8080/healthz|127\.0\.0\.1:9090/-/ready|127\.0\.0\.1:3000/api/health)" "$TMP/curl.log" || true)"
if ((waits >= 4)) && ! grep -qE 'http://' "$TMP/curl.log"; then
  pass "rule 13: up waits for the 4 services over https, trusting only certs/ca.crt"
else
  fail "rule 13: up waits for the 4 services over https, trusting only certs/ca.crt ($waits)"
fi
if grep -qiE 'certutil|addstore|update-ca-certificates|trust anchor' <(grep -vE '^\s*(#|echo|printf|  certutil)' "$R/dev.sh" | grep -vF 'certutil -user -addstore Root' || true); then
  fail "rule 24: dev.sh never changes a trust store itself"
else
  pass "rule 24: dev.sh never changes a trust store itself"
fi

# ---- rule 18: renewal and the CA warning ----
fresh
issue gateway 21 "DNS:gateway,DNS:localhost,IP:127.0.0.1"
before_cp="$(fp controlplane)"
devsh up
if [[ "$CODE" == 0 && "$OUT" == *"Renewed the TLS certificate of gateway (it had 21 days left); restarted gateway"* &&
  "$(lifetime "$R/certs/gateway.crt" 2>/dev/null)" == 365 ]] && verifies gateway && key_matches gateway; then
  pass "rule 18: up renews a certificate with fewer than 30 days left, and says so"
else
  fail "rule 18: up renews a certificate with fewer than 30 days left, and says so (exit $CODE)"
fi
if (($(line ' up -d') > 0 && $(line 'restart gateway$') > $(line ' up -d'))) && [[ "$(fp controlplane)" == "$before_cp" ]]; then
  pass "rule 18: only the renewed service is restarted, after up; the others are kept"
else
  fail "rule 18: only the renewed service is restarted, after up; the others are kept"
fi
issue gateway 31 "DNS:gateway,DNS:localhost,IP:127.0.0.1"
before="$(fp gateway)"
devsh up
check "rule 18: a certificate with 31 days left is kept" "$before" "$(fp gateway)"
issue grafana 300 "DNS:grafana,IP:127.0.0.1"
devsh up
if [[ "$OUT" == *"Renewed the TLS certificate of grafana (its names changed); restarted grafana"* &&
  "$(names "$R/certs/grafana.crt")" == "DNS:grafana DNS:localhost IP:127.0.0.1" ]]; then
  pass "rule 18: up renews a certificate whose names are wrong"
else
  fail "rule 18: up renews a certificate whose names are wrong"
fi
(
  umask 077
  openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$TMP/other.key" 2>/dev/null
  openssl req -x509 -new -key "$TMP/other.key" -subj "/CN=other" -days 30 -out "$TMP/other.crt" 2>/dev/null
)
issue prometheus 300 "DNS:prometheus,DNS:localhost,IP:127.0.0.1" "$TMP/other.key" "$TMP/other.crt"
devsh up
if [[ "$OUT" == *"Renewed the TLS certificate of prometheus (it was not signed by the local CA); restarted prometheus"* ]] &&
  verifies prometheus; then
  pass "rule 18: up renews a certificate signed by another CA"
else
  fail "rule 18: up renews a certificate signed by another CA"
fi
(umask 077; openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$R/secrets/controlplane_tls.key" 2>/dev/null)
devsh up
if [[ "$OUT" == *"Renewed the TLS certificate of controlplane (its key did not match); restarted controlplane"* ]] &&
  key_matches controlplane; then
  pass "rule 18: up renews a certificate whose key does not match"
else
  fail "rule 18: up renews a certificate whose key does not match"
fi
rm -f "$R/certs/grafana.crt"
devsh up
if [[ "$OUT" == *"Renewed the TLS certificate of grafana (it was missing); restarted grafana"* ]] && verifies grafana; then
  pass "rule 18: up makes a missing certificate again"
else
  fail "rule 18: up makes a missing certificate again"
fi
# A CA with 100 days left (same key, so the certificates still verify).
(
  cd "$R"
  openssl req -x509 -new -key secrets/ca.key -subj "/CN=offserve local CA" -days 100 -sha256 \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "nameConstraints=critical,permitted;DNS:gateway,permitted;DNS:controlplane,permitted;DNS:prometheus,permitted;DNS:grafana,permitted;DNS:localhost,permitted;IP:127.0.0.1/255.255.255.255" \
    -out certs/ca.crt 2>/dev/null
) || true
devsh up
expires="$(date -u -d "$(openssl x509 -in "$R/certs/ca.crt" -noout -enddate 2>/dev/null | cut -d= -f2)" +%F 2>/dev/null || true)"
if [[ "$CODE" == 0 && "$OUT" == *"warning: the local CA expires on $expires; run ./dev.sh rotate ca"* && "$(line ' up -d')" != 0 ]]; then
  pass "rule 18: up warns when the CA has fewer than 180 days left, and still starts"
else
  fail "rule 18: up warns when the CA has fewer than 180 days left, and still starts (exit $CODE)"
fi
fresh
devsh up
if [[ "$OUT" != *"warning: the local CA"* ]]; then pass "rule 18: no warning for a new CA"; else fail "rule 18: no warning for a new CA"; fi

# ---- rule 19: ./dev.sh certs ----
devsh certs
ok=1
for s in "${SERVICES[@]}"; do
  [[ "$OUT" == *"$s (certs/$s.crt): expires $(date -u -d '+365 days' +%F) (365 days left); names $s, localhost, 127.0.0.1"* ]] || ok=0
done
if [[ "$CODE" == 0 && "$ok" == 1 &&
  "$OUT" == *"local CA (certs/ca.crt): expires $(date -u -d '+1826 days' +%F) (1826 days left); may sign gateway, controlplane, prometheus, grafana, localhost, 127.0.0.1"* ]]; then
  pass "rule 19: ./dev.sh certs prints each certificate's names and expiry date"
else
  fail "rule 19: ./dev.sh certs prints each certificate's names and expiry date"
fi
if leaked; then fail "rule 19: ./dev.sh certs prints no key"; else pass "rule 19: ./dev.sh certs prints no key"; fi

# ---- rule 20: rotate tls ----
fresh
ca_before="$(fp ca) $(keyfp ca.key)"
declare -A OLD_CRT OLD_KEY
for s in "${SERVICES[@]}"; do OLD_CRT[$s]="$(fp "$s")"; OLD_KEY[$s]="$(keyfp "${s}_tls.key")"; done
devsh rotate tls
ok=1
for s in "${SERVICES[@]}"; do
  [[ "$(fp "$s")" != "${OLD_CRT[$s]}" && "$(keyfp "${s}_tls.key")" != "${OLD_KEY[$s]}" &&
    "$(mode "secrets/${s}_tls.key") $(mode "certs/$s.crt")" == "600 644" ]] && verifies "$s" && key_matches "$s" || ok=0
done
if [[ "$CODE" == 0 && "$ok" == 1 && "$(fp ca) $(keyfp ca.key)" == "$ca_before" ]]; then
  pass "rule 20: rotate tls gives the 4 services new keys and certificates from the same CA"
else
  fail "rule 20: rotate tls gives the 4 services new keys and certificates from the same CA (exit $CODE)"
fi
refresh="$(line 'run --rm --no-deps secrets')"
restart="$(line 'restart gateway controlplane prometheus grafana$')"
audit="$(line "run --rm --no-deps -T -e OFFSERVE_ROTATED_BY=[^ ]+ controlplane python -m controlplane.features.audit.rotation tls\$")"
if [[ "$OUT" == *"Rotated tls; restarted gateway, controlplane, prometheus and grafana"* ]] &&
  ((refresh > 0 && restart > refresh && audit > restart)); then
  pass "rules 20 and 21: rotate tls copies the keys, restarts the 4 services, then records secrets.rotate tls"
else
  fail "rules 20 and 21: rotate tls copies the keys, restarts the 4 services, then records secrets.rotate tls ($refresh $restart $audit)"
fi
if leaked; then fail "rule 20: rotate tls prints no key"; else pass "rule 20: rotate tls prints no key"; fi
if compgen -G "$R/secrets/*.new" >/dev/null || compgen -G "$R/certs/*.new" >/dev/null; then
  fail "rule 21: rotate tls leaves no .new file"
else
  pass "rule 21: rotate tls leaves no .new file"
fi
devsh rotate all
order="$({ grep -o 'Rotated [a-z_]*' "$TMP/out" || true; } | cut -d' ' -f2 | paste -sd' ')"
check "rule 20: rotate all does the 7 secrets, then tls, and never the CA" \
  "postgres_password gateway_db_password controlplane_db_password admin_token routes_token metrics_token grafana_admin_password tls" "$order"
check "rule 20: rotate all keeps the CA" "$ca_before" "$(fp ca) $(keyfp ca.key)"

# ---- rule 21: rotate ca ----
fresh
for s in "${SERVICES[@]}"; do cp "$R/certs/$s.crt" "$TMP/old-$s.crt" 2>/dev/null || true; done
cp "$R/certs/ca.crt" "$TMP/old-ca.crt" 2>/dev/null || true
ca_before="$(fp ca) $(keyfp ca.key)"
DISTRO=Ubuntu devsh rotate ca
ok=1
for s in "${SERVICES[@]}"; do verifies "$s" && key_matches "$s" || ok=0; done
if [[ "$CODE" == 0 && "$ok" == 1 && "$(fp ca) $(keyfp ca.key)" != "$ca_before" && "$(mode secrets/ca.key)" == 600 &&
  "$(lifetime "$R/certs/ca.crt" 2>/dev/null)" == 1826 && "$(allowed "$R/certs/ca.crt")" == "$STANDARD" ]]; then
  pass "rule 21: rotate ca makes a new CA and new certificates signed by it"
else
  fail "rule 21: rotate ca makes a new CA and new certificates signed by it (exit $CODE)"
fi
if openssl verify -CAfile "$R/certs/ca.crt" "$TMP/old-gateway.crt" >/dev/null 2>&1 ||
  openssl verify -CAfile "$TMP/old-ca.crt" "$R/certs/gateway.crt" >/dev/null 2>&1; then
  fail "rule 21: old certificates are not trusted by the new CA, nor new ones by the old CA"
else
  pass "rule 21: old certificates are not trusted by the new CA, nor new ones by the old CA"
fi
audit="$(line "controlplane.features.audit.rotation ca\$")"
restart="$(line 'restart gateway controlplane prometheus grafana$')"
if [[ "$OUT" == *"Rotated ca; restarted gateway, controlplane, prometheus and grafana"* && "$OUT" == *"certutil -user -addstore Root"* &&
  "$OUT" == *"import"*"again"* ]] && ((restart > 0 && audit > restart)); then
  pass "rule 21: rotate ca restarts the 4 services, records secrets.rotate ca, and says to import the CA into Windows again"
else
  fail "rule 21: rotate ca restarts the 4 services, records secrets.rotate ca, and says to import the CA into Windows again"
fi
if leaked; then fail "rule 21: rotate ca prints no key"; else pass "rule 21: rotate ca prints no key"; fi

# rule 21: no lockout. A failure while making the new certificates changes nothing.
mkdir -p "$TMP/failbin"
cat >"$TMP/failbin/openssl" <<EOF
#!/usr/bin/env bash
# Fails when asked to sign a certificate request; everything else goes to the real openssl.
[[ " \$* " == *" x509 -req "* ]] && exit 1
exec $(command -v openssl) "\$@"
EOF
chmod +x "$TMP/failbin/openssl"
fresh
before="$(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key; for s in "${SERVICES[@]}"; do keyfp "${s}_tls.key"; done)"
for cmd in "rotate ca" "rotate tls"; do
  : >"$TMP/docker.log"
  CODE=0
  # shellcheck disable=SC2086  # two words: the command and its argument
  (cd "$R" && PATH="$TMP/failbin:$TMP/bin:$PATH" ./dev.sh $cmd) >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
  after="$(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key; for s in "${SERVICES[@]}"; do keyfp "${s}_tls.key"; done)"
  if [[ "$CODE" == 1 && "$after" == "$before" && "$OUT" == *"could not make the new certificates; nothing was changed"* &&
    "$(line 'restart')" == 0 ]] && ! compgen -G "$R/secrets/*.new" >/dev/null && ! compgen -G "$R/certs/*.new" >/dev/null; then
    pass "rule 21: if $cmd fails half way, the old CA, keys and certificates stay and nothing restarts"
  else
    fail "rule 21: if $cmd fails half way, the old CA, keys and certificates stay and nothing restarts (exit $CODE)"
  fi
done
# Left-over .new files (a rotation stopped half way) are removed by up; what is in use stays.
(umask 077; printf 'x' >"$R/secrets/ca.key.new"; printf 'x' >"$R/secrets/gateway_tls.key.new")
mkdir -p "$R/certs" && printf x >"$R/certs/gateway.crt.new"
devsh up
if [[ "$CODE" == 0 && "$(for s in ca "${SERVICES[@]}"; do fp "$s"; done; keyfp ca.key; for s in "${SERVICES[@]}"; do keyfp "${s}_tls.key"; done)" == "$before" ]] &&
  ! compgen -G "$R/secrets/*.new" >/dev/null && ! compgen -G "$R/certs/*.new" >/dev/null; then
  pass "rule 21: up removes the .new files of a rotation that stopped half way and keeps what is in use"
else
  fail "rule 21: up removes the .new files of a rotation that stopped half way and keeps what is in use (exit $CODE)"
fi
devsh rotate nonsense
if [[ "$CODE" == 1 && "$OUT" == *"unknown secret nonsense"*"tls, ca, or all"* ]]; then
  pass "rules 20 and 21: the list of names in the error includes tls and ca"
else
  fail "rules 20 and 21: the list of names in the error includes tls and ca"
fi

# ---- rule 5: ca.key never leaves secrets/; git ignores secrets/ and certs/ ----
ignored=1
for path in secrets/ca.key secrets/gateway_tls.key certs/ca.crt certs/gateway.crt certs/anything; do
  git -C "$ROOT" check-ignore -q "$path" || ignored=0
done
if ((ignored)); then pass "rule 5: git ignores secrets/ and certs/"; else fail "rule 5: git ignores secrets/ and certs/"; fi
tracked="$(git -C "$ROOT" ls-files secrets certs | paste -sd' ')"
check "rule 5: no file in secrets/ or certs/ is in git" "" "$tracked"

# ---- Compose, Prometheus and Grafana config ----
compose_env=(MODELS_DIR=/tmp DOCKER_GID=0)
JSON="$(env "${compose_env[@]}" docker compose -p offserve -f deploy/compose/compose.yaml --env-file /dev/null \
  config --format json 2>"$TMP/cfgerr" || cat "$TMP/cfgerr")"
q() {
  python3 -c '
import json, sys
try:
    c = json.loads(sys.argv[1])
    s = c["services"]
    def vols(name):
        return [(v.get("type"), v.get("source"), v.get("target"), bool(v.get("read_only")))
                for v in s[name].get("volumes", [])]
    def cmd(name):
        c = s[name].get("command") or []
        return " ".join(c) if isinstance(c, list) else c
    def health(name):
        return " ".join(s[name]["healthcheck"]["test"])
    print(json.dumps(eval(sys.argv[2])))
except Exception as exc:
    print("error:", type(exc).__name__, exc)' "$JSON" "$1"
}
CERTS="$ROOT/certs"

# rule 5: ca.key is mounted by no service; the secrets service sees an empty file in its place.
check "rule 5: no service mounts ca.key (the secrets service sees /dev/null in its place)" \
  '[["secrets", "/dev/null", "/in/ca.key", true]]' \
  "$(q '[[n, v[1], v[2], v[3]] for n in s for v in vols(n) if "ca.key" in (v[1] or "") + (v[2] or "")]')"
check "rule 5: the secrets service never names ca.key" "false" "$(q '"ca.key" in json.dumps(s["secrets"]["command"])')"

# rule 6: each service gets only its own TLS key; certs/ is read-only.
for svc in "${SERVICES[@]}"; do
  check "rule 6: the secrets service copies ${svc}_tls.key to $svc" "true" \
    "$(q "'${svc}_tls.key' in [l for l in s['secrets']['command'][0].splitlines() if l.strip().startswith('copy $svc ')][0]")"
  check "rule 6: $svc mounts certs/ read-only at /etc/offserve/certs" \
    "[[\"bind\", \"$CERTS\", \"/etc/offserve/certs\", true]]" \
    "$(q "[v for v in vols('$svc') if v[2] == '/etc/offserve/certs']")"
done
check "rule 6: no other service gets a TLS key" '[]' \
  "$(q '[l.split()[1] for l in s["secrets"]["command"][0].splitlines() if l.strip().startswith("copy ") and "_tls.key" in l and not all(k.startswith(l.split()[1] + "_") for k in l.split()[3:] if k.endswith("_tls.key"))]')"
check "rule 6: postgres and migrate get no TLS key, nor certs/" '[]' \
  "$(q '[[n, l] for n in ("postgres", "migrate") for l in s["secrets"]["command"][0].splitlines() if l.strip().startswith("copy " + n + " ") and "_tls.key" in l] + [n for n in ("postgres", "migrate") for v in vols(n) if v[2] == "/etc/offserve/certs"]')"
check "rule 6: a missing TLS key stops the secrets service like a missing secret" "true" \
  "$(q 'all(k in s["secrets"]["command"][0].split("for name in", 1)[1].split("; do", 1)[0] for k in ("gateway_tls.key", "controlplane_tls.key", "prometheus_tls.key", "grafana_tls.key"))')"

# rule 7: HTTPS only, ports unchanged.
check "rule 7: the gateway serves HTTPS with its own certificate and key (uvicorn)" "true" \
  "$(q '"--ssl-certfile /etc/offserve/certs/gateway.crt" in cmd("gateway") and "--ssl-keyfile /run/secrets/gateway_tls.key" in cmd("gateway") and "--port 8000" in cmd("gateway")')"
check "rule 7: the control plane serves HTTPS with its own certificate and key (uvicorn)" "true" \
  "$(q '"--ssl-certfile /etc/offserve/certs/controlplane.crt" in cmd("controlplane") and "--ssl-keyfile /run/secrets/controlplane_tls.key" in cmd("controlplane") and "--port 8080" in cmd("controlplane")')"
check "rule 7: the gateway still runs one worker, without access logs" "true" \
  "$(q '"--workers" not in cmd("gateway") and "--no-access-log" in cmd("gateway") and "gateway.main:create_app --factory" in cmd("gateway")')"
check "rule 7: Prometheus reads its web config (HTTPS)" "true" \
  "$(q '"--web.config.file=/etc/prometheus/web.yml" in cmd("prometheus")')"
WEB="deploy/compose/prometheus/web.yml"
check "rule 7: Prometheus's web config: its certificate, its key, TLS 1.2 or newer" \
  '["/etc/offserve/certs/prometheus.crt", "/run/secrets/prometheus_tls.key", "TLS12"]' \
  "$(python3 -c 'import json, sys, yaml; t = yaml.safe_load(open(sys.argv[1]))["tls_server_config"]; print(json.dumps([t["cert_file"], t["key_file"], t["min_version"]]))' "$WEB" 2>/dev/null || echo missing)"
check "rule 7: Grafana serves HTTPS with its own certificate and key, TLS 1.2 or newer" \
  '["https", "/etc/offserve/certs/grafana.crt", "/run/secrets/grafana_tls.key", "TLS1.2"]' \
  "$(q '[s["grafana"]["environment"].get(k) for k in ("GF_SERVER_PROTOCOL", "GF_SERVER_CERT_FILE", "GF_SERVER_CERT_KEY", "GF_SERVER_MIN_TLS_VERSION")]')"
check "rule 7: the published ports are unchanged" \
  '[["controlplane", "127.0.0.1", "8080", 8080], ["gateway", "", "8000", 8000], ["grafana", "127.0.0.1", "3000", 3000], ["prometheus", "127.0.0.1", "9090", 9090]]' \
  "$(q 'sorted([n, p.get("host_ip", ""), p["published"], p["target"]] for n in s for p in s[n].get("ports") or [])')"

# rule 8: internal addresses.
check "rule 8: the gateway reaches the control plane at https://controlplane:8080, trusting only the CA" \
  '["https://controlplane:8080", "/etc/offserve/certs/ca.crt"]' \
  "$(q '[s["gateway"]["environment"].get("GATEWAY_CONTROLPLANE_URL"), s["gateway"]["environment"].get("GATEWAY_CA_FILE")]')"
check "rule 8: the control plane reaches the gateway at https://gateway:8000, trusting only the CA" \
  '["https://gateway:8000", "/etc/offserve/certs/ca.crt"]' \
  "$(q '[s["controlplane"]["environment"].get("CONTROLPLANE_GATEWAY_URL"), s["controlplane"]["environment"].get("CONTROLPLANE_CA_FILE")]')"
check "rule 8: no service setting holds an http:// address" '[]' \
  "$(q '[f"{n}.{k}" for n in s for k, v in (s[n].get("environment") or {}).items() if "http://" in str(v)]')"

# rule 9: health checks over HTTPS, trusting the CA.
for pair in gateway:8000 controlplane:8080; do
  svc="${pair%%:*}"
  check "rule 9: $svc's health check uses https with the CA file" "true" \
    "$(q "\"https://localhost:${pair#*:}/healthz\" in health('$svc') and \"cafile='/etc/offserve/certs/ca.crt'\" in health('$svc')")"
done
check "rule 9: Prometheus's health check: promtool over https, trusting the CA" "true" \
  "$(q '"promtool check ready --url=https://localhost:9090 --http.config.file=/etc/prometheus/promtool.yml" in health("prometheus")')"
check "rule 9: promtool's config trusts only the CA" '"/etc/offserve/certs/ca.crt"' \
  "$(python3 -c 'import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))["tls_config"]["ca_file"]))' deploy/compose/prometheus/promtool.yml 2>/dev/null || echo missing)"
check "rule 9: Grafana's health check: curl over https, trusting the CA" "true" \
  "$(q '"curl -fsS --cacert /etc/offserve/certs/ca.crt -o /dev/null https://localhost:3000/api/health" in health("grafana")')"

# rule 15: Prometheus scrapes over https; Grafana reaches Prometheus over https.
check "rule 15: Prometheus scrapes both jobs over https, trusting only the CA" \
  '[["controlplane", "https", "/etc/offserve/certs/ca.crt"], ["gateway", "https", "/etc/offserve/certs/ca.crt"]]' \
  "$(python3 -c '
import json, sys, yaml
c = yaml.safe_load(open(sys.argv[1]))
print(json.dumps(sorted([j["job_name"], j.get("scheme"), (j.get("tls_config") or {}).get("ca_file")] for j in c["scrape_configs"])))' deploy/compose/prometheus/prometheus.yml)"
DS="deploy/compose/grafana/provisioning/datasources/prometheus.yaml"
check "rule 15: Grafana's data source is https://prometheus:9090, trusting the CA from its file" \
  '["https://prometheus:9090", true, "$__file{/etc/offserve/certs/ca.crt}"]' \
  "$(python3 -c '
import json, sys, yaml
d = yaml.safe_load(open(sys.argv[1]))["datasources"][0]
print(json.dumps([d["url"], (d.get("jsonData") or {}).get("tlsAuthWithCACert"), (d.get("secureJsonData") or {}).get("tlsCACert")]))' "$DS")"

# rules 13 and 14: scripts and the example.
for script in tests/e2e/smoke.sh tests/e2e/monitoring.sh; do
  if grep -q -- '--cacert' "$script" && ! grep -qE 'http://(localhost|127\.0\.0\.1)' "$script"; then
    pass "rule 13: $script uses https with --cacert certs/ca.crt"
  else
    fail "rule 13: $script uses https with --cacert certs/ca.crt"
  fi
done
if grep -q 'https://gateway:8000/healthz' tests/e2e/egress.sh && grep -qE 'certs/ca\.crt:[^ ]*:ro' tests/e2e/egress.sh; then
  pass "rule 13: egress.sh's probe reaches the gateway over https, with ca.crt mounted read-only"
else
  fail "rule 13: egress.sh's probe reaches the gateway over https, with ca.crt mounted read-only"
fi
if grep -q '"https://localhost:8000/v1"' examples/chat.py && grep -q 'OFFSERVE_CA_FILE' examples/chat.py &&
  grep -q 'http_client=' examples/chat.py; then
  pass "rule 14: examples/chat.py defaults to https and trusts OFFSERVE_CA_FILE (default certs/ca.crt)"
else
  fail "rule 14: examples/chat.py defaults to https and trusts OFFSERVE_CA_FILE (default certs/ca.crt)"
fi

# ---- rule 17: nothing turns certificate checks off ----
# insecure_lines FILE...: lines that turn a certificate check off.
insecure_lines() {
  grep -nHE -- '(curl|wget)\b[^#]*[[:space:]](-[a-zA-Z]*k[a-zA-Z]*|--insecure|--no-check-certificate)\b|verify *= *False|insecure_skip_verify|CERT_NONE|_create_unverified_context|check_hostname *= *False|PYTHONHTTPSVERIFY|NODE_TLS_REJECT_UNAUTHORIZED|tlsSkipVerify' "$@" 2>/dev/null || true
}
printf 'curl -sk https://x\n' >"$TMP/planted.sh"
printf 'httpx.Client(verify=False)\n' >"$TMP/planted.py"
printf 'tls_config:\n  insecure_skip_verify: true\n' >"$TMP/planted.yml"
check "rule 17: the search finds curl -k, verify=False and insecure_skip_verify" "3" \
  "$(insecure_lines "$TMP"/planted.* | wc -l)"
# Every file git has or would add (this script, which holds the patterns, and the change log,
# which may quote them, are left out).
mapfile -t files < <({ git ls-files; git ls-files --others --exclude-standard; } |
  grep -vE '^(tests/e2e/tls-config\.sh|docs/change-log\.md)$' | while read -r f; do [[ -f "$f" ]] && echo "$f"; done)
found="$(insecure_lines "${files[@]}" | cut -c1-160)"
check "rule 17: no file turns a certificate check off (-k, --insecure, verify=False, insecure_skip_verify, CERT_NONE)" "" "$found"

# ---- rule 25: known limits ----
KL=docs/known-limits.md
for pattern in 'Fixed in Phase 5: logins and passwords travel(led)? as plain HTTP' 'Fixed in Phase 5: no HTTPS'; do
  if grep -qiE -- "$pattern" "$KL"; then pass "rule 25: known limits: $pattern"; else fail "rule 25: known limits: $pattern"; fi
done
for pattern in 'model containers and Postgres' 'ca.key' 'revocation' 'Firefox'; do
  if grep -qiF -- "$pattern" "$KL"; then pass "rule 25: known limits mention $pattern"; else fail "rule 25: known limits mention $pattern"; fi
done

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
