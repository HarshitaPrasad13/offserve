#!/usr/bin/env bash
# Checks the running monitoring stack. Needs ./dev.sh up.
# Phase 3 step 2 rules 2, 4-8 and 12; step 3 rules 2-9 and 12; step 4 rule 12; step 5 rule 12;
# step 6 rules 1, 2, 4, 10, 11 and 14-17 (step 6 rule 10 replaces step 2 rules 4 and 8);
# step 7 rules 1, 11, 13 and 16 (step 7 rule 1 replaces step 3 rule 7's single graph);
# Phase 5 step 3 rules 7, 12 and 15 (they replace step 6 rule 1's open /metrics).
# Time between tokens (Phase 7 prep) rules 11, 12 and 15.
# Step 5 needs one streamed chat since the gateway started: run tests/e2e/smoke.sh first.
# It stops the gateway for about half a minute (step 2 rule 7), then starts it again.
# It reads the Grafana password and the metrics token from secrets/ (Phase 5 step 5) but never
# prints them. The token is sent from a header file (mode 600, deleted at the end), never on a
# command line. It makes one failed Grafana login (admin/admin); Grafana locks a user after 5
# failed logins in 5 minutes, so do not run it more than 4 times in a row.
set -euo pipefail

cd "$(dirname "$0")/../.."

GATEWAY="${OFFSERVE_GATEWAY_URL:-https://localhost:8000}"
PROM="https://127.0.0.1:9090"
CONTROLPLANE="https://127.0.0.1:$(grep '^CONTROLPLANE_PORT=' .env 2>/dev/null | cut -d= -f2- | grep . || echo 8080)"
GRAFANA="https://127.0.0.1:3000"
# Phase 5 step 6: every service serves HTTPS; trust only the local CA (never -k).
CA="$PWD/certs/ca.crt"
curl() { command curl --cacert "$CA" "$@"; }
FAILED=0
TMP="$(mktemp -d)"
GATEWAY_ID=""
# Deletes the header file; starts the gateway again if the script stopped while it was down.
cleanup() {
  rm -rf "$TMP"
  if [[ -n "$GATEWAY_ID" ]]; then docker start "$GATEWAY_ID" >/dev/null; fi
}
trap cleanup EXIT

# Phase 5 step 3 rule 15: the /metrics pages need METRICS_TOKEN.
METRICS_HEADER="$TMP/metrics-header"
(
  umask 077
  printf 'Authorization: Bearer %s\n' "$(cat secrets/metrics_token 2>/dev/null || true)" >"$METRICS_HEADER"
)
# mcurl ARGS...: curl with the metrics token.
mcurl() { curl -H @"$METRICS_HEADER" "$@"; }

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

container() {
  docker ps -aq --filter label=com.docker.compose.project=offserve \
    --filter "label=com.docker.compose.service=$1"
}

# query PROMQL: the first result's value, or "none".
query() {
  curl -fs --max-time 5 "$PROM/api/v1/query" --data-urlencode "query=$1" | python3 -c '
import json, sys
result = json.load(sys.stdin)["data"]["result"]
print(result[0]["value"][1] if result else "none")' 2>/dev/null || echo "none"
}

# wait_for NAME SECONDS EXPECTED COMMAND...: run COMMAND every 2 s until it prints EXPECTED.
# WAIT_OK is then 1 if it did, 0 if not.
WAIT_OK=1
wait_for() {
  local name="$1" seconds="$2" expected="$3" got=""
  shift 3
  local start=$SECONDS
  while ((SECONDS - start < seconds)); do
    got="$("$@")"
    if [[ "$got" == "$expected" ]]; then
      pass "$name (after $((SECONDS - start)) s)"
      WAIT_OK=1
      return
    fi
    sleep 2
  done
  fail "$name (expected $expected within $seconds s, got $got)"
  WAIT_OK=0
}

gateway_counter() {
  mcurl -fs --max-time 3 "$GATEWAY/metrics" | awk '$1 ~ /^gateway_requests_total[{ ]?/ { sum += $NF } END { print sum + 0 }'
}

if [[ -z "$(container prometheus)" ]]; then
  echo "FAIL  no prometheus container; run ./dev.sh up first"
  exit 1
fi

# Rule 2: reachable on 127.0.0.1:9090, published nowhere else.
check "step 2 rule 2: Prometheus answers on 127.0.0.1:9090" "200" \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$PROM/-/ready" || true)"
check "step 2 rule 2: port 9090 is published on 127.0.0.1 only" "127.0.0.1:9090" \
  "$(docker port "$(container prometheus)" 9090/tcp | sort -u | paste -sd,)"

