#!/usr/bin/env bash
# Checks tests/e2e/install-live-prepare.sh offline (no Docker, no install), with a stand-in
# `platform` CLI and a stand-in /proc/meminfo. That helper gets a fresh test install ready for the
# zero-outbound test in `install-live.sh finish`. The rules it checks (agreed 2026-12-24):
#   1. it deploys qwen3-0.6b-gguf:2 until ready, then undeploys it until stopped, then the same
#      for :3, printing PASS or FAIL for each step;
#   2. a version that is already stopped is skipped;
#   7. before each deploy, and before the zero-outbound test starts, it checks the free memory in
#      WSL (MemAvailable); under 1.5 GiB it stops with a clear message instead of deploying, and
#      never undeploys anything to make room.
# (Rule 1 against a real install, and rules 3 to 6, are checked by the live rerun.)
set -euo pipefail

cd "$(dirname "$0")/../.."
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
has() {
  if grep -qE -- "$3" <<<"$2"; then pass "$1"; else fail "$1 (no line matches: $3)"; fi
}
lacks() {
  if grep -qE -- "$3" <<<"$2"; then fail "$1 (a line matches: $3)"; else pass "$1"; fi
}

# The stand-in CLI: `status` prints the states in $FAKE_STATES (lines "NAME VERSION STATE");
# `deploy NAME:V --wait ...` makes it ready, `undeploy NAME:V --wait` stopped. Every call is
# logged to $FAKE_LOG. FAKE_DEPLOY_FAIL=NAME:V makes that deploy fail; FAKE_LOW_AFTER_UNDEPLOY=1
# makes the stand-in meminfo report 1.0 GiB after the first undeploy.
cat >"$TMP/platform.py" <<'EOF'
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\n")
states_file = os.environ["FAKE_STATES"]
states = [line.split() for line in open(states_file) if line.strip()]
def save():
    with open(states_file, "w") as f:
        f.writelines(" ".join(s) + "\n" for s in states)
def put(ref, state):
    name, version = ref.split(":")
    for s in states:
        if s[0] == name and s[1] == version:
            s[2] = state
            break
    else:
        states.append([name, version, state])
    save()
if args[0] == "status":
    print("MODEL VERSION ENGINE STATE TRAFFIC")
    for name, version, state in states:
        print(f"{name} {version} llama.cpp {state} 0")
elif args[0] == "deploy":
    if os.environ.get("FAKE_DEPLOY_FAIL") == args[1]:
        print("error: the model did not become ready in time", file=sys.stderr)
        sys.exit(1)
    put(args[1], "ready")
elif args[0] == "undeploy":
    put(args[1], "stopped")
    if os.environ.get("FAKE_LOW_AFTER_UNDEPLOY"):
        with open(os.environ["OFFSERVE_MEMINFO"], "w") as f:
            f.write("MemTotal: 8005272 kB\nMemAvailable: 1048576 kB\n")
else:
    sys.exit(2)
EOF
D="$TMP/install"
mkdir -p "$D"
printf 'OFFSERVE_CLI="python3 %s"\n' "$TMP/platform.py" >"$D/.env"
export FAKE_LOG="$TMP/calls.log" FAKE_STATES="$TMP/states" OFFSERVE_MEMINFO="$TMP/meminfo"

# setup STATE_OF_2 STATE_OF_3 AVAILABLE_KB: a fresh stand-in; "none" leaves the version out.
setup() {
  : >"$FAKE_LOG"
  echo "qwen3-0.6b-gguf 1 ready" >"$FAKE_STATES"
  [[ "$1" == none ]] || echo "qwen3-0.6b-gguf 2 $1" >>"$FAKE_STATES"
  [[ "$2" == none ]] || echo "qwen3-0.6b-gguf 3 $2" >>"$FAKE_STATES"
  printf 'MemTotal: 8005272 kB\nMemFree: 900000 kB\nMemAvailable: %s kB\n' "$3" >"$OFFSERVE_MEMINFO"
}
# prepare ARGS...: run the helper; OUTPUT and CODE.
prepare() {
  CODE=0
  OUTPUT="$(tests/e2e/install-live-prepare.sh "$@" 2>&1)" || CODE=$?
}
calls() { grep -E '^(deploy|undeploy)' "$FAKE_LOG" | awk '{print $1, $2}' | paste -sd, - || true; }
TWO=(stopped "$D" qwen3-0.6b-gguf:2 qwen3-0.6b-gguf:3)

