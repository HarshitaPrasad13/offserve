# Decision records

Each record is one big choice: what was decided, the other options, why, and what it costs.
They are short on purpose. Read the one that answers your "why did you do it this way?".

| Record | The choice in one line |
|---|---|
| [k3s.md](k3s.md) | Run on Docker Compose; the move to Kubernetes (k3s) waits for a GPU machine, more machines or a site that needs it |
| [cpu-llamacpp.md](cpu-llamacpp.md) | On a laptop with no NVIDIA GPU, GGUF models run on the CPU with llama.cpp; vLLM stays for GPUs |
| [metric-labels.md](metric-labels.md) | Every number carries only `team` and `model` (or `model` and `state`), never user text, IDs or secrets |
| [eval-gate-margin.md](eval-gate-margin.md) | A new version may score up to 10 points below the one it replaces, chosen from measured scores |
| [bundle-signing.md](bundle-signing.md) | One cosign key signs the bundle's file list; a standalone script checks it offline |
