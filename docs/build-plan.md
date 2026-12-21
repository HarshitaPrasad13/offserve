# Build plan: offline-ready model deployment platform
 
*Last updated: 6 Nov 2026*
 
## How to use this plan
 
This plan takes the platform from an empty laptop to the final offline demo in 10 phases. Do them in order: each phase builds on the one before it. Every phase ends with something that works and that you can show.
 
### Decisions already made
 
| Topic | Decision | Reason |
| --- | --- | --- |
| Language | Python 3.12 with FastAPI | Same language as vLLM and the ML ecosystem; fastest for you to start |
| Linux on Windows | WSL2 + Docker Desktop now, dual-boot Ubuntu later | Start today with no reinstall; switch before k3s and the air-gap work |
| Running containers | Docker Compose first, k3s later (Phase 6) | Get a working platform first, then add Kubernetes once the core works |
| Model file storage | Plain disk folders | Works offline, nothing extra to run; MinIO can come later if needed |
| Main development model | Qwen3-0.6B (Apache-2.0) on vLLM | Fits in your 4 GB GPU with room for the KV cache; licence allows any use |
| Second engine | llama.cpp running a GGUF model on the CPU | Your GPU only fits one model; this lets you test multiple models and canaries |
 
**Still open:** the project name. Use a working name (the plan uses the repo name `modelport` and the CLI name `platform`). Renaming later is a find-and-replace.
 
### How each step is written
 
Each step has:
 
- **Do:** what to build or run.
- **Why:** the reason the step exists, and what goes wrong without it.
Each phase ends with **Done when**: a checklist. Do not start the next phase until every box is ticked. A phase that is 90% done is where most projects stop.
 
### Rules for every phase
 
1. **Make it work end to end first, then improve it.** A rough request that goes all the way through beats a perfect gateway with no model behind it.
2. **Commit to Git after every step that works.** Then you can always go back to a working state.
3. **Write a test for every rule** (a status code, a state change, a limit) when you write the rule, not later.
4. **When something breaks**, check Part 13 of the concept doc first, then ask me with the exact error text.
5. **Note what you learn** in the learning log in the project, so the next session starts from where you are.
## Phases at a glance
 
| Phase | Goal | What works at the end | Concept doc parts |
| --- | --- | --- | --- |
| 0 | Set up the laptop | A container on WSL2 can use your GPU; Qwen3-0.6B is downloaded | 3, 6 |
| 1 | One model behind our gateway | An app using the OpenAI SDK gets streamed answers through our gateway with an API key | 1, 4, 5, 6, 8 |
| 2 | Registry and deployment manager | `platform model add` and `platform deploy` start models; crashed models restart by themselves | 3, 8 |
| 3 | Monitoring | Grafana shows speed, errors and GPU memory; alerts fire when a model is down | 9 |
| 4 | Evals and safe rollouts | A worse v2 is caught by evals and rolled back automatically | 8 |
| 5 | Security | Roles, an audit log you can verify, HTTPS, and model servers with no internet access | 2, 10 |
| Switch | Move to dual-boot Ubuntu | The whole stack runs on real Linux | 6 |
| 6 | Move to k3s | The deployment manager runs models as Kubernetes pods with probes and network rules | 7, 10 |
| 7 | Offline bundle | `install.sh bundle.tar` installs everything with no network; the zero-outbound test passes | 2, 11 |
| 8 | Proof and polish | Benchmarks, README, demo video, blog posts | All |
| 9 (v2) | Connected mode | The platform serves models over the internet at `https://api.<your domain>` | 12 |
 
The build phase numbers here replace the phase list in the project details doc. The k3s move is now its own phase (6), because it happens after the switch to dual-boot.
 
## Phase 0: Set up the Windows laptop
 
**Goal:** a container running in WSL2 can use your RTX 3050, and Qwen3-0.6B answers a request. This proves the hardest part of the setup works before you write any code.
 
**Step 0.1: Check that virtualization is on.**
 
- **Do:** open Task Manager → Performance → CPU. Look for "Virtualization: Enabled". If it says Disabled, turn on "SVM Mode" (AMD) in your laptop's BIOS settings.
- **Why:** WSL2 runs Linux in a lightweight virtual machine. Without virtualization, it will not start.
**Step 0.2: Update the NVIDIA driver on Windows only.**
 
- **Do:** install the latest driver for "GeForce RTX 3050 Laptop GPU" from the NVIDIA App or nvidia.com. Then run `nvidia-smi` in PowerShell and note the driver version and the CUDA version shown at the top.
- **Why:** WSL2 uses the Windows driver to reach the GPU. **Never install an NVIDIA driver inside Ubuntu on WSL2.** It replaces the special files WSL2 provides and breaks GPU access.
**Step 0.3: Set the laptop up for GPU work.**
 
- **Do:** keep the charger plugged in whenever you run models. Set Windows power mode to "Best performance". Close games and other GPU-heavy apps before starting vLLM.
- **Why:** laptop GPUs slow down heavily on battery, so your speed numbers would change from run to run. Other apps also take some of your 4 GB of VRAM. CUDA works on laptops with two GPUs (built-in plus NVIDIA) without changing any graphics setting.
**Step 0.4: Install WSL2 with Ubuntu.**
 
- **Do:** open PowerShell as administrator and run `wsl --install -d Ubuntu-24.04`. Restart when asked, then open Ubuntu and create a username and password. Run `wsl --update`, then `wsl -l -v` and check that Ubuntu shows VERSION 2.
- **Why:** vLLM and almost all of our tools need Linux. Ubuntu 24.04 is a long-term support version, so it gets security fixes for years and most guides use it.
**Step 0.5: Give WSL2 enough memory.**
 
- **Do:** create the file `C:\Users\<your name>\.wslconfig` with:
```ini
[wsl2]
memory=14GB
swap=8GB
```
 
Then run `wsl --shutdown` in PowerShell, and open Ubuntu again.
 
- **Why:** by default WSL2 gets half your RAM (12 GB). vLLM, PostgreSQL, Prometheus and Grafana together need more room. 14 GB still leaves 10 GB for Windows.
**Step 0.6: Prepare Ubuntu.**
 
- **Do:** in Ubuntu, run `sudo apt update && sudo apt upgrade -y`, then `sudo apt install -y git curl jq build-essential`. Run `nvidia-smi` inside Ubuntu: it should show your GPU.
- **Why:** you need these basic tools in every later phase. `nvidia-smi` working inside Ubuntu proves the Windows driver reaches WSL2.
**Step 0.7: Install Docker Desktop.**
 
- **Do:** install Docker Desktop for Windows. In Settings, check "Use the WSL 2 based engine". In Resources → WSL integration, turn on Ubuntu-24.04. In Ubuntu, run `docker run --rm hello-world`.
- **Why:** Docker Desktop runs the Docker engine inside WSL2 and supports GPU access from containers. Turning on WSL integration lets you use the `docker` command from Ubuntu.
**Step 0.8: Test the GPU inside a container.**
 
- **Do:** run `docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi`. You should see your GPU listed.
- **Why:** this is the full chain: Windows driver → WSL2 → Docker → container. vLLM depends on every link. If this fails, update Docker Desktop and the driver, then restart.
**Step 0.9: Install your editor and Python tools.**
 
- **Do:** install VS Code on Windows with the "WSL" extension. Install **uv**, a fast tool that installs Python versions and manages packages: `curl -LsSf https://astral.sh/uv/install.sh | sh`, then `uv python install 3.12`.
- **Why:** the WSL extension lets VS Code edit and run code inside Ubuntu while the window stays on Windows. uv gives every component its own isolated packages, and one exact list of versions (a **lock file**) that we will need for the offline bundle.
**Step 0.10: Keep all project files inside Ubuntu.**
 
- **Do:** create `~/code` and `~/models` inside Ubuntu. Never put the project under `/mnt/c/...` (your Windows drive).
- **Why:** reading Windows files from WSL2 is many times slower, and Linux file permissions do not work properly there. Docker volume mounts from `/mnt/c` are slow as well.
**Step 0.11: Create the GitHub repository.**
 
- **Do:** create an SSH key with `ssh-keygen -t ed25519` and add the public key to GitHub. Create the repository `modelport`, then clone it into `~/code`. Add a `.gitignore` containing at least `models/`, `.env`, `__pycache__/`, `.venv/`.
- **Why:** GitHub keeps your work safe, and it is how you move the code to dual-boot Ubuntu later. Model files and secrets must never enter Git: weights are gigabytes, and a pushed secret counts as leaked.
**Step 0.12: Create the folder layout.**
 