# Rule 12: the Docker health check reports healthy.
check "step 2 rule 12: the container is healthy" "healthy" \
  "$(docker inspect -f '{{.State.Health.Status}}' "$(container prometheus)")"

# Step 2 rules 4 and 8, as changed by step 6 rule 10: the gateway and the control plane, every 15 s.
targets="$(curl -fs --max-time 5 "$PROM/api/v1/targets?state=active" | python3 -c '
import json, sys
targets = json.load(sys.stdin)["data"]["activeTargets"]
print(";".join(sorted(" ".join((t["labels"]["job"], t["scrapeUrl"], t["scrapeInterval"])) for t in targets)))')"
check "step 6 rule 10: the gateway and the control plane are scraped, at /metrics every 15 s" \
  "controlplane https://controlplane:8080/metrics 15s;gateway https://gateway:8000/metrics 15s" "$targets"

# Rule 5: the target is UP.
wait_for "step 2 rule 5: up{job=\"gateway\"} is 1" 35 1 query 'up{job="gateway"}'

# Rule 6: Prometheus has the gateway's counter, within one scrape.
for _ in 1 2 3; do curl -s -o /dev/null "$GATEWAY/v1/models"; done # 401s, still counted
expected="$(gateway_counter)"
wait_for "step 2 rule 6: gateway_requests_total matches /metrics" 20 "$expected" \
  query 'sum(gateway_requests_total{job="gateway"})'
# For 5 minutes after Prometheus restarts it still shows the old gateway's series.
((WAIT_OK)) || echo "      hint: for 5 minutes after Prometheus restarts (./dev.sh up, rotate tls or ca) it still shows the old gateway's numbers; wait 5 minutes and run this again"

# Step 4 rule 12: the labelled metrics reach Prometheus with no config change. The three
# requests above had no API key, so they are team "none", model "none", and client errors.
# rate() needs two scrapes of a series, so this can take up to one more scrape interval.
wait_for "step 4 rule 12: requests per model can be queried" 40 1 \
  query 'count(sum by (model) (rate(gateway_requests_total{model="none"}[1m])))'
check "step 4 rule 12: requests per team can be queried" "1" \
  "$(query 'count(sum by (team) (gateway_requests_total{team="none"}))')"
check "step 4 rule 12: the duration histogram has 12 buckets" "12" \
  "$(query 'count(gateway_request_duration_seconds_bucket{team="none",model="none"})')"
check "step 4 rule 12: client errors are collected" "1" \
  "$(query 'count(gateway_client_errors_total{team="none",model="none"})')"

# Step 5 rule 12: the stream metrics reach Prometheus with no config change. They exist only
# after a streamed chat (step 5 rule 11), which needs an API key; smoke.sh makes one.
if mcurl -fs --max-time 3 "$GATEWAY/metrics" | grep -q '^gateway_tokens_per_second_count'; then
  wait_for "step 5 rule 12: p95 time to first token per model can be queried" 40 1 \
    query 'clamp_max(count(histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_to_first_token_seconds_bucket[5m])))), 1)'
  check "step 5 rule 12: the time to first token histogram has 11 buckets" "11" \
    "$(query 'max(count by (team, model) (gateway_time_to_first_token_seconds_bucket))')"
  check "step 5 rule 12: the tokens per second histogram has 13 buckets" "13" \
    "$(query 'max(count by (team, model) (gateway_tokens_per_second_bucket))')"
  check "step 5 rule 13: completion tokens are collected" "1" \
    "$(query 'clamp_max(count(gateway_completion_tokens_total > 0), 1)')"
else
  echo "SKIP  step 5 rules 12 and 13: no finished streamed chat yet; run tests/e2e/smoke.sh first"
fi

# Time between tokens rules 11 and 15: collected with no config change. The series exists only
# after a streamed chat with at least 2 content chunks (rule 10); smoke.sh makes one.
if mcurl -fs --max-time 3 "$GATEWAY/metrics" | grep -q '^gateway_time_between_tokens_seconds_count'; then
  wait_for "TBT rule 11: p95 time between tokens per model can be queried" 40 1 \
    query 'clamp_max(count(histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_between_tokens_seconds_bucket[5m])))), 1)'
  check "TBT rule 15: the time between tokens histogram has 14 buckets" "14" \
    "$(query 'max(count by (team, model) (gateway_time_between_tokens_seconds_bucket))')"
else
  echo "SKIP  TBT rules 11 and 15: no streamed chat with 2+ chunks yet; run tests/e2e/smoke.sh first"
fi

