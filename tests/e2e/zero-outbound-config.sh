#!/usr/bin/env bash
# Checks the zero-outbound test (Phase 6 step 1) without a running stack: its arguments and
# refusals (rules 1, 2 and 11), what the watcher stores from a recorded connection table and
# recorded DNS packets (rules 3 to 6 and 8), and the verdict and report built from them (rules 4,
# 5, 8, 9 and 10). Only `docker ps` goes to the real Docker (for rule 11). No network.
# tests/e2e/zero-outbound.sh runs the real check on a running stack.
set -euo pipefail

cd "$(dirname "$0")/../.."
SCRIPT=tests/e2e/zero-outbound.sh
TOOL=tests/e2e/zero_outbound.py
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
# has NAME TEXT PATTERN: TEXT has a line matching the extended regex PATTERN.
has() {
  if grep -qE -- "$3" <<<"$2"; then pass "$1"; else fail "$1 (no line matches: $3)"; fi
}
# lacks NAME TEXT PATTERN: no line of TEXT matches PATTERN.
lacks() {
  if grep -qE -- "$3" <<<"$2"; then fail "$1 (a line matches: $3)"; else pass "$1"; fi
}
# run_script ARGS...: runs the script; OUT is its output (both streams), CODE its exit code.
run_script() {
  CODE=0
  OUT="$("$@" 2>&1)" || CODE=$?
}

# ---- rule 1: a script that runs directly ----
if [[ -x "$SCRIPT" ]]; then pass "rule 1: $SCRIPT is executable"; else fail "rule 1: $SCRIPT is executable"; fi

# ---- rule 2: the period, 10 minutes by default, at least 1 ----
run_script "$SCRIPT" --help
check "rule 2: --help exits 0" 0 "$CODE"
has "rule 2: --help names --minutes N" "$OUT" '--minutes N'
has "rule 2: --help says the period is 10 minutes by default" "$OUT" 'default:? 10'
for bad in 0 -3 abc 1.5 ""; do
  run_script "$SCRIPT" --minutes "$bad"
  check "rule 2: --minutes '$bad' is refused with exit 2" 2 "$CODE"
  has "rule 2: --minutes '$bad' says what is allowed" "$OUT" \
    '^error: --minutes must be a whole number, at least 1$'
done
run_script "$SCRIPT" --no-such-option
check "rule 2: an unknown option is refused with exit 2" 2 "$CODE"

# ---- rule 11: a stack that is not running is refused before anything starts ----
run_script env OFFSERVE_PROJECT=offserve-zero-outbound-none "$SCRIPT" --minutes 1
check "rule 11: a stack that is not running stops the test with exit 2" 2 "$CODE"
has "rule 11: it says to run ./dev.sh up" "$OUT" 'not running.*\./dev\.sh up'
lacks "rule 11: nothing is watched when the stack is not running" "$OUT" '^(PASS|FAIL) '

# ---- the recorded inputs ----
# Networks: default 172.18.0.0/16 (gateway .1), models 172.19.0.0/16, backend 172.20.0.0/16.
SUBNETS=(--subnet 172.18.0.0/16 --subnet 172.19.0.0/16 --subnet 172.20.0.0/16)
cat >"$TMP/networks.json" <<'EOF'
[{"name": "offserve_default", "subnet": "172.18.0.0/16", "gateway": "172.18.0.1"},
 {"name": "offserve_models", "subnet": "172.19.0.0/16", "gateway": "172.19.0.1"},
 {"name": "offserve_backend", "subnet": "172.20.0.0/16", "gateway": "172.20.0.1"}]
