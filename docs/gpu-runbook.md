# GPU runbook: benchmarks and a rollout on a rented GPU

> **UNTESTED. Nothing on this page has been run yet.** Every time and cost below is a plan or
> an estimate, not a measurement. offserve has never served a model on a GPU: its vLLM path is
> written and unit-tested, but this laptop has no NVIDIA GPU (see
> [known-limits.md](known-limits.md)). When this runbook has been run, its results go into
> [benchmarks.md](benchmarks.md) and this banner is replaced with the date and the machine.

This page is the plan for the one GPU session of the project: rent a machine with a large NVIDIA
GPU for a few hours, install offserve on it from the signed bundle, measure vLLM, run one canary
rollout on the GPU, copy the results home and delete the machine. Everything that can be done at
home is done first, so that the paid hours are spent only on measuring.

## What it should show

1. **vLLM in full precision against 4-bit**, the same model (Qwen3-0.6B) in BF16 (16-bit
   numbers, the model as published) and in a 4-bit copy (smaller and usually faster, slightly
   worse answers). Measured through offserve's gateway and directly, as on the laptop.
2. **A bigger model**, Qwen3-8B in BF16 and in 4-bit (AWQ), so the numbers are not only for a
   toy model.
3. **A canary rollout with the speed check on**, with both versions on the GPU at once. On the
   laptop both versions shared 4 CPU cores, so the speed check could only be tried roughly.
4. **The llama.cpp numbers on the rented machine's CPU**, as a bridge to the laptop's numbers.
   offserve runs llama.cpp on the CPU only, so this is not a GPU number.

## Expected time and cost

