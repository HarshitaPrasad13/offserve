# Inventory (CPU-only setup)

What was downloaded and measured while checking Phase 1 and Phase 2 on a laptop without an
NVIDIA GPU (2026-12-22). Details of every step are in `docs/phase-1-and-2-verification.md`.

**Hardware for every number below:** laptop with an Intel Core i5-1155G7 (4 cores, 8 threads),
Intel Iris Xe graphics (no NVIDIA GPU), 16 GB RAM. Everything ran inside Ubuntu on WSL2
(Docker 29.10.2), which can use **7.6 GiB** of that memory plus 2 GiB swap.

## Downloaded files

### Docker images

| Image (name:tag) | Size on disk | Download size | Used for |
| --- | --- | --- | --- |
| `ghcr.io/ggml-org/llama.cpp:server-b11977` | 1.2 GB | 309 MB | Runs GGUF models on the CPU |
| `postgres:17.11-bookworm` | 626 MB | 156 MB | The platform's database; also the throwaway test database |
| `python:3.12.16-slim-bookworm` | 188 MB | 45 MB | Base of the gateway and control plane images; the Docker tests |
| `prom/prometheus:v3.17.0` | 401 MB | 113 MB | Prometheus: collects the platform's numbers (Phase 3) |
| `grafana/grafana:13.4.0` | 2.02 GB | 493 MB | Grafana: dashboards over Prometheus's numbers (Phase 3) |

Built on this machine by `./dev.sh up` (from the images above, plus `ghcr.io/astral-sh/uv:0.13.7`
which the build copies `uv` from): `offserve-gateway:latest` 394 MB, `offserve-controlplane:latest`
482 MB, `offserve-migrate:latest` 482 MB.

The vLLM image (`vllm/vllm-openai:v0.33.0`) was not downloaded: it needs an NVIDIA GPU.

### The image scanner (Phase 5 step 6)

Downloaded only by `./dev.sh scan --update-db` (2026-12-23); `./dev.sh scan` then runs offline.

| What | Size on disk | Download size | Used for |
| --- | --- | --- | --- |
| `aquasec/trivy:0.77.0`, pinned by digest `sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36` (amd64 image `sha256:2549d88efbca87517ad102cbd43e741624b5ecd04cb86fa17798774f5a80844c`) | 276 MB (275,502,242 bytes, as Docker reports it) | 67.0 MB | Trivy: scans images and git files for vulnerabilities and secrets |
| Vulnerability database `ghcr.io/aquasecurity/trivy-db:2`, in the volume `offserve_trivy-cache` | 1.8 GB (`trivy.db` is 1,965,441,024 bytes) | 154.7 MB (took 61 s) | Trivy's list of known vulnerabilities; refreshed by `--update-db` at most once a day |

`docker save` writes each image (up to about 2 GB for Grafana) to a private temporary folder for
the scan, deleted after each one. Measured on 2026-12-23: `./dev.sh scan --update-db` (database
already fresh, 8 images on this machine plus the git files) took 1 min 34 s; its JSON report was
25 MB.

### Model file

| File | Size | SHA-256 |
| --- | --- | --- |
| `~/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf` (from Hugging Face `Qwen/Qwen3-0.6B-GGUF`) | 639,446,688 bytes (609.8 MB as the CLI shows it) | `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031` |
| `~/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q4_K_M.gguf` (from Hugging Face `unsloth/Qwen3-0.6B-GGUF`, downloaded 2026-12-22 for Phase 4: version 2, the "good" new version) | 396,705,472 bytes (378.3 MiB) | `ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a` (matches the hash Hugging Face shows) |
| `~/models/qwen3-0.6b-gguf/Qwen3-0.6B-Q2_K.gguf` (from Hugging Face `unsloth/Qwen3-0.6B-GGUF`, downloaded 2026-12-22 for Phase 4: version 3, the "bad" new version) | 296,238,784 bytes (282.5 MiB) | `26d035ea15c4a2853e8d20ffc56a76f6164e17dbb6c9e532c5766700c404519d` (matches the hash Hugging Face shows) |

## The offline bundle (Phase 6 step 2)

Measured on 2026-12-23 with a trial bundle (`--allow-dirty`, all three models, Trivy included).
What goes in is listed in `bundle/inventory.toml`.

