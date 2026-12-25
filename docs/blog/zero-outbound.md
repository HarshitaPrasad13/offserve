# Outline: proving an LLM stack never phones home

**Working title:** "Zero outbound attempts: how to prove a self-hosted LLM stack keeps its data in"
**For:** engineers who deploy software into restricted networks, and security reviewers.
**Length:** about 1,500 words, one diagram.

## 1. The promise and why "we blocked it" is not proof (hook)

- Air-gapped customers ask one question first: does anything try to get out?
- Blocking the network hides the answer: a program that phones home just fails quietly, and you
  never learn it tried. The test must run **with the internet available** and watch.

## 2. Where to watch from

- With Docker Desktop, containers run inside a small virtual machine. Everything leaving any
  container passes that machine's kernel.
- The kernel's connection-tracking table lists every connection, including attempts that never
  got an answer (they stay listed for 30 to 120 s). Reading it once a second misses none.
- Name lookups are the first step of almost every phone-home. Docker answers the stack's own
  names itself and forwards the rest, so the watcher also reads the DNS questions leaving the VM.
- The watcher blocks nothing, stores only time, address, port and protocol (and for lookups
  only the name and type), and is removed at the end.

## 3. Proving the watcher is not blind

- A watcher that sees nothing passes every test. Two deliberate probes during the run: a TCP
  connection to 192.0.2.1 (an address reserved to reach nobody, RFC 5737) and a lookup of
  `zero-outbound-probe.example` (reserved, RFC 2606). Missing either fails the test as "watcher
  blind".

## 4. Use every feature while watching

- Chats (streamed and not), a deploy and undeploy, an eval, a rollout that the eval gate
  refuses, Prometheus and Grafana reads, the audit check, the offline image scan.

## 5. Results

- `0 outbound attempts from 8 containers in 10 minutes`, both probes seen: on the dev stack on
  2026-12-23, and on a fresh install of the signed 1.0.0-rc.7 bundle on 2026-12-24
  (change log: "Zero-outbound test (Phase 6, step 1)" and "Live check of the installer with the
  signed rc.6 and rc.7").
- What made this pass in the first place: model containers on an internal Docker network with
  no route out, and every image pinned and loaded from the bundle.

## 6. What it does not prove (be honest)

- A forwarded lookup cannot be tied to one container: Docker makes it on the container's behalf.
- It watches containers only, not programs on the host, and only for the time it runs: something
  that phones home once a day would be missed.
- The four services with a published port still have a normal network; the test shows they do
  not try, not that they cannot ([known-limits.md](../known-limits.md)).

## Evidence to link

`tests/e2e/zero-outbound.sh`, `tests/e2e/zero_outbound.py`, the offline check in CI
(`tests/e2e/zero-outbound-config.sh`), and the two change-log entries above.
