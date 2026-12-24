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

All are environment variables of the control plane service (prefix `CONTROLPLANE_`):

| Setting | Default | What it means |
| --- | --- | --- |
| `GPU_MEMORY_GB` | 4 | GPU memory the fit check counts with |
| `CPU_MEMORY_GB` | 4 | Memory all CPU (llama.cpp) models may use together |
| `DEFAULT_GPU_SHARE` | 0.6 | `--gpu-share` when it is not given |
| `GPU_SHARE_LIMIT` | 0.9 | Most of the GPU all GPU models may take together |
| `DEFAULT_MAX_MODEL_LEN` | 2048 | `--max-model-len` when it is not given |
| `GPU_OVERHEAD_GB` / `CPU_OVERHEAD_GB` | 0.5 | Extra memory each model server needs |
| `LLAMACPP_CACHE_RAM_MB` | 512 | Phase 7: llama.cpp's prompt cache in MiB (its `--cache-ram`), counted by the fit check for each llama.cpp model; 0 turns it off. Applies to model containers started after a change (deploy again to apply it). |
| `DRAIN_TIMEOUT_SECONDS` | 60 | Phase 4: longest wait for running answers before an undeployed model is stopped anyway (0 = stop at once) |
| `VLLM_IMAGE` | `vllm/vllm-openai:v0.33.0` | Image for GPU models |
| `LLAMACPP_IMAGE` | `ghcr.io/ggml-org/llama.cpp:server-b11977` | Image for CPU models |

The platform never downloads images, because it must work offline. Load each image once
with `docker pull <image>` before deploying a model that uses it.

Limits of this phase are listed in `docs/known-limits.md`.