| What | Size in the bundle |
| --- | --- |
| `images/images.tar.gz`: postgres, prometheus, grafana, llama.cpp, python, gateway, controlplane, migrate (5.9 GB on disk) | 1,242.5 MB |
| The three model files (`qwen3-0.6b-gguf` versions 1, 2 and 3) | 1,332.4 MB |
| `trivy/trivy-db.tar.gz` (the 1.97 GB database) | 154.7 MB |
| `trivy/trivy-image.tar.gz` | 66.8 MB |
| `bin/platform` (the CLI as a zip app) and 15 wheels (2.4 MB) | 11.3 MB |
| Repository files at the commit (318 files) | 1.9 MB |
| **Whole bundle** | **2.8 GB (2,809,937,920 bytes)** |

Building it took 4 min 51 s (the secret scan of 9 images, then saving and compressing them).
The first real bundle, `offserve-1.0.0-rc.1.tar` (commit `da12d16`, not dirty), took 6 min 10 s and
is 2,810,030,080 bytes, SHA-256 `69dcfb040268d196b5b8df920c8073a0f390a781613721d3409b4ccc2b308e82`;
unpacked, its 345 files all pass `sha256sum -c MANIFEST`. That was before signing: signed on
2026-12-23 (Phase 6 step 3, key fingerprint `79cc736b…c7b9`), it is still 2,810,030,080 bytes (the
signature fits in the tar's end padding), SHA-256
`b41936650f7b6562d591dd1dfd4c220e8b376d0a38d00f8a02068e2c3fade7c1`. Its verifier,
`offserve-1.0.0-rc.1.verify.sh`, has SHA-256
`60b48f76ed11d5bd130fcf6f34ea09f74d3cd8320c0cc55cc6b2a7f6cfcd62bc` and checks the whole bundle in
19 s.
The CLI's wheels were downloaded once with `./dev.sh bundle --fetch-wheels` (15 files, 2.4 MB, from
files.pythonhosted.org) into `~/.cache/offserve-bundle/wheels/`.

## The v1.0.0 release (Phase 7)

The bundle given to sites for v1.0.0. A site checks the first two codes below through a separate
channel before trusting it (`docs/signing.md`).

| What | Value |
| --- | --- |
| Signing key fingerprint | `79cc736b58dfc384ed7db5df78ba3c3c2651b1955a8f3c3ea62cde57ee82c7b9` (the key made on 2026-12-23) |
| Verifier `offserve-1.0.0.verify.sh`, SHA-256 | `8fbeb125dfe300e867d374bbaa82559843a5a04452359e777237dc27736f5495` (the same as for rc.2 to rc.7: same key, same verifier program) |
| Bundle `offserve-1.0.0.tar`, signed, SHA-256 | `0940372f0d7b46ce0888f3b5af65f2e3e75b4ad383812f13ae2cc3c6a602fd5b` |
| Size (before and after signing) | 2,817,167,360 bytes (2.8 GB) |
| Before signing, SHA-256 | `03834a78da17c92c57f90c1236a0a526b56f38a81ccc8b5b42141d7f91714f31` |
| Built from | commit `f6ba89e` (tag `v1.0.0`), not dirty, on 2026-12-24, in 5 min 35 s |
| Files checked by the verifier | 393 |
| Trivy database inside | 2026-12-23 |
| Upgrade tested from | `offserve-1.0.0-rc.7.tar` (signed 2026-12-24) |

## Measured numbers

All on the hardware above, with the model deployed with the default `--max-model-len` 2048.
These come from a handful of requests, one at a time. They show the rough size of things, not a
benchmark.

