# Outline: refusing a bad model before anyone talks to it

**Working title:** "Eval-gated canary rollouts on a laptop CPU"
**For:** ML platform and MLOps engineers.
**Length:** about 1,500 words, one state diagram (pending → evaluating → canary → finishing →
complete, with failed_eval and rolled_back).

## 1. Why models need a different rollout (hook)

- A new model version can be "healthy" (answers 200, fast) and still be wrong. Error rates and
  latency do not see quality. A quantized model is the everyday case: smaller and faster, but
  how much worse?

## 2. The three versions

- Qwen3-0.6B at 8 bits (Q8_0), about 4 bits (Q4_K_M) and about 2 bits (Q2_K).
- A golden dataset: 40 questions a program can check (facts, sums, yes/no, JSON), temperature 0.
  Scores 55.0, 47.5 and 12.5, the first one the same on two runs (`docs/inventory.md`).

## 3. Choosing the margin from real numbers

- Pass mark = the serving version's score minus a margin. 0 or 2 points would refuse the
  usable 4-bit version for losing one question; 10 points lets it pass and refuses the broken
  one ([decisions/eval-gate-margin.md](../decisions/eval-gate-margin.md)).
- The catch: compared with the previous version each time, the baseline can drift down.

## 4. After the gate: watching the canary

- 10% of chats, then 50%, then 100%, each step after a time and a minimum number of canary chats.
- The gateway counts chats, server errors and times separately for `stable` and `canary`
  (labels kept to `model` and `state`, [decisions/metric-labels.md](../decisions/metric-labels.md)).
- Automatic rollback on more errors, a crash, or a much slower canary, with the numbers in the
  reason line.

## 5. The bug: a speed check that rolled back a good version

- In the live check, one slow chat out of 14 made the good version look twice as slow, and it
  was rolled back.
- The fix: roll back only if the canary's p95 is both over 1.5 times the old version's **and**
  at least 0.25 s slower, with a more precise p95 estimate. Lesson: with few samples, p95 is
  close to the single slowest request.

## 6. Testing failure without a broken model

- A "fake engine": a tiny server that answers from a table and fails every 5th chat, refused
  unless a setting turns it on. Result: "auto rollback: canary error rate 16.7% (1/6) vs stable
  0.0% (0/46)". Killing the canary container: rolled back 11 s later.

## 7. Limits to state

- On one CPU, both versions share 4 cores during a rollout, so the speed check is rough.
- The gate measures only what 40 questions ask. No GPU results yet.

## Evidence to link

Change log: "Evals: score a model version on a golden dataset", "Canary rollouts and rollback",
"Eval gate and automatic rollback"; `evals/general/v1.jsonl`.