- **Do:** create these folders, each with a one-line `README.md`:
```text
modelport/
  gateway/          # data plane: the front door (Phase 1)
  controlplane/     # registry, deployments, rollouts, users (Phase 2+)
  cli/              # the platform command (Phase 1+)
  evals/            # golden datasets and the eval runner (Phase 4)
  deploy/compose/   # Docker Compose files (Phase 1-5)
  deploy/helm/      # Kubernetes charts (Phase 6)
  bundle/           # offline bundle builder and installer (Phase 7)
  docs/
  tests/
```
 
- **Why:** the folders match the platform's components. Clear borders from day one stop the gateway and control plane from turning into one tangled program.
**Step 0.13: Download Qwen3-0.6B.**
 
- **Do:** run `uv tool install huggingface_hub`, then `hf download Qwen/Qwen3-0.6B --local-dir ~/models/qwen3-0.6b`. (Older versions name the command `huggingface-cli download`.) Then run `ls ~/models/qwen3-0.6b` and check you have the `.safetensors` file, `config.json` and the tokenizer files.
- **Why:** models stay outside the repository and are mounted into containers. Download the whole folder, not just the weights. A missing tokenizer file makes vLLM try to download it, which will fail later offline.
**Step 0.14: Run vLLM by hand once.**
 
- **Do:** pick the newest release tag from the vLLM releases page on GitHub, and always use that exact tag (never `latest`). Run:
```bash
docker run --rm --gpus all --ipc=host -p 8001:8000 \
  -v ~/models:/models \
  -e VLLM_NO_USAGE_STATS=1 -e HF_HUB_OFFLINE=1 \
  vllm/vllm-openai:<pinned tag> \
  --model /models/qwen3-0.6b --served-model-name qwen3-0.6b \
  --max-model-len 4096 --gpu-memory-utilization 0.85
```
 
Wait until the logs say the server is running. In a second terminal, run `curl localhost:8001/v1/models`, then send a chat request:
 
```bash
curl localhost:8001/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "qwen3-0.6b",
  "messages": [{"role": "user", "content": "Say hello in five words"}],
  "max_tokens": 50,
  "chat_template_kwargs": {"enable_thinking": false}
}'
```
 
- **Why:** you learn whether the model fits on your GPU before writing any code around it. `--ipc=host` gives vLLM the shared memory it needs between its processes. `enable_thinking: false` turns off Qwen3's long "thinking" section, so short tests stay short.
- **If it runs out of memory:** add `--enforce-eager`, and lower `--max-model-len` to `2048`. Write down the settings that work, because Phase 1 uses them.
### Done when
 
- [ ] `nvidia-smi` works in PowerShell, in Ubuntu and inside a container
- [ ] Docker runs from Ubuntu
- [ ] The `modelport` repo is on GitHub with the folder layout
- [ ] vLLM answers a chat request from Qwen3-0.6B on your GPU
- [ ] The working vLLM settings are written down in the dev setup notes
## Phase 1: One model behind our gateway
 
**Goal:** an app using the normal OpenAI Python SDK sends a request with an API key to our gateway, and gets a streamed answer from Qwen3-0.6B. The gateway checks the key, applies a rate limit, and logs the request. This is the core of the platform: everything later adds to this path.
 
**Step 1.1: Put vLLM into Docker Compose.**
 
- **Do:** create the Compose file for the stack, with a vLLM service using the settings that worked in Step 0.14. Do not publish its port to Windows. Add a Compose health check that calls vLLM's health path.
- **Why:** Compose lets one command start the whole stack. Not publishing vLLM's port means only containers on the Compose network can reach it, which is how it must be in the real platform. The health check lets other services wait until the model is actually loaded.
**Step 1.2: Create the gateway service.**
 
- **Do:** in `gateway/`, run `uv init`, then `uv add fastapi uvicorn httpx pydantic-settings`. Read settings, such as the address of the model server, from environment variables using pydantic-settings. Add a health-check endpoint that returns a simple OK status. Write a Dockerfile (concept doc Part 6) and add a gateway service to Compose that publishes port 8000.
- **Why:** settings from environment variables let the same image run on your laptop, in k3s, and at a customer site with different values. The health-check endpoint gives Docker and later Kubernetes a way to check the gateway is alive.
**Step 1.3: Forward non-streaming requests.**
 
- **Do:** add the chat completions endpoint. It reads the JSON body and sends it to the model server's chat completions endpoint with **one shared** async HTTP client (from httpx), created when the app starts and closed when it stops. Set timeouts: connect 5 seconds, read 120 seconds. Return vLLM's answer and status code.
- **Why:** this is the smallest working gateway. One shared client reuses open connections to vLLM instead of opening a new one per request, which saves time on every call. Timeouts stop a stuck request from hanging forever.
**Step 1.4: Forward streaming requests.**
 
- **Do:** when the body asks for streaming (`"stream": true`), stream the request to vLLM and return a streaming response (server-sent events). Pass on each chunk from vLLM as soon as it arrives. Make sure the upstream request to vLLM is closed if the user disconnects. Test with `curl -N`, which prints data as it arrives.
- **Why:** users see tokens appear as they are made, instead of waiting for the full answer. Closing the upstream request when the user leaves stops vLLM from generating an answer nobody will read, which wastes GPU time.
**Step 1.5: Return errors in OpenAI format.**
 
- **Do:** map failures to clear status codes. vLLM unreachable → 503. vLLM too slow → 504. vLLM returns a 4xx → pass the same code and message through. Anything unexpected → 502. Always use the body shape `{"error": {"message": "...", "type": "...", "code": "..."}}`.
- **Why:** OpenAI SDKs read this exact shape to show errors and decide whether to retry. A wrong code makes apps retry when they should not, or give up when they should retry.
**Step 1.6: Add the model-list endpoint.**
 
- **Do:** return the list of models the gateway can serve, in OpenAI's format. For now, read it from a setting.
- **Why:** many SDKs and tools call this first to check the server and see what is available.
**Step 1.7: Prove OpenAI compatibility.**
 
- **Do:** write a small example app using the official `openai` package, pointed at our gateway. Test one normal request and one streamed request.
- **Why:** "existing apps work without code changes" is one of the platform's main promises. This script is the proof, and you will run it after every change.
**Step 1.8: Add PostgreSQL and the control plane skeleton.**
 
- **Do:** add a PostgreSQL service to Compose with a named volume. In `controlplane/`, create a second FastAPI service that owns the database: add SQLAlchemy 2 (async), asyncpg and Alembic. Write the first migration with two tables: one for teams (name, rate limit) and one for API keys (owning team, key prefix, key hash, allowed models, created and revoked times).
- **Why:** keys must survive restarts, so they go in a database. The control plane owns the database from the start, because Part 8's rule is that the gateway (data plane) handles requests and the control plane manages things. Alembic migrations mean every machine gets exactly the same tables, which matters for upgrades later.
**Step 1.9: Create API keys through the control plane.**
 
- **Do:** add endpoints to the control plane to create, list and revoke keys. Protect them for now with a single admin token from an environment variable. Generate keys with a secure random generator and a recognisable prefix. Store only the SHA-256 hash and the first 8 characters. In `cli/`, create the `platform` command with **Typer** (a library for building command-line tools). Add `platform keys create --team <name>`, which calls this API and prints the key once.
- **Why:** if the database leaks, hashes are useless as keys. Showing the key only once is the normal safe practice. The CLI calls the API rather than the database, so the same rules apply to every client. The admin token is temporary: Phase 5 replaces it with real users and roles.
**Step 1.10: Check API keys in the gateway.**
 
- **Do:** give the gateway a read-only database user. Every 5 seconds, it loads all non-revoked key hashes into memory. For each request: read the `Authorization: Bearer` header, hash the key, look it up. Unknown → 401. Model not in the key's allowed list → 403.
- **Why:** checking memory is far faster than querying the database on every request, and the gateway keeps working for a while if the database restarts. A revoked key stops working within 5 seconds, which is acceptable. A read-only user means a gateway bug cannot change data.
**Step 1.11: Add rate limits.**
 
- **Do:** keep one token bucket per team in memory (concept doc Part 8), with the size and refill rate from the teams data in the database. Over the limit → 429 with a `Retry-After` header.
- **Why:** one busy team must not take all the GPU time from the others. Note in the known-limits doc that the buckets live in one gateway's memory, so running two gateway copies would double the real limit. That is fine for now.
**Step 1.12: Add request size limits.**
 