| What | Measured | Hardware |
| --- | --- | --- |
| Memory WSL2 can use | 7.6 GiB + 2 GiB swap (of 16 GB in the laptop) | i5-1155G7 laptop, WSL2 |
| Model memory (real) | about 0.9 GB: 286 MiB for the program + 623 MiB for the model file, which llama.cpp reads in place (`docker stats` shows only the first part, about 285 MiB) | i5-1155G7, llama.cpp CPU |
| Model memory (fit check's estimate) | 1.3 GB (weights 0.6 + KV cache + overhead 0.5) | Calculated, not measured |
| Platform memory without the model | about 166 MiB: control plane 77 MiB, gateway 53 MiB, PostgreSQL 36 MiB | i5-1155G7, WSL2 |
| Whole WSL2 in use with everything running | 2.0 to 2.1 GiB used, 5.6 GiB still available | i5-1155G7, WSL2 |
| Prometheus memory (Phase 3 step 2) | about 35 MiB (cap 256 MiB), scraping only the gateway; its data volume about 21 kB after a few minutes | i5-1155G7, WSL2 |
| Whole WSL2 in use with Prometheus added | about 2.1 GiB used (2,178 MiB), 5.5 GiB still available, with the model deployed | i5-1155G7, WSL2 |
| Grafana memory (Phase 3 step 3) | about 257 MiB (cap 384 MiB), a few minutes after start, one dashboard; Prometheus was at 52 MiB at the same time | i5-1155G7, WSL2 |
| Whole WSL2 in use with Prometheus and Grafana added | about 2.4 GiB used (2,426 MiB), 5.3 GiB still available, with the model deployed | i5-1155G7, WSL2 |
| First `./dev.sh up` (builds images, needs internet) | 55 s | i5-1155G7, WSL2 |
| Later `./dev.sh up` | 15 s; the deployed model is answering 9 s later | i5-1155G7, WSL2 |
| Register the model (read and hash 610 MB) | 2.8 s | i5-1155G7, WSL2 |
| Deploy until `ready` (`--wait`) | 6 to 8 s (llama.cpp itself loads the model in about 1.3 s) | i5-1155G7, llama.cpp CPU |
| Writing speed, long answer | 26.5 tokens/s (1,024 tokens in 38.9 s, using about all 4 cores) | i5-1155G7, llama.cpp CPU, 4 threads |
| Writing speed, short answers | about 45 to 49 tokens/s (10 to 20 tokens, user's offline test) | i5-1155G7, llama.cpp CPU, 4 threads |
| Prompt reading speed | 188.7 tokens/s for a normal prompt; about 10 to 80 tokens/s for very short prompts | i5-1155G7, llama.cpp CPU, 4 threads |
| Short chat, start to finish | 0.31 s (19-token prompt, 10-token answer) | i5-1155G7, llama.cpp CPU |
| Revoked key refused by the gateway | 1.1 s after `platform keys revoke` | i5-1155G7, WSL2 |
| Crash noticed (`restarting` shown) | 3.8 to 7.6 s after `docker kill` | i5-1155G7, WSL2 |
| Wait before the 1st restart / 2nd restart | about 10 s / about 31 s (documented: 10 s / 30 s) | i5-1155G7, WSL2 |
| Crash to `ready` again (1st crash) | about 20 to 21 s | i5-1155G7, llama.cpp CPU |
| 3 crashes to `failed` | 65 s from the first kill | i5-1155G7, WSL2 |
| `failed` to `ready` with one `platform deploy --wait` | 7.3 s | i5-1155G7, llama.cpp CPU |
| Undeploy of a model started before Phase 4 (no `--metrics`) | `draining` for 64.7 s, then `stopped` with the 60 s limit reason (60 s limit + up to one 5 s loop pass) | i5-1155G7, WSL2 |
| Undeploy during a 500-token stream (Phase 4 step 1) | the stream finished whole (`[DONE]`) about 13 s after the undeploy; the container was stopped 1.7 s after the stream ended; a new chat 3.4 s after the undeploy got 404 | i5-1155G7, llama.cpp CPU |

## Eval scores (Phase 4 step 2)

Dataset `general` v1 (40 cases, `evals/general/v1.jsonl`), temperature 0, thinking off, 64
tokens per answer, one case at a time, straight to the model server. Each case is worth 2.5
points.

| Version | File | Score | Run time | Hardware |
| --- | --- | --- | --- | --- |
| `qwen3-0.6b-gguf:1` (baseline) | Q8_0 | general v1: 55.0 (22/40), twice, with the same answer to every case | 16 s, then 9 s | i5-1155G7, llama.cpp CPU |
| `qwen3-0.6b-gguf:2` | Q4_K_M | general v1: 47.5 (19/40); it misses `fact-05`, `fact-09` and `math-09`, which v1 gets right, and gets nothing right that v1 misses | 11 s | i5-1155G7, llama.cpp CPU |
| `qwen3-0.6b-gguf:3` | Q2_K | general v1: 12.5 (5/40); 17 cases that v1 passes fail | 22 s | i5-1155G7, llama.cpp CPU |
| Whole WSL2 in use with v1 and v2 both loaded | | about 2.9 GiB used (2,980 MiB), 4.7 GiB still available | | i5-1155G7, WSL2 |

Gate margin for Phase 4 step 5: **10 points** below the baseline. With v1 at 55.0 the pass mark
is 45.0, so v2 passes (47.5) and v3 fails (12.5). A 2-point margin would have failed v2 for
losing a single case (2.5 points).
