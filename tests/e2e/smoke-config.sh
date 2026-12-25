#!/usr/bin/env bash
# Checks how tests/e2e/smoke.sh picks its model (fix "smoke.sh takes the model", rules 1 to 5).
# Runs a copy of smoke.sh with stand-ins for `uv` (the platform CLI) and `curl`, so nothing is
# deployed, no request leaves this machine, and the real .env and login are never touched.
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

mkdir -p "$TMP/bin" "$TMP/copy/tests/e2e"
cp tests/e2e/smoke.sh "$TMP/copy/tests/e2e/"
printf 'CONTROLPLANE_PORT=8099\n' >"$TMP/copy/.env"
cat >"$TMP/bin/uv" <<EOF
#!/usr/bin/env bash
# Stand-in for "uv run -q --project cli platform ARGS": records ARGS and gives canned answers.
shift 5
echo "\$*" >>"$TMP/platform.log"
case "\$*" in
  "users list") exit 0 ;;
  status) printf '%s\n' "MODEL  VERSION  ENGINE  STATE  TRAFFIC" "\$STATUS_ROWS" ;;
  "teams create"*) echo "created team" ;;
  "keys create"*) echo sk-os-fake; echo "id:     k1" >&2 ;;
  "keys revoke"*) echo revoked ;;
  *) exit 1 ;;
esac
EOF
cat >"$TMP/bin/curl" <<EOF
#!/usr/bin/env bash
# Stand-in for curl: records the arguments and answers 200.
echo "\$*" >>"$TMP/curl.log"
case " \$* " in *" -w "*) printf 200 ;; esac
EOF
chmod +x "$TMP/bin/uv" "$TMP/bin/curl"

# smoke STATUS_ROWS [MODEL]: runs the copy; sets OUT and CODE.
smoke() {
  : >"$TMP/platform.log"
  : >"$TMP/curl.log"
  CODE=0
  STATUS_ROWS="$1" MODEL="${2:-}" PATH="$TMP/bin:$PATH" "$TMP/copy/tests/e2e/smoke.sh" \
    >"$TMP/out" 2>&1 || CODE=$?
  OUT="$(cat "$TMP/out")"
}

# Never deploys or registers anything (all rules; your answer to question 2).
no_changes() {
  if grep -qE '^(deploy|undeploy|model )' "$TMP/platform.log"; then
    fail "$1: smoke.sh never deploys or registers a model"
  fi
}

ROWS="$(printf '%s\n' \
  'old-model        1  llamacpp  stopped  -' \
  'qwen3-0.6b-gguf  1  llamacpp  ready    -' \
  'other            2  llamacpp  ready    -')"

smoke "$ROWS"
if [[ "$(head -1 "$TMP/out")" == "using model qwen3-0.6b-gguf:1" ]]; then
  pass "rules 1 and 4: without MODEL the first ready model is used and named first"
else
  fail "rules 1 and 4: without MODEL the first ready model is used and named first (got: $(head -1 "$TMP/out"))"
fi
if grep -q '"model":"qwen3-0.6b-gguf"' "$TMP/curl.log" && ! grep -q '"model":"qwen3-0.6b"[,}]' "$TMP/curl.log"; then
  pass "rule 1: the chats go to that model"
else
  fail "rule 1: the chats go to that model"
fi
chats="$(grep -c '"messages"' "$TMP/curl.log" || true)"
thinking_off="$(grep -c '"chat_template_kwargs":{"enable_thinking":false}' "$TMP/curl.log" || true)"
if ((chats > 0)) && [[ "$chats" == "$thinking_off" ]]; then
  pass "rule 5: every chat ($chats) sends enable_thinking false"
else
  fail "rule 5: every chat sends enable_thinking false ($thinking_off of $chats)"
fi
no_changes "rule 1"

smoke "$ROWS" other
if [[ "$(head -1 "$TMP/out")" == "using model other:2" ]] && grep -q '"model":"other"' "$TMP/curl.log"; then
  pass "rule 1: MODEL=other uses other:2"
else
  fail "rule 1: MODEL=other uses other:2 (got: $(head -1 "$TMP/out"))"
fi
no_changes "rule 1 with MODEL"

smoke 'old-model        1  llamacpp  stopped  -'
if [[ "$CODE" == 1 && "$OUT" == *"no ready model; deploy one or set MODEL=NAME"* ]] &&
  [[ ! -s "$TMP/curl.log" ]]; then
  pass "rule 2: no ready model: exit 1 with the message, no chats"
else
  fail "rule 2: no ready model: exit 1 with the message, no chats (exit $CODE: $OUT)"
fi
no_changes "rule 2"

smoke "$ROWS" old-model
if [[ "$CODE" == 1 && "$OUT" == *"old-model has no ready version; run platform deploy NAME:VERSION --wait first"* ]] &&
  [[ ! -s "$TMP/curl.log" ]]; then
  pass "rule 3: MODEL with no ready version: exit 1 with the message, no chats"
else
  fail "rule 3: MODEL with no ready version: exit 1 with the message, no chats (exit $CODE: $OUT)"
fi
no_changes "rule 3"

smoke "$ROWS" qwen3-0.6b
if [[ "$CODE" == 1 && "$OUT" == *"qwen3-0.6b has no ready version"* ]]; then
  pass "rule 3: a name that only starts like a ready model does not count"
else
  fail "rule 3: a name that only starts like a ready model does not count (exit $CODE)"
fi
no_changes "rule 3 prefix"

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