- **Do:** reject bodies over 1 MB, requests with no `max_tokens` or with `max_tokens` over a set cap (for example 1024), and an unknown `model`, all with a 400 or 404 and a clear message.
- **Why:** one huge request can occupy the GPU for minutes and fill the KV cache. These checks are cheap now, and connected mode needs them later anyway.
**Step 1.13: Add request IDs and structured logs.**
 
- **Do:** add middleware that creates a request ID (or uses one sent by the caller in a header), returns it in the response header, and sends it to vLLM. Log one JSON line per request: time, request ID, team, model, status, total time, time to first token, prompt and completion tokens. For streamed requests, turn on vLLM's usage reporting for the request before forwarding, so vLLM sends token counts in the last chunk. Never log prompts or answers.
- **Why:** when a request fails, the request ID lets you find every log line about it. Token counts per team are needed for monitoring and quotas later. Prompts may contain private data, so they stay out of logs.
**Step 1.14: Write tests that do not need a GPU.**
 
- **Do:** use pytest with pytest-asyncio. Replace vLLM in tests with a small fake server that returns fixed answers and fixed streams. Test every path: 200, streaming, 400, 401, 403, 404, 429, 503, 504.
- **Why:** tests must run on any machine, including GitHub's servers, which have no GPU. Testing each status code locks in the behaviour so later phases cannot break it without you noticing.
**Step 1.15: Run checks on every push.**
 
- **Do:** add a GitHub Actions workflow that runs `ruff check`, `ruff format --check` and `pytest` on every push.
- **Why:** problems are caught minutes after you make them, not weeks later. A green check mark on every commit also shows reviewers and employers that the project is maintained properly.
**Step 1.16: Make starting the stack one command.**
 
- **Do:** add a single script with commands to start the stack (waiting until the gateway and vLLM are healthy), stop it, and show logs. Write a short doc describing what works in this phase. Tag the commit `v0.1.0`.
- **Why:** you will start the stack hundreds of times. A tag marks a known-good point you can return to.
### Done when
 
- [ ] One command starts vLLM, gateway, control plane and PostgreSQL
- [ ] The example app gets a normal and a streamed answer through the gateway
- [ ] A request with no key gets 401, a revoked key gets 401 within 5 seconds, and too many requests get 429
- [ ] Each request writes one JSON log line with a request ID and token counts
- [ ] Tests and lint pass on GitHub Actions
- [ ] `v0.1.0` is tagged
## Phase 2: Registry and deployment manager
 
**Goal:** models are no longer written into the Compose file by hand. You run `platform model add` and `platform deploy`. The control plane checks the model fits, starts the right engine, waits until it is healthy, and tells the gateway where it is. If a model server crashes, it is restarted by itself.
 
**Step 2.1: Create the registry tables.**
 
- **Do:** add a migration with a table of models (name, license, description) and a table of model versions (model, version, folder path, format, size in bytes, SHA-256, quantization, parameter count, layers, KV heads, head size, max context, added by, added at). Make the model and version together unique.
- **Why:** the registry is the single record of what exists. Every later feature reads from it: the fit check, deployments, evals, rollouts. The unique rule stops two different files being registered as the same version.
**Step 2.2: Add `platform model add`.**
 
- **Do:** mount `~/models` read-only into the control plane container. The command sends the control plane a folder path inside it, plus name, version and license. The control plane reads the files in chunks to calculate SHA-256, reads the model's config file, detects the format (a safetensors folder or a `.gguf` file), and stores everything in the registry.
- **Why:** model files are gigabytes, so they are registered where they already are, not uploaded through an HTTP request. Reading in chunks keeps memory use small, even for big files. The hash lets us detect a changed or corrupt file later.
**Step 2.3: Write the fit check.**
 
- **Do:** write one function: weights + (KV per token × max context) + overhead, compared with GPU memory × the utilization setting (concept doc Part 3). For now, GPU memory is a setting (4 GB on your laptop). Write unit tests using the Qwen3-0.6B numbers from the concept doc.
- **Why:** a deploy that cannot fit should fail in one second with a clear reason, not after two minutes of vLLM loading and crashing. Unit tests prove the maths is right before anything depends on it.
**Step 2.4: Add the other registry commands.**
 
- **Do:** `platform model list`, `show`, `verify` (recalculates the hash and compares) and `delete`. `delete` is refused while any deployment uses that version.
- **Why:** an admin needs to see and clean up what is stored. Refusing to delete a model in use stops someone from removing files under a running server.
**Step 2.5: Add deployments and their state machine.**
 
- **Do:** add a table for deployments: model version, engine (`vllm` or `llamacpp`), settings (max context, memory share), desired state (`running` or `stopped`), current state, and error message. Write the allowed moves between states as a Python dictionary, and one function that performs every state change and refuses any move not in it. Write a test for every allowed and every forbidden move.
- **Why:** without a state machine, bugs like "a failed deployment marked ready" happen easily and are hard to find. Keeping all state changes in one function makes them easy to test and to audit later.
**Step 2.6: Define a runtime driver, and build the Docker one.**
 
- **Do:** write a small interface with four operations: start, stop, inspect (running or exited, and the exit code) and logs, each for one deployment. Build a Docker driver with the `docker` Python package. Mount the Docker socket into the control plane so it can start containers. Give every container it starts a label that identifies its deployment, and attach it to the Compose network.
- **Why:** the rest of the control plane only talks to the interface. In Phase 6 you add a Kubernetes driver without changing anything else. Labels let the control plane find its containers again after it restarts, because nothing is kept only in memory. The Docker socket gives full control of Docker, so this is a development-only shortcut. Write it in the known-limits doc. k3s replaces it in Phase 6.
**Step 2.7: Build one engine adapter per engine.**
 
- **Do:** write one engine adapter for vLLM and one for llama.cpp. Each one turns a deployment record into an image, start command, port and health check path.
- **Why:** which engine runs a model and where it runs (Docker or Kubernetes) are separate decisions. Keeping them in separate pieces means two engines × two drivers works without four copies of the same code.
**Step 2.8: Write the reconciliation loop.**
 
- **Do:** a background task in the control plane wakes every 5 seconds. It takes a PostgreSQL advisory lock (so only one loop runs at a time), then for each deployment compares the desired state with what `inspect` reports. It takes one step to close the gap: start, stop, mark ready, or restart.
- **Why:** this is the heart of the deployment manager (concept doc Part 8). It recovers from crashes by itself, including its own crashes, because every decision is made from the database and real container state. The lock stops two copies of the control plane from fighting each other.
**Step 2.9: Add health checks and safe restarts.**
 
- **Do:** a deployment moves from `loading` to `ready` only when its health path returns 200. If its container exits, restart it after a growing wait (10, 30, 60 seconds). After 3 failures in 10 minutes, mark it `failed` and save the last 50 log lines in the error field.
- **Why:** sending traffic to a model that is still loading gives users errors. Restarting immediately and forever fills the logs and hides the real problem. Saving the last log lines means `platform status` can tell you why it failed without digging.
**Step 2.10: Remove vLLM from the Compose file.**
 
- **Do:** Compose now runs only the platform's own services: gateway, control plane, PostgreSQL. Model servers are started only by the deployment manager.
- **Why:** from now on there is one way models start. Two ways would drift apart, and you would not know which one is running.
**Step 2.11: Make the gateway route from the control plane.**
 
- **Do:** add an internal routes endpoint to the control plane. It returns each model name with the addresses of its `ready` copies. The gateway asks every 2 seconds and keeps the last good answer if the control plane does not reply. For each request, it picks the ready copy with the fewest requests in progress, or returns 503 if none are ready. The model-list endpoint now uses this list.
- **Why:** the gateway learns about new and removed models without restarting. Keeping the last good answer means the data plane keeps serving even when the control plane is down. Picking the least busy copy is simple and works well for LLMs, where request lengths vary widely.
**Step 2.12: Add a second model on llama.cpp.**
 
- **Do:** download a GGUF version of Qwen3-0.6B (for example the `Q8_0` file from `Qwen/Qwen3-0.6B-GGUF`) into `~/models`. Register it under its own name, and deploy it with the llama.cpp server image (a pinned tag), running on the CPU.
- **Why:** your 4 GB GPU fits only one vLLM model. A CPU model lets you test two models at once, two engines, and routing by model name. It is slow, which is fine for testing.
**Step 2.13: Add the deploy commands.**
 
- **Do:** `platform deploy <model>:<version> [--max-model-len N] [--wait]`, `platform undeploy`, `platform status` and `platform logs <deployment>`. Running the same `deploy` twice returns the existing deployment instead of creating a second one.
- **Why:** this is the daily interface for an ML engineer. `--wait` lets scripts and the final demo block until the model is ready. Idempotency (concept doc Part 8) stops retries from starting duplicate servers on a GPU that has room for only one.
**Step 2.14: Test it, including failures.**
 
