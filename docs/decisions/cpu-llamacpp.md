# Decision record: models on the CPU with llama.cpp, vLLM kept for GPUs

**Status:** accepted, 2026-12-22. Recorded on 2026-12-24.
**Revisit:** when offserve runs on a machine with an NVIDIA GPU ([gpu-runbook.md](../gpu-runbook.md)).

## Context

The plan was to build offserve on a PC with an NVIDIA RTX 3050 (4 GB of GPU memory) and to run
every model with **vLLM**, a model server that needs an NVIDIA GPU. The machine actually used is
a laptop with an Intel i5-1155G7 (4 cores, 8 threads), 7.6 GiB of memory in WSL2 and **no NVIDIA
GPU**. vLLM cannot run on it.

offserve must still deploy, serve, measure, evaluate and roll out real models on that laptop,
and it must work with no internet.

## Options considered

| Option | For | Against |
|---|---|---|
| **A. Rent a GPU for all development** | vLLM from day one | Paid by the hour for months; the offline tests would run on someone else's network; every test waits for a remote machine |
| **B. A CPU build of vLLM** | One engine for everything | A separate image that this project has not tried; it would still not test the GPU path |
| **C. llama.cpp on the CPU for GGUF files, vLLM kept for GPUs** (chosen) | llama.cpp runs a GGUF file (one compact file per model, often quantized: stored with fewer bits per number) well on a few CPU cores; one image (`ghcr.io/ggml-org/llama.cpp:server-b11977`, 1.2 GB); it speaks the same OpenAI API as vLLM, so the gateway does not care which engine answers | Two engines to support; the GPU path stays untested |

## Decision

Option C. **The model's format chooses the engine**, with no option to override it:

- a folder with `config.json` and `.safetensors` files runs on **vLLM, on the GPU**;
- a single `.gguf` file runs on **llama.cpp, on the CPU**.

Both kinds go through the same registry, fit check, deployment loop, gateway, evals and
rollouts. The fit check counts GPU memory for vLLM and a separate CPU memory budget (4 GB by
default) for llama.cpp, so a model too big for the laptop is refused instead of freezing it.

## Consequences

- Every measured number in this project is a **CPU number** for a 0.6B model
  ([benchmarks.md](../benchmarks.md)). There are no GPU numbers until the GPU runbook is run.
- llama.cpp writes at most 4 answers at once (its 4 *slots*). Past 4 users, chats wait.
- llama.cpp's prompt cache had to be bounded (512 MiB per model) and counted by the fit check:
  its default would have used more memory than the laptop has.
- The vLLM path is written and unit-tested, but **has never served a model**. vLLM containers
  still run as root, and the bundle has no vLLM image ([known-limits.md](../known-limits.md)).
- llama.cpp is also what a small site without a GPU could use, so the CPU path is a feature,
  not only a workaround.

## Related

- [k3s.md](k3s.md): why offserve runs on Docker Compose and not Kubernetes, also decided by
  this laptop.
