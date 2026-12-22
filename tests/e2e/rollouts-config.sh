#!/usr/bin/env bash
# Checks Phase 4 (safe rollouts) files without starting anything.
# Step 1 (draining) rule 17: the docs record the fixed limit, the new one, and the 503 change.
set -euo pipefail

cd "$(dirname "$0")/../.."

FAILED=0
pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

LIMITS=docs/known-limits.md
VERIFY=docs/phase-1-and-2-verification.md

if ! grep -q '^- \*\*Undeploying cuts off answers in progress.\*\*' "$LIMITS" &&
  grep -qE '^- \*\*Fixed in Phase 4: undeploying cut off answers' "$LIMITS"; then
  pass "drain rule 17: known limits mark 'undeploy cuts off answers' as fixed"
else
  fail "drain rule 17: known limits mark 'undeploy cuts off answers' as fixed"
fi

if grep -qE '^- \*\*`\./dev\.sh down` stops models at once' "$LIMITS"; then
  pass "drain rule 17: known limits say ./dev.sh down stops model containers at once"
else
  fail "drain rule 17: known limits say ./dev.sh down stops model containers at once"
fi

if grep -q 'model_failed' "$VERIFY" && grep -qi 'without `Retry-After`' "$VERIFY"; then
  pass "drain rule 17: the verification doc notes the new 503 for failed models"
else
  fail "drain rule 17: the verification doc notes the new 503 for failed models"
fi

exit "$FAILED"