- **Do:** unit tests for the fit check, state machine and engine adapters. An integration test using a tiny fake "engine" image (a small HTTP server with a health endpoint), so the driver and the loop can be tested without a GPU. A manual failure test: `docker kill` a running model container, and check it comes back to `ready` by itself.
- **Why:** the deployment manager's whole job is handling failures. Code that only ever ran in the success case will fail the first time something really goes wrong.
### Done when
 
- [ ] `platform model add` registers both models with their hashes
- [ ] Deploying a model too big for the GPU fails at once with a clear message
- [ ] `platform deploy qwen3-0.6b:1 --wait` returns only when the model is ready
- [ ] Requests are routed by model name to the GPU model and the CPU model
- [ ] A killed model container comes back to `ready` without help
- [ ] Restarting the control plane does not lose or duplicate any deployment
- [ ] `v0.2.0` is tagged
## Phase 3: Monitoring
 
**Goal:** one Grafana dashboard shows request speed, errors, queue length and GPU memory for every model, and an alert fires when a model goes down. Phase 4's canary rollouts depend on these numbers, so monitoring must come before them.
 
**Step 3.1: Add metrics to the gateway.**
 
- **Do:** add the `prometheus-client` package and a metrics endpoint. Record a counter for requests (labels: model, team, status), a counter for rate-limited requests, histograms for total time and time to first token, a counter for prompt and completion tokens, and a gauge for requests in progress per model.
- **Why:** the gateway is the only place that sees every request, from the user's side. These are the numbers users feel. Keep labels to small fixed sets: never request ID or user ID (concept doc Part 9).
**Step 3.2: Add metrics to the control plane.**
 
- **Do:** a gauge for deployments in each state, a counter for reconcile loop errors, and a histogram for how long each loop takes.
- **Why:** if the deployment manager is stuck or failing, nothing restarts crashed models. You need to see that before users do.
**Step 3.3: Add Prometheus, with model servers found automatically.**
 
- **Do:** add a pinned `prometheus` service to Compose, with a config file in the repo. Scrape the gateway and the control plane at fixed addresses. For model servers, add a control plane endpoint that lists the metrics address of every running deployment, and point Prometheus's HTTP service discovery at it.
- **Why:** model servers appear and disappear as you deploy. With HTTP service discovery, Prometheus asks the control plane for the current list, so you never edit the config by hand.
**Step 3.4: Add GPU metrics.**
 
- **Do:** write a small exporter (about 40 lines) with the `nvidia-ml-py` package that publishes GPU memory used, memory total, GPU busy percent and temperature on its metrics endpoint. Run it as a container with GPU access.
- **Why:** VRAM is the platform's scarcest resource. NVIDIA's standard DCGM exporter may not work under WSL2, and writing your own teaches you exactly how a metric is produced.
**Step 3.5: Add Grafana with dashboards stored in the repo.**
 
- **Do:** add a pinned `grafana` service. Use Grafana's **provisioning** folders to load the Prometheus data source and dashboards from JSON files in the repo. Build one dashboard with these panels: requests per second by model, error rate, p50 and p95 time to first token, tokens per second, requests in progress and waiting, KV cache use, and GPU memory. Set `GF_ANALYTICS_REPORTING_ENABLED=false` and `GF_ANALYTICS_CHECK_FOR_UPDATES=false`, and change the default admin password.
- **Why:** dashboards made by clicking in the UI are lost when the container is recreated. As files, they are versioned in Git and ship in the offline bundle. Turning off analytics and update checks now removes two internet calls before Phase 7.
**Step 3.6: Write a load generator.**
 
- **Do:** write an async load-generator script that sends a fixed set of prompts at a chosen concurrency (1, 4, 8) for a chosen time. It prints p50 and p95 time to first token, time between tokens, and total tokens per second. Save the results of each run in the docs, in a benchmarks section.
- **Why:** dashboards are empty without traffic. This gives you your first real numbers, shows you how batching changes speed (concept doc Part 5), and becomes the benchmark tool in Phase 8.
**Step 3.7: Add alerts.**
 
- **Do:** write alert rules in a file in the repo. Model down: a deployed model has no ready copy for 2 minutes. High error rate: more than 5% 5xx responses for 5 minutes. Slow first token: p95 time to first token over 2 seconds for 10 minutes. High GPU memory: over 95% for 10 minutes. Add Alertmanager, with a webhook that sends alerts to a control plane endpoint, which stores them. Add `platform alerts` to list them.
- **Why:** a dashboard only helps when someone is looking at it. Air-gapped sites usually have no email or Slack connection, so alerts must be stored and visible inside the platform.
**Step 3.8: Test that the alerts fire.**
 
- **Do:** kill a model container with its restart turned off, and check that the model-down alert appears in `platform alerts`. Bring it back and check the alert clears.
- **Why:** an alert rule with a typo never fires, and you only find out during a real failure. Testing it once proves it works.
**Step 3.9: Write down your targets.**
 
- **Do:** in a targets doc, write the targets for your laptop setup, for example "99% of requests succeed; p95 time to first token under 1 second at 4 concurrent users". Use the numbers from Step 3.6 to choose realistic values.
- **Why:** Phase 4's automatic rollback needs a clear line between "fine" and "worse". Writing it down makes that line a decision, not a guess.
### Done when
 
- [ ] Grafana shows all dashboard panels with live data while the load generator runs
- [ ] New deployments appear in Prometheus without editing any config
- [ ] GPU memory on the dashboard matches `nvidia-smi`
- [ ] Killing a model makes the model-down alert appear in `platform alerts`
- [ ] The first benchmark results are saved in the docs
- [ ] `v0.3.0` is tagged
## Phase 4: Evals and safe rollouts
 
**Goal:** a new model version is tested before it gets any traffic, receives a small share of traffic first, and is rolled back automatically if it is worse. This is the feature that turns "run a model" into "run a model safely in production".
 
**A constraint to know first:** your GPU fits one vLLM model, so during a rollout on your laptop, v1 runs on the GPU and v2 runs on llama.cpp on the CPU. The CPU version will always be slower. So on your laptop, the rollout's speed check must be configurable, and you will judge mainly by eval score and error rate. On a bigger GPU (Phase 8), both versions run on the GPU and the speed check is turned on.
 
**Step 4.1: Write the golden dataset.**
 
- **Do:** create a first general-purpose dataset (version 1) in the evals folder, with about 40 test cases, one JSON object per line: an ID, the messages, the expected answer, and how to check it (`exact`, `contains`, `regex` or `json`). Choose tasks with answers that can be checked by code: short facts, simple sums, "answer only with yes or no", "return JSON with these fields". Never edit a dataset once used. Make a new version of the dataset instead.
- **Why:** an eval gate is only as good as its tests. Answers checkable by code give the same score every run. If a dataset changed, old and new scores could no longer be compared.
**Step 4.2: Build the eval runner.**
 
- **Do:** in the control plane, a background job sends every test case directly to one specific deployment, with `temperature: 0`, thinking turned off and a small `max_tokens`. It scores each answer, and stores an eval-run record: model version, dataset version, score, per-case results, and time taken.
- **Why:** sending to one exact deployment, not through normal routing, guarantees the score belongs to that version. Temperature 0 makes answers repeatable. Per-case results let you see which questions a new version gets wrong, not only that the score dropped.
**Step 4.3: Add eval commands and a baseline.**
 
- **Do:** add `platform eval run <model>:<version>` and `platform eval show <model>:<version>`. Run it on v1 now to get its baseline score.
- **Why:** the gate compares v2 with v1. Without a stored v1 score, there is nothing to compare with.
**Step 4.4: Add rollouts and their state machine.**
 
- **Do:** add a table for rollouts: model, old version, new version, current traffic share, settings (steps, time per step, limits), state and reason. States: `pending` → `evaluating` → `canary` (10%, then 50%) → `complete`; or `failed_eval` or `rolled_back`. Use the same state-machine approach as deployments, with tests.
- **Why:** a rollout lasts many minutes and must survive control plane restarts. Storing it as a state machine in the database means a restart continues it from exactly where it stopped.
**Step 4.5: Add traffic weights to the gateway.**
 
- **Do:** extend the internal routes endpoint so each model lists its versions with a weight (for example v1: 90, v2: 10). The gateway first picks a version at random using the weights, then the least busy ready copy of that version. Add `version` as a label on the gateway's metrics.
- **Why:** the canary needs exact control over how much traffic v2 receives. The version label lets Prometheus compare v1 and v2 side by side, which the next step needs. It is a small, fixed set of values, so it is safe as a label.
**Step 4.6: Write the rollout controller.**
 
