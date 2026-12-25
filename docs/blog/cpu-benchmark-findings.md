# Outline: what an honest benchmark on a laptop found

**Working title:** "Benchmarking a 0.6B model on a laptop found two bugs before any user did"
**For:** engineers who serve models, and anyone who publishes benchmark numbers.
**Length:** about 1,800 words, two small tables.

## 1. Why benchmark a toy model on a laptop (hook)

- The first question about any gateway: how much slower does it make things? The answer needs
  the same chats sent through the gateway and directly, alternating, with repeats.
- The rules set before measuring: report the spread between repeats, not the best run; say the
  hardware; never estimate.

## 2. How it was measured

- `bench/run.sh`: 1, 2, 4, 8 and 16 users, 3 repeats of 16 chats each, 128-token answers,
  temperature 0, streamed. Time to first token, time between tokens, whole answer, throughput;
  container memory once a second. The client runs in a locked-down throwaway container.

## 3. Finding 1: chats failing with 502 right after a stream

- The first short run: some chats failed with 502. A temporary instrumented copy of the gateway
  logged the exact exception: 7 of 7 were `RemoteProtocolError: Server disconnected without
  sending a response`, on reused connections.
- Not idle expiry (42 tries around the 5 s keep-alive timeout, 0 failures). The cause: llama.cpp
  answers a streamed chat with `Keep-Alive: timeout=5, max=100` and then closes the connection
  anyway; the next chat that reused it failed.
- The fix: `Connection: close` for streamed chats, plus at most one retry, only when no byte of
  an answer has arrived. Retries are counted (`gateway_upstream_retries_total`, label `model`).
  Reproduction: 9 of 144 failed before, 0 of 144 after.
- The trade-off to state: a retried chat can make the model server do the work twice.

## 4. Finding 2: a model of 0.6 GB using 4 GiB

- The first full run: one model container reached 4,011 MiB, and free memory fell to 2,195 MiB.
- The cause: llama.cpp's prompt cache (`--cache-ram`, default 8,192 MiB: more than the laptop
  has). It saves earlier prompts so repeated ones start faster.
- The fix: start llama.cpp with `--cache-ram 512`, and count those 512 MiB in the deploy's fit
  check, so two versions still fit during a rollout. Measured: 283 MiB idle, at most 832 MiB,
  then level; llama.cpp drops the oldest entry (about 17 MiB each).
- Re-run: peaks of 851 / 1,119 / 950 MiB instead of 1,156 / 2,981 / 4,011 MiB.

## 5. What the numbers say

- One user: about 30 to 39 tokens/s per answer; the gateway adds 13 to 45 ms to the first token
  (HTTPS, key check, routing).
- Past 4 users only the waiting grows: llama.cpp writes 4 answers at once.
- Honest odd result: in 3 of 15 pairs the gateway was slower than direct beyond the spread in
  the re-run, and in none in the first run. Not explained yet; say so.

## 6. Lessons

- Benchmarks are tests: both bugs would have reached users.
- Measure first, then fix, then measure again, and keep both runs.

## Evidence to link

[benchmarks.md](../benchmarks.md) and its raw data in `docs/benchmarks/data/`; change log:
"Streamed chats no longer fail with 502 …" and "llama.cpp's prompt cache is bounded …".