# ---- Step 6: control plane metrics ----
for page in "$GATEWAY/metrics" "$CONTROLPLANE/metrics"; do
  check "Phase 5 step 3 rule 15: $page without METRICS_TOKEN is 401" "401" \
    "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$page" || true)"
  check "Phase 5 step 3 rule 15: $page with METRICS_TOKEN is 200 (no admin token)" "200" \
    "$(mcurl -s -o /dev/null -w '%{http_code}' --max-time 5 "$page" || true)"
done
wait_for "step 6 rule 10: up{job=\"controlplane\"} is 1" 35 1 query 'up{job="controlplane"}'
if [[ "$(query 'count(controlplane_deployments)')" == "none" ]]; then
  echo "SKIP  step 6 rules 2, 4 and 11: no deployments; deploy a model first"
else
  check "step 6 rules 2 and 4: each model shows all 8 states (draining included)" "8" \
    "$(query 'max(count by (model) (controlplane_deployments))')"
  check "step 6 rule 11: deployments per state can be queried" "8" \
    "$(query 'count(sum by (state) (controlplane_deployments))')"
  # increase() needs two scrapes of a series, so this can take one more scrape interval.
  wait_for "step 6 rule 11: restarts per model can be queried" 40 1 \
    query 'clamp_max(count(sum by (model) (increase(controlplane_restarts_total[1h]))), 1)'
fi
check "step 6 rules 14 and 17: the loop error counter is collected" "1" \
  "$(query 'count(controlplane_reconcile_errors_total)')"
check "step 6 rules 15 and 16: the loop duration histogram has 12 buckets" "12" \
  "$(query 'count(controlplane_reconcile_duration_seconds_bucket)')"

# ---- Step 7: alert rules (rule 16: loaded after a plain ./dev.sh up, with no manual reload) ----
check "step 7 rule 16: Prometheus's last config reload succeeded" "1" \
  "$(curl -fs --max-time 5 "$PROM/metrics" | awk '$1 == "prometheus_config_last_reload_successful" {print $2 + 0}')"
check "step 7 rules 13 and 16: both alert rules are loaded, with no errors" \
  '[["GatewayHighErrorRate", "2m0s", "ok"], ["DeploymentNotReady", "2m0s", "ok"]]' \
  "$(curl -fs --max-time 5 "$PROM/api/v1/rules?type=alert" | python3 -c '
import json, sys
groups = json.load(sys.stdin)["data"]["groups"]
rules = [r for g in groups for r in g["rules"]]
def duration(seconds):
    return f"{int(seconds) // 60}m{int(seconds) % 60}s"
print(json.dumps([[r["name"], duration(r["duration"]), r["health"]] for r in rules]))' 2>/dev/null || echo "unreadable")"
check "step 7 rule 11: the alerts page answers" "200" \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$PROM/alerts" || true)"
check "step 7 rule 11: firing alerts can be listed (the ALERTS series)" "success" \
  "$(curl -fs --max-time 5 "$PROM/api/v1/query" --data-urlencode 'query=ALERTS{alertstate="firing"}' |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["status"])' 2>/dev/null || echo "unreadable")"

# ---- Step 3: Grafana ----
if [[ -z "$(container grafana)" ]]; then
  fail "step 3: no grafana container; run ./dev.sh up first"
