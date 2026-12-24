#!/usr/bin/env bash
# Checks the monitoring setup in the Compose file and config files, without starting anything.
# Phase 3 step 2 rules 1-3, 9-13 and 15; step 3 rules 1-13 and 15 (not 5's live part, not 14);
# step 6 rules 10 and 12; step 7 rules 1-12, 14 and 15 (step 7 rule 1 replaces step 3 rule 7's
# "one graph"; the step 7 mount of the whole folder replaces step 2 rule 3's single file);
# time between tokens (Phase 7 prep) rules 12 to 14.
# Since Phase 5 step 5 the Grafana password is the file secrets/grafana_admin_password, not a
# line in .env: step 3 rules 3 to 5 are checked on the file.
# Needs Docker and the prom/prometheus image. Never prints a password.
set -euo pipefail

cd "$(dirname "$0")/../.."

PROM_IMAGE="prom/prometheus:v3.17.0"
GRAFANA_IMAGE="grafana/grafana:13.4.0"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# promtool checks that the token file named in prometheus.yml exists (Phase 5 step 3): a dummy.
SECRETS="$TMP/secrets"
mkdir -p "$SECRETS" && printf dummy >"$SECRETS/metrics_token" && chmod -R a+rX "$SECRETS"
FAILED=0

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

# The Compose file as Docker reads it, with dummy values for the required settings.
CONFIG="$(
  MODELS_DIR=/tmp DOCKER_GID=0 docker compose -p offserve -f deploy/compose/compose.yaml \
    --env-file /dev/null config --format json
)"

# service NAME FIELD-EXPRESSION: a value from one service in the Compose file, as JSON.
service() {
  python3 -c '
import json, sys
services = json.loads(sys.argv[1])["services"]
s = services.get(sys.argv[2], {})
print(json.dumps(eval(sys.argv[3], {"s": s})))' "$CONFIG" "$1" "$2"
}
prom() { service prometheus "$1"; }
graf() { service grafana "$1"; }

check "step 2 rule 1: prometheus uses the pinned image" "\"$PROM_IMAGE\"" "$(prom 's.get("image")')"

check "step 2 rule 2: port 9090 is published on 127.0.0.1 only" \
  '[["127.0.0.1", "9090", 9090]]' \
  "$(prom '[[p.get("host_ip"), p.get("published"), p.get("target")] for p in s.get("ports", [])]')"

# The whole folder is mounted (not single files), so a file replaced by git or an editor is
# seen by Prometheus at its next reload.
check "step 2 rule 3 and step 7 rule 7: the config folder from the repo is mounted read-only" \
  '[["/etc/prometheus", true]]' \
  "$(prom '[[v["target"], v.get("read_only", False)] for v in s.get("volumes", []) if v["type"] == "bind" and v["target"] != "/etc/offserve/certs"]')"
case "$(prom '[v["source"] for v in s.get("volumes", []) if v["type"] == "bind" and v["target"] != "/etc/offserve/certs"]')" in
  *'deploy/compose/prometheus"]') pass "step 2 rule 3: the mounted folder is deploy/compose/prometheus" ;;
  *) fail "step 2 rule 3: the mounted folder is deploy/compose/prometheus" ;;
esac
if [[ -f deploy/compose/prometheus/prometheus.yml ]] &&
  docker run --rm -v "$PWD/deploy/compose/prometheus:/cfg:ro" -v "$SECRETS:/run/secrets:ro" \
    --entrypoint promtool "$PROM_IMAGE" check config /cfg/prometheus.yml >/dev/null 2>&1; then
  pass "step 2 rule 3: promtool accepts the config file"
else
  fail "step 2 rule 3: promtool accepts the config file"
fi

check "step 2 rule 9: data is kept in the promdata volume" \
  '[["promdata", "/prometheus"]]' \
  "$(prom '[[v["source"], v["target"]] for v in s.get("volumes", []) if v["type"] == "volume" and v["target"] != "/run/secrets"]')"

