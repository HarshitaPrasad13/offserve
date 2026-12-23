#!/usr/bin/env bash
# End-to-end smoke test for the whole stack. Needs `./dev.sh up`, .env, a saved login of an
# admin (`platform login`; the test creates teams), and a model that is already ready. It never
# deploys or registers anything.
#   tests/e2e/smoke.sh                        # the first ready model in `platform status`
#   MODEL=qwen3-0.6b-gguf tests/e2e/smoke.sh  # a ready version of this model
set -euo pipefail

cd "$(dirname "$0")/../.."

GATEWAY="${OFFSERVE_GATEWAY_URL:-https://localhost:8000}"
MODEL="${MODEL:-}"
FAILED=0
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [[ ! -f .env ]]; then
  echo "No .env found. Run ./dev.sh init and ./dev.sh up first." >&2
  exit 1
fi
CONTROLPLANE_PORT="$(grep '^CONTROLPLANE_PORT=' .env | cut -d= -f2- || true)"
PLATFORM_URL="https://127.0.0.1:${CONTROLPLANE_PORT:-8080}"
# Phase 5 step 6: HTTPS only, trusting only the local CA (never -k).
PLATFORM_CA_FILE="$PWD/certs/ca.crt"
export PLATFORM_URL PLATFORM_CA_FILE
curl() { command curl --cacert "$PLATFORM_CA_FILE" "$@"; }

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}

platform() { uv run -q --project cli platform "$@"; }

# create_key TEAM [team limit args] -> creates the team, then a key for it; prints "KEY ID"
create_key() {
  local team="$1" key id
  shift
  platform teams create "$team" "$@" >/dev/null 2>"$TMP/create.err" || {
    cat "$TMP/create.err" >&2
    return 1
  }
  key="$(platform keys create --team "$team" 2>"$TMP/create.err")" || {
    cat "$TMP/create.err" >&2
    return 1
  }
  id="$(awk '/^id:/ {print $2}' "$TMP/create.err")"
  echo "$key $id"
}

# status METHOD PATH [KEY] [BODY] -> prints the HTTP status code
status() {
  local args=(-s -o "$TMP/body" -w '%{http_code}' -X "$1" "$GATEWAY$2")
  [[ -n "${3:-}" ]] && args+=(-H "Authorization: Bearer $3")
  [[ -n "${4:-}" ]] && args+=(-H "Content-Type: application/json" -d "$4")
  curl "${args[@]}" || true # on connection errors curl prints 000
}

# wait_status EXPECTED PATH KEY: repeat a GET for up to 7 s until it returns EXPECTED
wait_status() {
  local code="" i
  for i in $(seq 1 14); do
    code="$(status GET "$2" "$3")"
    [[ "$code" == "$1" ]] && break
    sleep 0.5
  done
  echo "$code"
}

chat_body() {
  printf '{"model":"%s","messages":[{"role":"user","content":"Say hi."}],"max_tokens":%s,"stream":%s,"chat_template_kwargs":{"enable_thinking":false}}' \
    "$1" "$2" "$3"
}

# Uses your own saved login: no password or admin token is read by this script.
if ! platform users list >/dev/null 2>"$TMP/login.err"; then
  cat "$TMP/login.err" >&2
  echo "run platform login first (as an admin)" >&2
  exit 1
fi

# The model to chat with: the first ready one, or a ready version of MODEL. Columns of
# `platform status`: MODEL VERSION ENGINE STATE ...
ready="$(platform status | awk -v want="$MODEL" \
  'NR > 1 && $4 == "ready" && (want == "" || $1 == want) { print $1 ":" $2; exit }')"
if [[ -z "$ready" && -z "$MODEL" ]]; then
  echo "no ready model; deploy one or set MODEL=NAME" >&2
  exit 1
elif [[ -z "$ready" ]]; then
  echo "$MODEL has no ready version; run platform deploy NAME:VERSION --wait first" >&2
  exit 1
fi
MODEL="${ready%:*}"
echo "using model $ready"

suffix="$(openssl rand -hex 4)"

check "gateway /healthz" 200 "$(status GET /healthz)"

read -r KEY KEY_ID < <(create_key "smoke-$suffix") || {
  fail "create key with the CLI"
  exit 1
}
pass "create key with the CLI"

# The gateway refreshes its key cache every 5 s, so a new key can take a moment.
check "/v1/models with key" 200 "$(wait_status 200 /v1/models "$KEY")"

check "chat (non-stream)" 200 "$(status POST /v1/chat/completions "$KEY" "$(chat_body "$MODEL" 20 false)")"

stream_out="$TMP/stream"
curl -sN -X POST "$GATEWAY/v1/chat/completions" \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d "$(chat_body "$MODEL" 20 true)" >"$stream_out" || true
if grep -q '^data: {' "$stream_out" && grep -q '^data: \[DONE\]' "$stream_out"; then
  pass "chat (stream) sends data: lines and [DONE]"
else
  fail "chat (stream) sends data: lines and [DONE]"
fi

check "no key -> 401" 401 "$(status POST /v1/chat/completions "" "$(chat_body "$MODEL" 5 false)")"

check "unknown model -> 404" 404 \
  "$(status POST /v1/chat/completions "$KEY" "$(chat_body no-such-model 5 false)")"

if platform keys revoke "$KEY_ID" >/dev/null; then
  check "revoked key -> 401 within 7 s" 401 "$(wait_status 401 /v1/models "$KEY")"
else
  fail "revoke key with the CLI"
fi

if read -r LIMITED_KEY LIMITED_ID < <(create_key "smoke-$suffix-rl" --burst 2 --refill-per-second 0.1); then
  wait_status 200 /v1/models "$LIMITED_KEY" >/dev/null
  got=""
  for _ in 1 2 3 4; do
    code="$(status POST /v1/chat/completions "$LIMITED_KEY" "$(chat_body "$MODEL" 5 false)")"
    if [[ "$code" == "429" ]]; then
      got="429"
      break
    fi
  done
  check "rate limit -> 429 within 4 requests" 429 "${got:-none}"
  platform keys revoke "$LIMITED_ID" >/dev/null || true
else
  fail "create rate-limited key with the CLI"
fi

if ((FAILED)); then
  echo "Smoke test FAILED"
  exit 1
fi
echo "Smoke test passed"