EOF
# The connection table, as Docker's VM shows it in /proc/net/nf_conntrack.
cat >"$TMP/conntrack" <<'EOF'
ipv4     2 tcp      6 100 TIME_WAIT src=172.18.0.4 dst=172.18.0.5 sport=45774 dport=8080 src=172.18.0.5 dst=172.18.0.4 sport=8080 dport=45774 [ASSURED] mark=0 zone=0 use=2
ipv4     2 tcp      6 100 TIME_WAIT src=172.19.0.3 dst=172.19.0.2 sport=41000 dport=8000 src=172.19.0.2 dst=172.19.0.3 sport=8000 dport=41000 [ASSURED] mark=0 zone=0 use=2
ipv4     2 tcp      6 431999 ESTABLISHED src=172.18.0.1 dst=172.18.0.4 sport=50000 dport=8000 src=172.18.0.4 dst=172.18.0.1 sport=8000 dport=50000 [ASSURED] mark=0 zone=0 use=2
ipv4     2 tcp      6 114 SYN_SENT src=172.18.0.4 dst=93.184.216.34 sport=53088 dport=443 [UNREPLIED] src=93.184.216.34 dst=192.168.65.3 sport=443 dport=53088 mark=0 zone=0 use=2
ipv4     2 udp      17 29 src=172.19.0.3 dst=8.8.8.8 sport=40000 dport=53 [UNREPLIED] src=8.8.8.8 dst=192.168.65.3 sport=53 dport=40000 mark=0 zone=0 use=2
ipv4     2 icmp     1 29 src=172.20.0.2 dst=1.1.1.1 type=8 code=0 id=7 [UNREPLIED] src=1.1.1.1 dst=192.168.65.3 type=0 code=0 id=7 mark=0 zone=0 use=2
ipv4     2 tcp      6 100 SYN_SENT src=172.18.0.4 dst=172.18.0.1 sport=50001 dport=8000 [UNREPLIED] src=172.18.0.1 dst=172.18.0.4 sport=8000 dport=50001 mark=0 zone=0 use=2
ipv4     2 tcp      6 100 SYN_SENT src=172.17.0.2 dst=1.1.1.1 sport=50002 dport=443 [UNREPLIED] src=1.1.1.1 dst=192.168.65.3 sport=443 dport=50002 mark=0 zone=0 use=2
ipv4     2 tcp      6 100 SYN_SENT src=172.18.0.9 dst=192.0.2.1 sport=50003 dport=443 [UNREPLIED] src=192.0.2.1 dst=192.168.65.3 sport=443 dport=50003 mark=0 zone=0 use=2
EOF
# The probe's connection only: what a quiet stack shows.
grep -E 'src=172.18.0.9 |src=172.18.0.4 dst=172.18.0.5 ' "$TMP/conntrack" >"$TMP/conntrack-quiet"
# DNS packets (Ethernet frames, hex): an outside lookup (A), the probe's lookup (AAAA, over
# IPv6), and a UDP packet that is not DNS. Each DNS question also carries an ID and flags,
# which must never be stored.
python3 - "$TMP" <<'EOF'
import socket, struct, sys
def dns(name, qtype):
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    return struct.pack("!HHHHHH", 0xBEEF, 0x0100, 1, 0, 0, 0) + q + struct.pack("!HH", qtype, 1)
def udp4(dport, payload):
    udp = struct.pack("!HHHH", 40001, dport, 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 1, 0, 64, 17, 0,
                     socket.inet_aton("192.168.65.6"), socket.inet_aton("192.168.65.7"))
    return b"\0" * 12 + b"\x08\x00" + ip + udp
def udp6(dport, payload):
    udp = struct.pack("!HHHH", 40002, dport, 8 + len(payload), 0) + payload
    ip = struct.pack("!IHBB16s16s", 0x60000000, len(udp), 17, 64,
                     socket.inet_pton(socket.AF_INET6, "fd00::6"), socket.inet_pton(socket.AF_INET6, "fd00::7"))
    return b"\0" * 12 + b"\x86\xdd" + ip + udp
frames = [udp4(53, dns("example.org", 1)), udp6(53, dns("zero-outbound-probe.example", 28)),
          udp4(123, b"\x23" + b"\0" * 47)]
open(sys.argv[1] + "/packets", "w").write("".join(f.hex() + "\n" for f in frames))
open(sys.argv[1] + "/packets-probe", "w").write(frames[1].hex() + "\n")
EOF
NOW="$(date +%s)"
START=$((NOW - 600))
# Containers seen during the period: the gateway (172.18.0.4), the control plane (172.18.0.5), a
# model (172.19.0.3), Postgres (172.20.0.2), the probe (172.18.0.9), and one container that is
# not part of the stack and not on its networks; snapshots at the start and at the end.
for t in "$START" "$NOW"; do
  cat <<EOF
{"t": $t, "ip": "172.18.0.4", "name": "offserve-gateway-1", "stack": true}
{"t": $t, "ip": "172.18.0.5", "name": "offserve-controlplane-1", "stack": true}
{"t": $t, "ip": "172.19.0.3", "name": "offserve-model-qwen3-0.6b-gguf-1", "stack": true}
{"t": $t, "ip": "172.20.0.2", "name": "offserve-postgres-1", "stack": true}
{"t": $t, "ip": "172.18.0.9", "name": "offserve-zero-outbound-probe", "stack": false}
{"t": $t, "ip": "", "name": "someone-elses-container", "stack": false}
EOF
done >"$TMP/containers.jsonl"

# watch ARGS...: the watcher replaying recorded inputs once (no waiting, no real network).
watch() { python3 "$TOOL" watch "${SUBNETS[@]}" --seconds 0 "$@"; }
# report EVENTS: the report on recorded watcher output; OUT and CODE as for run_script.
report() {
  run_script python3 "$TOOL" report --events "$1" --containers "$TMP/containers.jsonl" \
    --networks "$TMP/networks.json" --start "$START" --end "$NOW" --minutes 10 \
    --probe-ip 172.18.0.9 --probe-name zero-outbound-probe.example --out "$TMP/report.txt"
}

# ---- rules 3 to 6 and 8: what the watcher stores ----
CODE=0
watch --conntrack-file "$TMP/conntrack" --packets-file "$TMP/packets" >"$TMP/events.jsonl" 2>"$TMP/watch.err" || CODE=$?
check "rule 6: the watcher replays a recorded table and packets without error" 0 "$CODE"
EVENTS="$(cat "$TMP/events.jsonl")"
# fields KIND: the sorted field names of every stored event of KIND, one set per line, unique.
fields() {
  python3 -c '
import json, sys
seen = {",".join(sorted(e)) for e in map(json.loads, open(sys.argv[1])) if e.get("kind") == sys.argv[2]}
print("|".join(sorted(seen)))' "$TMP/events.jsonl" "$1"
}
check "rule 8: a lookup is stored with its time, name and type only (no ID, flags or addresses)" \
  "kind,name,t,type" "$(fields dns)"
