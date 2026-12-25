# Project Details — Offline-ready Model Deployment Platform
 
*Working name: to be decided. Owner: Vansham. Last updated: 3 Nov 2026.*
 
This is the single complete record of the project: what it is, why it exists, how it works, what is in and out of scope, and every decision made so far. Update it whenever something about the project changes.
 
---
 
## 1. Summary
A platform that a company can install on its own servers, **even with no internet**, to run, manage and update open-source AI models safely.
 
- The platform **manages** models: storing, deploying, routing, monitoring, updating, securing.
- Existing engines (**vLLM**, **llama.cpp**) **run** the models. We do not build our own engine.
- It works like the deployment systems of big AI companies, but it is designed to be **installed anywhere** and **run any open model**.
- **Version 1** focuses on **air-gapped mode** (no internet). **Version 2** adds a **connected mode** so solo developers and small teams can serve their own models to apps over the public internet (see section 12).
---
 
## 2. Why this project exists
 
**The problem**
- Banks, hospitals, defense companies and government offices hold data that cannot leave their buildings.
- They cannot send that data to cloud AI APIs (OpenAI, Anthropic, Google).
- To use AI, they must run models inside their own walls. That is hard: they need GPUs, serving software, security, monitoring, updates and an offline installer.
**The signal**
- Y Combinator's Winter 2027 Requests for Startups includes "AI for the Air-Gapped Economy" (Brad Flora): on-prem models, deployment tooling, security accreditation and hardware for places the cloud can't reach.
- A related request, "Own Your Intelligence" (Jon Xu): companies running and controlling their own models.
- In India, banking and data rules (RBI data localisation, DPDP Act) push companies toward on-prem or India-hosted AI.
**Personal goal**
- Not to start a company.
- To build one deep, production-grade project that gets Vansham hired at companies working on AI deployment, ML platforms or on-prem AI (job switch possible after Aug 2027).
- Target roles: forward-deployed engineer, deployment engineer, ML platform engineer, MLOps engineer, inference/GenAI platform engineer.
**Why this is not "another wrapper project"**
- Simple "chat with your documents" apps are very common and already exist as large open-source tools (Open WebUI, AnythingLLM, PrivateGPT).
- This project's main work is the **deployment layer**: offline install, model lifecycle, safe updates, monitoring, security and proof that no data leaves. That matches what job posts in this space ask for.
---
 
## 3. Goals and non-goals
 
**Goals**
1. Install the whole platform on a machine with no internet, from one bundle.
2. Add, deploy, serve, monitor, update and roll back open models with simple commands.
3. Give apps an OpenAI-compatible API so they work without code changes.
4. Make updates safe: test before serving, small rollouts first, automatic rollback.
5. Keep data inside: no outbound connections, with a test that proves it.
6. Be well documented and measured (benchmarks, evals, known limits).
7. *(Version 2)* Run the same platform on an internet-facing server through a connected mode.
**Non-goals**
- Competing with big serving platforms on scale or speed.
- Building a new inference engine.
- Building a chat app.
---
 
## 4. Users
 
| User | What they do with the platform |
|---|---|
| Admin | Installs the platform, adds GPU machines, manages users and roles |
| ML engineer | Adds models, deploys them, rolls out new versions, checks evals |
| App developer | Calls models through the OpenAI-compatible API with an API key |
| Security reviewer | Reads audit logs, checks that outbound traffic is blocked |
| Solo developer / small team *(Version 2, connected mode)* | Runs the platform on one internet-facing GPU server and serves their own models to their apps over the public internet |
 
---
 