check "step 2 rule 10: data older than 7 days is deleted, storage capped at 1 GB" \
  '[true, true]' \
  "$(prom '["--storage.tsdb.retention.time=7d" in (s.get("command") or []), "--storage.tsdb.retention.size=1GB" in (s.get("command") or [])]')"

check "step 2 rule 11: memory is capped at 256 MiB" '"268435456"' \
  "$(prom 'str(s.get("mem_limit") or s.get("deploy", {}).get("resources", {}).get("limits", {}).get("memory"))')"

case "$(prom '" ".join(s.get("healthcheck", {}).get("test", []))')" in
  # Phase 5 step 6: `promtool check ready` asks /-/ready over HTTPS.
  *"/-/ready"* | *"promtool check ready"*) pass "step 2 rule 12: the health check asks /-/ready" ;;
  *) fail "step 2 rule 12: the health check asks /-/ready" ;;
esac
if grep -q 'PROMETHEUS_URL="https://127.0.0.1:9090"' dev.sh && grep -q 'PROMETHEUS_URL/-/ready' dev.sh; then
  pass "step 2 rule 12: ./dev.sh up waits for Prometheus"
else
  fail "step 2 rule 12: ./dev.sh up waits for Prometheus"
fi

check "step 2 rule 13: it restarts unless stopped" '"unless-stopped"' "$(prom 's.get("restart")')"

if grep -q "\`$PROM_IMAGE\`" docs/inventory.md; then
  pass "step 2 rule 15: docs/inventory.md lists $PROM_IMAGE"
else
  fail "step 2 rule 15: docs/inventory.md lists $PROM_IMAGE"
fi

# ---- Step 3: Grafana ----
GRAFANA_DIR=deploy/compose/grafana

check "step 3 rule 1: grafana uses the pinned image" "\"$GRAFANA_IMAGE\"" "$(graf 's.get("image")')"

check "step 3 rule 2: port 3000 is published on 127.0.0.1 only" \
  '[["127.0.0.1", "3000", 3000]]' \
  "$(graf '[[p.get("host_ip"), p.get("published"), p.get("target")] for p in s.get("ports", [])]')"

check "step 3 rule 3: admin user admin, password from secrets/grafana_admin_password" \
  '["admin", "/run/secrets/grafana_admin_password", null]' \
  "$(graf '[s.get("environment", {}).get("GF_SECURITY_ADMIN_USER"), s.get("environment", {}).get("GF_SECURITY_ADMIN_PASSWORD__FILE"), s.get("environment", {}).get("GF_SECURITY_ADMIN_PASSWORD")]')"
# A missing password file stops the secrets service, and so Grafana (tests/e2e/hardening-config.sh).
check "step 3 rule 3: Grafana starts only after its password is copied" '"service_completed_successfully"' \
  "$(graf 's.get("depends_on", {}).get("secrets", {}).get("condition")')"

# Rules 4 and 5 run a copy of dev.sh in a scratch folder, with docker and curl replaced by
# stand-ins that do nothing, so nothing starts and the real .env is never touched.
mkdir -p "$TMP/bin" "$TMP/run"
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/docker"
printf '#!/bin/sh\nexit 0\n' >"$TMP/bin/curl"
chmod +x "$TMP/bin/docker" "$TMP/bin/curl"
cp dev.sh "$TMP/run/dev.sh"
devsh() { (cd "$TMP/run" && PATH="$TMP/bin:$PATH" HOME="$TMP" ./dev.sh "$@"); }
PW_FILE="$TMP/run/secrets/grafana_admin_password"
# password: the scratch Grafana password (only compared, never printed).
password() { cat "$PW_FILE" 2>/dev/null || true; }

devsh init >/dev/null 2>&1 || true
init_pw="$(password)"
if [[ "$init_pw" =~ ^[0-9a-f]{32,}$ ]]; then
  pass "step 3 rule 4: ./dev.sh init writes a random secrets/grafana_admin_password"
