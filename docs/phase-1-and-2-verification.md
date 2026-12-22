# Phase 1 and Phase 2 verification (CPU only)

**Started:** 2026-12-22 12:36 IST

This is a record of running Phase 1 and Phase 2 for real on a laptop with **no NVIDIA GPU**
(Intel Iris Xe, 16 GB RAM, 4 CPU cores), inside Ubuntu on WSL2 with Docker Desktop.

- Only the CPU path was used: a GGUF model file served by llama.cpp. The vLLM image,
  safetensors models and anything that needs a GPU were skipped.
- Phase 1 features (teams, keys, auth, rate limits, request limits, streaming) were checked
  **through a GGUF model deployed with the Phase 2 commands**, because since Phase 2 no model
  is part of Docker Compose.
- `tests/e2e/smoke.sh` was **not** run (it needs a GPU model). The same checks were done by hand
  with the CLI and `curl`.
- No API key or admin token appears in this file. Where a key was needed it was kept in a shell
  variable or a private file and never printed.

Result values: **PASS** (matched what was expected), **FAIL** (did not match; the exact error is
shown), **SKIPPED** (not run; the reason is given).

## Part 0: Preparation

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 0.1a | `docker run --rm hello-world` | Prints "Hello from Docker!", exit 0 | "Hello from Docker! This message shows that your installation appears to be working correctly.", exit 0 | PASS |
| 0.1b | `ls -la ~/models/qwen3-0.6b-gguf/` | `Qwen3-0.6B-Q8_0.gguf` is there | `ls: cannot access '/home/hp_13/models/qwen3-0.6b-gguf/': No such file or directory` (the whole `~/models` folder does not exist) | FAIL |
| 0.1c | `docker image ls` (looking for the llama.cpp image `ghcr.io/ggml-org/llama.cpp:server-b11977`, the value of `llamacpp_image` in `controlplane/src/controlplane/core/config.py`) | Image is pulled | Not pulled. Only `hello-world:latest` and `postgres:16` are present. `postgres:17.11-bookworm` (used by `dev.sh` and step 0.3) and `python:3.12.16-slim-bookworm` are also missing. | FAIL |