- **Do:** add rollouts to the reconciliation loop. Each step: deploy v2 and wait until ready → run evals → refuse to continue if v2's score is below v1's minus a margin (for example 2 points) → set 10% → wait for the step time **and** a minimum number of requests (for example 10 minutes and 200 requests) → compare v2 with v1 in Prometheus (error rate, and p95 time to first token if the speed check is on) → 50% → same check → 100% → drain and stop v1.
- **Why:** each check catches a different problem. Evals catch worse answers before any user sees them. The small canary catches errors that only real traffic shows, while affecting few users. The minimum request count stops one unlucky error in 10 requests from counting as a 10% error rate.
**Step 4.7: Add rollback, automatic and manual.**
 
- **Do:** if any check fails, set v2's weight to 0, stop v2, and save the reason in the rollout record. Add `platform rollback <model>`, which does the same at any time. Add `platform rollout status`.
- **Why:** a fast, reliable way back is what makes trying a new version safe. Saving the reason tells the engineer what to fix, and gives the security reviewer a record.
**Step 4.8: Drain properly.**
 
- **Do:** before stopping any version, set it to `draining`: the gateway sends it no new requests, and the control plane waits until its in-progress count is 0, or 60 seconds pass, before stopping it.
- **Why:** stopping a model server immediately cuts off every answer it is still streaming. Users would see broken responses during every rollout.
**Step 4.9: Add the rollout command.**
 
- **Do:** `platform rollout <model>:<new version> --canary 10 --then 50 --step-time 10m [--no-speed-check]`.
- **Why:** one command with sensible defaults, so the final demo is one line. `--no-speed-check` exists for your laptop's GPU-versus-CPU case, and its use is recorded in the rollout record.
**Step 4.10: Test three rollout cases.**
 
- **Do:**
  1. A good v2 (the `Q8_0` GGUF) passes evals and reaches 100%.
  2. A bad v2 (a heavily quantized `Q2_K` GGUF, or a version registered with a broken chat template) fails at the eval gate and never gets traffic.
  3. A v2 that passes evals but fails under traffic: use the fake engine from Step 2.14, set to return errors for 20% of requests, and check it is rolled back automatically during the canary.
- **Why:** each case exercises a different path through the rollout controller. Case 2 is the scene for your final demo. Case 3 proves the metric check works, not only the eval check.
### Done when
 
- [ ] v1 has a stored baseline eval score
- [ ] A good v2 reaches 100% and v1 is drained without cutting off streams
- [ ] A bad v2 is stopped at the eval gate with a clear reason
- [ ] An error-prone v2 is rolled back automatically during the canary
- [ ] A control plane restart in the middle of a rollout continues it correctly
- [ ] `v0.4.0` is tagged
## Phase 5: Security
 
**Goal:** the platform can answer a security reviewer's four questions (concept doc Part 10) with proof. Who can do what: users and roles. What did each person do: an audit log that shows any tampering. Can data leave: model servers with no route to the internet. Is traffic safe: HTTPS with our own certificate authority.
 
**Step 5.1: Add users and login.**
 
- **Do:** add a table of users with username, role and password hash, using **argon2** (the `argon2-cffi` package). Add `platform admin init`, which creates the first admin once and refuses to run again. Add `platform login`: the control plane returns a random session token that expires after 12 hours. The control plane stores only its hash. The CLI saves the token in a credentials file in the user's config folder with file permissions `600` (readable only by you). Remove the temporary admin token from Phase 1.
- **Why:** every action must be tied to a named person, or the audit log means nothing. Passwords need a slow hash because they are short and guessable (concept doc Part 10). Expiring tokens limit the damage if one is copied.
**Step 5.2: Check roles on every control plane endpoint.**
 
- **Do:** define the three roles (`admin`, `deployer`, `user`) and one table in code saying which role may do which action. Write one FastAPI dependency that checks the required permission, and use it on every endpoint. A deployer may only create keys for their own team. Write a test for every role against every endpoint.
- **Why:** checks in the CLI alone are useless, because anyone can call the API directly. One table of permissions is easy to review. The test grid catches an endpoint someone forgot to protect.
**Step 5.3: Add the audit log.**
 
- **Do:** add an audit-log table: time, user, action, target, details (JSON), result (allowed or denied), previous hash, hash. Write the entry in the **same database transaction** as the action itself. Also log denied attempts. Remove the `UPDATE` and `DELETE` permissions on this table from the control plane's database user.
- **Why:** the same transaction means an action can never happen without its audit entry. Denied attempts are often the most interesting entries for a reviewer. Removing the permissions makes "the audit log only grows" a rule the database enforces, not just a promise in the code.
**Step 5.4: Chain the audit entries and add verify.**
 
- **Do:** each entry's hash = SHA-256 of (previous entry's hash + this entry's content). Take a lock while writing, so two entries never claim the same previous entry. Add `platform audit list` and `platform audit verify`. Test it: change one old row by hand with `psql` as the database owner, and check that `verify` names the broken entry.
- **Why:** someone with full database access could still change rows. The chain makes any change visible, because every hash after it stops matching. The lock prevents a split chain when two actions happen at the same moment.
**Step 5.5: Remove internet access from everything except the gateway.**
 
- **Do:** in Compose, create two networks: an edge network (normal) and an internal network (with `internal: true`, which Docker gives no route outside). Put the gateway on both. Put PostgreSQL, the control plane, Prometheus and every model container (the Docker driver attaches them) on the internal network only. Grafana goes on both, with its port published only on `127.0.0.1`. Test it: `docker exec <model container> curl -m 5 https://huggingface.co` must fail.
- **Why:** this is "deny-by-default egress" on your laptop. A model server, or anything inside it, has no way to send data out. Only the gateway can be reached from outside, and only Grafana is visible locally, for you.
**Step 5.6: Move secrets out of the Compose file.**
 
- **Do:** put database passwords and similar values in files in a secrets folder next to the Compose file (ignored by Git), and give them to containers with Compose `secrets`. They appear inside as files under `/run/secrets/`. Make the services read them from there. Check that no secret appears in logs or `docker inspect`.
- **Why:** environment variables are shown by `docker inspect` and often printed in crash logs. Secret files are not. It also matches how Kubernetes Secrets work in Phase 6.
**Step 5.7: Run containers with fewer rights.**
 
- **Do:** add a `USER` line to our Dockerfiles so our services run as a normal user, not root. Use `read_only: true` in Compose where possible, with a small writable `tmpfs` for `/tmp`. Fix folder ownership where a service writes to a volume.
- **Why:** if someone finds a bug in one service, a non-root, read-only container limits what they can change. Reviewers check for this.
**Step 5.8: Add HTTPS with our own certificate authority.**
 
- **Do:** write a script using `openssl`. It creates a CA (valid 10 years) and a gateway certificate (valid 1 year) for the names `gateway.local` and `localhost`. Run the gateway with `--ssl-keyfile` and `--ssl-certfile`. Add the CA to Ubuntu's trust store (copy it to `/usr/local/share/ca-certificates/` and run `sudo update-ca-certificates`). For Python clients, also set `SSL_CERT_FILE` to the CA file. Never commit any key file.
- **Why:** API keys and prompts must not cross the company network as plain text. A surprise you will hit: Python's `httpx` and the `openai` package use their own built-in list of CAs (from the `certifi` package), not Ubuntu's. So they will reject our certificate until `SSL_CERT_FILE` points at our CA. In Phase 7, the installer creates the CA on the customer's machine, so its private key never leaves that machine.
**Step 5.9: Scan the images for known security holes.**
 
- **Do:** run **Trivy** (a scanner) on every image we build and use. Save the report in the security docs. Fix high and critical findings where an updated base image solves them. List the rest in the known-limits doc.
- **Why:** reviewers ask for scan results. Trivy needs the internet to download its list of known problems, so scanning is part of building the bundle, never part of the offline install.
### Done when
 
- [ ] `platform login` works and every endpoint enforces roles, proven by the test grid
- [ ] Every action, allowed or denied, appears in the audit log
- [ ] `platform audit verify` passes, and catches a row changed by hand
- [ ] A model container cannot reach the internet
- [ ] The OpenAI SDK example works over HTTPS with our CA
- [ ] No secrets in Git, logs or `docker inspect`
- [ ] `v0.5.0` is tagged
## Switch point: move from WSL2 to dual-boot Ubuntu
 