else
  fail "step 3 rule 4: ./dev.sh init writes a random secrets/grafana_admin_password"
fi
mv "$TMP/run/secrets" "$TMP/secrets.first"
rm "$TMP/run/.env"
devsh init >/dev/null 2>&1 || true
if [[ -n "$init_pw" && "$(password)" != "$init_pw" ]]; then
  pass "step 3 rule 4: each ./dev.sh init makes a different password"
else
  fail "step 3 rule 4: each ./dev.sh init makes a different password"
fi
if ! grep -q 'GRAFANA_ADMIN_PASSWORD' .env.example; then
  pass "step 3 rule 4: .env.example has no Grafana password (it is a file in secrets/)"
else
  fail "step 3 rule 4: .env.example has no Grafana password (it is a file in secrets/)"
fi

# Rule 5: an install without the password file gets one from ./dev.sh up, not printed.
rm "$PW_FILE"
up_out="$(devsh up 2>&1 || true)"
up_pw="$(password)"
if [[ "$up_pw" =~ ^[0-9a-f]{32,}$ ]]; then
  pass "step 3 rule 5: ./dev.sh up adds a missing secrets/grafana_admin_password"
else
  fail "step 3 rule 5: ./dev.sh up adds a missing secrets/grafana_admin_password"
fi
if [[ "$up_out" == *"Added a random secrets/grafana_admin_password"* ]] &&
  [[ -z "$up_pw" || "$up_out" != *"$up_pw"* ]]; then
  pass "step 3 rule 5: ./dev.sh up says so without printing the password"
else
  fail "step 3 rule 5: ./dev.sh up says so without printing the password"
fi
check "step 3 rule 5: the password file is readable by its owner only" "600" "$(stat -c %a "$PW_FILE" 2>/dev/null || echo none)"
devsh up >/dev/null 2>&1 || true
if [[ -n "$up_pw" && "$(password)" == "$up_pw" ]]; then
  pass "step 3 rule 5: a second ./dev.sh up keeps the same password"
else
  fail "step 3 rule 5: a second ./dev.sh up keeps the same password"
fi

check "step 3 rules 6 and 7: provisioning files are mounted read-only" \
  '[["/etc/grafana/dashboards", true], ["/etc/grafana/provisioning/dashboards", true], ["/etc/grafana/provisioning/datasources", true]]' \
  "$(graf 'sorted([v["target"], v.get("read_only", False)] for v in s.get("volumes", []) if v["type"] == "bind" and v["target"] != "/etc/offserve/certs")')"

datasource="$GRAFANA_DIR/provisioning/datasources/prometheus.yaml"
if [[ -f "$datasource" ]] && grep -q 'name: Prometheus' "$datasource" &&
  grep -q 'url: https://prometheus:9090' "$datasource" && grep -q 'isDefault: true' "$datasource" &&
  grep -q 'editable: false' "$datasource"; then
  pass "step 3 rule 6: data source file: Prometheus, https://prometheus:9090, default, not editable"
else
  fail "step 3 rule 6: data source file: Prometheus, https://prometheus:9090, default, not editable"
fi

# Step 7 rules 1 to 5 (replacing step 3 rule 7's single graph): the dashboard's settings, then
# every panel in order as [type, title, unit, queries].
check "step 7 rule 1: dashboard offserve, read-only, refreshes every 30 s, last hour" \
  '["offserve", "offserve", false, "30s", "now-1h"]' \
  "$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps([d.get("uid"), d.get("title"), d.get("editable"), d.get("refresh"), d.get("time", {}).get("from")]))' "$GRAFANA_DIR/dashboards/offserve.json" 2>/dev/null || echo "no file")"
