# Blog post outlines

Outlines for posts about the hardest problems solved in offserve. Each one lists the story, the
sections, and the measured evidence to quote, with where it comes from, so a post never claims
more than was measured.

| Outline | The problem |
|---|---|
| [zero-outbound.md](zero-outbound.md) | Proving that a running LLM stack never tries to reach the internet |
| [eval-gated-rollouts.md](eval-gated-rollouts.md) | Refusing a bad model version before any user sees it, and a speed check that was too jumpy |
| [cpu-benchmark-findings.md](cpu-benchmark-findings.md) | What an honest benchmark on a laptop found: a 502 bug and a 4 GiB prompt cache |

Other candidates, not outlined yet: a tamper-evident audit log in PostgreSQL (each entry
chained to the one before), and signing an offline bundle so a site can check it with no
internet ([decisions/bundle-signing.md](../decisions/bundle-signing.md)).

Rules for every post: numbers only as measured, with the hardware (one laptop, CPU only); no
GPU claims until [gpu-runbook.md](../gpu-runbook.md) has been run; no keys, passwords or real
names in examples.
