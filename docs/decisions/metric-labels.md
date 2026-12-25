# Decision record: few, fixed labels on every number

**Status:** accepted, 2026-12-22 (Phase 3, step 4), kept in every later step.
**Revisit:** when one model must serve several versions side by side for a long time.

## Context

offserve's gateway and control plane publish numbers for Prometheus (requests, errors, times,
tokens, deployments). In Prometheus a number can carry **labels**: extra names such as
`team="demo"`. Every different combination of label values is stored as its own series, with its
own memory and disk.

Two risks come with labels:

- **Size.** A label filled from something a user types (a model name that does not exist, a
  path) or from something unique (a request ID) makes a new series for every value. Prometheus
  then grows without limit.
- **Privacy.** A label is copied into Prometheus, Grafana and every backup of them. Prompts,
  answers, keys or IDs must never end up there.

## Options considered

| Option | For | Against |
|---|---|---|
| No labels at all | Smallest | Cannot tell which team or model is slow or failing |
| Labels for everything useful (team, model, version, status code, path) | Most detail | Grows with every version, path and status; user-typed text becomes a label |
| **A short fixed list, with fixed fallback values** (chosen) | Small and private; still answers "which team, which model" | Less detail: no version, no status code |

## Decision

1. The gateway's request numbers carry exactly two labels: **`team`** and **`model`**.
2. `team` is the team of a valid API key, or `none`.
3. `model` is a model the gateway knows; an unknown name becomes `other`, and no model at all is
   `none`. Text a user types never becomes a label value unless it is a real model's name.
4. The deployment and rollout numbers carry **`model`** and **`state`** only (for rollouts,
   `stable` or `canary`, never a version number).
5. Label values never contain prompts, answers, keys, key prefixes, request IDs, paths or
   status codes. The kind of error goes into the number's name instead
   (`gateway_client_errors_total` for 4xx, `gateway_server_errors_total` for 5xx).
6. A new number or label is added only with agreed rules that say why.

The build plan asked for a `version` label on the gateway's numbers (step 4.5). It was replaced
by the `state` label, which is all a rollout needs to compare the old and new version.

## Consequences

- The number of series stays small and known in advance: teams × models × a few states.
- Prometheus and Grafana hold no user text and no secrets.
- Outside a rollout, the numbers cannot tell two versions of one model apart, for example during
  a traffic split set by hand. `platform traffic show` and the model servers' own logs are the
  way to look then.
- Every later step was checked against these rules (time between tokens, the retry counter,
  the draining state).