EXPECTED_PANELS="$TMP/panels.json"
cat >"$EXPECTED_PANELS" <<'JSON'
[
  ["timeseries", "Requests per second by model", "reqps", ["sum by (model) (rate(gateway_requests_total[1m]))"]],
  ["timeseries", "Requests per second by team", "reqps", ["sum by (team) (rate(gateway_requests_total[1m]))"]],
  ["timeseries", "Errors per second by model", "reqps", ["sum by (model) (rate(gateway_server_errors_total[1m]))", "sum by (model) (rate(gateway_client_errors_total[1m]))"]],
  ["timeseries", "Errors per second by team", "reqps", ["sum by (team) (rate(gateway_server_errors_total[1m]))", "sum by (team) (rate(gateway_client_errors_total[1m]))"]],
  ["timeseries", "Server error rate by model", "percentunit", ["sum by (model) (rate(gateway_server_errors_total[1m])) / sum by (model) (rate(gateway_requests_total[1m]))"]],
  ["timeseries", "p95 request duration by model", "s", ["histogram_quantile(0.95, sum by (le, model) (rate(gateway_request_duration_seconds_bucket[5m])))"]],
  ["timeseries", "p95 time to first token by model", "s", ["histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_to_first_token_seconds_bucket[5m])))"]],
  ["timeseries", "Time between tokens by model (p50 and p95)", "s", ["histogram_quantile(0.5, sum by (le, model) (rate(gateway_time_between_tokens_seconds_bucket[5m])))", "histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_between_tokens_seconds_bucket[5m])))"]],
  ["timeseries", "p95 request duration by team", "s", ["histogram_quantile(0.95, sum by (le, team) (rate(gateway_request_duration_seconds_bucket[5m])))"]],
  ["timeseries", "Median writing speed by model", "suffix: tokens/s", ["histogram_quantile(0.5, sum by (le, model) (rate(gateway_tokens_per_second_bucket[5m])))"]],
  ["timeseries", "Tokens written per second by model", "suffix: tokens/s", ["sum by (model) (rate(gateway_completion_tokens_total[1m]))"]],
  ["timeseries", "Deployments by state", "short", ["sum by (state) (controlplane_deployments)"]],
  ["timeseries", "Restarts by model (last 5 minutes)", "short", ["sum by (model) (increase(controlplane_restarts_total[5m]))"]],
  ["timeseries", "Deployment loop errors per second", "short", ["rate(controlplane_reconcile_errors_total[1m])"]],
  ["timeseries", "p95 deployment loop round time", "s", ["histogram_quantile(0.95, sum by (le) (rate(controlplane_reconcile_duration_seconds_bucket[5m])))"]],
  ["table", "Firing alerts", "short", ["ALERTS{alertstate=\"firing\"}"]]
]
JSON
check "step 7 rules 2 to 5, TBT rules 12 and 14: the 16 panels, their units and queries, in order" "same" \
  "$(python3 -c '
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except OSError:
    print("no file"); sys.exit()
got = [[p.get("type"), p.get("title"), p.get("fieldConfig", {}).get("defaults", {}).get("unit"),
        [t.get("expr") for t in p.get("targets", [])]] for p in d.get("panels", [])]
want = json.load(open(sys.argv[2]))
if got == want:
    print("same")
else:
    for g, w in zip(got + [None] * len(want), want + [None] * len(got)):
        if g != w:
            print("first difference: got", json.dumps(g), "want", json.dumps(w)); break' \
    "$GRAFANA_DIR/dashboards/offserve.json" "$EXPECTED_PANELS")"
# Time between tokens rule 13: TTFT and time between tokens side by side, every panel 8 high,
# no overlaps, as [x, y, w] in panel order.
check "TBT rule 13: the panel layout" \
  '[[0, 0, 12], [12, 0, 12], [0, 8, 12], [12, 8, 12], [0, 16, 12], [12, 16, 12], [0, 24, 12], [12, 24, 12], [0, 32, 12], [12, 32, 12], [0, 40, 24], [0, 48, 12], [12, 48, 12], [0, 56, 12], [12, 56, 12], [0, 64, 24]]' \
  "$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps([[p["gridPos"]["x"], p["gridPos"]["y"], p["gridPos"]["w"]] for p in d.get("panels", [])]))' "$GRAFANA_DIR/dashboards/offserve.json" 2>/dev/null || echo "no file")"
