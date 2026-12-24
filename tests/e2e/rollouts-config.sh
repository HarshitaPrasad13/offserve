#!/usr/bin/env bash
# Checks Phase 4 (safe rollouts) files without starting anything.
# Step 1 (draining) rule 17: the docs record the fixed limit, the new one, and the 503 change.
# Step 2 (evals) rules 29 to 31: the golden datasets folder is mounted read-only, no new
# images, the eval scores are recorded, and the new limits are written down.
# Step 3 (traffic split) rules 19 and 20: still no new images, and the known limits say the
# split is random per chat.
# Step 4 (canary and rollback) rules 17 and 18: still no new images, and the known limits say
# both versions share the CPU during a rollout on this laptop.
# Step 5 (eval gate and auto-rollback) rules 21, 24 and 30, and the user's answers to Q2 and
# Q3: no new images, the fake engine switch is off by default, and the new limits are written.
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

# The Compose file as Docker reads it, with dummy values for the required settings.
CONFIG="$(
  POSTGRES_PASSWORD=x GATEWAY_DB_PASSWORD=x CONTROLPLANE_DB_PASSWORD=x ADMIN_TOKEN=x ROUTES_TOKEN=x METRICS_TOKEN=x MODELS_DIR=/tmp DOCKER_GID=0 \
    GRAFANA_ADMIN_PASSWORD=dummy-for-checks docker compose -p offserve \
    -f deploy/compose/compose.yaml --env-file /dev/null config --format json
)"

MOUNT="$(python3 -c '
import json, os, sys
cp = json.loads(sys.argv[1])["services"]["controlplane"]
evals = os.path.realpath("evals")
found = [v for v in cp.get("volumes", []) if v.get("target") == "/evals"]
ok = len(found) == 1 and found[0].get("source") == evals and found[0].get("read_only") is True
print("ok" if ok else json.dumps(found))
' "$CONFIG")"
if [[ "$MOUNT" == ok ]]; then
  pass "eval rule 29: the control plane gets the evals folder read-only at /evals"
else
  fail "eval rule 29: the control plane gets the evals folder read-only at /evals ($MOUNT)"
fi

IMAGES="$(python3 -c '
import json, sys
services = json.loads(sys.argv[1])["services"]
print(" ".join(sorted({s["image"] for s in services.values() if "image" in s and "build" not in s})))
' "$CONFIG")"
EXPECTED_IMAGES="grafana/grafana:13.4.0 postgres:17.11-bookworm prom/prometheus:v3.17.0"
if [[ "$IMAGES" == "$EXPECTED_IMAGES" ]]; then
  pass "eval rule 29, split rule 19, rollout rule 17, gate rule 21: no new images"
else
  fail "eval rule 29, split rule 19, rollout rule 17, gate rule 21: no new images (got: $IMAGES)"
fi

INVENTORY=docs/inventory.md
missing=""
for v in 1 2 3; do
  grep -qE "qwen3-0\.6b-gguf:$v.*general v1.*[0-9]+\.[0-9] \([0-9]+/[0-9]+\)" "$INVENTORY" ||
    missing="$missing :$v"
done
if [[ -z "$missing" ]]; then
  pass "eval rule 30: the inventory records the general v1 scores of versions 1, 2 and 3"
else
  fail "eval rule 30: the inventory records the general v1 scores (missing$missing)"
fi

for pattern in "restart.*eval run|eval run.*restart" "one case at a time|one at a time" \
  "dataset.*(repo|repository)"; do
  if grep -iqE "^- \*\*.*($pattern)" "$LIMITS"; then
    pass "eval rule 31: known limits mention: $pattern"
  else
    fail "eval rule 31: known limits mention: $pattern"
  fi
done

if grep -iqE '^- \*\*.*split.*random' "$LIMITS"; then
  pass "split rule 20: known limits say the traffic split is random per chat"
else
  fail "split rule 20: known limits say the traffic split is random per chat"
fi

if grep -iqE '^- \*\*.*rollout.*(CPU|slower)' "$LIMITS"; then
  pass "rollout rule 18: known limits say both versions share the CPU during a rollout"
else
  fail "rollout rule 18: known limits say both versions share the CPU during a rollout"
fi

if grep -qxE 'CONTROLPLANE_ALLOW_FAKE_ENGINE=false' .env.example; then
  pass "gate rule 24: .env.example sets CONTROLPLANE_ALLOW_FAKE_ENGINE=false"
else
  fail "gate rule 24: .env.example sets CONTROLPLANE_ALLOW_FAKE_ENGINE=false"
fi

FAKE_SWITCH="$(python3 -c '
import json, sys
env = json.loads(sys.argv[1])["services"]["controlplane"].get("environment", {})
print(env.get("CONTROLPLANE_ALLOW_FAKE_ENGINE"))
' "$CONFIG")"
# Since Phase 7 (".env settings" rule 2), a setting .env leaves out arrives empty, and the control
# plane keeps its own default, false (its tests check that); before, Compose passed false.
if [[ "$FAKE_SWITCH" == false || "$FAKE_SWITCH" == "" ]]; then
  pass "gate rule 24: the control plane gets CONTROLPLANE_ALLOW_FAKE_ENGINE=false by default"
else
  fail "gate rule 24: the control plane gets CONTROLPLANE_ALLOW_FAKE_ENGINE=false by default ($FAKE_SWITCH)"
fi

for pattern in "min-requests|canary chats" "speed check.*rough|rough.*speed" \
  "baseline.*drift|drift.*baseline" "canary numbers|gateway_rollout" "fake engine"; do
  if grep -iqE "^- \*\*.*($pattern)|^- .*($pattern)" "$LIMITS"; then
    pass "gate rules 21 and 30, Q2, Q3: known limits mention: $pattern"
  else
    fail "gate rules 21 and 30, Q2, Q3: known limits mention: $pattern"
  fi
done

exit "$FAILED"
