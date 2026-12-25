#!/usr/bin/env bash
# Gets a fresh test install ready for the zero-outbound test in `install-live.sh finish`
# (agreed 2026-12-24). zero-outbound.sh needs two versions that are registered and stopped; an
# install only registers them, so they are deployed once and undeployed here.
#
#   tests/e2e/install-live-prepare.sh stopped INSTALL_DIR NAME:VERSION...
#       for each version, in order: skipped if it is already stopped (rule 2); otherwise checks
#       the free memory (rule 7), deploys it until ready, then undeploys it until stopped (rule 1).
#   tests/e2e/install-live-prepare.sh memory LABEL
#       only the free-memory check (rule 7), e.g. before the zero-outbound test starts.
#
# The CLI is the install's own (OFFSERVE_CLI in INSTALL_DIR/.env), with the caller's
# PLATFORM_URL, PLATFORM_CA_FILE and XDG_CONFIG_HOME: the caller must already be logged in to
# that install. It only ever undeploys a version it has just deployed itself; it never stops
# anything to make room.
#
# Free memory is MemAvailable in /proc/meminfo (OFFSERVE_MEMINFO replaces the file, for the
# offline test only). Under 1.5 GiB it stops before deploying.
#
# Exit codes: 0 done; 1 a deploy or undeploy failed (a FAIL line names it); 2 not enough free
# memory, or wrong arguments.
set -euo pipefail

NEEDED_KB=$((3 * 1024 * 1024 / 2)) # 1.5 GiB
MEMINFO="${OFFSERVE_MEMINFO:-/proc/meminfo}"

die() {
  echo "error: $1" >&2
  exit 2
}
# gib KB: KB as GiB, rounded down to two decimals.
gib() { awk -v kb="$1" 'BEGIN { printf "%.2f", int(kb * 100 / 1048576) / 100 }'; }
memory() { # LABEL
  local kb
  kb="$(awk '$1 == "MemAvailable:" {print $2}' "$MEMINFO" 2>/dev/null)"
  [[ "$kb" =~ ^[0-9]+$ ]] || die "cannot read the free memory (MemAvailable) from $MEMINFO"
  if ((kb < NEEDED_KB)); then
    echo "error: only $(gib "$kb") GiB of memory is available in WSL before $1; at least 1.5 GiB is needed." \
      "Nothing was deployed, and nothing of yours was stopped to make room. Close other programs" \
      "(or give WSL more memory) and run it again." >&2
    exit 2
  fi
  echo "Free memory in WSL before $1: $(gib "$kb") GiB available"
}

case "${1:-}" in
  memory)
    (($# == 2)) || die "usage: $0 memory LABEL"
    memory "$2"
    ;;
  stopped)
    (($# >= 3)) || die "usage: $0 stopped INSTALL_DIR NAME:VERSION..."
    DIR="$2"
    shift 2
    read -ra CLI <<<"$(sed -n 's/^OFFSERVE_CLI="\(.*\)"$/\1/p' "$DIR/.env" 2>/dev/null)"
    ((${#CLI[@]})) || die "$DIR/.env has no OFFSERVE_CLI"
    for ref in "$@"; do
      [[ "$ref" == *:* ]] || die "$ref is not NAME:VERSION"
      state="$("${CLI[@]}" status 2>/dev/null |
        awk -v m="${ref%%:*}" -v v="${ref##*:}" '$1 == m && $2 == v {print $4; f=1} END {if (!f) print "none"}')"
      if [[ "$state" == stopped ]]; then
        echo "SKIP  $ref is already stopped; not deployed again"
        continue
      fi
      memory "deploying $ref"
      if out="$("${CLI[@]}" deploy "$ref" --wait --timeout 5m 2>&1)"; then
        echo "PASS  deploy $ref until ready"
      else
        echo "FAIL  deploy $ref until ready ($(grep . <<<"$out" | tail -n 1))"
        exit 1
      fi
      if out="$("${CLI[@]}" undeploy "$ref" --wait 2>&1)"; then
        echo "PASS  undeploy $ref until stopped"
      else
        echo "FAIL  undeploy $ref until stopped ($(grep . <<<"$out" | tail -n 1))"
        exit 1
      fi
    done
    ;;
  *)
    die "usage: $0 stopped INSTALL_DIR NAME:VERSION... | memory LABEL"
    ;;
esac