check "step 7 rule 2: the error rate panel draws a line at the 5% alert threshold" '["line", 0.05]' \
  "$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
p = next((p for p in d.get("panels", []) if p.get("title") == "Server error rate by model"), {})
f = p.get("fieldConfig", {}).get("defaults", {})
steps = f.get("thresholds", {}).get("steps", [])
print(json.dumps([f.get("custom", {}).get("thresholdsStyle", {}).get("mode"), steps[-1].get("value") if steps else None]))' "$GRAFANA_DIR/dashboards/offserve.json" 2>/dev/null || echo "no file")"
check "step 7 rule 4: deployments by state are stacked" '"normal"' \
  "$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
p = next((p for p in d.get("panels", []) if p.get("title") == "Deployments by state"), {})
print(json.dumps(p.get("fieldConfig", {}).get("defaults", {}).get("custom", {}).get("stacking", {}).get("mode")))' "$GRAFANA_DIR/dashboards/offserve.json" 2>/dev/null || echo "no file")"
check "step 7 rule 5: every panel uses the Prometheus data source" '["prometheus"]' \
  "$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps(sorted({t.get("datasource", {}).get("uid") for p in d.get("panels", []) for t in p.get("targets", [])})))' "$GRAFANA_DIR/dashboards/offserve.json" 2>/dev/null || echo "no file")"
provider="$GRAFANA_DIR/provisioning/dashboards/offserve.yaml"
if [[ -f "$provider" ]] && grep -q 'allowUiUpdates: false' "$provider"; then
  pass "step 3 rule 7: dashboard changes in the UI cannot be saved over the file"
else
  fail "step 3 rule 7: dashboard changes in the UI cannot be saved over the file"
fi

check "step 3 rules 8 and 9: no internet calls, no anonymous access, no sign-up" \
  '{"GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES": "false", "GF_ANALYTICS_CHECK_FOR_UPDATES": "false", "GF_ANALYTICS_FEEDBACK_LINKS_ENABLED": "false", "GF_ANALYTICS_REPORTING_ENABLED": "false", "GF_AUTH_ANONYMOUS_ENABLED": "false", "GF_NEWS_NEWS_FEED_ENABLED": "false", "GF_PLUGINS_PLUGIN_ADMIN_ENABLED": "false", "GF_PLUGINS_PREINSTALL_DISABLED": "true", "GF_PLUGINS_PUBLIC_KEY_RETRIEVAL_DISABLED": "true", "GF_SECURITY_DISABLE_GRAVATAR": "true", "GF_SNAPSHOTS_EXTERNAL_ENABLED": "false", "GF_USERS_ALLOW_SIGN_UP": "false"}' \
  "$(graf '{k: v for k, v in sorted(s.get("environment", {}).items()) if k.startswith("GF_") and not k.startswith(("GF_SECURITY_ADMIN", "GF_LOG_MODE", "GF_SERVER_"))}')"

check "step 3 rule 10: no data volume (only its secrets volume)" '["/run/secrets"]' \
  "$(graf '[v["target"] for v in s.get("volumes", []) if v["type"] != "bind"]')"

check "step 3 rule 11: memory is capped at 384 MiB" '"402653184"' \
  "$(graf 'str(s.get("mem_limit") or s.get("deploy", {}).get("resources", {}).get("limits", {}).get("memory"))')"

case "$(graf '" ".join(s.get("healthcheck", {}).get("test", []))')" in
  *"/api/health"*) pass "step 3 rule 12: the health check asks /api/health" ;;
  *) fail "step 3 rule 12: the health check asks /api/health" ;;
