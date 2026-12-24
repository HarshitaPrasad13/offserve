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
- **Model server:** llama.cpp `server-b11977`, CPU, with its defaults: 4 *slots* (4 chats are
  written at once; more wait in its queue) and a 2,048-token context.
- **offserve:** commit `aca34e5` (the gateway with the fix for "502 after a streamed answer"),
  plus the then uncommitted benchmark files themselves, which is why the report says "with
  uncommitted changes".
- **When:** 2026-12-24, 11:05 to 12:00 UTC, laptop plugged in and left alone.

## Results

All **1,440 chats succeeded** (720 through the gateway, 720 direct, 0 failed).

What the tables below say, in short:

- **One user:** version 1 writes about 30 tokens/s per answer (throughput 28.4 tokens/s through
  the gateway), version 2 about 41 (38.6), version 3 about 38 (35.7). The smaller version 3 is
  not faster than version 2 on this CPU, and its answers are much worse (eval score 12.5).
- **More users, more throughput, up to 4:** throughput rises to 55.9 / 58.0 / 48.4 tokens/s at
  4 users (versions 1 / 2 / 3), while each single answer gets slower (13 to 16 tokens/s).
- **Past 4 users, only waiting grows:** throughput stays between 45.3 and 56.3 tokens/s at 8 and 16
  users, but the median time to first token jumps from under 0.4 s to 4 to 11.5 s, because
  llama.cpp writes only 4 answers at once and the others wait in its queue.
- **The gateway's cost:** with one user the gateway adds 44 / 46 / 12 ms to the median time to
  first token (versions 1 / 2 / 3): HTTPS, a new connection, the key check and routing. For the
  whole answer, the gateway-minus-direct differences (from -2.96 s to +1.03 s) are inside the
  spread of the repeats, so on this laptop they cannot be told apart from noise.
- **Memory:** the model container's peak grew to 1,156 / 2,981 / 4,011 MiB, much more than the
  model files. The cause is llama.cpp's prompt cache (see "Memory" below); the lowest free
  memory of the whole run was 2,195 MiB.

The tables are copied unchanged from the run's report. Raw data, one line per chat:
[`benchmarks/data/bench-20261224-110555.jsonl`](benchmarks/data/bench-20261224-110555.jsonl)
(3.1 MiB); the report itself:
[`benchmarks/data/bench-20261224-110555.md`](benchmarks/data/bench-20261224-110555.md).

## The tables

### Version 1 (Qwen3-0.6B-Q8_0.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 92.0 | 356.4 | 29.1 | 55.1 | 2.97 | 5.00 | 30.6 | 28.4 | 2.52-3.03 | 27.1-29.6 |
| direct | 1 | 48 / 0 | 48.0 | 320.2 | 29.8 | 56.3 | 3.31 | 4.86 | 30.2 | 28.3 | 2.60-3.31 | 26.9-29.7 |
| gateway | 2 | 48 / 0 | 122.9 | 373.4 | 39.2 | 69.1 | 4.16 | 6.55 | 22.7 | 41.2 | 3.37-4.23 | 39.7-43.4 |
| direct | 2 | 48 / 0 | 124.3 | 324.7 | 39.7 | 64.6 | 3.97 | 6.34 | 23.5 | 42.0 | 3.69-4.14 | 39.9-44.1 |
| gateway | 4 | 48 / 0 | 187.6 | 519.8 | 56.9 | 94.8 | 5.83 | 9.14 | 15.8 | 55.9 | 5.09-5.95 | 54.1-58.9 |
| direct | 4 | 48 / 0 | 277.8 | 416.4 | 57.1 | 93.6 | 5.68 | 9.06 | 15.7 | 56.0 | 5.17-5.70 | 53.1-58.2 |
| gateway | 8 | 48 / 0 | 5686.4 | 8700.9 | 59.2 | 95.8 | 10.29 | 16.17 | 15.3 | 55.0 | 8.77-10.92 | 54.3-55.5 |
| direct | 8 | 48 / 0 | 5323.2 | 8733.6 | 59.6 | 98.0 | 9.62 | 15.17 | 15.2 | 54.5 | 9.03-11.36 | 51.7-56.0 |
| gateway | 16 | 48 / 0 | 8460.8 | 20159.7 | 60.7 | 102.5 | 15.13 | 25.05 | 14.9 | 55.5 | 12.69-15.72 | 52.3-58.7 |
| direct | 16 | 48 / 0 | 9182.8 | 21002.7 | 59.9 | 99.1 | 14.09 | 25.62 | 15.0 | 54.9 | 11.55-14.23 | 53.1-56.4 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +43.9 | -0.33 |
| 2 | -1.4 | +0.20 |
| 4 | -90.2 | +0.15 |
| 8 | +363.2 | +0.67 |
| 16 | -721.9 | +1.03 |