**Goal:** the whole Phase 1 to 5 platform runs on real Ubuntu on your laptop, with the full 4 GB of VRAM. Do this after Phase 5, before Phase 6. k3s with GPU access and the zero-outbound test both need real Linux. Set aside half a day.
 
**Before you start:** tell me your laptop's brand and model. The key that opens the boot menu, and some BIOS settings, differ by brand, and I will give you the exact ones instead of guessing.
 
**Step S.1: Back up.**
 
- **Do:** copy your important Windows files to an external drive or cloud storage. Push all code to GitHub.
- **Why:** resizing a disk is normally safe, but a mistake or power cut during it can destroy data. A backup turns a disaster into an inconvenience.
**Step S.2: Save your BitLocker recovery key.**
 
- **Do:** in Windows, search for "Device encryption" or "BitLocker". If it is on, save the recovery key (it is usually in your Microsoft account at account.microsoft.com/devices/recoverykey) somewhere outside the laptop.
- **Why:** changing how the laptop starts can make Windows ask for this key at the next boot. Without it, you cannot get back into Windows.
**Step S.3: Make space for Ubuntu.**
 
- **Do:** open Disk Management in Windows, right-click the C: drive, choose "Shrink Volume", and free about 150 GB. Leave it as unallocated space.
- **Why:** model files, container images and bundle builds take a lot of room. Shrinking from inside Windows is the safest way to do it.
**Step S.4: Turn off Windows Fast Startup.**
 
- **Do:** Control Panel → Power Options → "Choose what the power buttons do" → untick "Turn on fast startup".
- **Why:** with Fast Startup, Windows does not fully shut down. It leaves the disk in a half-saved state, which can cause file damage when Ubuntu touches it.
**Step S.5: Install Ubuntu 24.04 next to Windows.**
 
- **Do:** write the Ubuntu 24.04 installer to a USB stick (8 GB or more) with **Rufus** on Windows. Start the laptop from the USB stick using the boot menu key. Choose to install into the free space, next to Windows. Leave Secure Boot on. Tick "Install third-party software for graphics and Wi-Fi hardware", and set the password it asks for. After the first restart, a blue "Enroll MOK" screen appears: choose Enroll and type that password.
- **Why:** Secure Boot only lets signed drivers load. The NVIDIA driver is not signed by Microsoft, so Ubuntu signs it with a key you approve on the MOK screen. If you skip that screen, the NVIDIA driver silently does not load.
**Step S.6: Check the GPU.**
 
- **Do:** run `nvidia-smi`. Then run `prime-select query`. `on-demand` or `nvidia` are both fine.
- **Why:** on laptops with two GPUs, Ubuntu can switch between them. CUDA programs use the NVIDIA GPU in both of these modes, and `on-demand` leaves the desktop on the built-in GPU, so more VRAM is free for models.
**Step S.7: Fix the clock difference.**
 
- **Do:** run `timedatectl set-local-rtc 1 --adjust-system-clock`.
- **Why:** Windows stores the hardware clock in local time, Ubuntu in UTC. Without this, your clock is off by 5 hours 30 minutes every time you switch. Certificates and signatures depend on the correct time (concept doc Part 11).
**Step S.8: Install Docker Engine and NVIDIA Container Toolkit.**
 
- **Do:** install Docker Engine from Docker's own apt repository (not Docker Desktop). Add yourself to the `docker` group. Install the NVIDIA Container Toolkit from NVIDIA's apt repository, run `sudo nvidia-ctk runtime configure --runtime=docker`, then restart Docker. Test with the same `nvidia-smi` container as Step 0.8.
- **Why:** Docker Engine is what real Linux servers run, with no extra virtual machine in between. The Container Toolkit is the piece that Docker Desktop provided for you on Windows.
**Step S.9: Bring the platform over and prove it still works.**
 
- **Do:** install uv, clone the repo, download or copy the models into `~/models`, start the stack, and go through every "Done when" list from Phases 1 to 5 again. Note anything that behaved differently in the dev setup notes.
- **Why:** this is the first real test of the claim that containers make the platform portable. Anything that breaks here would also break at a customer site, so it is better to find it now.
### Done when
 
- [ ] Windows and Ubuntu both start, and Windows did not ask for the BitLocker key, or you had it
- [ ] `nvidia-smi` works on Ubuntu and inside a container
- [ ] The clock is correct in both systems
- [ ] Every Phase 1 to 5 check passes on Ubuntu
## Phase 6: Move to k3s
 
**Goal:** the platform runs on k3s. The deployment manager starts each model as a Kubernetes Deployment with proper health probes, GPU requests and network rules. The Docker socket shortcut from Phase 2 is gone. The Compose setup stays as a "light mode" for one small server, which connected mode (Phase 9) will use.
 
**Step 6.1: Install k3s with GPU support.**
 
- **Do:** stop the Compose stack first, so it releases the GPU. Install k3s with Traefik turned off (`--disable traefik`). Copy `/etc/rancher/k3s/k3s.yaml` to `~/.kube/config` so `kubectl` works. k3s detects the NVIDIA Container Toolkit when it starts and adds an `nvidia` runtime. Create a `RuntimeClass` named `nvidia`, then install the NVIDIA device plugin (pinned version) using that runtime class. Test it with a pod that requests `nvidia.com/gpu: 1` and runs `nvidia-smi`.
- **Why:** the device plugin is what tells Kubernetes "this machine has 1 GPU", so pods can request it. Testing with a small pod first separates GPU setup problems from problems in our own code. Traefik is turned off because our gateway already does its job (it receives outside traffic), and every extra component is one more thing to ship offline.
**Step 6.2: Create the namespaces.**
 
- **Do:** create one namespace for the platform services and one for model servers.
- **Why:** network rules and permissions are set per namespace. Keeping model servers in their own namespace lets us lock them down tightly without affecting the platform services.
**Step 6.3: Run a local image registry now.**
 
- **Do:** run a registry container (`registry:2`, pinned) on the machine, push our images to it, and create `/etc/rancher/k3s/registries.yaml` so k3s pulls from it. Use image digests in the chart.
- **Why:** k3s has its own container store and cannot see images you built with Docker. Phase 7 needs a local registry anyway, so setting it up now means Phase 6 already works the way the offline install will.
**Step 6.4: Write the Helm chart for the platform.**
 
- **Do:** create the platform's Helm chart with templates for the gateway, control plane, PostgreSQL (a StatefulSet with a PersistentVolumeClaim, using k3s's built-in local storage), Prometheus, Alertmanager and Grafana. Put image digests, passwords (as Secrets) and settings in `values.yaml`. Expose the gateway with a `LoadBalancer` Service, which k3s handles with its built-in ServiceLB.
- **Why:** one `helm install` sets up the whole platform with the same settings every time. Helm also records versions, so `helm upgrade` and `helm rollback` work in Phase 7.
**Step 6.5: Build the Kubernetes driver.**
 
- **Do:** write a Kubernetes driver with the `kubernetes` Python package, implementing the same four operations as the Docker driver. `start` creates a Deployment and a Service for one model deployment, with labels, `runtimeClassName: nvidia` and `nvidia.com/gpu: 1` for vLLM (CPU and memory requests only for llama.cpp), and the model folder mounted read-only from the host. It adds three probes on the health path: a startup probe allowing up to 10 minutes, plus readiness and liveness probes. Give the control plane a ServiceAccount with a Role that only allows managing Deployments, Services and Pods in the model namespace.
- **Why:** the interface from Step 2.6 pays off: nothing else in the control plane changes. The startup probe stops Kubernetes killing vLLM while it is still loading (concept doc Part 7). The limited Role replaces the Docker socket, which could do anything, with permission to do only what the deployment manager needs.
**Step 6.6: Decide who restarts crashed models.**
 
- **Do:** let Kubernetes restart crashed containers. Change the reconcile loop so it only watches: it marks a deployment `failed` when its pod is in `CrashLoopBackOff` with more than 3 restarts, and saves the last log lines.
- **Why:** if both Kubernetes and our loop restart things, they fight each other and create confusing states. Kubernetes already does restarts well. Our loop's job is to report and decide, not to repeat that work.
**Step 6.7: Set the update strategy for one GPU.**
 
- **Do:** for GPU model Deployments, use `RollingUpdate` with `maxSurge: 0` and `maxUnavailable: 1`. Keep each model version as its own Deployment, so our canary rollout from Phase 4 still controls version changes.
- **Why:** with one GPU, a new pod cannot start while the old one holds the GPU, so the default rolling update would wait forever (concept doc Part 7). Separate Deployments per version keep traffic weights in our hands, not Kubernetes'.
**Step 6.8: Add network rules.**
 