else
  GRAFANA_PW="$(cat secrets/grafana_admin_password 2>/dev/null || true)"
  # Logs in as admin without the password ever being on a command line.
  gcurl() { curl -s --max-time 10 --netrc-file <(printf 'machine 127.0.0.1 login admin password %s\n' "$GRAFANA_PW") "$@"; }
  # json EXPRESSION: evaluates EXPRESSION on the JSON read from stdin (as "d").
  json() { python3 -c 'import json, sys; d = json.load(sys.stdin); print(json.dumps(eval(sys.argv[1], {"d": d})))' "$1" 2>/dev/null || echo "unreadable"; }

  check "step 3 rule 2: Grafana answers on 127.0.0.1:3000" "200" \
    "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$GRAFANA/api/health" || true)"
  check "step 3 rule 2: port 3000 is published on 127.0.0.1 only" "127.0.0.1:3000" \
    "$(docker port "$(container grafana)" 3000/tcp | sort -u | paste -sd,)"
  check "step 3 rule 12: the container is healthy" "healthy" \
    "$(docker inspect -f '{{.State.Health.Status}}' "$(container grafana)")"

  if [[ -n "$GRAFANA_PW" ]]; then
    pass "step 3 rule 5: secrets/grafana_admin_password is there"
  else
    fail "step 3 rule 5: secrets/grafana_admin_password is there"
  fi
  if [[ -n "$GRAFANA_PW" ]] && ! git grep -qF -- "$GRAFANA_PW"; then
    pass "step 3 rule 4: the real password is in no committed file"
  else
    fail "step 3 rule 4: the real password is in no committed file"
  fi

  check "step 3 rule 3: admin logs in with the password from secrets/" "200" \
    "$(gcurl -o /dev/null -w '%{http_code}' "$GRAFANA/api/user")"
  check "step 3 rule 3: admin/admin is refused" "401" \
    "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -u admin:admin "$GRAFANA/api/user")"

  check "step 3 rule 6: data source Prometheus, https://prometheus:9090, default, read-only" \
    '["Prometheus", "https://prometheus:9090", true, true]' \
    "$(gcurl "$GRAFANA/api/datasources/uid/prometheus" | json '[d["name"], d["url"], d["isDefault"], d["readOnly"]]')"
  check "step 3 rule 6: Grafana can reach Prometheus" '"OK"' \
    "$(gcurl "$GRAFANA/api/datasources/uid/prometheus/health" | json 'd["status"]')"

  dashboard="$(gcurl "$GRAFANA/api/dashboards/uid/offserve")"
  check "step 7 rule 1, TBT rule 15: dashboard offserve is provisioned, with 16 panels" \
    '["offserve", true, 16]' \
    "$(json '[d["dashboard"]["title"], d["meta"]["provisioned"], len(d["dashboard"]["panels"])]' <<<"$dashboard")"
  # Rule 13: every panel's queries run through Grafana without an error ("No data" is fine).
  query_errors="$(python3 -c '
import json, sys
d = json.load(sys.stdin)["dashboard"]
queries = []
for p in d["panels"]:
    for t in p["targets"]:
        queries.append({"refId": "P%s%s" % (p["id"], t["refId"]), "datasource": {"uid": "prometheus"},
                        "expr": t["expr"], "range": True, "intervalMs": 15000, "maxDataPoints": 100})
print(json.dumps({"from": "now-15m", "to": "now", "queries": queries}))' <<<"$dashboard" |
    gcurl -H 'Content-Type: application/json' -d @- "$GRAFANA/api/ds/query" |
    json '[k for k, r in d.get("results", {"all": {"error": "no results"}}).items() if r.get("error") or r.get("status", 200) != 200]')"
  check "step 7 rule 13: every dashboard query runs through Grafana without an error" "[]" "$query_errors"
  save_body="$(json '{"dashboard": d["dashboard"], "overwrite": True}' <<<"$dashboard")"
  save_status="$(gcurl -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d "$save_body" "$GRAFANA/api/dashboards/db")"
  if [[ "$save_status" != "200" ]]; then
    pass "step 3 rule 7: saving over the dashboard is refused ($save_status)"
  else
    fail "step 3 rule 7: saving over the dashboard is refused (got 200)"
  fi

  check "step 3 rules 8 and 9: settings for no internet, no anonymous access, no sign-up" \
    '["false", "false", "false", "false", "true", "false", "true", "false", "true", "false", "false", "false"]' \
    "$(gcurl "$GRAFANA/api/admin/settings" | json '[d["analytics"]["reporting_enabled"], d["analytics"]["check_for_updates"], d["analytics"]["check_for_plugin_updates"], d["analytics"]["feedback_links_enabled"], d["plugins"]["preinstall_disabled"], d["plugins"]["plugin_admin_enabled"], d["plugins"]["public_key_retrieval_disabled"], d["news"]["news_feed_enabled"], d["security"]["disable_gravatar"], d["snapshots"]["external_enabled"], d["auth.anonymous"]["enabled"], d["users"]["allow_sign_up"]]')"
  check "step 3 rule 9: the dashboard needs a login" "401" \
    "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$GRAFANA/api/dashboards/uid/offserve")"
fi

# Rule 7: gateway stopped -> DOWN (0), Prometheus keeps running; gateway back -> UP (1).
GATEWAY_ID="$(container gateway)"
docker stop "$GATEWAY_ID" >/dev/null
wait_for "step 2 rule 7: gateway stopped, up{job=\"gateway\"} is 0" 40 0 query 'up{job="gateway"}'
check "step 2 rule 7: Prometheus keeps running while the gateway is down" "200" \
  "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$PROM/-/ready" || true)"
docker start "$GATEWAY_ID" >/dev/null
GATEWAY_ID=""
wait_for "step 2 rule 7: gateway back, up{job=\"gateway\"} is 1" 60 1 query 'up{job="gateway"}'

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