## 5. Key ideas used in this project
| Idea | Meaning here |
|---|---|
| Control plane | The part that manages things: registry, deploy, rollout, evals, users. It decides what should run. |
| Data plane | The part that handles real requests: gateway and model servers. It does the actual work. |
| Desired state | What should be running ("model A v2, 2 copies"). The platform keeps working until reality matches it. |
| Air-gapped | No network connection to the outside world at all. Everything must be brought in on a bundle. |
| OpenAI-compatible API | The same request and response format as OpenAI's API, so existing apps and SDKs work unchanged. |
| Ingress vs egress | Ingress = traffic coming in to the platform. Egress = traffic going out from it. The platform blocks egress by default; ingress is what apps use to call models. |
| Platform mode | Air-gapped mode (v1) or connected mode (v2). The core components are the same in both; only install, certificates, model downloads and abuse protection differ. |
 
*(These are explained fully during the 15-day learning plan.)*
 
---
 
## 6. Architecture overview
 
```
                 Company apps and users
                          │
                          ▼
        ┌───────────────────────────────────┐
        │  GATEWAY  (data plane)            │
        │  API keys · rate limits · routing │
        └───────────────────────────────────┘
              │             │             │
              ▼             ▼             ▼
        ┌─────────┐   ┌─────────┐   ┌─────────┐
        │ Model A │   │ Model B │   │ Model B │   model servers
        │  vLLM   │   │  vLLM   │   │ copy 2  │   (data plane)
        └─────────┘   └─────────┘   └─────────┘
              │             │             │
              ▼             ▼             ▼
        ┌───────────────────────────────────┐        ┌──────────────────────┐
        │  GPU MACHINES                     │ ◄───── │  CONTROL PLANE       │
        │  Kubernetes (k3s) places models   │        │  Model registry      │
        └───────────────────────────────────┘        │  Deploy and rollout  │
                          ▲                          │  Evals gate          │
                          │                          │  Monitoring          │
        ┌───────────────────────────────────┐        │  Security and audit  │
        │  OFFLINE INSTALLER BUNDLE         │        │  CLI                 │
        │  weights · images · packages      │        └──────────────────────┘
        │  all signed                       │
        └───────────────────────────────────┘
```
 
**Three layers (common industry split)**
| Layer | Job | In our project |
|---|---|---|
| Inference engine | Runs the model on the GPU | vLLM, llama.cpp (reused) |
| Serving layer | API, routing, batching of requests | Our gateway (built) |
| Orchestration layer | Placing, scaling, health of containers | Kubernetes/k3s (reused) + our control plane (built) |
 
---
 
## 7. Components in detail
 