# ---- rule 1: a fresh install (never deployed) ----
setup none none 6170040
prepare "${TWO[@]}"
check "rule 1: a fresh install: it succeeds (exit 0)" 0 "$CODE"
check "rule 1: it deploys and undeploys :2, then :3, in that order" \
  "deploy qwen3-0.6b-gguf:2,undeploy qwen3-0.6b-gguf:2,deploy qwen3-0.6b-gguf:3,undeploy qwen3-0.6b-gguf:3" "$(calls)"
check "rule 1: each deploy and undeploy waits" 4 "$(grep -cE '^(deploy|undeploy) .* --wait' "$FAKE_LOG" || true)"
has "rule 1: it prints PASS for deploying :2 until ready" "$OUTPUT" '^PASS  .*qwen3-0\.6b-gguf:2.*ready'
has "rule 1: it prints PASS for undeploying :3 until stopped" "$OUTPUT" '^PASS  .*qwen3-0\.6b-gguf:3.*stopped'
check "rule 1: both end stopped" "stopped stopped" \
  "$(awk '$2 == 2 || $2 == 3 {print $3}' "$FAKE_STATES" | paste -sd' ' -)"

setup none none 6170040
FAKE_DEPLOY_FAIL=qwen3-0.6b-gguf:2 prepare "${TWO[@]}"
check "rule 1: a deploy that fails: exit 1" 1 "$CODE"
has "rule 1: ... with a FAIL line naming it" "$OUTPUT" '^FAIL  .*qwen3-0\.6b-gguf:2'
check "rule 1: ... and nothing more is deployed" "deploy qwen3-0.6b-gguf:2" "$(calls)"

# ---- rule 2: already stopped ----
setup stopped none 6170040
prepare "${TWO[@]}"
check "rule 2: :2 already stopped: exit 0" 0 "$CODE"
check "rule 2: ... only :3 is deployed and undeployed" \
  "deploy qwen3-0.6b-gguf:3,undeploy qwen3-0.6b-gguf:3" "$(calls)"
has "rule 2: ... and it says :2 was skipped" "$OUTPUT" 'qwen3-0\.6b-gguf:2 is already stopped'
setup stopped stopped 6170040
prepare "${TWO[@]}"
check "rule 2: both already stopped: nothing is deployed or undeployed" "0 " "$CODE $(calls)"

# ---- rule 7: free memory ----
setup none none 6170040
prepare "${TWO[@]}"
has "rule 7: it reports the free memory before each deploy" "$OUTPUT" \
  '^Free memory in WSL before deploying qwen3-0\.6b-gguf:2: 5\.88 GiB available'
setup none none 1468416
prepare "${TWO[@]}"
check "rule 7: 1.4 GiB available: it stops (exit 2)" 2 "$CODE"
has "rule 7: ... with a clear message" "$OUTPUT" \
  '^error: only 1\.40 GiB of memory is available in WSL before deploying qwen3-0\.6b-gguf:2; at least 1\.5 GiB is needed'
check "rule 7: ... and nothing is deployed or undeployed" "" "$(calls)"
setup none none 1572864
prepare "${TWO[@]}"
check "rule 7: exactly 1.5 GiB is enough" 0 "$CODE"
setup none none 6170040
FAKE_LOW_AFTER_UNDEPLOY=1 prepare "${TWO[@]}"
check "rule 7: memory drops after :2: it stops before deploying :3 (exit 2)" 2 "$CODE"
check "rule 7: ... :2 was done, :3 never deployed, nothing else undeployed" \
  "deploy qwen3-0.6b-gguf:2,undeploy qwen3-0.6b-gguf:2" "$(calls)"
lacks "rule 7: ... and no undeploy happens to make room" "$(grep -c '^undeploy' "$FAKE_LOG")" '^[2-9]'

setup none none 6170040
prepare memory "the zero-outbound test"
check "rule 7: before the zero-outbound test, enough memory: exit 0" 0 "$CODE"
has "rule 7: ... and it reports the free memory" "$OUTPUT" \
  '^Free memory in WSL before the zero-outbound test: 5\.88 GiB available'
setup none none 1048576
prepare memory "the zero-outbound test"
check "rule 7: before the zero-outbound test, 1.0 GiB: exit 2" 2 "$CODE"
has "rule 7: ... with a clear message" "$OUTPUT" \
  '^error: only 1\.00 GiB of memory is available in WSL before the zero-outbound test; at least 1\.5 GiB is needed'
check "rule 7: ... and the CLI is never called" "" "$(cat "$FAKE_LOG")"

if ((FAILED)); then
  echo "install-live-prepare-check: FAILED"
  exit 1
fi
echo "install-live-prepare-check: all checks passed"
