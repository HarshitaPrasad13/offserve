# Phase 2: registry and deployment manager

## What works

- **Models are no longer written in `compose.yaml`.** You put model files in your models
  folder (`MODELS_DIR` in `.env`), register them with `platform model add`, and start them
  with `platform deploy`. Compose now runs only the platform itself: gateway, control plane
  and PostgreSQL.
- **Registry.** The control plane stores each model version: where its files are, its format
  (`safetensors` or `gguf`), size, parameter count, maximum context, licence, and a SHA-256
  hash of every file. `platform model verify` checks the hashes again later.
- **Fit check.** Before anything starts, the control plane works out how much memory the model
  needs (weights + KV cache + overhead) and refuses the deploy at once, with the numbers, if it
  does not fit.
- **Two engines.** `safetensors` models run on **vLLM** on the GPU. `gguf` models run on
  **llama.cpp** on the CPU. The format decides the engine.
- **Deployment manager.** A loop in the control plane runs every 5 seconds. It compares what
  should run (the database) with what does run (Docker) and fixes the difference: it starts
  containers, marks them `ready` once their health check answers, and restarts them after a
  crash (after 10 s, then 30 s, then 60 s). After 3 failures in 10 minutes it gives up and
  marks the deployment `failed`, keeping the last 50 log lines.
- **Gateway routing.** The gateway asks the control plane every 2 seconds which models are
  ready and where. New models get requests without a restart. A deployed model that is not
  ready yet answers **503** with `Retry-After: 5`. With two ready copies of one model, each
  request goes to the less busy one.

## Run it

Needs Docker with GPU support, uv, and model files in your models folder (see
`docs/dev-setup.md`).

```bash
./dev.sh up            # builds and starts gateway, control plane and PostgreSQL

# ./dev.sh up prints this line with the right address and the real path of certs/ca.crt
# (HTTPS with a local CA since Phase 5 step 6)
export PLATFORM_URL="https://127.0.0.1:8080" PLATFORM_CA_FILE="$PWD/certs/ca.crt"; alias platform='uv run --project cli platform'
# The first time only: create the first admin. Then log in (lasts 12 hours).
platform admin init --admin-token-file secrets/admin_token
platform login

# 1. Register models that are already in the models folder (paths are inside that folder)
platform model add qwen3-0.6b --name qwen3-0.6b --version 1 --license apache-2.0
platform model add qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf \
  --name qwen3-0.6b-gguf --version 1 --license apache-2.0
platform model list
platform model show qwen3-0.6b:1
platform model verify qwen3-0.6b:1            # hashes the files again

# 2. Deploy. --wait returns only when the model is ready (or failed)
platform deploy qwen3-0.6b:1 --wait
platform deploy qwen3-0.6b-gguf:1 --max-model-len 4096 --wait

# 3. Watch them
platform status                  # every deployment, its state and restarts
platform status qwen3-0.6b:1     # one deployment in full
platform logs qwen3-0.6b:1 --tail 50

# 4. Chat: the "model" field picks the model
OFFSERVE_API_KEY=sk-os-... uv run examples/chat.py

# 5. Stop and clean up
platform undeploy qwen3-0.6b-gguf:1 --wait
platform model delete qwen3-0.6b-gguf:1      # forgets it; the files stay in the folder

./dev.sh down          # stops everything, including model containers
```

`./dev.sh down` and `./dev.sh up` keep your models and deployments: every model that was
running before starts again by itself.

## Try the failure handling

```bash
docker kill offserve-model-qwen3-0.6b-1     # crash the model server
platform status                              # restarting, then loading, then ready
```

## Settings

A site can change the settings below in `.env`, the settings file in the stack's folder
(Phase 7). `./dev.sh init` and the installer write the whole list into a new `.env`, each line
commented out with its default; the same list is in `deploy/settings.env.example`. To change
one, remove the `# ` in front of its line, write the new value and run `./dev.sh up`, which
restarts the service:

```bash
# in .env
CONTROLPLANE_GPU_MEMORY_GB=24
```