### A. Offline installer and bundle
- **Purpose:** install and update everything with no internet.
- **Bundle contents:** model weights, container images, Python packages, Helm charts, config, checksums, signatures.
- **Install flow:** verify signatures → load images into local registry → install k3s and platform → load models into registry → run self-test.
- **Must solve:** hidden internet calls (tokenizer downloads, telemetry, public DNS/time servers, image pulls from the internet).
- **Proof:** a "zero outbound connections" test that runs the full platform and logs any attempt to reach outside.
### B. Model registry
- **Purpose:** the record of every model and version.
- **Stores per version:** name, version, file location, size, checksum, license, format (safetensors/GGUF), quantization, memory needed, eval score, who added it, when.
- **Commands:** add, list, show, delete.
- **Storage:** files on disk or object storage (MinIO); metadata in PostgreSQL.
### C. Deployment manager
- **Purpose:** turn "deploy model X" into a running, healthy model server.
- **Does:** checks the model fits the GPU memory → starts vLLM or llama.cpp with the right settings (GPU, quantization, max context length) → waits until loaded → marks it ready.
- **Health:** readiness check (only gets traffic when loaded), liveness check, auto-restart on crash.
- **Tracks state:** pending → loading → ready → draining → stopped / failed.
### D. Gateway
- **Purpose:** the single front door for all model requests.
- **Does:** OpenAI-compatible endpoints (`/v1/chat/completions`, `/v1/completions`, `/v1/models`), API key check, per-team rate limits, routing to the right model and the least busy copy, streaming responses, request logging.
### E. Safe updates (rollouts)
- **Purpose:** change model versions without breaking users.
- **Does:** canary rollout (small share of traffic to the new version first), eval gate (must pass tests before getting more traffic), one-command rollback, automatic rollback when error rate or eval score is bad.
### F. Evals
- **Purpose:** check a model gives good enough answers before and during serving.
- **Does:** runs a fixed set of test prompts with expected answers (golden dataset), scores them, stores the score in the registry, blocks rollout if the score drops.
### G. Monitoring
- **Purpose:** know if the platform is healthy.
- **Key metrics:** time to first token, tokens per second, request latency (p50/p95/p99), queue length, error rate, GPU memory and use, requests per model and per team.
- **Tools:** Prometheus (collect), Grafana (dashboards), basic alerts.
### H. Security
- **Login and roles:** admin, deployer, user.
- **API keys:** per app or team, can be revoked.
- **Audit log:** every action (who, what, when).
- **Network:** all outbound traffic blocked by default (deny-by-default network policy).
- **Supply chain:** signed bundles and images, checksums on model files.
### I. CLI
- **Purpose:** one command-line tool for all of the above.
- **Example commands:** `platform install`, `platform model add`, `platform deploy`, `platform rollout`, `platform rollback`, `platform status`, `platform logs`, `platform keys create`.
### J. Connected mode *(Version 2)*
- **Purpose:** let a solo developer or small team run the same platform on an internet-facing server and serve their own models to their apps over the public internet.
- **Same as air-gapped mode:** gateway, OpenAI-compatible API, API keys, rate limits, registry, deployment manager, rollouts, evals, monitoring, audit log.
- **What changes:**
| Area | Air-gapped mode (v1) | Connected mode (v2) |
|---|---|---|
| Install and updates | Offline signed bundle | Bundle still works; also online install and direct model downloads (e.g. Hugging Face), with checksums still recorded |
| HTTPS certificates | Internal certificate authority (trusted only by company machines) | Public certificates (e.g. Let's Encrypt), so browsers and phones on the internet trust the server |
| Incoming traffic (ingress) | From company network only | From the public internet: domain name, DNS record, port 443 opened in the firewall |
| Outgoing traffic (egress) | Blocked by default | Still blocked by default; only allowed for specific needs (certificate renewal, model downloads) |
| Abuse protection | Basic (users are employees) | Stronger: usage caps per key, blocking repeated bad requests, request size limits |
| Setup weight | k3s + full stack | Option for a light single-machine setup (e.g. Docker Compose) for one small GPU server |
 
- **Command idea:** `platform install --mode connected` (exact design decided later).
---
 
## 8. How one request flows
1. An app sends a request to the gateway with an API key.
2. The gateway checks the key and the team's rate limit.
3. The gateway picks the model and its least busy healthy copy.
4. The model server (vLLM) adds the request to its batch and generates tokens on the GPU.
5. Tokens stream back through the gateway to the app.
6. Metrics (latency, tokens, errors) are recorded; the request is logged.
*In connected mode, step 1 comes from the public internet over HTTPS with a public certificate. Steps 2–6 are the same.*
 
## 9. Life of a model
1. **Add**: upload weights; checksum, license and size recorded.
2. **Check**: memory needed is calculated; format verified.
3. **Test**: evals run; score stored.
4. **Deploy**: server started; health checks pass.
5. **Serve**: receives traffic through the gateway.
6. **Watch**: metrics and alerts.
7. **Update**: new version via canary + eval gate; auto rollback if bad.
8. **Retire**: old version drained, stopped and removed.
---
 
## 10. Tech stack
| Part | Tool | Why |
|---|---|---|
| Control plane, gateway, CLI | Python (FastAPI) or Go | To decide (see Open questions) |
| Model running | vLLM; llama.cpp for small GPUs | Widely used, OpenAI-compatible, open source |
| Scheduling | k3s (lightweight Kubernetes) | Real Kubernetes, small enough for one machine |
| Database | PostgreSQL | Reliable store for registry and platform state |
| Model file storage | Local disk or MinIO | Works offline |
| Monitoring | Prometheus, Grafana | Industry standard, run fully offline |
| Packaging | Docker, Helm, local container registry | Standard way to ship software to Kubernetes |
| Signing | cosign | Sign and verify images and bundles |
| Public certificates *(v2, connected mode)* | Let's Encrypt (or similar) | Free, widely trusted HTTPS certificates |
 
## 11. Hardware and development setup
- **Own PC:** RTX 3050 (4 GB VRAM), 24 GB RAM, Ryzen 7. Use small quantized models (~0.5–3B parameters).
- **Rented GPU:** a few hours at the end for bigger-model benchmarks.
- **Offline testing:** run the platform with networking disabled.
- **Connected-mode testing (v2):** a rented GPU server with a public address and a domain.
---
 
## 12. Scope
 
**Version 1 — must have**
Installer and bundle (A) · Model registry (B) · Deployment manager (C) · Gateway (D) · Safe updates (E) · Evals (F) · Monitoring (G) · Security (H) · CLI (I).
 
**Version 2 — nice to have (only after v1 works)**
- **Connected mode (J):** run on an internet-facing server for solo developers and small teams: public HTTPS certificates, domain/DNS/firewall setup, stronger abuse protection, online install and model downloads, optional light single-machine setup.
- Web dashboard
- Token usage and quotas per team
- Autoscaling
- Privacy router (sensitive prompts to local model, others to cloud)
- Multiple GPU machines
**Not included (on purpose)**
Own inference engine · training or fine-tuning · chat app · closed models (GPT, Claude) · huge models across many GPUs · real security certification · billing.
 
## 13. Final demo (network turned off)
1. `./install.sh bundle.tar` → platform installs offline
2. `platform model add qwen-3b` → model checked and stored
3. `platform deploy qwen-3b` → model running on the GPU
4. An app calls `/v1/chat/completions` → gets an answer
5. Dashboard shows speed, errors, GPU memory
6. `platform rollout qwen-3b:v2 --canary 10%`
7. v2 fails the eval check → automatic rollback to v1
8. Audit log shows who did what; the zero-outbound test passes
*(Version 2 extra demo: the same platform installed in connected mode on a rented server, called by an app over the internet at `https://api.<domain>`.)*
 
## 14. Definition of done
1. Public GitHub repo with clean code and tests
2. README with architecture diagram, setup steps and "known limits"
3. Benchmark report (speed and memory across models and quantization levels)
4. 3-minute offline demo video
5. 2–3 blog posts about the hard problems solved
## 15. Build phases
| Phase | What | Learn first (curriculum days) |
|---|---|---|
| 1 | One model on vLLM behind the gateway, with API keys | Days 1–9, 12 |
| 2 | Registry, deploy command, health checks, multiple models | Days 10–12 |
| 3 | Monitoring dashboard and alerts | Day 13 |
| 4 | Canary rollout, eval gate, rollback | Day 12 |
| 5 | Roles, audit logs, blocked outbound traffic | Day 13 |
| 6 | Offline bundle, signing, zero-outbound test | Day 14 |
| 7 | Benchmarks, docs, demo video, blog posts | Day 15 |
| 8 *(v2)* | Connected mode: public certificates, domain setup, abuse protection, online model downloads, light setup | Days 3, 13, 14 |
 
Concepts come first (15-day plan in `01-curriculum.md`). Build start date: Vansham's choice.
 
---
 
## 16. Existing tools and how we differ
| Tool | What it is | Our relationship |
|---|---|---|
| vLLM, llama.cpp, SGLang, TensorRT-LLM | Inference engines | We reuse vLLM and llama.cpp |
| KServe | Kubernetes-based model serving platform | Study it; ours is simpler and offline-first |
| llm-d | Kubernetes-native distributed LLM inference | Study its routing ideas |
| NVIDIA Dynamo | Orchestration layer above inference engines | Study; built for data-center scale |
| vLLM Production Stack | Reference Kubernetes/Helm setup for vLLM | Useful reference |
| Open WebUI, AnythingLLM, PrivateGPT | Local chat/RAG apps | Can connect to our API; we don't rebuild them |
| Google Distributed Cloud, TrueFoundry, Red Hat OpenShift AI | Commercial on-prem/private AI platforms | Show the market exists |
 
**What makes ours different:** offline-first design, a full model lifecycle with eval-gated rollouts, and proof that no data leaves, all small enough to run on one machine. In Version 2, the same platform also runs on an internet-facing server through connected mode.
 
---
 
## 17. Decisions log
| Date | Decision | Reason |
|---|---|---|
| 2 Nov 2026 | Build a project, not a company | Bond until Aug 2027; goal is getting hired |
| 2 Nov 2026 | Focus on the deployment layer, not a chat/RAG app | RAG chat apps are overdone; deployment skills are what this space hires for |
| 2 Nov 2026 | Reuse vLLM/llama.cpp, don't build an engine | Engines are huge projects; value is in the platform layer |
| 2 Nov 2026 | Offline-first (air-gapped) design | Matches YC RFS and regulated-industry needs; rare skill |
| 3 Nov 2026 | Learn all concepts first in a 15-day plan | Vansham prefers full understanding before implementation |
| 3 Nov 2026 | Add **connected mode** as a Version 2 item: one platform, two modes (air-gapped and connected) | Lets solo developers and small teams serve their own models over the internet; the core already fits, only install, certificates, ingress, abuse protection and setup weight differ; shows the design adapts to where it is installed |
| 24 Dec 2026 | Stay on **Docker Compose** for v1; **k3s deferred** until a GPU machine, a second node or a site that requires Kubernetes ([decision record](decisions/k3s.md)) | The offline install, upgrade, rollback and zero-outbound test are proven on Compose; k3s would add about 1.6–2 GB of memory on a CPU-only 7.6 GiB WSL2 laptop and most of Phase 6 rebuilt, for features this machine cannot use yet |
 
## 18. Open questions (decide later)
- Project name.
- Python (FastAPI) or Go for the control plane and gateway?
- v1 on k3s from the start, or Docker Compose first and k3s later? *(Also affects the light setup for connected mode.)* *Decided 24 Dec 2026: Compose for v1, k3s deferred; see the decisions log.*
- Model file storage: plain disk or MinIO?
- Which small models to use for development and demo?
- Connected mode: how is the mode chosen (install flag, config file, or both)?
- Connected mode: which abuse protections are needed, and should any of them (e.g. request size limits) go into the v1 gateway already?
- Connected mode: which outgoing connections are allowed (certificate renewal, model downloads), and how does the egress test change for this mode?
## 19. References
- YC Requests for Startups: https://www.ycombinator.com/rfs
- Anthropic postmortem of three recent issues: https://www.anthropic.com/research/a-postmortem-of-three-recent-issues
- TrueFoundry — Air-gapped AI in regulated industries: https://truefoundry.com/blog/air-gapped-ai-deploying-enterprise-llms-in-highly-regulated-industries
- KServe + llm-d: https://terrytangyuan.github.io/2026/03/05/cloud-native-ai-inference-kserve-llm-d
- Model serving architecture (Runpod): https://runpod.io/articles/guides/ai-model-serving-architecture-building-scalable-inference-apis-for-production-applications
## 20. Change history
| Date | Change |
|---|---|
| 3 Nov 2026 | Document created from planning conversations (replaces the earlier scope doc) |
| 3 Nov 2026 | Added connected mode (Version 2): summary, goal 7, new user type, key ideas (ingress/egress, platform mode), component J, request-flow note, tech stack row, hardware note, scope, v2 demo, build phase 8, decision, 3 open questions |
| 24 Dec 2026 | Decisions log: Compose for v1, k3s deferred (decisions/k3s.md); open question on k3s marked decided |