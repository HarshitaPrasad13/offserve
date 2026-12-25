# Benchmarks (CPU only)

How fast offserve answers on one laptop, measured by `bench/run.sh`. **CPU only, no GPU:**
every number here comes from an Intel i5 laptop without an NVIDIA GPU. Numbers for a GPU will
come from the [GPU runbook](gpu-runbook.md) once it has been run; until then there are none.

## What was measured

The model is `qwen3-0.6b-gguf`, a small (0.6 billion parameter) open model, in three versions.
They differ only in *quantization*, which means how many bits each number in the model is
stored with (fewer bits: a smaller file, usually a little less accurate):

| Version | File | Size | Eval score (`general` v1) |
| --- | --- | --- | --- |
| 1 | `Qwen3-0.6B-Q8_0.gguf` (8-bit) | 609.8 MB | 55.0 |
| 2 | `Qwen3-0.6B-Q4_K_M.gguf` (about 4-bit) | 378.3 MB | 47.5 |
| 3 | `Qwen3-0.6B-Q2_K.gguf` (about 2-bit) | 282.5 MB | 12.5 |

Each version is measured on its own (only one is loaded at a time) by the llama.cpp model server
(`ghcr.io/ggml-org/llama.cpp:server-b11977`), in two ways:

- **gateway**: through offserve's gateway, as an app would call it: HTTPS, API key check, rate
  limit, routing.
- **direct**: straight to the model server, over plain HTTP, skipping the gateway.

The difference between the two is what the gateway costs. Both are measured from the same small
client container on offserve's internal model network, so the network path is the same.

Each measurement sends **16 chats** with 1, 2, 4, 8 or 16 **parallel users** (each user sends
its next chat as soon as the last one is answered), and is **repeated 3 times**. The chats use 8
fixed prompts (`bench/prompts.jsonl`), each twice, with temperature 0 (no randomness),
"thinking" off and at most 128 tokens per answer. Before each version, 2 warm-up chats per way
are sent and not counted.

**The words in the tables:**

| Word | Meaning |
| --- | --- |
| Token | A piece of a word; the model writes one at a time. |
| TTFT | Time to first token: from sending the chat to the first piece of the answer. |
| TBT | Time between tokens: the gap between two pieces of a streamed answer. |
| Latency | The time for the whole answer. |
| p50 / p95 | Half / 95% of the chats were at least this fast (nearest-rank method: always a time that was really measured). |
| Tokens/s per request | How fast one answer was written once it started: (tokens - 1) / time from first to last token. Median of all chats. |
| Throughput | Tokens written per second by all users together: all tokens / all time. |
| Spread | The lowest and highest value among the 3 repeats: how much the laptop varied. |
| OK / failed | Chats that got a whole answer / chats that did not. |

## The machine and the software

