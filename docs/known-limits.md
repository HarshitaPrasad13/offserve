# Known limits (Phase 2)

- **Docker only.** The stack runs with Docker Compose on one machine; there is no k3s setup yet (Phase 6).
- **The control plane has full control of Docker.** It starts model containers through the Docker socket (`/var/run/docker.sock`), which can do anything Docker can. This is a development shortcut; the Kubernetes driver replaces it in Phase 6.
- **Undeploying cuts off answers in progress.** The model container is stopped at once. Waiting for running answers to finish (draining) comes with safe rollouts in Phase 4.
- **The route list has no password.** The gateway reads `/internal/routes` from the control plane without a token. It holds only model names and internal addresses, and the control plane's port is published only on `127.0.0.1`. Phase 5 adds proper access control.
- **One temporary admin token.** Anyone with `ADMIN_TOKEN` can manage every key and model. Every registered model is recorded as added by `admin`. Roles and named users come in Phase 5.
- **The fit check uses settings, not the real GPU.** GPU memory is a setting (4 GB by default). It does not read the GPU itself, and it does not know about programs outside offserve that use GPU memory.
- **Images are never downloaded.** Each engine image must be loaded once with `docker pull` before a deploy that uses it; otherwise the deploy fails with that command in the reason.
- **Rate limits live in one gateway process.** Token buckets are kept in memory, so the gateway runs exactly one worker. Two gateway copies would each allow the full limit (double the rate), and a restart resets the buckets.
- **The gateway reads the control plane's key tables directly.** It is coupled to the `teams` and `api_keys` schema (read-only user).
- **Teams cannot be renamed or deleted yet.** Only their rate limit can be changed.
- **Changes reach the gateway after a short delay.** Keys are refreshed every 5 seconds (a revoked key keeps working for up to 5 seconds), and the model list every 2 seconds.
- **Secrets are in `.env` and environment variables.** Phase 5 moves them to secret files.
- **No HTTPS.** Traffic is plain HTTP (Phase 5).
- **The gateway log has more than the request lines.** Each request gets exactly one JSON access line, but the log also has a few plain-text start-up lines from the web server, one line every 2 seconds when the gateway asks for the model list (about 1,800 lines an hour, even when idle), and a second line for every chat that reaches a model. None of them contain prompts, answers or keys.
- **CLI errors have an extra prefix.** The CLI prints `error: request failed (<status>): <message>`, for example `error: request failed (409): qwen3-0.6b:1 is already registered`. The Phase 2 rules quote only `error: <message>`; the message itself is the same.
- **Two different hashes are both labelled `sha256`.** In `platform model add` and `model show`, the `sha256:` line is one hash for the whole model (the SHA-256 of a `sha256sum`-style list of its files). The hashes under `files:` are each file's own SHA-256, which is what `sha256sum <file>` prints. For a single `.gguf` file the two differ, which can look like a damaged file.
- **A crash shows up in `platform status` a few seconds late.** The deployment loop runs every 5 seconds, so after a crash `platform status` can still say `ready` for a few seconds while the gateway already answers 503. On a CPU laptop, `restarting` was first seen 4 to 8 seconds after a `docker kill`.
