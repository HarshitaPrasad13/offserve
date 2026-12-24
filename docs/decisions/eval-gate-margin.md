# Decision record: the eval gate lets a new version score up to 10 points lower

**Status:** accepted, 2026-12-22 (chosen from measured scores in Phase 4, step 2; used from
Phase 4, step 5).
**Revisit:** when the golden dataset grows, or when a release must never fall below a fixed level.

## Context

Before a new model version gets any real chat, a rollout scores it on the **golden dataset**:
40 fixed questions whose answers a program can check (short facts, sums, yes/no, JSON), asked
at temperature 0. Each question is worth 2.5 points. The **eval gate** compares the new score
with the score of the version now serving, and refuses the new version if it is clearly worse.

The question is how much worse is "clearly worse". Measured on this laptop:

| Version | File | Score |
|---|---|---|
| `qwen3-0.6b-gguf:1` | Q8_0 (8 bits per number) | 55.0 (22 of 40), the same twice |
| `qwen3-0.6b-gguf:2` | Q4_K_M (about 4 bits) | 47.5 (19 of 40): misses 3 questions version 1 gets right |
| `qwen3-0.6b-gguf:3` | Q2_K (about 2 bits) | 12.5 (5 of 40): 17 questions version 1 passes fail |

Version 2 is the usual trade (smaller, slightly worse) that a site would accept. Version 3 is
broken. The gate must let the first through and stop the second.

## Options considered

| Margin | Version 2 (47.5) | Version 3 (12.5) | Problem |
|---|---|---|---|
| 0 (never worse) | refused | refused | Blocks every quantized version, even good ones |
| 2 points | refused | refused | Fails a version for losing a single question (2.5 points) |
| **10 points** (chosen) | passes (pass mark 45.0) | refused | Allows losing up to 4 of 40 questions |
| 25 points | passes | refused | Would also pass a version that loses 10 questions |

Also considered: comparing with a fixed reference score instead of the version now serving
(stops slow drift, but a site's first model sets a bar that later better models are measured
against forever), and a statistical test (40 questions are too few for one to say much).

## Decision

**Pass mark = the serving version's latest score on the same dataset version, minus 10 points.**
The new version passes at or above the pass mark. The margin is the control plane setting
`CONTROLPLANE_EVAL_GATE_MARGIN`. A rollout from a version with no score is refused, so the
baseline is never guessed. A failure ends the rollout in `failed_eval` with both scores in the
reason, for example:

```
qwen3-0.6b-gguf:3 scored 12.5 on general v1, below the pass mark 45.0 (qwen3-0.6b-gguf:1 scored 55.0, margin 10)
```

## Consequences

- Version 2 passes and version 3 is refused, as measured in the live check of Phase 4, step 5.
- **The baseline can drift down:** each release is compared with the one before, so several
  releases that each lose up to 10 points can add up ([known-limits.md](../known-limits.md)).
- The gate measures only what the 40 questions ask. It is a floor against broken versions, not
  proof that a version is as good. The canary that follows watches errors and speed on real
  chats.
- In the Compose stack, `CONTROLPLANE_EVAL_GATE_MARGIN` is not passed through from `.env` yet,
  so changing it means editing `deploy/compose/compose.yaml`.