- **Do:** in the model namespace, add a NetworkPolicy that blocks all traffic in and out, then policies that allow traffic in from the gateway and Prometheus, and out to the cluster DNS only. In the platform namespace, block traffic out of the cluster for every pod. Test from inside a model pod: `curl -m 5 https://huggingface.co` must fail, while the gateway can still reach the model.
- **Why:** this replaces the Compose internal network from Step 5.5 with the Kubernetes version, which security reviewers expect. DNS must be allowed, or nothing can find anything (concept doc Part 10).
**Step 6.9: Keep monitoring discovery as it is.**
 
- **Do:** keep Prometheus using the control plane's HTTP discovery endpoint from Step 3.3, now returning Kubernetes Service addresses.
- **Why:** the same discovery method works on both Compose and k3s. Fewer differences between the two modes means fewer bugs that appear in only one of them.
**Step 6.10: Test everything on k3s.**
 
- **Do:** run every "Done when" check from Phases 1 to 5 on k3s. Then add Kubernetes failure tests: delete a model pod and check it returns to `ready`; restart k3s itself and check that everything comes back with no lost data.
- **Why:** the move only counts as done when everything that worked before still works, plus the new failure cases that Kubernetes brings.
### Done when
 
- [ ] A test pod sees the GPU through the device plugin
- [ ] `helm install` brings up the whole platform from the local registry
- [ ] `platform deploy` creates a Kubernetes Deployment that becomes `ready`
- [ ] Model pods cannot reach the internet, and the gateway can still reach them
- [ ] A canary rollout works on k3s
- [ ] Restarting k3s loses nothing
- [ ] The Compose "light mode" still works
- [ ] `v0.6.0` is tagged
## Phase 7: Offline bundle, installer and zero-outbound test
 
**Goal:** one signed file installs the whole platform on a machine with no network, and an automatic test proves that nothing in the platform tries to reach outside. This is the feature that makes the project different from other model-serving projects.
 
**Step 7.1: List every outside dependency.**
 
- **Do:** write an inventory file in the bundle folder listing everything the install needs, each with an exact version or digest: every container image (ours, vLLM, llama.cpp, PostgreSQL, Prometheus, Grafana, Alertmanager, the registry, the NVIDIA device plugin), the k3s binary and its air-gap images file, the Helm binary, our chart, the CLI and its Python packages, the NVIDIA Container Toolkit `.deb` packages, a copy tool for loading images into a registry (such as `skopeo` or `crane`), the models, and the dashboards.
- **Why:** you cannot download a forgotten piece at the customer site. A written list is how you check nothing is missing, and the bundle builder reads it so the list and the bundle never differ.
**Step 7.2: Create the signing key.**
 
- **Do:** run `cosign generate-key-pair`. Keep the private key and its password outside the repo, with a backup. Commit the public key, and build it into the installer.
- **Why:** the installer uses the public key to prove a bundle came from you and was not changed. If the private key leaks, anyone can sign a fake bundle. If it is lost, you cannot sign updates.
**Step 7.3: Write the bundle builder.**
 
- **Do:** write a bundle build script, run on a machine with internet. It pulls each image by digest and saves it to a file with `docker save`, downloads the k3s files, builds the CLI package and downloads its dependencies, copies the models, and writes a manifest listing every file with its SHA-256 and size. It signs the manifest with `cosign sign-blob`, then packs everything into one versioned archive.
- **Why:** a script makes the bundle the same every time, and makes a new version a single command. Signing only the manifest is enough, because it holds every file's hash (concept doc Part 11).
**Step 7.4: Write the installer.**
 
- **Do:** write an install script, which runs these steps in order and stops at the first failure:
  1. Verify the manifest signature, then every file's hash.
  2. Check the machine: Ubuntu version, free disk, NVIDIA driver working, free ports.
  3. Install the NVIDIA Container Toolkit from the bundled packages if it is missing.
  4. Install k3s in air-gap mode.
  5. Start the local registry and copy every image into it.
  6. Create the CA and the gateway certificate on this machine.
  7. Run `helm install` with values pointing to the local registry.
  8. Copy the models into the platform's models folder and register them.
  9. Create the first admin user.
  10. Run the self-test: deploy the small model, send one request, check the answer and the metrics.
  Each step first checks whether it is already done, so the script is safe to run again. Everything is logged to an install log file.
- **Why:** the order matters. Nothing changes on the machine until the bundle is proven genuine. Re-running safely matters because installs fail halfway in real life. A disk fills up, or a driver is wrong, and the admin fixes it and runs the script again. The log is what you would ask a customer to send you.
**Step 7.5: Check every offline setting.**
 
- **Do:** search the repo for outside addresses (`http://` and `https://` that are not local). Check that every model container has `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `VLLM_NO_USAGE_STATS=1` and `DO_NOT_TRACK=1`, and that the Grafana settings from Step 3.5 are in the chart.
- **Why:** each forgotten setting is one hidden internet call (concept doc Part 11). It is cheaper to find them by searching than by waiting for the zero-outbound test to fail.
**Step 7.6: Build the zero-outbound test.**
 
- **Do:** write a firewall rule set with **nftables** (Linux's built-in firewall) that allows only local and k3s-internal traffic, and blocks **and logs** everything else. It must cover traffic from the machine itself and from pods, which pass through a different part of the firewall. Write an end-to-end demo script, which runs the full demo: install, add model, deploy, send requests, roll out a bad v2, roll back, verify the audit log. The test turns the firewall on, runs the demo, then reads the firewall log. It passes only if the log has no blocked attempts.
- **Why:** "it worked with the network off" is not proof, because a program can try to connect, fail quietly, and carry on. Only a log of attempts shows that nothing tried at all. This test result is the main proof in your README and demo video.
**Step 7.7: Install on a clean machine.**
 
- **Do:** create a fresh Ubuntu 24.04 virtual machine on your laptop with networking turned off. Install from the bundle with a no-GPU option, which uses the llama.cpp CPU model, because the virtual machine cannot use your GPU.
- **Why:** your laptop already has images, packages and files left from development, so a missing piece in the bundle can go unnoticed there. A clean machine shows exactly what a customer would experience.
**Step 7.8: Test that tampering is caught.**
 
- **Do:** change one byte of one file in a copy of the bundle, and check that the installer refuses it and names the file. Then try a bundle signed with a different key, and check that it is refused too.
- **Why:** signature checking that was never tested might not actually check anything. This takes 5 minutes and proves the security claim.
**Step 7.9: Test an upgrade and a rollback.**
 
- **Do:** build `v1.0.0` and `v1.0.1` bundles. Make `v1.0.1` include an "expand" database migration (concept doc Part 11). Add an upgrade command to the installer, which verifies the bundle, loads the new images, runs migrations and runs `helm upgrade`. Upgrade, then roll back with `helm rollback`, and check the platform still works with the database.
- **Why:** a customer will install your platform once, but upgrade it many times. An upgrade path that was never tested usually fails on the first real attempt, at the customer's site.
**Step 7.10: Write the install guide.**
 
- **Do:** write an install guide: machine requirements, how to copy the bundle across, every command, what each step prints when it works, and what to do when it fails.
- **Why:** air-gapped customers cannot message you while installing. The guide must be enough on its own.
### Done when
 
- [ ] The bundle build script produces a signed bundle from the inventory
- [ ] The installer installs the platform on a clean virtual machine with no network
- [ ] Running the installer a second time changes nothing and reports success
- [ ] A changed or wrongly signed bundle is refused
- [ ] The zero-outbound test passes with an empty log of blocked attempts
- [ ] An upgrade from `v1.0.0` to `v1.0.1` and a rollback both work
- [ ] `v1.0.0` is tagged
## Phase 8: Benchmarks, documentation and demo
 
**Goal:** someone who has never met you can understand the project in 5 minutes, see that it works, and trust its numbers. The project's purpose is getting you hired, so this phase matters as much as the code.
 
**Step 8.1: Benchmark on your laptop.**
 
- **Do:** with the load generator from Step 3.6, measure concurrency 1, 4, 8 and 16 for Qwen3-0.6B in BF16 on vLLM, a 4-bit version on vLLM, and the GGUF version on llama.cpp. Record p50 and p95 time to first token, time between tokens, total tokens per second, and VRAM used. Also run the same test directly against vLLM, and compare it with going through the gateway.
- **Why:** these numbers show you understand serving, not just wiring. The gateway comparison answers the first question any reviewer asks: "how much does your platform slow things down?"
**Step 8.2: Benchmark once on a bigger rented GPU.**
 
- **Do:** prepare everything first: the bundle, the scripts, and a list of runs. Then rent one machine with a larger GPU (for example 24 GB) for a few hours. Install from the bundle in offline mode. Run the same benchmarks with a 7B to 8B model. Run one canary rollout with both versions on the GPU and the speed check turned on. Copy the results, then delete the machine.
- **Why:** it shows the platform works beyond one laptop, and that the speed check from Phase 4 works. Preparing first keeps the rental short and cheap.
**Step 8.3: Write the README.**
 
- **Do:** in this order: the problem in two sentences, what the platform does, an architecture picture, a 3-minute quick start (Compose light mode), a link to the demo video, the benchmark table, the zero-outbound test result, known limits, and links to the deeper docs.
- **Why:** the README is the first and often only thing a hiring manager reads. Known limits written honestly show engineering judgement, and build more trust than claiming everything is perfect.
**Step 8.4: Write the design and operations docs.**
 
- **Do:** an architecture doc, with one short **decision record** for each big choice: what was decided, the options, and why. Cover Python, Compose then k3s, poll-based routing, the driver interface and the audit hash chain. Then a runbook: for each alert, what it means and what to do.
- **Why:** decision records are what interviewers ask about ("why did you do it this way?"), and you will have forgotten the reasons in six months. The runbook is what an operator at a customer site would actually use.
**Step 8.5: Record the 3-minute demo.**
 
- **Do:** write the script first, following the final demo in the project details doc: network off, install, add model, deploy, an app calls the API, the dashboard, roll out a bad v2, eval fails and it rolls back, audit log verified, zero-outbound test passes. Rehearse, then record with OBS (free screen recorder).
- **Why:** a video proves it works more convincingly than any text. A written script keeps it to 3 minutes, which is about as long as people watch.
**Step 8.6: Write 2 to 3 blog posts.**
 
- **Do:** pick the hardest problems you actually solved. Possible topics: finding every hidden internet call in an LLM stack; eval-gated canary rollouts on a 4 GB GPU; a tamper-evident audit log in PostgreSQL. Link them from the README.
- **Why:** posts show how you think through problems, which a repository alone does not. They also bring the project to people who would never search GitHub for it.
**Step 8.7: Final clean-up.**
 
- **Do:** make sure CI is green, critical paths are tested, the repo has a licence file for our own code (for example Apache-2.0), and every known limit has an issue on GitHub. Make the repository public.
- **Why:** a clean, public, maintained-looking repository is the final product of this whole plan.
### Done when
 
- [ ] The benchmark table is in the README, with laptop and rented-GPU results
- [ ] The README, architecture doc and runbook are written
- [ ] The 3-minute demo video is recorded and linked
- [ ] At least 2 blog posts are published
- [ ] The repository is public with CI green
## Phase 9 (Version 2): Connected mode
 
**Goal:** the same platform, installed on one rented GPU server, serves your models to apps over the internet at `https://api.<your domain>`, safely. Start this only after Phase 8 is done. Version 1 is the main project.
 