A setting left out (or written with no value) keeps its default. A wrong value stops `./dev.sh up`
with one line naming it, for example
`error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0`. A name offserve does not read
(a typo, or one of the fixed settings below) gives a warning, and is ignored. Upgrades keep `.env`
as it is.

**Control plane** (each name starts with `CONTROLPLANE_`):

| Setting | Default | Range | What it means |
| --- | --- | --- | --- |
| `GPU_MEMORY_GB` | 4 | over 0 | GPU memory the fit check counts with |
| `CPU_MEMORY_GB` | 4 | over 0 | Memory all CPU (llama.cpp) models may use together |
| `DEFAULT_GPU_SHARE` | 0.6 | over 0, at most 1 | `--gpu-share` when it is not given |
| `GPU_SHARE_LIMIT` | 0.9 | over 0, at most 1 | Most of the GPU all GPU models may take together |
| `DEFAULT_MAX_MODEL_LEN` | 2048 | a whole number, at least 1 | `--max-model-len` when it is not given |
| `GPU_OVERHEAD_GB` / `CPU_OVERHEAD_GB` | 0.5 | 0 or more | Extra memory each model server needs |
| `LLAMACPP_CACHE_RAM_MB` | 512 | a whole number, 0 or more | Phase 7: llama.cpp's prompt cache in MiB (its `--cache-ram`), counted by the fit check for each llama.cpp model; 0 turns it off. Applies to model containers started after a change (deploy again to apply it). |
| `DRAIN_TIMEOUT_SECONDS` | 60 | 0 or more | Phase 4: longest wait for running answers before an undeployed model is stopped anyway (0 = stop at once) |
| `EVAL_GATE_MARGIN` | 10 | 0 to 100 | Phase 4: how many points below the old version's score a new version may score and still pass the eval gate |
| `ALLOW_FAKE_ENGINE` | false | true or false | Phase 4: allow the fake test engine (`*.fake.json`); for tests only |
| `DEFAULT_BURST` | 20 | a whole number, at least 1 | The rate limit's burst for a new team when `teams create` gives none |
| `DEFAULT_REFILL_PER_SECOND` | 2 | over 0 | The rate limit's refill per second for a new team when `teams create` gives none |

**Gateway** (each name starts with `GATEWAY_`). These have no range checks yet, only the kind
of value: a whole number or a number.

| Setting | Default | Kind | What it means |
| --- | --- | --- | --- |
| `DEFAULT_MAX_TOKENS` | 256 | whole number | `max_tokens` for a chat that gives none |
| `MAX_TOKENS_CAP` | 1024 | whole number | The largest `max_tokens` a chat may ask for (more is refused with 400) |
| `MAX_BODY_BYTES` | 1048576 | whole number | The largest request body, in bytes (more is refused with 413) |
| `CONNECT_TIMEOUT` | 5 | number | Seconds to wait for a connection to a model server |
| `READ_TIMEOUT` | 120 | number | Seconds to wait for the next part of a model server's answer |
| `NOT_READY_RETRY_AFTER_SECONDS` | 5 | whole number | The `Retry-After` sent with 503 while a model is not ready yet |
| `ROUTES_REFRESH_SECONDS` | 2 | number | How often the gateway reads the list of models again |
| `KEY_REFRESH_SECONDS` | 5 | number | How often the gateway reads the API keys again (a revoked key works until then) |

**Fixed**, not read from `.env`: the database addresses, the tokens, the networks, the install's
name, the addresses of the gateway and the control plane, the certificates, the model folders
(set with `MODELS_DIR`), the deployment loop's interval, and the engine images
(`vllm/vllm-openai:v0.33.0`, `ghcr.io/ggml-org/llama.cpp:server-b11977`), which are pinned,
shipped in the bundle and scanned.

The platform never downloads images, because it must work offline. Load each image once
with `docker pull <image>` before deploying a model that uses it.

Limits of this phase are listed in `docs/known-limits.md`.