**Machine facts found during 0.1:** WSL2 sees 7.6 GiB of memory (not 16 GB; WSL gets only part of
the laptop's memory) plus 2 GiB swap, and 8 logical CPUs. Docker 29.10.2, uv 0.14.0. No `.env`
and no offserve database volume existed yet, so the stack starts fresh.

**Downloads needed (sizes looked up without downloading):** model file 639 MB (Hugging Face
`Qwen/Qwen3-0.6B-GGUF`, SHA-256 `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`),
llama.cpp image 309 MB, `postgres:17.11-bookworm` 156 MB, `python:3.12.16-slim-bookworm` 45 MB
(all compressed sizes).

After you approved the downloads, step 0.1 was run again:

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 0.1b (re-run) | `curl -fL -o ~/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf`, then `sha256sum` | File exists, SHA-256 matches Hugging Face | 639,446,688 bytes, SHA-256 `9465e63a…bb031`, same as Hugging Face | PASS |
| 0.1c (re-run) | `docker pull` for `ghcr.io/ggml-org/llama.cpp:server-b11977`, `postgres:17.11-bookworm`, `python:3.12.16-slim-bookworm` | All three pulled | All exit 0. Sizes on disk: 1.2 GB, 626 MB, 188 MB | PASS |
| 0.2 gateway | `cd gateway && uv sync --frozen && uv run ruff check . && uv run ruff format --check .` | All exit 0 | sync exit 0; "All checks passed!"; "43 files already formatted" | PASS |
| 0.2 controlplane | same, in `controlplane/` | All exit 0 | sync exit 0; "All checks passed!"; "69 files already formatted" | PASS |
| 0.2 cli | same, in `cli/` | All exit 0 | sync exit 0; "All checks passed!"; "24 files already formatted" | PASS |
| 0.3 gateway | `cd gateway && uv run pytest` | All pass | 49 passed, 0 failed, 0 skipped | PASS |
| 0.3 cli | `cd cli && uv run pytest` | All pass | 53 passed, 0 failed, 0 skipped | PASS |
| 0.3 controlplane | Start throwaway `os-test-pg` (`postgres:17.11-bookworm`, port 5432; ready after about 3 s), then `TEST_DATABASE_URL=postgresql+asyncpg://offserve:offserve@localhost:5432/offserve uv run pytest -rs`, then `docker rm -f os-test-pg` | All pass; only the Docker tests skipped | 109 passed, 0 failed, 3 skipped. `os-test-pg` removed afterwards. | PASS |
| 0.4 | `docker pull python:3.12.16-slim-bookworm` (already done in 0.1c), then `cd controlplane && OFFSERVE_DOCKER_TESTS=1 uv run pytest tests/integration` | 3 pass; `busybox:1.36.1` stays absent | 3 passed (`test_start_inspect_logs_kill_and_remove`, `test_missing_image_says_how_to_load_it`, `test_a_missing_image_is_never_downloaded`). `busybox:1.36.1` still absent afterwards, and no test containers left behind. | PASS |

**Why 3 control plane tests were skipped in 0.3:** all 3 are in
`tests/integration/test_docker_driver.py` and are marked to run only when
`OFFSERVE_DOCKER_TESTS=1` is set, because they start real Docker containers. The skip reason
printed was `set OFFSERVE_DOCKER_TESTS=1`. Step 0.4 ran exactly these 3, and they passed, so
nothing in the control plane went untested.

**Safety note:** the control plane tests reset the database schema and empty every table. They
only ever pointed at the throwaway `os-test-pg` container, never at the offserve stack's database.

## Part 1: Bring the stack up

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 1.1 init | `./dev.sh init` | Creates `.env` with random secrets (no `.env` existed) | `/bin/bash: line 1: ./dev.sh: Permission denied`, exit 126. No `.env` was created. Cause: git stores `dev.sh` as a normal file (mode `100644`), not as a program (mode `100755`), so a fresh checkout has no "execute" permission on it (`-rw-r--r--`). `tests/e2e/smoke.sh` has the same mode. | FAIL |

**Stopped here** at the first failure, as agreed. Waiting for the user's decision on the fix.

**Fix for the 1.1 failure (approved by the user, not committed):** the user approved 4 rules and
a CI check (see the change log entry "Make dev.sh and smoke.sh runnable after a fresh clone").
A new `scripts` job in `.github/workflows/ci.yaml` was written first. Its steps were run against
a copy of the project exported from git (`git checkout-index`), with `bash --noprofile --norc -eo
pipefail`, the shell GitHub uses:

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| fix: test before fix | CI step `./dev.sh help` + `grep -qx 'Usage: ./dev.sh <command>'`; CI step `test -x tests/e2e/smoke.sh` | Both fail for the right reason | `bash: line 1: ./dev.sh: Permission denied`, exit 126; `test -x` exit 1 | PASS (failed as expected) |
| fix: apply | `chmod +x dev.sh tests/e2e/smoke.sh && git update-index --chmod=+x dev.sh tests/e2e/smoke.sh`, then `git diff --cached --summary` | Mode change recorded in git for both files | ` mode change 100644 => 100755 dev.sh` and ` mode change 100644 => 100755 tests/e2e/smoke.sh`. File contents unchanged (same blob hashes). | PASS |
| fix: test after fix | the same two CI steps | Both pass | exit 0, exit 0 | PASS |

Then step 1.1 continued:

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 1.1 init | `./dev.sh init` (after the fix) | Creates `.env`, never overwrites | "Created .env (MODELS_DIR=/home/hp_13/models; edit it if your model folder is elsewhere).", exit 0. `.env` is `-rw-------` and git-ignored. Running `./dev.sh init` again: ".env already exists; not overwriting it.", exit 1 | PASS |
| 1.1 up | `./dev.sh up` | Builds images, starts the stack, gateway=ok and controlplane=ok | Exit 0 after 55 s. It printed "offserve is up." with Gateway `http://localhost:8000/v1` and Control plane `http://127.0.0.1:8080` (dev.sh prints this only after both `/healthz` answer ok). `docker ps`: `offserve-gateway-1` (healthy, port 8000), `offserve-controlplane-1` (healthy, `127.0.0.1:8080`), `offserve-postgres-1` (healthy, no published port) | PASS |
| 1.2 | `export PLATFORM_URL="http://127.0.0.1:8080"`; `export PLATFORM_ADMIN_TOKEN="$(grep '^ADMIN_TOKEN=' .env \| cut -d= -f2-)"`; `alias platform='uv run --project cli platform'` | CLI can reach the control plane | Set as `dev.sh` prints (token read from `.env`, never echoed). `platform --help` works | PASS |

Observation (not a failure): the gateway port is published on all network interfaces
(`0.0.0.0:8000`), while the control plane is only on `127.0.0.1`. This matches `compose.yaml`
as written; HTTPS and access control are listed for Phase 5 in `docs/known-limits.md`.

## Part 2 (start): health checks

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 2.1 gateway | `curl -s -w '%{http_code}' http://localhost:8000/healthz` | 200 | 200 `{"status":"ok"}` | PASS |
| 2.1 control plane | `curl -s -w '%{http_code}' http://127.0.0.1:8080/healthz` | 200 | 200 `{"status":"ok"}` | PASS |

## Part 3 (first): register and deploy the GGUF model

Steps 3.1 to 3.3 were run here, before the rest of Part 2, because Part 2 needs a real model to
chat with.

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 3.1 add | `platform model add qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf --name qwen3-0.6b-gguf --version 1 --license apache-2.0` | Registered; summary with format, size, parameters, max context, hash; exit 0 | Took 2.8 s. "registered qwen3-0.6b-gguf:1", format `gguf (runs on llamacpp, CPU)`, size `609.8 MB`, parameters `596M`, max context `40960 tokens`, sha256 `9de527cc…7eb7`; exit 0 | PASS |
| 3.1 list | `platform model list` | One row with NAME, VERSION, FORMAT, ENGINE, SIZE, LICENSE, ADDED | `qwen3-0.6b-gguf  1  gguf  llamacpp  609.8 MB  apache-2.0  2026-12-22 07:21:55` | PASS |
| 3.1 show | `platform model show qwen3-0.6b-gguf:1` | Format gguf, size, licence, per-file hashes, deployed state | format `gguf (runs on llamacpp, CPU)`, size 609.8 MB, license `apache-2.0`, quantization `Q8_0`, layers 28, KV heads 8, head size 128, added by `admin`, deployed `no`; file hash `9465e63a…bb031  Qwen3-0.6B-Q8_0.gguf`, the same as `sha256sum` and Hugging Face | PASS |
| 3.1 verify | `platform model verify qwen3-0.6b-gguf:1` | `ok: all files match`, exit 0 | "ok: all files match", exit 0 | PASS |
| 3.2 duplicate | the same `model add` again | Refused, HTTP 409, `qwen3-0.6b-gguf:1 is already registered` | `error: request failed (409): qwen3-0.6b-gguf:1 is already registered`, exit 1 (API status checked with curl: 409) | PASS |
| 3.2 missing path | `platform model add no-such-model/x.gguf --name missing --version 1 --license apache-2.0` | `nothing found at <path> in the models folder` | `error: request failed (400): nothing found at no-such-model/x.gguf in the models folder`, exit 1 | PASS |
| 3.2 outside (`../`) | `platform model add ../offserve/README.md --name outside --version 1 --license apache-2.0` | `path must be inside the models folder` | `error: request failed (400): path must be inside the models folder`, exit 1 | PASS |
| 3.2 outside (absolute) | `platform model add /etc/passwd --name outside --version 1 --license apache-2.0` | `path must be inside the models folder` | `error: request failed (400): path must be inside the models folder`, exit 1. `model list` still shows only the one model. | PASS |

Notes on 3.1 and 3.2 (by design, not failures):

- **Two different hashes are shown.** The `sha256:` line in the summary (`9de527cc…`) is one
  hash for the whole model: the SHA-256 of a `sha256sum`-style list of its files. This was
  checked by hand: `sha256sum Qwen3-0.6B-Q8_0.gguf | sha256sum` gives `9de527cc…7eb7`. The
  per-file hash under `files:` (`9465e63a…`) is the file's own SHA-256. This is tested
  (`test_register.py`), but the label `sha256:` alone could make a user think the file is
  corrupt when it does not match `sha256sum`.
- **Size units.** `609.8 MB` uses 1 MB = 1024 × 1024 bytes (the CLI's documented choice). The
  same file is 639.4 MB in the units Hugging Face and most download tools use.
- **Error text has a prefix.** The agreed Phase 2 rules quote errors like
  `error: qwen3-0.6b:1 is already registered`. The CLI prints
  `error: request failed (409): qwen3-0.6b:1 is already registered`. The agreed text is there in
  full; the `request failed (<status>):` part is the CLI's general error format from Phase 1,
  and the CLI tests check for it.
| 3.3 deploy | `platform deploy qwen3-0.6b-gguf:1 --wait` | States shown, ends `is ready`, exit 0; no mount errors | `deploying qwen3-0.6b-gguf:1 (state: pending)` → `pending` → `loading` → `ready` → `qwen3-0.6b-gguf:1 is ready`, exit 0, **8 s** in total. No mount errors. | PASS |
| 3.3 status | `platform status` | One row, engine llamacpp, state ready | `qwen3-0.6b-gguf  1  llamacpp  ready  0  5s  -` | PASS |
| 3.3 status one | `platform status qwen3-0.6b-gguf:1` | Full details and settings | engine `llamacpp`, state `ready (for 5s)`, max length `2048 tokens` (the default), GPU share `- (runs on the CPU)`, restarts 0, reason `-` | PASS |
| 3.3 logs | `platform logs qwen3-0.6b-gguf:1 --tail 50` | The container's last lines | 11 lines (all the container has; `docker logs` also has 11). Key lines: `loading model '/model/Qwen3-0.6B-Q8_0.gguf'`, `llama threadpool init, n_threads = 4`, `n_slots = 4, n_ctx_slot = 2048`, `model loaded` at 1.3 s, `listening on http://0.0.0.0:8080` | PASS |
| 3.3 CPU engine | `docker inspect offserve-model-qwen3-0.6b-gguf-1` | llama.cpp on CPU, read-only mount, no published port | Name `offserve-model-qwen3-0.6b-gguf-1`, image `ghcr.io/ggml-org/llama.cpp:server-b11977`, entrypoint `/app/llama-server`, GPU requests `null`, no CPU backend other than the default (no CUDA/Vulkan lines in the log), mount `/home/hp_13/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf -> /model/Qwen3-0.6B-Q8_0.gguf` with `rw=false`, ports: none, network `offserve_default`, offline variables `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `DO_NOT_TRACK`, `VLLM_NO_USAGE_STATS` set | PASS |

Notes on 3.3 (not failures): the model container has no Docker memory limit (`Memory=0`); the
4 GB CPU setting is only used by the fit check before starting. llama.cpp logs two harmless
warnings (`LLAMA_ARG_HOST`/`LLAMA_ARG_PORT` set twice) and
`security: no API key is set and CORS allows all origins`. The last one is acceptable here
because the container publishes no port and is reachable only through the gateway.

## Part 2: Phase 1 behaviour, through the GGUF model

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 2.2 create | `platform teams create demo` | Team created with default limit (burst 20, refill 2/s) | `created team demo (burst 20, refill 2/s)`, exit 0 | PASS |
| 2.2 list | `platform teams list` | Shows demo | `demo  20  2  0  2026-12-22 07:23:20` | PASS |
| 2.2 update | `platform teams update demo --burst 50`, then `platform teams list` | Burst 50 shown | `updated team demo (burst 50, refill 2/s)`; list: `demo  50  2  0 …` | PASS |
| 2.2 duplicate (extra) | `platform teams create demo` again | Refused | `error: request failed (409): team 'demo' already exists`, exit 1 | PASS |
| 2.3 create | `platform keys create --team demo > <private file>` | Key on stdout once, info on stderr | stdout: exactly 1 line, 49 characters, starting `sk-os-` (saved to a `chmod 600` scratch file, never printed). stderr: `id: 9c6c1323-…`, `team: demo`, `models: *`, `Store this key now: it will not be shown again.` | PASS |
| 2.3 list | `platform keys list` | Prefix only, never the key | `9c6c1323-4844-4dc3-b4ed-67e0969a21f2  sk-os-******  demo  *  2026-12-22 07:23:32  -` (prefix is 12 characters; masked here) | PASS |
| 2.3 shown once | `curl /admin/keys` with the admin token | No field holds the key | Fields: `allowed_models, created_at, id, prefix, revoked_at, team`. The full key appears 0 times in the response. | PASS |
| 2.3 hash only | `psql` on the stack's database: columns of `api_keys`; count rows where `key_hash = sha256(key)`; `pg_dump \| grep -cF <key>` | Only a SHA-256 hash stored | Columns: `id, team_id, prefix, key_hash, allowed_models, created_at, revoked_at`. 1 row's `key_hash` (64 hex characters) equals SHA-256 of the key. The full key appears 0 times in the full database dump (379 lines). | PASS |
| 2.4 | `curl -K <auth file> http://localhost:8000/v1/models` (key sent from a private curl config file) | 200, lists `qwen3-0.6b-gguf` | 200 `{"object":"list","data":[{"id":"qwen3-0.6b-gguf","object":"model","created":0,"owned_by":"offserve"}]}` | PASS |
| 2.4 no key (extra) | `curl http://localhost:8000/v1/models` | 401 | 401 `missing or malformed Authorization header`, code `invalid_api_key` | PASS |
| 2.5 no key | `curl -d '{"model":"qwen3-0.6b-gguf",…}' http://localhost:8000/v1/chat/completions` | 401 | 401 `{"error":{"message":"missing or malformed Authorization header","type":"authentication_error","code":"invalid_api_key"}}` | PASS |
| 2.5 wrong key | same, with `Authorization: Bearer sk-os-this-is-a-wrong-key-…` | 401 | 401 `{"error":{"message":"invalid API key","type":"authentication_error","code":"invalid_api_key"}}` | PASS |
| 2.6 | chat with `"model":"no-such-model"` and the real key | 404 | 404 `{"error":{"message":"model 'no-such-model' does not exist","type":"invalid_request_error","code":"model_not_found"}}` | PASS |
| 2.7 normal | chat, `"messages":[{"role":"user","content":"Say hello in one short sentence."}]`, `max_tokens 100`, thinking off | 200 with a normal answer | 200 in 0.31 s, `"Hello! How can I assist you today?"`, finish `stop`, 19 prompt + 10 completion tokens. **Offline (4.1, run by the user):** also worked; with thinking on and `max_tokens` 20 the answer had empty `content` (see the note in Part 4), and with thinking off it gave the same `"Hello! How can I assist you today?"`, finish `stop` | PASS (online and offline) |
| 2.7 streamed | same with `"stream":true`, "Count from 1 to 5." | `data:` lines ending in `data: [DONE]` | 200, `content-type: text/event-stream`, 26 `data:` lines and nothing else, last line `data: [DONE]`; joined text `"Count from 1 to 5 is:\n\n1, 2, 3, 4, 5."`, finish `stop`. **Offline (4.1, run by the user):** also worked; the chunks carried `reasoning_content` (thinking on), finish `length`, and the stream ended with `data: [DONE]` | PASS (online and offline) |
| 2.8 default | long-story prompt, no `max_tokens` | Gateway adds `max_tokens` 256 (`default_max_tokens`, test `test_default_max_tokens_injected`) | 200, finish `length`, exactly 256 completion tokens (6 s) | PASS |
| 2.8 at max | `"max_tokens":1024` | Allowed (cap is 1024) | 200, finish `stop` | PASS |
| 2.8 above max | `"max_tokens":1025` and `"max_tokens":5000` | **Rejected, not clamped**: 400 `max_tokens_too_large` (`max_tokens_cap`, test `test_max_tokens_over_cap_is_400`) | 400 `{"error":{"message":"max_tokens must be at most 1024","type":"invalid_request_error","code":"max_tokens_too_large"}}` for both | PASS |
| 2.8 extra | `"max_completion_tokens":1025`; `"max_tokens":0`; `"max_tokens":"10"` | 400 each | 400 `max_completion_tokens must be at most 1024` (`max_tokens_too_large`); 400 `max_tokens must be at least 1`; 400 `max_tokens: Input should be a valid integer` | PASS |
| 2.9 size | body of 1,048,577 bytes (1 byte over `max_body_bytes` = 1,048,576) | 413 `request_too_large` (test `test_oversized_body_is_413`) | 413 `{"error":{"message":"request body is larger than 1048576 bytes","type":"invalid_request_error","code":"request_too_large"}}` | PASS |
| 2.9 chunked | same body sent with `Transfer-Encoding: chunked` (no size declared) | 413 (test `test_oversized_chunked_body_is_413`) | 413, same message | PASS |
| 2.9 order | same body, no key | 401 before the size check (test `test_auth_checked_before_body`) | 401 `missing or malformed Authorization header` | PASS |
| 2.9 extra | body `{not json` | 400 | 400 `request body must be valid JSON` | PASS |
| 2.10 | `platform keys revoke 9c6c1323-4844-4dc3-b4ed-67e0969a21f2`, then `GET /v1/models` with that key every 0.5 s | 401 within about 7 s (keys refresh every 5 s) | Before: 200. `revoked 9c6c1323-… (sk-os-******, team demo)`. **401 after 1.06 s**: `{"error":{"message":"invalid API key","type":"authentication_error","code":"invalid_api_key"}}`. Chat with it: 401. `keys list` shows REVOKED `2026-12-22 07:24:55`. | PASS |
| 2.11 setup | `platform teams create ratelimit-test --burst 2 --refill-per-second 0.1`; `platform keys create --team ratelimit-test` | Team and key created | `created team ratelimit-test (burst 2, refill 0.1/s)`; key id `0c998f03-…`; the gateway accepted the new key after about 2 s | PASS |
| 2.11 429 | 4 chats in a row (`max_tokens` 1) | A 429 within 4 requests, with `Retry-After` | Request 1: 200. Request 2: 200. **Request 3: 429** `retry-after: 10`, `{"error":{"message":"rate limit exceeded for your team, retry later","type":"rate_limit_error","code":"rate_limit_exceeded"}}`. Request 4: 429, `retry-after: 10`. (1 request ÷ 0.1 per second = 10 s.) | PASS |
| 2.12 | `docker logs offserve-gateway-1`, each line parsed as JSON; searched for every prompt, answer, the full keys and the admin token | One JSON line per request; no prompts or answers | 186 lines in total. **57 `gateway.access` lines for 57 requests (57 unique `request_id`s)**, each with: `ts, level, logger, msg, request_id, method, path, status, team, key_prefix, model, stream, duration_ms, ttft_ms, prompt_tokens, completion_tokens, error_code`. Example: `{"logger":"gateway.access","path":"/v1/chat/completions","status":200,"team":"demo","model":"qwen3-0.6b-gguf","stream":false,"duration_ms":302.1,"prompt_tokens":19,"completion_tokens":10,"error_code":null,…}`. Prompt and answer texts, the words `messages`/`content`, both full keys and the admin token: **0 matches each**. | PASS (see note) |

Note on 2.12 (for the user to decide; not counted as a failure). The access log meets the rule,
but the gateway log also contains lines that are not access lines:

- 4 plain-text uvicorn startup lines (`INFO:     Started server process [1]` and so on), which are not JSON.
- 118 `httpx` lines `HTTP Request: GET http://controlplane:8080/internal/routes "HTTP/1.1 200 OK"`, one every 2 seconds (about 1,800 lines an hour while idle).
- 1 `httpx` line per forwarded chat: `HTTP Request: POST http://offserve-model-dd0a3d518b05404f:8080/v1/chat/completions "HTTP/1.1 200 OK"`. So a successful chat writes **two** lines, not one.
- 1 warning at startup, `route refresh failed` (`ConnectError`), written while the control plane was still starting. This is expected.

None of these lines contain prompts, answers or keys.

## Part 3 (continued): Phase 2 behaviour

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 3.4 setup | `platform model add qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf --name qwen3-0.6b-gguf-b --version 1 --license apache-2.0`, then `platform deploy qwen3-0.6b-gguf-b:1` (no `--wait`) | Registered; `deploying … (state: pending)`, exit 0 | As expected. A different *name* was used on purpose: a second *version* of `qwen3-0.6b-gguf` would be served by the ready version 1, so it could never show 503. Memory was fine for two copies (5.7 GiB available). | PASS |
| 3.4 not ready | chat with `"model":"qwen3-0.6b-gguf-b"` every 0.2 s, right after deploy | 503 with `Retry-After: 5` until ready, then 200 | t=0.0 s: 404 `model 'qwen3-0.6b-gguf-b' does not exist` (the gateway had not refreshed its 2-second model list yet). t=1.2 s: **503 `retry-after: 5`** `model 'qwen3-0.6b-gguf-b' is not ready yet (state: pending)`. t=5.2 s: **503 `retry-after: 5`** `… (state: loading)`. **t=11.5 s: 200.** `platform status` then showed both models `ready`. | PASS |
| 3.4 cleanup | `platform undeploy qwen3-0.6b-gguf-b:1 --wait` | `stopping …`, then stopped | `stopping qwen3-0.6b-gguf-b:1` / `qwen3-0.6b-gguf-b:1 is stopped`, exit 0; its container is gone. Its registry entry was kept (deleting needs the user's OK). | PASS |
| 3.5 absurd | `platform deploy qwen3-0.6b-gguf-b:1 --max-model-len 10000000` | Refused at once | 0.14 s: `error: request failed (422): qwen3-0.6b-gguf-b:1 supports at most 40960 tokens`, exit 1. This is agreed rule 24 (above the model's own maximum), so there are **no memory numbers** in this message; the memory fit check is only reached for values the model supports. | PASS |
| 3.5 fit check | `platform deploy qwen3-0.6b-gguf-b:1 --max-model-len 40960` (the model's maximum) | Refused at once with memory numbers; no container | 0.15 s: `error: request failed (422): qwen3-0.6b-gguf-b:1 does not fit: needs 5.5 GB (weights 0.6 GB + KV cache 4.4 GB + overhead 0.5 GB), but only 2.7 GB of the 4 GB CPU memory for models is free (qwen3-0.6b-gguf:1 uses 1.3 GB). Try a smaller --max-model-len.`, exit 1. No container started. | PASS |
| 3.5 extra: changed settings | `platform deploy qwen3-0.6b-gguf:1 --max-model-len 40960` (already running) | 409, rule 34 | `error: request failed (409): qwen3-0.6b-gguf:1 is already deployed with --max-model-len 2048; undeploy it first` | PASS |
| 3.5 extra: GPU option on CPU model | `platform deploy qwen3-0.6b-gguf-b:1 --gpu-share 0.5` | Refused | `error: request failed (422): qwen3-0.6b-gguf-b:1 runs on the CPU with llama.cpp; --gpu-share is only for GPU models` | PASS |
| 3.5 normal | `platform deploy qwen3-0.6b-gguf-b:1 --max-model-len 4096 --wait`, then `platform undeploy qwen3-0.6b-gguf-b:1 --wait` | Fits, becomes ready | `pending` → `loading` → `ready`, `qwen3-0.6b-gguf-b:1 is ready` in 6 s, `max length: 4096 tokens`; then stopped again, exit 0 | PASS |

The fit check's KV cache number was checked by hand: 28 layers × 8 KV heads × 128 head size × 2
(keys and values) × 2 bytes = 114,688 bytes per token; × 40,960 tokens = 4.70 × 10⁹ bytes =
4.4 GB in the 1024-based units the platform uses.
| 3.6 | `docker kill offserve-model-qwen3-0.6b-gguf-1`, then `platform status`, a gateway chat and `docker ps` about every 1.2 s (times are seconds after the kill) | Noticed within about 5 s → `restarting` → restart after 10 s → `loading` → `ready` | t=2.9: status still `ready`, gateway **503** (`upstream_unavailable`, "model server is unavailable"), container `Exited`. t=6.4: container removed by the control plane. **t=7.6: `restarting`, restarts=1.** t=14.8: new container `Created`. **t=16.0: `loading`.** **t=20.8: `ready`.** t=22.1: gateway 200. While not ready the gateway answered 503 `model_not_ready`. | PASS |

Notes on 3.6:
- **Timing.** The crash was noticed between 2.9 s and 6.4 s (the container was removed by then).
  `restarting` was first seen at 7.6 s, a little later than "about 5 seconds"; the 5-second
  loop plus the watcher's 1.2-second sampling explains this. The new container appeared about
  10 s after the crash was noticed, which matches the first documented delay (10 s). The model
  was back in **about 21 s** in total. The 30 s delay and the "3 failures in 10 minutes" case
  were tested later, with the user's approval (see Part 5).
- **Status lags behind the gateway.** For the first few seconds after the kill, `platform status`
  still said `ready` while the gateway already answered 503 `upstream_unavailable`.
| 3.7 down | `./dev.sh down` | Stack and model containers stopped; data volume kept | exit 0 in 8 s; 0 offserve containers left; network removed; volume `offserve_pgdata` kept | PASS |
| 3.7 up | `./dev.sh up`, then `platform status` and a gateway chat every second, with **no deploy command** | Running deployment comes back by itself; stopped one stays stopped | `up` exit 0 in 15 s. +1 s: `qwen3-0.6b-gguf: pending`; +3 s: `loading`; +8 s: `ready`; **+9 s: gateway 200**. `qwen3-0.6b-gguf-b` stayed `stopped`. Restarts stayed at 1 (the removal by `down` was not counted as a crash). Teams and keys survived: the `demo` key still worked. | PASS |
| 3.8 extra: delete while running | `platform model delete qwen3-0.6b-gguf:1` (state ready) | Refused, 409, rule 20 | `error: request failed (409): qwen3-0.6b-gguf:1 is deployed (state: ready); run platform undeploy qwen3-0.6b-gguf:1 first`, exit 1 | PASS |
| 3.8 undeploy | `platform undeploy qwen3-0.6b-gguf:1 --wait` (and once more) | `stopping …` then stopped; repeat is harmless | `stopping qwen3-0.6b-gguf:1` / `qwen3-0.6b-gguf:1 is stopped`, exit 0. Again: `qwen3-0.6b-gguf:1 is already stopped`, exit 0 | PASS |
| 3.8 delete | `platform model delete qwen3-0.6b-gguf:1` | Removed from the registry, files kept | `deleted qwen3-0.6b-gguf:1 from the registry (files in the models folder were not touched)`, exit 0. `model list` no longer shows it; `model show` gives `error: request failed (404): qwen3-0.6b-gguf:1 is not registered` | PASS |
| 3.8 files kept | `ls -l ~/models/qwen3-0.6b-gguf/; sha256sum …` | File still there, unchanged | `Qwen3-0.6B-Q8_0.gguf`, 639,446,688 bytes, same date (Dec 22 07:13), SHA-256 `9465e63a…bb031` (unchanged) | PASS |
| 3.8 again | `platform model add …` (same command as 3.1), `platform deploy qwen3-0.6b-gguf:1 --wait`, one chat | Ready again | Registered; `qwen3-0.6b-gguf:1 is ready` in 8 s (restarts back to 0); chat 200 `"Hello! How can I assist you today?"` | PASS |
| 3.9 idle | `docker stats --no-stream`; `free -h` | Report the memory cost | Model 282.9 MiB, 0% CPU; control plane 77 MiB; gateway 53 MiB; Postgres 36 MiB. `free -h`: 7.6 GiB total, 2.0 GiB used, 5.6 GiB available, swap 44 KiB used. | PASS (reported) |
| 3.9 generating | the same, 6 s into a 1024-token answer | Report the memory cost | Model **392% CPU** (about all 4 cores), 289.3 MiB; `free -h` used 2.1 GiB, available 5.6 GiB. The answer: 1024 tokens in 38.9 s, **26.5 tokens/s** written, 188.7 tokens/s for reading the prompt. | PASS (reported) |
| 3.9 real size | `docker exec … grep -E "VmRSS\|RssAnon\|RssFile" /proc/1/status` | Explain the low `docker stats` number | `VmRSS 930352 kB` = `RssAnon 292760 kB` (the program's own memory) + `RssFile 637592 kB` (the model file, read in place by llama.cpp's memory mapping). `docker stats` leaves out the second part, so the **real cost of the model is about 0.9 GB**. The fit check counted it as 1.3 GB (weights 0.6 + KV cache + 0.5 overhead), so the estimate is on the safe side. | PASS (reported) |

## Part 4: Offline behaviour

Step 4.1 was **run by the user by hand**, with Wi-Fi off, because Claude Code itself needs the
internet. The results below are as the user reported them.

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 4.1 offline | `curl https://example.com` | Fails (no internet) | Failed within 5 s | PASS |
| 4.1 status | `platform status`; `curl http://localhost:8000/healthz` | Stack still running | `qwen3-0.6b-gguf:1` ready, 0 restarts; `qwen3-0.6b-gguf-b:1` stopped. Gateway `{"status":"ok"}` | PASS |
| 4.1 chat (2.7 normal) | non-streamed chat, `max_tokens` 20, thinking on | 200 with an answer | Worked offline. finish `length`; `content` empty, the text was in `reasoning_content` (Qwen3's thinking used all 20 tokens). llama.cpp timings: prompt 8 tokens (3 cached) at about 10.5 tokens/s, 20 tokens written at about 45.4 tokens/s | PASS |
| 4.1 chat, thinking off | same with `"chat_template_kwargs":{"enable_thinking":false}` | Normal answer | `"Hello! How can I assist you today?"`, finish `stop`. Prompt 15 tokens at about 80 tokens/s, 10 tokens written at about 49 tokens/s | PASS |
| 4.1 streamed (2.7 streamed) | streamed chat | `data:` lines, ends with `data: [DONE]` | Worked offline. Chunks carried `reasoning_content` with `content` null, finish `length`, ended with `data: [DONE]` | PASS |
| 4.1 kill (3.6) | `docker kill offserve-model-qwen3-0.6b-gguf-1`, then `platform status` repeatedly | `restarting` → `loading` → `ready`, by itself | First check: still `ready`, 0 restarts (before the 5-second loop noticed). Then `restarting`, RESTARTS 1, for about 8 to 9 s, then `loading`, then `ready`. The model answered again at the user's next chat, 130 s after the previous one; **the exact time to `ready` was not captured** (online, in 3.6, it was about 21 s). | PASS (timing not measured) |
| 4.1 down/up offline | `./dev.sh down` and `./dev.sh up` with Wi-Fi off | — | Not run | SKIPPED (not tested by the user) |

The user turned Wi-Fi back on afterwards.

### Notes on Part 4 and the chat results

- **Qwen3's thinking mode can give empty answers with a small `max_tokens`.** Unless thinking is
  turned off, Qwen3 first writes a hidden "thinking" part. llama.cpp returns it in
  `reasoning_content`, and the answer only starts in `content` after the thinking ends. With a
  small `max_tokens` (20 here) the limit is used up while still thinking, so `content` is empty
  and `finish_reason` is `length`. This is not a platform fault. Send
  `"chat_template_kwargs":{"enable_thinking":false}` or allow more tokens.
- **`chat_template_kwargs` works with llama.cpp (resolved).** `tests/e2e/smoke.sh` (line 72),
  `examples/chat.py` and `docs/dev-setup.md` send `"chat_template_kwargs":{"enable_thinking":false}`,
  which was written for vLLM. It was not yet known whether llama.cpp accepts it. **It does:** it
  was accepted and turned thinking off in every chat in 2.7 to 3.9 (online) and in the user's
  offline test. The model container is started with `--jinja`, which makes llama.cpp use the
  model's chat template.
- **The speed and memory numbers come from a tiny sample** (a handful of requests, one at a time)
  on a 4-core CPU laptop under WSL2. They show the rough size of things, not a benchmark. For
  example, prompt reading measured 188.7 tokens/s in 3.9 but about 10.5 tokens/s in the user's
  8-token offline prompt, because very short prompts are dominated by fixed start-up cost.

## Part 5: Giving up after 3 failures in 10 minutes

Run after the user approved it (with Wi-Fi back on). The user's own offline kill in 4.1 was
still inside the 10-minute window, so the test first waited until the model had been `ready`
for 10½ minutes. After that, that crash no longer counted, and the restart waits started again
at 10 s (rule 42). Then the model was killed 3 times, each time once it was `ready` again. Times
are seconds after the first kill.

| Step | Command | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 5.1 wait | `platform status` until ready for ≥ 630 s | Old crash leaves the window | At 07:50:23 UTC: `ready`, restarts 1, for `10m 32s` | PASS |
| 5.2 kill 1 | `docker kill offserve-model-qwen3-0.6b-gguf-1` | `restarting`, new container after 10 s | t=0.7: kill. t=3.8: `restarting` (restarts 2). t=14.0: `loading`. t=19.5: `ready`. About 10 s wait: the count had been reset by the 10 quiet minutes (rule 42) | PASS |
| 5.3 kill 2 | the same | `restarting`, new container after 30 s | t=19.7: kill. t=24.0: `restarting` (restarts 3). t=55.7: `loading` (about 31 s later). t=60.8: `ready` | PASS |
| 5.4 kill 3 | the same | `failed` with a clear reason | t=61.0: kill. **t=65.0: `failed`**, restarts 4, reason `failed 3 times in 10 minutes; last: the container exited with code 137` (137 means killed) | PASS |
| 5.5 details | `platform status qwen3-0.6b-gguf:1` | Reason and saved log lines | `state: failed`, the same reason, then `last log lines:` with the saved lines | PASS |
| 5.6 saved logs | `platform logs qwen3-0.6b-gguf:1 --tail 50` | Saved lines (up to 50), marked as saved | First line `(these lines were saved when qwen3-0.6b-gguf:1 failed; its container is gone)`, then **11 saved lines** ending `listening on http://0.0.0.0:8080`. 11, not 50, because this llama.cpp writes only 11 lines in total (see 3.3). The 50-line limit itself could not be reached here. | PASS |
| 5.7 stays failed | `platform status` 29 s later; `docker ps`; `curl 127.0.0.1:8080/internal/routes` | Never back to `ready` by itself; no container | Still `failed` after 29 s; 0 model containers; route list `{"model":"qwen3-0.6b-gguf","state":"failed","ready":[]}` | PASS |
| 5.8 back | `platform deploy qwen3-0.6b-gguf:1 --wait` | One command brings it back to `ready` | `pending` → `loading` → `ready`, `qwen3-0.6b-gguf:1 is ready`, exit 0, **7.3 s**. Restarts back to 0, reason `-`; the route list shows it ready again | PASS |

Notes on Part 5:

- **Total time** from the first kill to `failed`: 65 s (waits of 10 s and 30 s, plus about 5 s
  loading each time). From `failed` back to `ready`: 7.3 s with one command.
- **The 60 s wait was not seen.** The third crash within 10 minutes gives up instead of
  waiting. The 60 s wait only happens with crashes spread over more than 10 minutes, which this
  test did not try.
- **What the gateway answers for a `failed` model** was not checked by request, because no API
  key was left (the test keys had been revoked). From the gateway code (`ready_route`), a model
  whose route is `failed` gets 503 `model_not_ready` with
  `model 'qwen3-0.6b-gguf' is not ready yet (state: failed)` and `Retry-After: 5`. This follows
  agreed rule 53 (deployed but no ready copy). But it tells apps to retry in 5 seconds for a
  model that will not come back by itself.
  **Changed in Phase 4 step 1:** a model whose every copy is `failed` now gets 503
  `model_failed` with `model 'qwen3-0.6b-gguf' has failed and will not come back by itself; an
  admin must deploy it again`, without `Retry-After`. A model with a copy still pending,
  loading or restarting keeps the 503 `model_not_ready` with `Retry-After: 5`.

## Clean-up after testing

- The scratch files that held the test API keys (3 key files and 2 `curl` config files) were
  deleted; `ls` confirmed they are gone. The keys were never printed.
- The test keys created during this check were revoked: `9c6c1323-…` (in 2.10), `2d18d175-…` and
  `0c998f03-…`. Key `3f5926a3-…` (team demo, created 07:37 UTC) was not created by Claude, so it
  was left active.
- Left in place on purpose: the stopped `qwen3-0.6b-gguf-b:1` registry entry and the
  `ratelimit-test` team (teams cannot be deleted yet). `qwen3-0.6b-gguf:1` is deployed and
  `ready`.

## Not run

- **The 60 s restart wait** (see the notes on Part 5).
- **Everything GPU-related** (vLLM, safetensors models, the GPU fit check, two engines at once,
  least-busy routing between two ready copies of one name). This laptop has no NVIDIA GPU.
- **`tests/e2e/smoke.sh`.** Not run, as agreed (it needs a GPU model). Its checks were done by
  hand in Part 2.
