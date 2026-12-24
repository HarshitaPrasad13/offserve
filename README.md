# offserve

Banks, hospitals and government offices often may not send their data to cloud AI services, so
they have to run open models on their own machines, sometimes with no internet at all. Running a
model is the easy part; the hard part is everything around it: installing offline, updating
models safely, watching them, and proving that no data leaves.

**offserve does that part around the model.** It installs from one signed file with no
internet, serves open models behind an OpenAI-compatible API, and rolls out new model versions
behind a quality check that rolls back on its own. A test shows that nothing in it tries to
connect to the outside world.

> **Status: v1.0.0, CPU-only so far.** Everything below was built and measured on one laptop
> with no NVIDIA GPU (Intel i5-1155G7, 4 cores, WSL2). The GPU path (vLLM) is written but has
> never served a model; the plan to measure it is in [docs/gpu-runbook.md](docs/gpu-runbook.md).

## What it does

- **Serves models through one API.** Apps use the OpenAI chat API with an offserve key; existing
  OpenAI client code works with a different address and key. Keys belong to teams, and each team
  has a rate limit.
- **Manages models.** `platform model add` registers a model file and records its SHA-256 and
  licence; `platform deploy` checks first that it fits in memory, then starts it. GGUF files run
  on the CPU with llama.cpp, Hugging Face folders on a GPU with vLLM.
- **Updates safely.** `platform rollout NAME:2` scores the new version on 40 fixed questions
  first (the *eval gate*), then sends it 10%, then 50%, then all of the chats. It rolls back by
  itself if the new version scores too low, fails more, is much slower or crashes.
- **Shows what is happening.** Prometheus and a Grafana dashboard: requests, errors, time to
  first token, tokens per second, deployment states, and two alerts.
- **Keeps a tamper-evident record.** Every change and refusal goes into an audit log in which
  each entry is chained to the one before; `platform audit verify` finds a changed or removed
  entry.
- **Installs offline.** `./dev.sh bundle` packs the images, models, program files and CLI into
  one `.tar`; it is signed, and a standalone script checks it at the site before installing.
  An upgrade keeps users, keys, models and the audit log; a rollback returns to the version
  and the data from before the upgrade.
- **Keeps data in.** Model containers sit on a network with no way out. HTTPS for every service
  with a port, with a local certificate authority, named users with roles, secrets in files, read-only containers.

## How it fits together

```
  apps: OpenAI API + API key                 people: platform CLI + login
             │ HTTPS                                    │ HTTPS
             ▼                                          ▼
   ┌────────────────────┐   model list, every 2 s  ┌──────────────────────┐
   │      gateway       │ ◄─────────────────────── │    control plane     │
   │ keys, rate limits, │                          │ registry, fit check, │
   │ routing, splits    │                          │ deploy loop, evals,  │
   └─────────┬──────────┘                          │ rollouts, audit log  │
             │                                     └──┬────────────────┬──┘
             │   "models" network: internal,          │ starts and     │
             │   no internet                          │ stops (Docker) │
             ▼                                        │                ▼
   ┌────────────────────┐                             │         ┌────────────┐
   │  model containers  │ ◄───────────────────────────┘         │ PostgreSQL │
   │ llama.cpp (CPU)    │                                       └────────────┘
   │ vLLM (GPU)         │
   └────────────────────┘

   Prometheus reads the gateway's and the control plane's numbers ──► Grafana: dashboard, alerts
```

The **gateway** is the only way in for apps. The **control plane** decides what runs: it keeps
the registry and the deployments in PostgreSQL, and a loop every 5 seconds makes the running
model containers match them. Both are Python (FastAPI). Everything runs on one machine with
Docker Compose ([why not Kubernetes](docs/decisions/k3s.md)).

## Quick start (from source)

