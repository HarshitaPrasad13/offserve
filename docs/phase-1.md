# Phase 1: one model behind our gateway

## What works

- **vLLM** serves Qwen3-0.6B on the GPU (no published port; only the gateway can reach it).
- **Gateway** (`localhost:8000`) speaks the OpenAI API: `GET /v1/models` and `POST /v1/chat/completions`, streamed and non-streamed. It checks the API key, the model allow-list, the request size and `max_tokens` (default 256, max 1024), applies a per-team rate limit, and writes one JSON log line per request (no prompts or answers).
- **Control plane** (`127.0.0.1:8080`) manages teams (create, list, change the rate limit) and API keys (create, list, revoke). It stores only a SHA-256 hash of each key.
- **CLI** `platform teams create | list | update` and `platform keys create | list | revoke` talk to the control plane.
- **Postgres** holds teams and keys. The gateway reads them with a read-only database user.

## Run it

Needs Docker with GPU support, uv, and the model in `~/models/qwen3-0.6b` (see `docs/dev-setup.md`).

```bash
./dev.sh init          # writes .env (edit MODELS_DIR if needed) and secrets/ (random secrets)
./dev.sh up            # builds, starts and waits until vLLM is loaded (a few minutes)

# Create a team, then a key for it (the key is printed once, on stdout)
# The first time only: create the first admin. Then log in (lasts 12 hours).
uv run --project cli platform admin init --admin-token-file secrets/admin_token
uv run --project cli platform login
uv run --project cli platform teams create demo                 # default limit: burst 20, refill 2/s
uv run --project cli platform keys create --team demo
uv run --project cli platform keys list
uv run --project cli platform teams list
uv run --project cli platform teams update demo --burst 50      # change the team's rate limit

# Chat through the OpenAI SDK (one normal and one streamed answer)
OFFSERVE_API_KEY=sk-os-... uv run examples/chat.py

# End-to-end checks; uses your login (auth, streaming, 404, revoke, rate limit)
tests/e2e/smoke.sh

./dev.sh logs gateway  # follow one service's logs
./dev.sh down          # stop (the database volume is kept)
```

New keys, revocations and rate-limit changes reach the gateway within about 5 seconds.

If host port 8080 is already taken, add `CONTROLPLANE_PORT=8081` to `.env` and
`export PLATFORM_URL=https://127.0.0.1:8081` before using the CLI (`./dev.sh up` prints it,
with `PLATFORM_CA_FILE`; HTTPS since Phase 5 step 6).

Limits of this phase are listed in `docs/known-limits.md`.