esac
if grep -q 'GRAFANA_URL="https://127.0.0.1:3000"' dev.sh && grep -q 'GRAFANA_URL/api/health' dev.sh; then
  pass "step 3 rule 12: ./dev.sh up waits for Grafana"
else
  fail "step 3 rule 12: ./dev.sh up waits for Grafana"
fi

check "step 3 rule 13: it restarts unless stopped" '"unless-stopped"' "$(graf 's.get("restart")')"

if grep -q "\`$GRAFANA_IMAGE\`" docs/inventory.md; then
  pass "step 3 rule 15: docs/inventory.md lists $GRAFANA_IMAGE"
else
  fail "step 3 rule 15: docs/inventory.md lists $GRAFANA_IMAGE"
fi

# ---- Step 6: control plane metrics ----
# Rule 10: a second scrape job, the control plane on the Docker network, every 15 s (the global
# interval; no job sets its own).
check "step 6 rule 10: Prometheus scrapes the gateway and the control plane" \
  'gateway:gateway:8000 controlplane:controlplane:8080' \
  "$(awk '/job_name:/ {job = $NF} /targets:/ {gsub(/[\[\]",]/, "", $NF); printf "%s%s:%s", sep, job, $NF; sep = " "}' deploy/compose/prometheus/prometheus.yml)"
check "step 6 rule 10: every job uses the 15 s interval" "0" \
  "$(grep -c 'scrape_interval' deploy/compose/prometheus/prometheus.yml | awk '{print $1 - 1}')"
# Rule 12: still the same six images; the new package goes into the existing control plane image.
# (Phase 6 step 4 rule 4: our images now name their version tag, :latest by default.)
# (Two services may use one image: Phase 5 step 3's prometheus-token uses Prometheus's.)
check "step 6 rule 12: no new images" \
  "grafana/grafana:13.4.0 offserve-controlplane:latest offserve-gateway:latest offserve-migrate:latest postgres:17.11-bookworm prom/prometheus:v3.17.0" \
  "$(POSTGRES_PASSWORD=x GATEWAY_DB_PASSWORD=x CONTROLPLANE_DB_PASSWORD=x ADMIN_TOKEN=x ROUTES_TOKEN=x METRICS_TOKEN=x MODELS_DIR=/tmp DOCKER_GID=0 \
    GRAFANA_ADMIN_PASSWORD=x docker compose -p offserve -f deploy/compose/compose.yaml \
    --env-file /dev/null config --images | sort -u | paste -sd' ')"
if grep -q '"prometheus-client' controlplane/pyproject.toml; then
  pass "step 6 rule 12: the control plane depends on prometheus-client"
else
  fail "step 6 rule 12: the control plane depends on prometheus-client"
fi

# ---- Step 7: alert rules ----
PROM_DIR=deploy/compose/prometheus
check "step 7 rule 7: prometheus.yml loads alerts.yml" "alerts.yml" \
  "$(awk '/^rule_files:/ {f = 1; next} f && /^ *- / {print $2; exit} /^[a-z]/ {f = 0}' "$PROM_DIR/prometheus.yml")"
check "step 7 rule 7: rules are checked every 15 s" "15s" \
  "$(awk '/evaluation_interval:/ {print $2}' "$PROM_DIR/prometheus.yml")"
if [[ -f "$PROM_DIR/alerts.yml" ]] &&
  docker run --rm -v "$PWD/$PROM_DIR:/rules:ro" --entrypoint promtool \
    "$PROM_IMAGE" check rules /rules/alerts.yml >/dev/null 2>&1; then
  pass "step 7 rule 7: promtool accepts alerts.yml"
else
  fail "step 7 rule 7: promtool accepts alerts.yml"
fi
check "step 7 rules 8 and 9: exactly two alerts, each waiting 2 minutes" \
  '[["GatewayHighErrorRate", "2m"], ["DeploymentNotReady", "2m"]]' \
  "$(python3 -c '