### Version 2 (Qwen3-0.6B-Q4_K_M.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 116.3 | 230.1 | 22.3 | 38.3 | 1.95 | 3.64 | 40.6 | 38.6 | 1.90-1.97 | 37.6-39.8 |
| direct | 1 | 48 / 0 | 69.9 | 226.5 | 22.0 | 39.7 | 1.99 | 3.54 | 41.3 | 38.8 | 1.94-1.99 | 38.1-39.7 |
| gateway | 2 | 48 / 0 | 157.6 | 310.0 | 34.6 | 65.1 | 3.28 | 5.76 | 25.8 | 47.2 | 2.99-3.29 | 46.0-48.7 |
| direct | 2 | 48 / 0 | 135.0 | 262.1 | 34.7 | 56.2 | 3.07 | 5.42 | 26.2 | 48.7 | 2.92-3.08 | 48.0-49.9 |
| gateway | 4 | 48 / 0 | 230.8 | 324.5 | 54.8 | 107.4 | 5.21 | 8.95 | 16.0 | 58.0 | 4.55-5.55 | 55.7-62.9 |
| direct | 4 | 48 / 0 | 227.9 | 442.0 | 54.9 | 103.2 | 4.80 | 9.50 | 16.2 | 57.4 | 4.48-4.80 | 55.1-59.1 |
| gateway | 8 | 48 / 0 | 4002.4 | 7664.6 | 55.9 | 114.2 | 9.09 | 14.81 | 15.5 | 56.3 | 8.42-9.09 | 53.7-58.2 |
| direct | 8 | 48 / 0 | 4331.4 | 8677.1 | 58.4 | 110.7 | 9.33 | 14.32 | 15.5 | 54.6 | 8.90-9.33 | 51.9-56.3 |
| gateway | 16 | 48 / 0 | 7223.2 | 17625.3 | 56.3 | 113.1 | 12.30 | 23.43 | 15.6 | 55.1 | 11.48-12.30 | 54.6-55.5 |
| direct | 16 | 48 / 0 | 7498.9 | 19879.6 | 59.2 | 118.0 | 12.51 | 26.28 | 14.6 | 52.8 | 11.30-12.89 | 51.4-55.1 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +46.4 | -0.04 |
| 2 | +22.6 | +0.21 |
| 4 | +2.8 | +0.41 |
| 8 | -329.0 | -0.24 |
| 16 | -275.7 | -0.21 |

### Version 3 (Qwen3-0.6B-Q2_K.gguf)

| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) | TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) | Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gateway | 1 | 48 / 0 | 186.3 | 301.8 | 23.2 | 45.0 | 3.44 | 3.82 | 38.3 | 35.7 | 3.35-3.46 | 35.1-36.8 |
| direct | 1 | 48 / 0 | 174.7 | 306.4 | 23.1 | 45.1 | 3.33 | 4.08 | 38.4 | 35.8 | 3.28-3.48 | 34.7-37.0 |
| gateway | 2 | 48 / 0 | 242.9 | 424.7 | 40.8 | 76.1 | 6.06 | 6.86 | 21.5 | 40.6 | 5.85-6.10 | 39.9-41.0 |
| direct | 2 | 48 / 0 | 250.5 | 757.1 | 40.4 | 74.2 | 5.97 | 7.03 | 21.8 | 40.6 | 5.86-6.01 | 39.6-41.8 |
| gateway | 4 | 48 / 0 | 386.1 | 1012.9 | 67.4 | 122.9 | 9.99 | 11.00 | 13.1 | 48.4 | 9.72-10.32 | 47.5-49.0 |
| direct | 4 | 48 / 0 | 342.3 | 694.2 | 67.4 | 132.3 | 9.95 | 11.46 | 13.0 | 47.6 | 9.58-10.96 | 46.1-50.1 |
| gateway | 8 | 48 / 0 | 9318.7 | 11057.1 | 66.7 | 125.4 | 17.16 | 21.01 | 12.9 | 47.8 | 13.91-17.81 | 46.9-48.7 |
| direct | 8 | 48 / 0 | 9266.0 | 13075.3 | 68.0 | 142.4 | 17.30 | 23.67 | 12.2 | 45.4 | 14.70-18.93 | 43.2-50.0 |
| gateway | 16 | 48 / 0 | 11497.4 | 31612.2 | 69.3 | 122.9 | 21.48 | 38.34 | 12.7 | 46.8 | 21.24-21.48 | 46.3-47.3 |
| direct | 16 | 48 / 0 | 11478.8 | 35371.7 | 71.9 | 139.2 | 24.44 | 39.43 | 12.4 | 45.3 | 21.11-24.45 | 42.7-48.2 |

Gateway minus direct (p50):

| Users | TTFT extra (ms) | Latency extra (s) |
| --- | --- | --- |
| 1 | +11.6 | +0.11 |
| 2 | -7.7 | +0.09 |
| 4 | +43.9 | +0.04 |
| 8 | +52.7 | -0.14 |
| 16 | +18.5 | -2.96 |

### Memory

Container = the model container's peak in `docker stats`, sampled about once a second while it ran. Docker leaves out only the file cache Linux has not used lately, so this counts llama.cpp's own memory plus the recently used part of the model file (which llama.cpp maps into memory); it grows with load. Available = MemAvailable in /proc/meminfo (all of WSL2): the whole machine's view.

| Version | Container peak | Available before deploy | Available, loaded and idle | Available, lowest during the run |
| --- | --- | --- | --- | --- |
| 1 | 1156.1 MiB | 5874 MiB | 5562 MiB | 4768 MiB |
| 2 | 2980.9 MiB | 5923 MiB | 5416 MiB | 3070 MiB |
| 3 | 4011.0 MiB | 6034 MiB | 5658 MiB | 2195 MiB |

**Why the container memory grows.** llama.cpp keeps a *prompt cache* in memory (its
`--cache-ram` setting, 8,192 MiB at most by default), so that a prompt it has seen can be
answered sooner. Checked by hand after the run, with 48 chats at 4 users on version 1: the
server's own memory grew from 280 to 572 MiB with the default, and stayed at 283 to 294 MiB with
`--cache-ram 0`. offserve starts llama.cpp with the default, so the numbers above are measured
with the cache on, and repeated prompts may have been answered faster because of it. See
[known limits](known-limits.md).

## How to run it

Needs the stack up (`./dev.sh up`), an admin login (`platform login`) and at least 1.5 GiB of
free memory. It changes which model versions are deployed while it runs, and puts back the ones
that were ready before.

```bash
bench/run.sh                     # the full run above: about 55 minutes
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

An earlier quick run (`--repeats 1`, 2026-12-24 10:44 UTC, also 0 failures) is not used here.
Before it, the first quick run found the gateway bug "502 after a streamed answer", fixed in
commit `aca34e5`; see the [change log](change-log.md).