- **CPU:** 11th Gen Intel Core i5-1155G7 @ 2.50 GHz, 4 cores, 8 threads. No NVIDIA GPU.
- **Memory:** 7.63 GiB usable by Linux (WSL2 on Windows, of 16 GB in the laptop), plus 2 GiB swap.
- **Software:** Ubuntu on WSL2, kernel 6.18.58.1-microsoft-standard-WSL2, Docker 29.10.2.
- **Model server:** llama.cpp `server-b11977`, CPU: 4 *slots* (4 chats are written at once;
  more wait in its queue), a 2,048-token context, and a prompt cache of at most 512 MiB
  (`--cache-ram 512`, offserve's setting since commit `9114329`).
- **offserve:** commit `9114329`, with no uncommitted changes.
- **When:** 2026-12-24, 13:29 to 14:27 UTC.

## Results

All **1,440 chats succeeded** (720 through the gateway, 720 direct, 0 failed).

What the tables below say, in short:

- **One user:** about 30 / 39 / 35 tokens/s per answer through the gateway for versions
  1 / 2 / 3 (31 / 42 / 38 direct); throughput 27.5 / 36.9 / 31.5 tokens/s. The smaller version 3
  is not faster than version 2 on this CPU, and its answers are much worse (eval score 12.5).
- **More users, more throughput, up to 4:** throughput through the gateway rises to
  52.7 / 58.1 / 49.1 tokens/s at 4 users, while each single answer gets slower (12 to 18
  tokens/s).
- **Past 4 users, only waiting grows:** throughput stays between 35.0 and 60.4 tokens/s at 8 and
  16 users, but the median time to first token jumps from under 0.45 s to 4.0 to 17.1 s,
  because llama.cpp writes only 4 answers at once and the others wait in its queue.
- **The gateway's cost:** with one user the gateway adds 27 / 45 / 13 ms to the median time to
  first token (versions 1 / 2 / 3): HTTPS, a new connection, the key check and routing. For the
  whole answer, the gateway-minus-direct differences at 1 and 2 users (from -0.25 s to +0.31 s)
  are inside the spread of the repeats. In 3 of the 15 pairs the gateway's median latency was
  higher than direct beyond the spread: version 1 at 4 users (+1.01 s) and 16 users (+1.68 s),
  and version 2 at 16 users (+6.27 s). The first full run (below) had no such pair; the cause
  was not investigated.
- **Memory:** the model container's peak was 851 / 1,119 / 950 MiB, and the lowest free memory of
  the whole run was 4,653 MiB.

The tables are copied unchanged from the run's report. Raw data, one line per chat:
[`benchmarks/data/bench-20261224-132946.jsonl`](benchmarks/data/bench-20261224-132946.jsonl)
(3.1 MiB); the report itself:
[`benchmarks/data/bench-20261224-132946.md`](benchmarks/data/bench-20261224-132946.md).

## The tables

### Version 1 (Qwen3-0.6B-Q8_0.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 74.6 | 345.3 | 30.4 | 56.5 | 2.99 | 5.16 | 30.1 | 27.5 | 2.96-2.99 | 25.5-29.3 |
| direct | 1 | 48 / 0 | 47.7 | 295.9 | 29.8 | 52.7 | 3.01 | 4.73 | 31.1 | 28.7 | 2.84-3.13 | 28.1-29.5 |
| gateway | 2 | 48 / 0 | 105.2 | 308.2 | 40.7 | 67.7 | 3.84 | 6.41 | 22.3 | 40.3 | 3.76-3.84 | 40.1-40.8 |
| direct | 2 | 48 / 0 | 143.0 | 370.4 | 40.8 | 67.2 | 4.09 | 6.34 | 22.1 | 40.1 | 3.81-4.09 | 39.1-41.0 |
| gateway | 4 | 48 / 0 | 264.9 | 440.1 | 59.3 | 99.3 | 6.38 | 9.45 | 15.1 | 52.7 | 5.47-6.38 | 52.0-53.3 |
| direct | 4 | 48 / 0 | 252.9 | 500.8 | 58.7 | 94.6 | 5.37 | 9.01 | 15.2 | 55.0 | 5.23-5.37 | 54.9-55.1 |
| gateway | 8 | 48 / 0 | 5184.4 | 8228.4 | 60.6 | 105.7 | 10.75 | 16.91 | 14.7 | 52.1 | 9.65-11.04 | 49.4-54.2 |
| direct | 8 | 48 / 0 | 5341.1 | 8427.9 | 59.3 | 98.8 | 10.42 | 16.21 | 15.3 | 54.6 | 9.49-10.48 | 54.0-55.3 |
| gateway | 16 | 48 / 0 | 9461.2 | 21464.4 | 60.3 | 102.3 | 16.03 | 24.69 | 14.7 | 55.2 | 15.08-16.03 | 53.3-57.7 |
| direct | 16 | 48 / 0 | 8842.3 | 20451.5 | 59.7 | 93.5 | 14.35 | 25.06 | 15.4 | 55.3 | 11.96-14.61 | 52.6-57.2 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +26.9 | -0.01 |
| 2 | -37.7 | -0.25 |
| 4 | +12.0 | +1.01 |
| 8 | -156.8 | +0.33 |
| 16 | +618.9 | +1.68 |

### Version 2 (Qwen3-0.6B-Q4_K_M.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 111.9 | 216.7 | 23.1 | 42.4 | 2.15 | 3.88 | 39.4 | 36.9 | 1.92-2.20 | 35.7-39.3 |
| direct | 1 | 48 / 0 | 66.8 | 179.6 | 21.8 | 36.2 | 1.85 | 3.36 | 41.7 | 40.4 | 1.83-2.06 | 39.9-40.8 |
| gateway | 2 | 48 / 0 | 138.1 | 255.0 | 34.5 | 61.9 | 3.08 | 5.61 | 26.1 | 48.1 | 2.80-3.12 | 47.2-49.7 |
| direct | 2 | 48 / 0 | 137.1 | 285.1 | 35.0 | 62.2 | 3.16 | 5.52 | 25.7 | 48.3 | 2.86-3.40 | 46.9-50.3 |
| gateway | 4 | 48 / 0 | 195.3 | 327.1 | 52.1 | 115.0 | 4.86 | 8.84 | 16.8 | 58.1 | 4.05-5.80 | 52.7-65.3 |
| direct | 4 | 48 / 0 | 191.5 | 321.5 | 49.5 | 86.7 | 4.13 | 8.50 | 18.0 | 61.8 | 3.86-4.43 | 54.3-66.6 |
| gateway | 8 | 48 / 0 | 4408.0 | 9400.2 | 54.1 | 152.0 | 9.33 | 20.73 | 15.8 | 50.7 | 8.32-9.90 | 40.0-64.4 |
| direct | 8 | 48 / 0 | 4042.5 | 7527.1 | 51.6 | 110.4 | 8.94 | 13.51 | 17.2 | 60.4 | 7.44-10.09 | 57.9-63.3 |
| gateway | 16 | 48 / 0 | 10339.7 | 22596.8 | 55.0 | 183.5 | 16.33 | 28.90 | 15.7 | 49.4 | 13.85-18.23 | 42.2-55.0 |
| direct | 16 | 48 / 0 | 4822.4 | 19322.8 | 52.7 | 174.8 | 10.06 | 30.57 | 16.1 | 49.2 | 9.61-13.61 | 36.4-61.2 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +45.1 | +0.31 |
| 2 | +1.1 | -0.09 |
| 4 | +3.8 | +0.72 |
| 8 | +365.5 | +0.39 |
| 16 | +5517.3 | +6.27 |

### Version 3 (Qwen3-0.6B-Q2_K.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 182.1 | 370.2 | 23.8 | 58.4 | 3.53 | 5.56 | 35.4 | 31.5 | 3.18-3.75 | 29.5-34.8 |
| direct | 1 | 48 / 0 | 168.7 | 278.7 | 23.3 | 54.1 | 3.34 | 5.20 | 37.6 | 32.0 | 3.15-3.77 | 26.1-36.6 |
| gateway | 2 | 48 / 0 | 235.9 | 408.4 | 37.6 | 73.1 | 5.40 | 7.46 | 24.3 | 42.7 | 5.27-5.75 | 41.2-45.0 |
| direct | 2 | 48 / 0 | 209.8 | 504.8 | 37.0 | 65.3 | 5.35 | 6.36 | 24.4 | 45.1 | 5.21-5.44 | 43.9-46.1 |
| gateway | 4 | 48 / 0 | 422.7 | 2780.1 | 64.6 | 124.1 | 9.38 | 13.60 | 13.4 | 49.1 | 8.68-9.93 | 44.5-52.0 |
| direct | 4 | 48 / 0 | 445.8 | 2018.3 | 66.3 | 215.0 | 9.82 | 16.05 | 12.3 | 41.2 | 8.83-11.34 | 36.0-55.5 |
| gateway | 8 | 48 / 0 | 9149.2 | 18834.7 | 69.1 | 181.0 | 18.49 | 33.91 | 12.3 | 41.3 | 15.14-22.61 | 32.5-51.5 |
| direct | 8 | 48 / 0 | 9510.6 | 23093.0 | 66.9 | 272.2 | 17.25 | 41.91 | 13.0 | 37.2 | 14.65-31.47 | 28.9-49.6 |
| gateway | 16 | 48 / 0 | 17069.0 | 40921.5 | 70.1 | 178.7 | 26.75 | 47.30 | 12.2 | 42.0 | 18.89-29.20 | 37.8-52.2 |
| direct | 16 | 48 / 0 | 16666.1 | 43175.3 | 80.3 | 228.9 | 27.68 | 59.16 | 10.0 | 35.0 | 24.97-28.20 | 30.2-41.0 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +13.4 | +0.18 |
| 2 | +26.2 | +0.05 |
| 4 | -23.1 | -0.44 |
| 8 | -361.3 | +1.23 |
| 16 | +402.9 | -0.93 |

### Memory

Container = the model container's peak in `docker stats`, sampled about once a second while it ran. Docker leaves out only the file cache Linux has not used lately, so this counts llama.cpp's own memory plus the recently used part of the model file (which llama.cpp maps into memory); it grows with load. Available = MemAvailable in /proc/meminfo (all of WSL2): the whole machine's view.

| Version | Container peak | Available before deploy | Available, loaded and idle | Available, lowest during the run |
| --- | --- | --- | --- | --- |
| 1 | 850.6 MiB | 5855 MiB | 5506 MiB | 4966 MiB |
| 2 | 1119.2 MiB | 5850 MiB | 5338 MiB | 4653 MiB |
| 3 | 950.3 MiB | 5750 MiB | 5393 MiB | 4796 MiB |

**The prompt cache.** llama.cpp keeps earlier prompt states in memory (its *prompt cache*).
When a slot starts a new chat, the slot's previous prompt state is saved there; a later chat
whose prompt starts the same way (the same system prompt, the next turn of a conversation, a
repeated question, as with this benchmark's 8 prompts) reloads it instead of reading the prompt
again, so its first token comes sooner. offserve limits it to 512 MiB per model; when it is
full, the oldest saved prompt is dropped.

**Before the cache limit.** The first full run
([`bench-20261224-110555.md`](benchmarks/data/bench-20261224-110555.md), commit `aca34e5`)
used llama.cpp's default limit of 8,192 MiB. Its memory, compared with this run:

| Version | Container peak, default cache | Container peak, 512 MiB cache | Lowest free memory, default cache | Lowest free memory, 512 MiB cache |
| --- | --- | --- | --- | --- |
| 1 | 1,156.1 MiB | 850.6 MiB | 4,768 MiB | 4,966 MiB |
| 2 | 2,980.9 MiB | 1,119.2 MiB | 3,070 MiB | 4,653 MiB |
| 3 | 4,011.0 MiB | 950.3 MiB | 2,195 MiB | 4,796 MiB |

Its speed numbers are not used here: the cache size and the laptop's state both differ between
the runs. See [known limits](known-limits.md).

## How to run it

Needs the stack up (`./dev.sh up`), an admin login (`platform login`) and at least 1.5 GiB of
free memory. It changes which model versions are deployed while it runs, and puts back the ones
that were ready before.

```bash
bench/run.sh                     # the full run above: about 60 minutes
bench/run.sh --repeats 1         # a quick check: about 20 minutes
bench/run.sh --versions 2 --users 1,4 --repeats 1   # one version, two user counts
bench/run.sh --help              # all options
```

It writes `reports/bench-<UTC time>.jsonl` (one line per chat) and `reports/bench-<UTC time>.md`
(the tables). The `reports/` folder is not kept in git; the run above was copied to
`docs/benchmarks/data/`.

What it does, in order:

1. Checks the login and the versions, makes one API key for the team `bench` (and the team, the
   first time), and undeploys any ready version of the model.
2. For each version: checks that at least 1.5 GiB of memory is free (otherwise it stops with
   `stopped: only X GiB free (need 1.5 GiB)`), deploys it, waits until the gateway really serves
   it (up to 30 s), sends the warm-up chats, then the measurements, checking memory again
   before each number of users, and undeploys it.
3. At the end, and also after an error or Ctrl-C: revokes the key, undeploys what it deployed,
   deploys again the versions that were ready before, and writes the report.

The API key goes to the client only on its standard input: it is never printed, written to a
file or put on a command line. The raw data holds only the prompt ids and the measurements, never
a prompt's text, an answer or a key.

Earlier runs are not used for the tables. The first quick run found the gateway bug "502 after a
streamed answer" (fixed in commit `aca34e5`), and the first full run found the prompt cache's
memory growth (bounded in commit `9114329`); see the [change log](change-log.md).