import json, re, sys
try:
    text = open(sys.argv[1]).read()
except OSError:
    print("no file"); sys.exit()
print(json.dumps([list(m) for m in re.findall(r"- alert: (\S+)\n(?:.*\n)*?\s+for: (\S+)", text)]))' "$PROM_DIR/alerts.yml")"
check "step 7 rule 10: alerts add no labels of their own" "0" \
  "$(grep -cE '^ +labels:' "$PROM_DIR/alerts.yml" 2>/dev/null || true)"
# Rule 12: the alert rules' own unit tests, offline, with the image already on this machine.
if docker run --rm -v "$PWD/$PROM_DIR:/rules:ro" -v "$PWD/tests/e2e/prometheus:/tests:ro" \
  --entrypoint promtool "$PROM_IMAGE" test rules /tests/alerts.test.yml >"$TMP/promtool.out" 2>&1; then
  pass "step 7 rule 12: promtool test rules (alerts fire after 2 minutes, not before, and clear)"
else
  fail "step 7 rule 12: promtool test rules (alerts fire after 2 minutes, not before, and clear)"
  grep -E '^ +name:' "$TMP/promtool.out" | sed 's/^ */      failed: /' || true
fi
# Rule 11: no Alertmanager anywhere.
if grep -qE '^alerting:|alertmanager' "$PROM_DIR/prometheus.yml" ||
  [[ "$(service alertmanager 's != {}')" == "true" ]]; then
  fail "step 7 rule 11: no Alertmanager is configured"
else
  pass "step 7 rule 11: no Alertmanager is configured"
fi
# Rule 15: the known limits about the alerts.
for phrase in "stays silent" "low traffic" "load slowly"; do
  if grep -q "$phrase" docs/known-limits.md; then
    pass "step 7 rule 15: docs/known-limits.md mentions \"$phrase\""
  else
    fail "step 7 rule 15: docs/known-limits.md mentions \"$phrase\""
  fi
done

# ---- Phase 5 step 6 (live check): a hint when the count check fails ----
# For 5 minutes after Prometheus restarts it still shows the old gateway's series, so the
# count check can fail right after ./dev.sh up or a rotation. monitoring.sh then says so.
block="$(grep -A4 'wait_for "step 2 rule 6: gateway_requests_total matches /metrics"' tests/e2e/monitoring.sh || true)"
if grep -q 'WAIT_OK' <<<"$block" && grep -q 'hint: .*5 minutes after Prometheus restarts' <<<"$block" &&
  grep -q 'WAIT_OK=1' tests/e2e/monitoring.sh && grep -q 'WAIT_OK=0' tests/e2e/monitoring.sh; then
  pass "step 6 live-check addition: monitoring.sh prints the 5-minute hint only when the count check fails"
else
  fail "step 6 live-check addition: monitoring.sh prints the 5-minute hint only when the count check fails"
fi

# ---- Fix "monitoring.sh expects 8 states", rule 1: the live check expects one series per state ----
states="$(grep -cE '^    [A-Z_]+ = "[a-z_]+"$' <(sed -n '/^class State/,/^class /p' controlplane/src/controlplane/features/deployments/states.py))"
expected="$(grep -oE 'each model shows all [0-9]+ states[^"]*" "[0-9]+"' tests/e2e/monitoring.sh | grep -oE '"[0-9]+"$' | tr -d '"' || true)"
per_state="$(grep -A1 'deployments per state can be queried' tests/e2e/monitoring.sh | grep -oE '"[0-9]+"' | tail -1 | tr -d '"' || true)"
if [[ "$states" == 8 && "$expected" == "$states" && "$per_state" == "$states" ]]; then
  pass "states rule 1: monitoring.sh expects all $states deployment states, draining included"
else
  fail "states rule 1: monitoring.sh expects all $states deployment states, draining included (expects ${expected:-?} and ${per_state:-?})"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