**Before you start:** three questions from the project details doc are still open. How is the mode chosen? Which abuse protections are needed? Which outbound connections are allowed? My suggested answers are in Steps 9.1, 9.7 and 9.9. We confirm them together before you build.
 
**Step 9.1: Choose how the mode is set.**
 
- **Do:** suggested approach: the installer's connected-mode option writes the mode into the platform's config file. Every component reads the mode from that file at start-up.
- **Why:** the flag makes the choice obvious at install time. The config file keeps it the same after restarts and upgrades. One setting read in one place avoids parts of the platform disagreeing about which mode they are in.
**Step 9.2: Rent a server with a public IP address.**
 
- **Do:** rent a GPU server running Ubuntu 24.04 with its own public IP address. Log in with an SSH key, and turn off password login.
- **Why:** home internet in India usually sits behind CGNAT, so nobody outside can reach it (concept doc Part 12). Password login on a public server gets guessed at by bots within hours.
**Step 9.3: Point a domain at it.**
 
- **Do:** buy a domain, and create a DNS A record `api.<your domain>` pointing to the server's IP. Check it with `dig api.<your domain>`.
- **Why:** public certificates are issued for names, not IP addresses. Apps also need a stable name, in case the server's IP changes.
**Step 9.4: Open only the ports that are needed.**
 
- **Do:** with `ufw` (Ubuntu's simple firewall tool), allow 22 (SSH, ideally only from your own IP), 80 and 443, and block everything else.
- **Why:** port 443 serves the API, and port 80 is needed for Let's Encrypt's check. Anything else open is a way in. Grafana, Prometheus and vLLM must never be reachable from the internet.
**Step 9.5: Install the platform in light mode.**
 
- **Do:** install with the Compose light mode from Phase 6, in connected mode.
- **Why:** one small server does not need Kubernetes, and light mode uses less memory and has fewer parts to secure. This is exactly the setup the project details doc describes for solo developers.
**Step 9.6: Add public HTTPS certificates.**
 
- **Do:** suggested approach: put **Caddy** (a web server that gets and renews Let's Encrypt certificates automatically) in front of the gateway. Use Let's Encrypt's staging server until everything works, then switch to the real one. The gateway then listens only on the internal network.
- **Why:** browsers and phones trust Let's Encrypt, but not our private CA. Certificates expire every 90 days, and Caddy renews them with nothing for you to do. Staging first avoids Let's Encrypt's rate limits while you experiment.
**Step 9.7: Add stronger abuse protection.**
 
- **Do:** suggested set: daily and monthly token quotas per key (stored in the database), a limit on requests in progress per key, a time limit for receiving the request body, and blocking an IP address for 15 minutes after 20 failed logins or 401s within 5 minutes.
- **Why:** on the internet, anyone can send requests, including automated attacks. Quotas stop one leaked key from using your GPU all month. IP blocking stops key-guessing. The body time limit stops slow-sending attacks that tie up connections.
**Step 9.8: Allow downloading models directly.**
 
- **Do:** add `platform model pull hf:<repo name>`. It downloads into the models folder, then registers the model the normal way, with its hash and licence recorded.
- **Why:** connected-mode users expect to fetch models directly. Going through the same registration step keeps the same safety checks as the offline bundle.
**Step 9.9: Allow only specific outbound traffic, and test it.**
 
- **Do:** suggested approach: block outbound traffic as before, except through a small outbound proxy that allows only Let's Encrypt and Hugging Face, and logs every connection. Change the egress test so it checks that every logged destination is on the allowed list.
- **Why:** in connected mode "nothing goes out" is no longer true, so the claim becomes "only these specific places". A logging proxy turns that claim into something you can check.
**Step 9.10: Test from outside.**
 
- **Do:** from your phone or another network, call `https://api.<your domain>/v1` with the OpenAI SDK, and open it in a browser to check the certificate. From another machine, scan the server's ports with `nmap` and check that only 22, 80 and 443 are open.
- **Why:** testing from the server itself hides problems with DNS, the firewall and certificates. Only a real outside test shows what users and attackers actually see.
### Done when
 
- [ ] An app on another network gets answers from `https://api.<your domain>/v1`
- [ ] The certificate is trusted by a normal browser and renews automatically
- [ ] Only ports 22, 80 and 443 are reachable from outside
- [ ] Quotas and IP blocking work, proven by tests
- [ ] The egress test shows only allowed destinations
- [ ] The README has a connected-mode section
## Habits for every phase
 
These habits apply from the first day, in every phase.
 
| Habit | How | Why |
| --- | --- | --- |
| Small commits | Commit after every step that works, with a clear message ("gateway: forward streaming requests") | You can always go back to a working state, and the history tells the story of how you built it |
| One branch per step | `git switch -c step-1.4-streaming`, then merge when it works | `main` always works, which matters once CI and the demo depend on it |
| Pin every version | Exact versions in the lock files, exact image tags or digests, never `latest` | The offline bundle needs the exact same versions you tested |
| Test as you go | A test for every status code, state change and limit, written with the code | Later phases change shared code; tests tell you at once when something old breaks |
| Write down limits | Every shortcut goes in the known-limits doc | You will not forget to fix them, and an honest list builds trust with reviewers |
| Keep the learning log | After each session, a few lines in the project's learning log: what you built, what you learned, what is next | The next session, with me or alone, starts exactly where you stopped |
| Ask early | Stuck for more than 30 minutes on one error? Send me the exact command, the full error text and what you already tried | Most setup errors have a known cause; 30 minutes is long enough to learn from it, without losing a whole evening |
 
**Where to start today:** Phase 0, Step 0.1. Phase 0 usually takes an evening, most of it waiting for downloads (the vLLM image alone is over 10 GB).