The rental price comes from public price lists of October 2026, not from a quote: an RTX 4090
(24 GB) rented for **$0.33 to $0.89 per GPU-hour, median about $0.49**
([amcompute](https://www.amcompute.com/gpu-cloud-prices/rtx-4090),
[GetDeploying](https://getdeploying.com/reference/cloud-gpu/nvidia-rtx-4090)). Those cheapest
offers are often containers (“pods”) in which Docker cannot run; offserve needs a **full virtual
machine** with root and Docker, which can cost more. Check the price on the day.

| Part | Where | Planned time | Why that long |
| --- | --- | --- | --- |
| Code changes listed under "Before renting" | home | half a day | each needs agreed rules and tests first |
| Build and sign the bundle | home | about 10 min | the build took about 6 min on the laptop |
| Start the machine, check the GPU and Docker | rented | 15 min | |
| Copy the bundle there (2.8 GB) | rented | 8 to 40 min | 2.8 GB takes about 37 min at 10 Mbit/s upload, 8 min at 50 Mbit/s |
| Verify and install | rented | 15 min | estimate; the verifier unpacks 2.8 GB first |
| Download the vLLM image and the models | rented | 15 to 30 min | about 30 GB in all, at data-centre speed |
| Evals and benchmarks of 5 versions | rented | 60 to 90 min | the laptop took about 60 min for 3 versions; a GPU should be faster |
| Canary rollout with the speed check | rented | 15 min | |
| Zero-outbound test (optional, see below) | rented | 10 min | its length is fixed |
| Copy the results home, delete the machine | rented | 10 min | |

**Planned rental: about 4 hours; stop at 6 hours whatever happens.** At $0.33 to $0.89 per hour
that is about **$1.30 to $3.60** for 4 hours, and at most about **$5.40** for 6 hours, plus the
disk (about 100 GB, usually a few cents an hour). The first time vLLM runs under offserve,
something may fail; that is why the plan leaves 2 hours spare.

## Before renting (at home, no GPU needed)

These are gaps found while writing this page. Each one changes how offserve behaves, so each
needs its rules agreed and its tests written first (see `CLAUDE.md`), then a commit, before the
bundle is built.

1. **Settings from `.env`.** The fit check's GPU memory (`CONTROLPLANE_GPU_MEMORY_GB`, 4 by
   default) and the other control plane settings in [phase-2.md](phase-2.md) cannot be set from
   `.env` today: the Compose file passes only a fixed list of settings to the control plane.
   On a 24 GB GPU the fit check would still count 4 GB and refuse the 8B model. The Compose
   file must pass `CONTROLPLANE_GPU_MEMORY_GB` (and the other sizing settings) through from `.env`.
2. **The benchmark script for vLLM.** `bench/run.sh` is written for `qwen3-0.6b-gguf` on
   llama.cpp: the model name is fixed, it reads the slot count from llama.cpp's `/props` page
   (vLLM has none), it calls the model server directly on port 8080 (vLLM listens on 8000), and
   it measures memory with `docker stats` (that does not include GPU memory). It needs a
   `--model` option, no slot count for vLLM, the right port per engine, and GPU memory sampled
   with `nvidia-smi` once a second, and a `--gpu-share` option for its deploys.
3. **Choose the 4-bit copy of Qwen3-0.6B.** offserve registers a Hugging Face folder
   (`config.json` and `.safetensors` files) for vLLM and reads its `quantization_config`, so an
   AWQ or GPTQ 4-bit copy works. Pick one with a clear licence, write down its repository, commit
   and size, and get it approved before downloading. Qwen publishes `Qwen/Qwen3-8B-AWQ` for the
   8B model; check it is still there and its size.
4. **Rehearse the steps below on the laptop** with `CONTROLPLANE_GPU_MEMORY_GB` set and a fake
   engine, so the commands are known to be right. Only the vLLM container itself cannot be
   tried here.

Then build and sign the bundle as in [signing.md](signing.md), and write down the bundle's
SHA-256, the key fingerprint and the verifier's SHA-256.

## What to rent

- **GPU:** one NVIDIA GPU with 24 GB (an RTX 4090, an L4 or an A10 is enough).
- **Machine:** a full virtual machine with root access, Ubuntu 24.04 (it has Python 3.12 for
  the CLI), at least 32 GB of memory, 8 CPU cores and 100 GB of disk.
- **Software:** the NVIDIA driver, Docker with Compose v2 and the NVIDIA Container Toolkit
  (many GPU images come with all three; check before paying).
- **Access:** SSH with a key. Do not open any other port to the internet.

## On the rented machine

All commands run on the rented machine unless they say "at home". Replace `GPU_HOST` with its
address.

**1. Check the machine** (15 min):

```bash
nvidia-smi                                   # the GPU, its memory and the driver
docker compose version                       # Compose v2
python3.12 --version
df -h ~ && free -g
```

**2. Copy the bundle and its verifier** (at home):

```bash
scp ~/offserve-bundles/offserve-1.0.0.tar ~/offserve-bundles/offserve-1.0.0.verify.sh GPU_HOST:
```

**3. Verify and install.** Check the verifier's SHA-256 against the one you wrote down, then:

```bash
sha256sum offserve-1.0.0.verify.sh
bash offserve-1.0.0.verify.sh --install ~/offserve offserve-1.0.0.tar
```

The installer asks for the first admin's name and password. Choose a new password for this
machine only; it is deleted with the machine.

**4. Tell the fit check about the GPU** (needs change 1 above): in `~/offserve/.env` set
`CONTROLPLANE_GPU_MEMORY_GB=24` (or the GPU's size), then `cd ~/offserve && ./dev.sh up`.

**5. Download the vLLM image and the models.** This machine has internet, unlike a real site;
the downloads are the only internet use. Each must be approved before the session (name,
version, size), as for every download in this project.

```bash
docker pull vllm/vllm-openai:v0.33.0
uv tool run --from 'huggingface_hub[cli]' huggingface-cli download Qwen/Qwen3-0.6B --local-dir ~/offserve/models/qwen3-0.6b-bf16
uv tool run --from 'huggingface_hub[cli]' huggingface-cli download Qwen/Qwen3-8B --local-dir ~/offserve/models/qwen3-8b-bf16
uv tool run --from 'huggingface_hub[cli]' huggingface-cli download Qwen/Qwen3-8B-AWQ --local-dir ~/offserve/models/qwen3-8b-awq
# and the approved 4-bit copy of Qwen3-0.6B into ~/offserve/models/qwen3-0.6b-4bit
chmod -R a+rX ~/offserve/models
```

(`uv` is not part of the bundle; install it or use `pip install huggingface_hub` in a virtual
environment.) Write down each folder's commit, as `docs/inventory.md` does for the laptop's
files.

**6. Register, deploy and score.** Use the CLI as the installer printed it at the end
(`platform` below):

```bash
platform login
platform model add qwen3-0.6b-bf16 --name qwen3-0.6b --version 1 --license apache-2.0
platform model add qwen3-0.6b-4bit --name qwen3-0.6b --version 2
platform model add qwen3-8b-bf16 --name qwen3-8b --version 1 --license apache-2.0
platform model add qwen3-8b-awq --name qwen3-8b --version 2

platform deploy qwen3-0.6b:1 --gpu-share 0.4 --wait
platform eval run qwen3-0.6b:1
platform eval show qwen3-0.6b:1
```

**7. Benchmark each version**, one at a time (needs change 2 above):

```bash
bench/run.sh --model qwen3-0.6b --versions 1,2
bench/run.sh --model qwen3-8b --versions 1,2
bench/run.sh --model qwen3-0.6b-gguf --versions 1
```

Expected GPU memory, from the fit check's own formula (weights + memory for the conversation,
the *KV cache*, + 0.5 GB extra; 1 GB = 1024³ bytes): Qwen3-8B in BF16 has 8.2 billion
parameters, so about 16.4 billion bytes (15.3 GB) of weights, plus about 0.3 GB of KV cache for
2,048 tokens, plus 0.5 GB: about 16.1 GB, or 0.67 of a 24 GB GPU. Only 0.23 of the 0.9 limit
(5.5 GB) is then left, too little for the 4-bit 8B copy with its own KV cache and 0.5 GB extra,
so the two 8B versions are measured one at a time and the rollout uses the small model. The
benchmark script must therefore take a `--gpu-share` too (change 2). Check these figures with
the real file sizes before renting.

**8. A canary rollout with the speed check**, both versions on the GPU. Keep chats running in
the background (for example `bench/run.sh` in another window, or `examples/chat.py` in a loop),
because each step needs at least `--min-requests` canary chats:

```bash
platform deploy qwen3-0.6b:2 --gpu-share 0.4 --wait     # 0.4 + 0.4 stays under the 0.9 limit
platform rollout qwen3-0.6b:2 --canary 10 --then 50 --step-time 2m --wait
platform rollout status qwen3-0.6b
```

Version 2 is deployed first because a rollout deploys a version that is not yet running with
the default share (0.6), and 0.4 + 0.6 is over the 0.9 limit. The rollout scores version 2
itself (the eval gate) before it gets any chats. Write down every state it passes, its reason
lines and the SPEED column.

**9. Zero-outbound test (optional).** `tests/e2e/zero-outbound.sh` was written for Docker
Desktop: its watcher reads the connection table inside Docker Desktop's virtual machine. On a
plain Linux server it has never been tried, and may need changes. Run it only if time is left.

**10. Copy the results home and delete the machine** (at home):

```bash
scp -r GPU_HOST:offserve/reports/ ~/gpu-run-results/
```

Then delete the machine in the provider's console, check that it is gone and that billing has
stopped, and delete its SSH key from the provider. The admin password chosen in step 3 dies with
the machine.

## Afterwards

- Check the raw data for keys, passwords and user names, as for the laptop run, before it goes
  into `docs/benchmarks/data/`.
- Add the GPU tables to [benchmarks.md](benchmarks.md) with the machine (GPU, driver, vLLM
  image, CPU, memory), the date, the price paid and the hours used.
- Replace the "UNTESTED" banner on this page with what was run and what was changed.
- Update [known-limits.md](known-limits.md): the vLLM and GPU lines say what is now tested.
