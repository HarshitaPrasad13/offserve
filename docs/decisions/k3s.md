# Decision record: Docker Compose now, k3s later

**Status:** accepted, 2026-12-24. offserve v1 runs on Docker Compose; the move to k3s is deferred.
**Revisit:** when one of the triggers at the end happens.

## Context

The build plan's Phase 6, "Move to k3s" (steps 6.1 to 6.10), planned to run every model as a
Kubernetes Deployment with probes, GPU requests and network rules, behind a Helm chart and a
local registry, after a switch from WSL2 to dual-boot Ubuntu. Compose would stay as a "light
mode". This project instead did its Phase 6 as the offline work (zero-outbound test, signed
bundle, installer, steps 1 to 4), all on Compose; this record is step 5.

The machine it all runs on, measured on 2026-12-24:

| What | Measured |
|---|---|
| Machine | Intel i5-1155G7, 8 threads, **CPU only**: no NVIDIA GPU visible in WSL. Not the planned RTX 3050 PC in `project-details.md`. |
| Linux | WSL2 (kernel 6.18), Docker Desktop 29.10 (its own VM), Compose v5.8.1 |
| Memory in WSL | 7.6 GiB total, 2 GiB swap; 6.2 GiB available with the dev stack running |
| The stack, idle | about 0.67 GiB in all: Grafana 323 MiB (limit 384), Prometheus 127 MiB (limit 256), control plane 89, Postgres 60, gateway 47 |
| One model (qwen3-0.6b, llama.cpp) | files 0.3 to 0.6 GB (Q2_K to Q8_0); its container counts 54 MiB idle, because the weights are mapped from disk |
| A second, full install beside it | about 1.1 GiB: free memory fell from 6.2 to 5.12–5.15 GiB during the live checks |

## What a literal k3s move would take

1. **A Kubernetes driver** in the control plane instead of the Docker socket: Deployments and
   Services per model, probes, and a Role limited to the model namespace. Kubernetes restarts
   crashed pods; our loop only watches.
2. **Helm charts** (`deploy/helm/`) for the gateway, control plane, Postgres (StatefulSet with a
   volume), Prometheus and Grafana.
3. **A local image registry**, because k3s cannot see Docker's images.
4. **NVIDIA packages:** the Container Toolkit, a `nvidia` RuntimeClass and the device plugin.
5. **Native Linux:** the dual-boot switch, since k3s and GPU access are planned for real Ubuntu.
6. **NetworkPolicies** in place of the internal Docker networks (`<project>_models`, `_backend`).
7. **Kubernetes Secrets** for the seven secret files and the local CA.
8. **Bundle and installer:** the bundle gains the k3s binary and its air-gap images, Helm and
   the chart, the registry image, the NVIDIA packages and a copy tool for the registry. The
   installer installs k3s offline, fills the registry and runs `helm install`; upgrade and
   rollback become `helm upgrade` / `helm rollback` plus the database backup; installs are
   kept apart by namespaces instead of Compose project names. Signing and the verifier stay as
   they are.

## Options considered

| Option | For | Against | Extra memory |
|---|---|---|---|
| **A. Stay on Compose** (chosen) | Works now and is proven offline (install, upgrade, rollback, 0 outbound attempts); one install fits twice in this laptop's memory; fewer parts to ship and secure | The Docker-socket shortcut and the published services' internet access stay; no Kubernetes features | none |
| **B. k3s in WSL2** | No reinstall; tries the charts and driver early | Runs beside Docker Desktop, which is still needed to build images; needs systemd in WSL; WSL2 GPU access works differently from native Linux, and this laptop has no NVIDIA GPU anyway; not the shape any site would run | k3s server about 1.6 GB measured, 2 GB minimum (k3s docs), plus the registry: free memory during a test install would fall from about 5.1 to about 3.4 GiB |
| **C. k3s on native Linux** | The real target; no Docker Desktop VM; GPU path as planned | Half a day for the dual-boot switch, then most of Phase 6 rebuilt; still CPU only here | the same 1.6 to 2 GB for k3s, less the Docker Desktop VM |

## Consequences

We give up, for now: Kubernetes restarts and probes, NetworkPolicies, GPU scheduling through the
device plugin, and Helm's upgrade history. These known limits stay open (`known-limits.md`):

- Docker only; no k3s setup.
- The control plane has full control of Docker (the socket).
- The four published services can still reach the internet.
- vLLM is untested without a GPU, and the bundle has no vLLM image.
- The zero-outbound test watches only from inside Docker Desktop's VM.

## What carries over to k3s

Almost all of the logic. The **gateway** is unchanged (OpenAI API, keys, rate limits, routing by
polling). The **control plane** keeps its reconcile loop, database and API: only the driver
behind its interface changes, as Step 2.6 designed. **Rollouts and the eval gate** keep each
version as its own deployment with weights in our hands. **Evals**, the **audit hash chain**,
users and roles, and **monitoring discovery** do not change. **Secrets are already files**,
which is how Kubernetes Secrets are mounted. **Bundle signing** and the verifier carry over as
they are; the installer's checks, backup and live-check approach carry over, while its Compose
calls are replaced.

## When to revisit

Any one of these:

1. **A machine with an NVIDIA GPU** is used for offserve (vLLM and GPU scheduling become real).
2. **More than one node**: models must run on a second machine.
3. **A site requires Kubernetes**, or only allows software that installs onto its cluster.
