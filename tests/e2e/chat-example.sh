#!/usr/bin/env bash
# Checks examples/chat.py's model choice (chat.py rules 1 to 7) without the stack: the real
# chat.py talks to a small stand-in gateway on 127.0.0.1 that serves HTTPS with a throwaway CA
# made here, answers /v1/models as each check needs, and logs every request it gets. Needs uv
# (chat.py's openai package comes from uv's cache once downloaded). The API key is made up.
set -euo pipefail

cd "$(dirname "$0")/../.."
ROOT="$PWD"
FAILED=0
TMP="$(mktemp -d)"
SERVER_PID=""
cleanup() {
  [[ -n "$SERVER_PID" ]] && kill "$SERVER_PID" 2>/dev/null || true
  rm -rf "$TMP"
}
trap cleanup EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}

KEY="sk-os-madeupkeyforthechatexample0123456789"

# A throwaway CA and a certificate for 127.0.0.1, and another CA nobody trusts here. Every
# extension is written out here (no distro openssl.cnf defaults), so the certificates pass the
# strict checks of Python 3.13+ with any OpenSSL: the CA has keyUsage keyCertSign (RFC 5280)
# and the server certificate an authority key identifier.
(
  umask 077
  cd "$TMP"
  cat >ca.cnf <<'EOF'
[req]
distinguished_name = dn
x509_extensions = ca
[dn]
[ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
EOF
  cat >server.ext <<'EOF'
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
EOF
  openssl req -x509 -config ca.cnf -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout ca.key \
    -subj /CN=test-ca -days 2 -out ca.crt 2>/dev/null
  openssl req -x509 -config ca.cnf -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout other.key \
    -subj /CN=other -days 2 -out other.crt 2>/dev/null
  openssl req -new -config ca.cnf -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout server.key \
    -subj /CN=gw -out server.csr 2>/dev/null
  openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -days 2 -extfile server.ext -out server.crt 2>/dev/null
)

# The stand-in gateway. $TMP/models holds what /v1/models answers: model names, one per
# line, or "401". Each request is logged to $TMP/requests as "METHOD PATH MODEL AUTH".
cat >"$TMP/gateway.py" <<'EOF'
import json, ssl, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
folder = sys.argv[1]

class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def note(self, model=""):
        auth = "auth-ok" if self.headers.get("Authorization") == "Bearer " + sys.argv[2] else "auth-bad"
        with open(folder + "/requests", "a") as log:
            log.write(f"{self.command} {self.path} {model or '-'} {auth}\n")

    def send(self, status, body, kind="application/json"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.note()
        answer = open(folder + "/models").read().split()
        if answer == ["401"]:
            error = {"message": "invalid API key", "type": "invalid_request_error", "code": "invalid_api_key"}
            return self.send(401, json.dumps({"error": error}))
        data = [{"id": m, "object": "model", "created": 0, "owned_by": "offserve"} for m in answer]
        self.send(200, json.dumps({"object": "list", "data": data}))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.note(body["model"])
        if not body.get("stream"):
            reply = {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                     "choices": [{"index": 0, "finish_reason": "stop",
                                  "message": {"role": "assistant", "content": "Hello there."}}]}
            return self.send(200, json.dumps(reply))
        chunk = {"id": "c2", "object": "chat.completion.chunk", "created": 0, "model": body["model"],
                 "choices": [{"index": 0, "delta": {"content": "1 2 3 4 5"}, "finish_reason": None}]}
        self.send(200, f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n", "text/event-stream")

server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(folder + "/server.crt", folder + "/server.key")
server.socket = context.wrap_socket(server.socket, server_side=True)
open(folder + "/port", "w").write(str(server.server_address[1]))
server.serve_forever()
EOF
printf 'beta-model\nalpha-model\n' >"$TMP/models"
python3 "$TMP/gateway.py" "$TMP" "$KEY" &
SERVER_PID=$!
for _ in $(seq 50); do [[ -s "$TMP/port" ]] && break; sleep 0.1; done
URL="https://127.0.0.1:$(cat "$TMP/port")/v1"

# ---- the stand-in's certificates pass strict checks ----
# Python 3.13 and newer check certificates strictly by default (VERIFY_X509_STRICT), and uv may
# run chat.py on any Python from 3.12 up. A client with strict checks turned on explicitly (any
# Python) must trust the stand-in, or every check below fails for a reason that is not chat.py's.
strict="$(python3 -c '
import socket, ssl, sys
context = ssl.create_default_context(cafile=sys.argv[1])
context.verify_flags |= ssl.VERIFY_X509_STRICT
try:
    with socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname="127.0.0.1"):
            print("trusted")
except ssl.SSLCertVerificationError as exc:
    print(exc.verify_message)' "$TMP/ca.crt" "$(cat "$TMP/port")" 2>&1)"
if [[ "$strict" == trusted ]]; then
  pass "the stand-in gateway's certificate passes strict checks (Python 3.13+ default)"
else
  fail "the stand-in gateway's certificate passes strict checks (Python 3.13+ default) (got: $strict)"
fi
: >"$TMP/requests"

# chat [VAR=VALUE...]: runs the real chat.py against the stand-in; sets OUT and CODE.
chat() {
  : >"$TMP/requests"
  CODE=0
  OUT="$(env OFFSERVE_API_KEY="$KEY" OFFSERVE_BASE_URL="$URL" OFFSERVE_CA_FILE="$TMP/ca.crt" "$@" \
    uv run -q "$ROOT/examples/chat.py" 2>&1)" || CODE=$?
}
requests() { cat "$TMP/requests"; }
posts_for() { grep -c "^POST /v1/chat/completions $1 auth-ok$" "$TMP/requests" || true; }
leaked() { [[ "$OUT" == *"$KEY"* ]]; }

# ---- rule 1: OFFSERVE_MODEL is used as given ----
chat OFFSERVE_MODEL=gamma-model
if [[ "$CODE" == 0 && "$(posts_for gamma-model)" == 2 ]] && ! grep -q '^GET ' "$TMP/requests"; then
  pass "rule 1: OFFSERVE_MODEL is used for both chats, and /v1/models is not asked"
else
  fail "rule 1: OFFSERVE_MODEL is used for both chats, and /v1/models is not asked (exit $CODE: $(requests | paste -sd';'))"
fi

# ---- rules 2 and 3: otherwise the first model of /v1/models ----
chat
if [[ "$CODE" == 0 && "$(grep -c '^GET /v1/models - auth-ok$' "$TMP/requests" || true)" == 1 &&
  "$(posts_for beta-model)" == 2 ]]; then
  pass "rule 2: without OFFSERVE_MODEL, the first model /v1/models lists is used (with the key, over HTTPS)"
else
  fail "rule 2: without OFFSERVE_MODEL, the first model /v1/models lists is used (exit $CODE: $(requests | paste -sd';'))"
fi
if [[ "$(head -1 <<<"$OUT")" == "Model: beta-model (first ready model; set OFFSERVE_MODEL to choose)" ]]; then
  pass "rule 3: the first line names the model chosen from the list, and how to choose"
else
  fail "rule 3: the first line names the model chosen from the list, and how to choose (got: $(head -1 <<<"$OUT"))"
fi
if [[ "$OUT" == *"Normal: Hello there."* && "$OUT" == *"Stream: 1 2 3 4 5"* ]]; then
  pass "rules 2 and 6: the normal and the streamed chat still run"
else
  fail "rules 2 and 6: the normal and the streamed chat still run"
fi
chat OFFSERVE_MODEL=gamma-model
if [[ "$(head -1 <<<"$OUT")" == "Model: gamma-model (from OFFSERVE_MODEL)" ]]; then
  pass "rule 3: the first line says the model came from OFFSERVE_MODEL"
else
  fail "rule 3: the first line says the model came from OFFSERVE_MODEL (got: $(head -1 <<<"$OUT"))"
fi

# ---- rule 4: no model ready ----
: >"$TMP/models"
chat
if [[ "$CODE" == 1 && "$OUT" == "No model is ready for this key; deploy one (platform deploy MODEL:VERSION --wait) or set OFFSERVE_MODEL" ]] &&
  ! grep -q '^POST ' "$TMP/requests"; then
  pass "rule 4: an empty list exits 1 with the message, and sends no chat"
else
  fail "rule 4: an empty list exits 1 with the message, and sends no chat (exit $CODE: $OUT)"
fi

# ---- rule 5: the list cannot be read ----
echo 401 >"$TMP/models"
chat
if [[ "$CODE" == 1 && "$OUT" == "Cannot list models at $URL: invalid API key (401)" ]]; then
  pass "rule 5: a refused key: exit 1 and one line, invalid API key (401)"
else
  fail "rule 5: a refused key: exit 1 and one line, invalid API key (401) (exit $CODE: ${OUT:0:300})"
fi
printf 'alpha-model\n' >"$TMP/models"
chat OFFSERVE_CA_FILE="$TMP/other.crt"
if [[ "$CODE" == 1 && "$(wc -l <<<"$OUT")" == 1 && "$OUT" == "Cannot list models at $URL: "*"not trusted"* ]] &&
  [[ ! -s "$TMP/requests" ]]; then
  pass "rule 5: an untrusted certificate: exit 1 and one line, nothing sent"
else
  fail "rule 5: an untrusted certificate: exit 1 and one line, nothing sent (exit $CODE: ${OUT:0:300})"
fi
closed="https://127.0.0.1:9/v1"
CODE=0
OUT="$(OFFSERVE_API_KEY="$KEY" OFFSERVE_BASE_URL="$closed" OFFSERVE_CA_FILE="$TMP/ca.crt" \
  uv run -q "$ROOT/examples/chat.py" 2>&1)" || CODE=$?
if [[ "$CODE" == 1 && "$(wc -l <<<"$OUT")" == 1 && "$OUT" == "Cannot list models at $closed: "* ]]; then
  pass "rule 5: nothing listening: exit 1 and one line"
else
  fail "rule 5: nothing listening: exit 1 and one line (exit $CODE: ${OUT:0:300})"
fi
if [[ "$OUT" == *Traceback* ]]; then fail "rule 5: no traceback"; else pass "rule 5: no traceback"; fi
if leaked; then fail "rules 1 to 5: the API key is never printed"; else pass "rules 1 to 5: the API key is never printed"; fi

# ---- rule 6: documented; dev.sh's hint unchanged ----
if grep -q 'OFFSERVE_MODEL' <(sed -n '/^"""/,/^"""/p' examples/chat.py) &&
  grep -qF 'OFFSERVE_API_KEY=<key> uv run examples/chat.py' dev.sh; then
  pass "rule 6: chat.py's notes explain OFFSERVE_MODEL; dev.sh still prints the same line"
else
  fail "rule 6: chat.py's notes explain OFFSERVE_MODEL; dev.sh still prints the same line"
fi

# ---- rule 7: CI runs this check ----
if grep -qF 'tests/e2e/chat-example.sh' .github/workflows/ci.yaml; then
  pass "rule 7: CI runs tests/e2e/chat-example.sh"
else
  fail "rule 7: CI runs tests/e2e/chat-example.sh"
fi

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