For a development machine with internet: Linux or WSL2, Docker with Compose v2, `git` and
[uv](https://docs.astral.sh/uv/). It downloads the llama.cpp image (1.2 GB), the model
(640 MB) and the images it builds from. For a site with no internet, use the bundle instead:
[docs/install.md](docs/install.md).

Get the code, the model server image and one model (Qwen3-0.6B, 8-bit GGUF), and check the
model's SHA-256:

```bash
git clone https://github.com/HarshitaPrasad13/offserve.git && cd offserve
docker pull ghcr.io/ggml-org/llama.cpp:server-b11977
mkdir -p ~/models/qwen3-0.6b-gguf
curl -L -o ~/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf \
  https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q8_0.gguf
echo "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031  $HOME/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf" | sha256sum -c
```

Start the stack. `init` writes the settings (`.env`, with the models folder `~/models`) and
random secrets (`secrets/`); `up` makes the local certificates, builds the images and starts
everything:

```bash
./dev.sh init
./dev.sh up
```

Create the first admin (it asks for a name and a password), then register and start the model:

```bash
export PLATFORM_URL=https://127.0.0.1:8080 PLATFORM_CA_FILE=$PWD/certs/ca.crt
alias platform='uv run -q --project cli platform'
platform admin init --admin-token-file secrets/admin_token
platform login
platform model add qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf --name qwen3-0.6b-gguf --version 1 --license apache-2.0
platform deploy qwen3-0.6b-gguf:1 --wait
```

Make a team and a key, and chat (the key goes straight into a variable and is never shown):

```bash
platform teams create demo
export OFFSERVE_API_KEY="$(platform keys create --team demo)"
uv run examples/chat.py

curl --cacert certs/ca.crt https://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $OFFSERVE_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"qwen3-0.6b-gguf","messages":[{"role":"user","content":"Say hello in one sentence."}],"max_tokens":50,"chat_template_kwargs":{"enable_thinking":false}}'
```

`./dev.sh up` prints the Grafana address and how to log in. `./dev.sh help` lists everything
else; `./dev.sh down` stops the stack and keeps its data.

## Demo

The 5-to-10-minute walkthrough (install offline, deploy, chat, the dashboard, a bad version
refused by the eval gate, the audit check, the zero-outbound test) is in
[docs/demo.md](docs/demo.md). **Video:** not recorded yet.

## Measured numbers

Measured by `bench/run.sh` on the laptop above, **CPU only**, on 2026-12-24: Qwen3-0.6B on
llama.cpp, through the gateway, 128-token answers, 3 repeats of 16 chats at each number of
users. All 1,440 chats succeeded. Medians:

| Version (file) | Users | Time to first token | Tokens/s per answer | Throughput, all users (tokens/s) |
|---|---|---|---|---|
| 1 (Q8_0, 609.8 MiB) | 1 | 74.6 ms | 30.1 | 27.5 |
| | 4 | 264.9 ms | 15.1 | 52.7 |
| | 16 | 9.46 s | 14.7 | 55.2 |
| 2 (Q4_K_M, 378.3 MiB) | 1 | 111.9 ms | 39.4 | 36.9 |
| | 4 | 195.3 ms | 16.8 | 58.1 |
| | 16 | 10.34 s | 15.7 | 49.4 |
| 3 (Q2_K, 282.5 MiB) | 1 | 182.1 ms | 35.4 | 31.5 |
| | 4 | 422.7 ms | 13.4 | 49.1 |
| | 16 | 17.07 s | 12.2 | 42.0 |

- **The gateway's cost:** with one user it adds 26.9 / 45.1 / 13.4 ms to the median time to first
  token, compared with calling the model server directly (HTTPS, key check, routing).
- **Past 4 users only the waiting grows:** llama.cpp writes 4 answers at once, so at 16 users
  the first token takes seconds while throughput stays flat.
- **Memory:** the model container's peak was 850.6 / 1,119.2 / 950.3 MiB.

The full tables, with the direct path, p95, time between tokens and the spread between
repeats, plus how to run it yourself: [docs/benchmarks.md](docs/benchmarks.md).

## Zero-outbound test

`tests/e2e/zero-outbound.sh` watches every container of the stack for 10 minutes, **with Wi-Fi
on**, while it uses every feature (chats, deploy, eval, a rollout the eval gate refuses,
monitoring, the audit check, the image scan). It records every connection attempt to anything
outside the stack's own networks, and every name lookup that leaves the machine. Two deliberate
probes prove the watcher can see. Measured on a fresh install of a signed release candidate (1.0.0-rc.7) on 2026-12-24:

```
0 outbound attempts from 8 containers in 10 minutes
```

Installing, upgrading and rolling back from the signed bundle were also checked with Wi-Fi off
(53 of 53 checks passed).

## Known limits

The honest list is long and kept up to date in [docs/known-limits.md](docs/known-limits.md).
The biggest:

- **No GPU numbers yet.** vLLM has never served a model under offserve; vLLM containers still
  run as root, and the bundle has no vLLM image.
- **One machine, Docker Compose.** No Kubernetes, no second machine. The control plane controls
  Docker through its socket, which could do anything Docker can.
- **The four services with a published port can still reach the internet.** Only the model
  containers are cut off by the network; the zero-outbound test shows the services do not try.
- **The signing key lives on the development machine**, protected only by its password.
- **The eval gate is a floor, not a proof:** 40 questions, and a new version may score up to 10
  points below the one it replaces ([why 10](docs/decisions/eval-gate-margin.md)).
- **Some control plane settings** (GPU memory, the eval margin, the prompt cache size) cannot be
  changed from `.env` yet.

## Read more

| Document | What is in it |
|---|---|
| [docs/install.md](docs/install.md) | Install, upgrade, roll back and remove offserve from a bundle, offline |
| [docs/signing.md](docs/signing.md) | How bundles are signed and checked, and what to do if the key leaks |
| [docs/benchmarks.md](docs/benchmarks.md) | All measured numbers, and how to measure again |
| [docs/gpu-runbook.md](docs/gpu-runbook.md) | The plan for one session on a rented GPU (untested) |
| [docs/demo.md](docs/demo.md) | The demo walkthrough and how to record it |
| [docs/decisions/](docs/decisions/README.md) | Why: Compose, the CPU path, metric labels, the eval gate margin, bundle signing |
| [docs/known-limits.md](docs/known-limits.md) | Everything that does not work yet, or works only in part |
| [docs/phase-2.md](docs/phase-2.md) | The model registry, deployments and the control plane's settings |
| [docs/blog/](docs/blog/README.md) | Outlines of posts about the hardest problems |
| [docs/change-log.md](docs/change-log.md) | Every change, with the rules agreed before it was built |

The gateway, control plane and CLI test suites, and offline checks of the scripts, run in CI on
every push and every Monday.

## Licence

offserve's own code is under the Apache License 2.0: see [LICENSE](LICENSE). The models,
llama.cpp, vLLM and the other images it runs keep their own licences.