check "rule 9: a connection is stored with time, protocol, addresses and port only (nothing from inside it)" \
  "dport,dst,kind,proto,src,t" "$(fields flow)"
has "rule 5: the outside lookup is stored (example.org, A)" "$EVENTS" '"name": "example.org".*"type": "A"'
has "rule 8: the probe's lookup over IPv6 is stored (AAAA)" "$EVENTS" \
  '"name": "zero-outbound-probe.example".*"type": "AAAA"'
check "rule 5: a UDP packet that is not DNS is not stored as a lookup" 2 \
  "$(grep -c '"kind": "dns"' <<<"$EVENTS" || true)"
lacks "rule 3: a container outside the stack's networks (172.17.0.2) is not watched" "$EVENTS" '172\.17\.0\.2'
has "rule 3: a model container on offserve_models is watched" "$EVENTS" '"src": "172.19.0.3"'

# ---- rules 4, 5, 8, 9 and 10: the verdict ----
report "$TMP/events.jsonl"
check "rule 9: outbound attempts make the test fail (exit 1)" 1 "$CODE"
has "rule 5: TCP to an outside address is listed with time, container, protocol, address and port" "$OUT" \
  '^FAIL  rule 5: [0-9]{2}:[0-9]{2}:[0-9]{2} offserve-gateway-1 tcp 93\.184\.216\.34:443$'
has "rule 5: UDP to an outside DNS server is listed" "$OUT" \
  '^FAIL  rule 5: [0-9:]{8} offserve-model-qwen3-0\.6b-gguf-1 udp 8\.8\.8\.8:53$'
has "rule 5: ICMP is listed (no port)" "$OUT" '^FAIL  rule 5: [0-9:]{8} offserve-postgres-1 icmp 1\.1\.1\.1$'
has "rule 5: the Docker host (the network's gateway address) counts as outside" "$OUT" \
  '^FAIL  rule 5: [0-9:]{8} offserve-gateway-1 tcp 172\.18\.0\.1:8000$'
has "rule 5: a forwarded lookup is listed with name, type and an unknown container" "$OUT" \
  '^FAIL  rule 5: [0-9:]{8} lookup example\.org A, container: unknown \(Docker asks for every container\)'
has "rule 9: the lookup line lists the stack containers running then" "$OUT" \
  'running then: .*offserve-controlplane-1.*offserve-gateway-1'
lacks "rule 4: a connection inside the stack's networks is not listed" "$OUT" '172\.18\.0\.5:8080|172\.19\.0\.2:8000'
lacks "rule 4: a connection coming in through a published port is not listed" "$OUT" '172\.18\.0\.4:8000'
lacks "rule 8: the TCP probe is left out of the verdict" "$OUT" 'FAIL  rule 5: .*192\.0\.2\.1'
lacks "rule 8: the probe's lookup is left out of the verdict" "$OUT" 'FAIL  rule 5: .*zero-outbound-probe'
has "rule 8: the watcher saw the TCP probe" "$OUT" '^PASS  rule 8: .*192\.0\.2\.1:443'
has "rule 8: the watcher saw the probe's lookup" "$OUT" '^PASS  rule 8: .*zero-outbound-probe\.example'
has "rule 9: the count of attempts, containers and minutes" "$OUT" \
  '^FAIL  rule 9: 5 outbound attempts from 4 containers in 10 minutes$'
has "rule 10: containers outside the stack are counted in one line" "$OUT" \
  '^INFO  rule 10: 1 other container on this machine was not watched'
lacks "rule 10: the probe is not counted as a stack container or another container" "$OUT" \
  'offserve-zero-outbound-probe'
check "rule 9: the report file holds the same lines" "$OUT" "$(cat "$TMP/report.txt" 2>/dev/null)"

# ---- rule 9: a quiet stack passes ----
watch --conntrack-file "$TMP/conntrack-quiet" --packets-file "$TMP/packets-probe" >"$TMP/quiet.jsonl"
report "$TMP/quiet.jsonl"
check "rule 9: no attempts: exit 0" 0 "$CODE"
has "rule 9: no attempts: the PASS line" "$OUT" '^PASS  rule 9: 0 outbound attempts from 4 containers in 10 minutes$'

# ---- rule 8: a blind watcher fails the test ----
watch --conntrack-file "$TMP/conntrack-quiet" --packets-file /dev/null | grep -v 192.0.2.1 >"$TMP/blind.jsonl" || true
report "$TMP/blind.jsonl"
check "rule 8: a watcher that misses both probes fails the test (exit 1)" 1 "$CODE"
has "rule 8: missing the TCP probe says watcher blind" "$OUT" '^FAIL  rule 8: watcher blind'
has "rule 8: missing the probe's lookup says watcher blind (DNS)" "$OUT" '^FAIL  rule 8: watcher blind \(DNS\)'

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
