# Change log

A plain-English record of every change made to offserve: what was wanted, how things work now,
and which files changed. The newest entry is at the top. The rules for writing entries are in
`CLAUDE.md` at the root of the project.

---

## Release v1.0.0: the signed bundle, its live check and its codes

**Date and time:** 2026-12-25 19:38 IST

### What the user wanted
The user wanted to release offserve v1.0.0 (Phase 7, the last step): one signed offline bundle,
`offserve-1.0.0.tar`, that a site can trust and install with no internet. Before signing it, the
whole live check was to be rehearsed with a throwaway test key, nothing skipped (the
zero-outbound test and the scan included), so that a bundle that fails is never signed. Then the
user would sign the real bundle, run the install, upgrade from 1.0.0-rc.7, rollback and second
upgrade with Wi-Fi off, and the rest (zero-outbound, scan, uninstall, purge) would be run with
Wi-Fi on. The user's own install had to stay unchanged throughout. The codes a site needs (the
bundle's SHA-256, the verifier's SHA-256 and the key fingerprint) were to be written down, and
the temporary admin used for the check removed at the end.

### What changed
No program changed in this step; this entry records how v1.0.0 was checked and what was given
out. (The one change needed on the way, the live check's new options, has its own entry below.)

**The v1.0.0 bundle.** Built from commit `f6ba89e` (the commit tagged `v1.0.0`), signed by the
user with the offserve signing key:

| What | Value |
| --- | --- |
| Signing key fingerprint | `79cc736b58dfc384ed7db5df78ba3c3c2651b1955a8f3c3ea62cde57ee82c7b9` |
| Verifier `offserve-1.0.0.verify.sh`, SHA-256 | `8fbeb125dfe300e867d374bbaa82559843a5a04452359e777237dc27736f5495` |
| Bundle `offserve-1.0.0.tar`, signed, SHA-256 | `0940372f0d7b46ce0888f3b5af65f2e3e75b4ad383812f13ae2cc3c6a602fd5b` |
| Size | 2,817,167,360 bytes (2.8 GB); 393 files checked by the verifier |

The verifier's SHA-256 is the same as for rc.2 to rc.7, because the key and the verifier program
did not change. A site checks the fingerprint and the verifier's SHA-256 with us through a
separate channel (a phone call, paper), as `docs/signing.md` says.

**The rehearsal (Wi-Fi on, test key).** A test copy of 1.0.0 was built from the same commit and
signed with a throwaway key made with openssl in a temporary folder. The real verifier refused
it, as it must. The live check then ran through the real verifier and installer, with the real
script and `--wifi-on`, which skips only the "Wi-Fi must be off" check:

- install 1.0.0-rc.7 (the real signed bundle) as a separate test install (`offserve-t`), upgrade
  to the test 1.0.0, roll back, upgrade again: 60 of 60 checks passed, the two `.env` settings
  were kept each time;
- then the zero-outbound test (10 minutes: 0 outbound attempts from 8 containers),
  `./dev.sh scan` in the install folder, uninstall and purge: 32 of 32 passed.

An earlier practice run from the commit before had passed as well. Only after this did the test
key and test copies get deleted and the real bundle get built.

**Wi-Fi off (run by the user, 2026-12-25): 60 of 60 checks passed.** The rc.7 verifier checked
357 files and the 1.0.0 verifier 393, both signed by `79cc736b…c7b9`. The install of rc.7, a chat
with a new team's key, the upgrade to 1.0.0, the rollback to rc.7 (which waited for
`Ready again: qwen3-0.6b-gguf:1` before saying `Rolled back`) and the second upgrade all worked
with no internet. Users, the team, the key, the models, the audit chain and the `.env` settings
were kept each time, and the user's own install was unchanged.

**Wi-Fi on afterwards: 32 of 32 checks passed.** WSL had at least 4.63 GiB of memory free before
each deploy and before the zero-outbound test. The zero-outbound test saw both of its test probes
(so it was really watching) and **0 outbound attempts from 8 containers in 10 minutes**;
`./dev.sh scan` passed in the 1.0.0 install folder (the bug of rc.6 and rc.7 is gone). Uninstall
kept the data, purge removed every container, volume, network and the folder of `offserve-t`,
the images were kept, and the user's own install was unchanged at the end.

**Afterwards:** the temporary admin `claude-temp10` was disabled in the user's own install (a new
login with it is refused with 401), and its password file was deleted.

**A check that followed the old wording.** After the release notes were merged into `main`, CI
(GitHub's automatic checks) failed on the last check of the installer's offline test: it looked
for the words "same commit" in the known limit about the upgrade test, and the new wording says
instead that rc.7 and 1.0.0 come from different commits with no database change between them.
The check now looks for that limit by its title and for the sentence "no database migration
changed", so it still fails if the limit is removed. All 21 offline checks that CI runs pass.
The v1.0.0 tag and the bundle are not touched.

### Files changed
- `docs/inventory.md`: a "v1.0.0 release" section with the bundle's and the verifier's SHA-256, the key fingerprint, the size and the commit.
- `docs/known-limits.md`: the upgrade-test limit now names the v1.0.0 check (rc.7 to 1.0.0, no database change between them).
- `tests/e2e/install-config.sh`: its check of that limit follows the new wording.

---

## The installer's live check takes its versions and admin as options

**Date and time:** 2026-12-24 22:27 IST

### What the user wanted
Before building the real v1.0.0 bundle, the user wanted the installer's live check
(`tests/e2e/install-live.sh`, the test that installs a signed bundle, upgrades it, rolls it back
and removes it) to stop having the versions and the temporary admin written into it. Until now
they were fixed in the script as 1.0.0-rc.6, 1.0.0-rc.7 and `claude-temp8`, so every release meant
editing the test, and the rehearsal before signing had to run an edited copy. The user wanted to
give the version to install, the version to upgrade to and the admin each time, with today's
values shown only as an example in the help. This change goes into the commit that the v1.0.0
bundle is built from.

### Agreed rules
1. `tests/e2e/install-live.sh offline --from VERSION --to VERSION --admin NAME`: all three are required. If one is missing, it exits 2 with `error: offline needs --from, --to and --admin` plus the usage line, before any snapshot, install or report file. (you)
2. `tests/e2e/install-live.sh finish --admin NAME`: the to-version is not needed, because the script reads it from the test install (`.offserve-install.json`) before uninstalling. That version is used for the "images are still here" check. (suggestion: one less option that could disagree with the first part)
3. `--help` / `-h` prints the usage with today's values as examples only, `offline --from 1.0.0-rc.7 --to 1.0.0 --admin claude-temp10` and `finish --admin claude-temp10`, and exits 0. Nothing in the script uses them as defaults. (you)
4. A version that is not X.Y.Z or X.Y.Z-pre (SemVer) exits 2 with `error: --from must be a version like 1.0.0-rc.7`. The same goes for `--to`. An admin name that is not a plain name (letters, digits, `-`, `_`) exits 2. (suggestion: catches typos before a 15-minute run)
5. The existing early checks stay and now use the given values: the bundle or verifier is missing (`missing …/offserve-<from>.tar or its verifier`), or there is no `~/.offserve-test/<admin>.pw`. (suggestion)
6. An unknown option, a missing value or an extra word exits 2 with the usage line. (standard: common command-line conventions)
7. Every check, its output and the report are unchanged, except that they name the given versions and admin. (suggestion)
8. `--bundles DIR` (default `~/offserve-bundles`) is the folder holding the bundles and verifiers. (suggestion: the rehearsal can use test-signed copies kept apart from real bundles, through this same script)
9. `offline --wifi-on` skips only the Wi-Fi-off check. The first line says `REHEARSAL: Wi-Fi is not checked`, and the last line ends `(rehearsal, Wi-Fi on)`. (suggestion: `docs/signing.md` step 3 skips only that check, so rehearsals run the real script instead of an edited copy)
10. Tests: a new `tests/e2e/install-live-args-check.sh` checks rules 1 to 6, 8 and 9 offline, with no Docker and a stand-in `getent`. It is run in CI and shown failing before the change. (standard: CLAUDE.md)
11. The script's header, `docs/signing.md` (the rehearsal command) and one change-log entry show the new command lines. (suggestion)

### What changed
The live check is now told which bundles to use and which admin to log in as. Before:

```
tests/e2e/install-live.sh offline      # always rc.6 -> rc.7, always claude-temp8
tests/e2e/install-live.sh finish
```

Now (the values are only an example; `--help` shows them):

```
tests/e2e/install-live.sh offline --from 1.0.0-rc.7 --to 1.0.0 --admin claude-temp10
tests/e2e/install-live.sh finish --admin claude-temp10
```

There are no built-in versions: leaving one out stops at once with
`error: offline needs --from, --to and --admin` and the usage line, before anything is touched.
A mistyped version (`--from 1.0`) or an admin name with odd characters is refused the same way,
as is an option the script does not know. A variable called `OLD`, `NEW` or `ADMIN` in your
shell is never used.

Two options are for the rehearsal before signing (see `docs/signing.md`): `--bundles DIR` reads
the bundles from another folder (so test-signed copies stay away from the real ones), and
`--wifi-on` runs the offline part with Wi-Fi on. That skips only the "Wi-Fi must be off" check
and nothing else, and the output says so in its first line (`REHEARSAL: Wi-Fi is not checked`)
and its last line (`... (rehearsal, Wi-Fi on)`), so a rehearsal report can never pass for the
real Wi-Fi-off run.

The new offline test failed 63 of its 103 checks before the change (the other 40 are refusals
the old script already made, for other reasons) and passes all 103 after it.

**A fix to the new test after its first CI run.** In CI (GitHub's automatic checks on every push)
the test stopped at once with exit code 2 and printed nothing. It counts the report files the
script leaves in `reports/`, and in a fresh copy of the project that folder does not exist yet
(it is never committed), so its very first count failed and stopped the whole test. The test now
counts zero files when the folder is missing. The live-check script itself was not at fault: it
makes the folder when it needs it. Checked in a fresh copy of the project: 103 of 103 pass.

### Files changed
- `tests/e2e/install-live.sh`: takes `--from`, `--to`, `--admin`, `--bundles` and `--wifi-on` instead of fixed versions and admin; `finish` reads the installed version from the test install.
- `tests/e2e/install-live-args-check.sh`: new; offline test of the options and refusals (rules 1 to 6, 8 and 9). After the first CI run: it also works where `reports/` does not exist yet.
- `.github/workflows/ci.yaml`: runs the new test.
- `docs/signing.md`: the rehearsal step shows the command, with `--bundles` and `--wifi-on`.

---

## Settings in `.env` reach the control plane and the gateway, and upgrades keep them

**Date and time:** 2026-12-24 21:36 IST

### What the user wanted
While writing the GPU runbook it turned out that a site could not change most control plane
settings: the memory the deploy check counts with, the eval gate's margin, the prompt cache size,
the drain time. Setting them in `.env` (the settings file in the stack's folder) did nothing,
because the Compose file (the file that describes the services Docker starts) passed the control
plane only a fixed list. Changing them meant editing that Compose file, which every upgrade
replaces, so a site would lose its changes at each upgrade. The user wanted this fixed before the
v1.0.0 release: every setting a site may need can be set in `.env`, and an upgrade never loses
them. The user then asked for the same treatment of the gateway's settings in the same change,
for the same reason, with internal wiring kept fixed.

### Agreed rules
1. Bug fix: each of these settings, written in `.env` as `CONTROLPLANE_<NAME>=value`, reaches the control plane after the next `./dev.sh up`: `GPU_MEMORY_GB`, `CPU_MEMORY_GB`, `GPU_SHARE_LIMIT`, `DEFAULT_GPU_SHARE`, `DEFAULT_MAX_MODEL_LEN`, `GPU_OVERHEAD_GB`, `CPU_OVERHEAD_GB`, `LLAMACPP_CACHE_RAM_MB`, `EVAL_GATE_MARGIN`, `DRAIN_TIMEOUT_SECONDS`, `ALLOW_FAKE_ENGINE` (already works), `DEFAULT_BURST`, `DEFAULT_REFILL_PER_SECOND`. The test, with `CONTROLPLANE_CPU_MEMORY_GB=1`, expects the fit check to say 1 GB; it fails before and passes after. (you; suggestion for the last two: a team's default rate limit)
2. A setting missing from `.env`, or written with no value (`CONTROLPLANE_GPU_MEMORY_GB=`), keeps its default; defaults live only in the control plane, not repeated in the Compose file. (suggestion: one place to change a default)
3. These stay fixed and cannot be set from `.env`: the database address, tokens, network, install id, gateway address and CA file (internal wiring), the model folders (that is `MODELS_DIR`), the engine images (pinned, shipped in the bundle and scanned; another image would be none of these), and the deployment loop's interval (0 stops the loop; tests only). (suggestion)
4. `./dev.sh up` (and so the installer) warns about any other `CONTROLPLANE_*` line in `.env` (except `CONTROLPLANE_PORT`): `warning: .env: CONTROLPLANE_GPU_MEMORY is not a setting offserve reads; ignored`, and goes on. (suggestion: catches typos)
5. A wrong value (not a number, out of range): the control plane does not start, and `./dev.sh up` exits 1 as soon as it has stopped (instead of waiting up to 180 s for the timeout), printing `error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0`. The installer's start and an upgrade's start fail the same way, with the message, and the upgrade prints its rollback command as today. (suggestion)
6. The allowed ranges stay as they are today, and `docs/phase-2.md` gets a "range" column (memory over 0, shares over 0 and at most 1, margin 0 to 100, whole numbers where they are whole today). (suggestion)
7. An upgrade changes only the `OFFSERVE_VERSION` line of `.env`; every other line stays byte for byte, and the control plane uses the same values after the upgrade. A rollback restores the `.env` from before the upgrade. (you)
8. `./dev.sh init` and the installer write a new `.env` with a commented-out list of these settings and their defaults, so nothing changes until a line is uncommented. An existing `.env` is never rewritten. (suggestion: shows a site what it may set)
9. A changed value applies at the next `./dev.sh up`, which restarts the control plane; model containers already running keep their start options (the cache size) until deployed again. (standard: Compose recreates a service whose environment changed)
10. None of these settings is a secret; secrets stay files in `secrets/`, and no secret is in any container's environment. (you: Phase 5 rule)
11. Tests first, shown failing: pytest for rules 2, 5 and 6; a new `tests/e2e/settings-config.sh` (offline, in CI) using `docker compose config` for rules 1, 3 and 9 and stand-ins for rules 4, 5 and 8; `install-config.sh` for rule 7. (standard: CLAUDE.md)
12. Live check after the user's `./dev.sh up`: with `CONTROLPLANE_CPU_MEMORY_GB=1`, deploying `qwen3-0.6b-gguf:2` is refused naming 1 GB; with the line removed, it is as before; with `CONTROLPLANE_GPU_MEMORY_GB=0`, `./dev.sh up` stops with the rule 5 message. (suggestion)
13. `docs/phase-2.md` and `docs/install.md` say the settings go in `.env`; the known-limits line becomes "Fixed in Phase 7"; the README bullet is removed; the GPU runbook marks the to-do done; one change-log entry. (suggestion)

The user also asked (you) for rules 1 to 10 to apply to the gateway's settings, written as
`GATEWAY_<NAME>` in `.env`, with its internal wiring kept fixed as in rule 3. The gateway's
settings a site may change: `DEFAULT_MAX_TOKENS`, `MAX_TOKENS_CAP`, `MAX_BODY_BYTES`,
`CONNECT_TIMEOUT`, `READ_TIMEOUT`, `NOT_READY_RETRY_AFTER_SECONDS`, `ROUTES_REFRESH_SECONDS` and
`KEY_REFRESH_SECONDS`. Fixed: its database address, the control plane's address, the CA file and
the tokens. `GATEWAY_PORT` and `GATEWAY_LISTEN` are not warned about. As rule 6 keeps ranges as
they were, and the gateway's settings had none, they are only checked for the kind of value (a
whole number, or a number).

### What changed
**Settings now live in `.env`.** A new `.env` (from `./dev.sh init` or the installer) ends with
the list of everything a site may change, each line commented out (it starts with `#`, so it is
only a note) and showing its default:

```
# CONTROLPLANE_GPU_MEMORY_GB=4
# CONTROLPLANE_EVAL_GATE_MARGIN=10
# GATEWAY_MAX_BODY_BYTES=1048576
...
```

To change one, remove the `# ` and write the new value, then run `./dev.sh up`; the service is
restarted with it. An existing `.env` is not rewritten; the same list is in
`deploy/settings.env.example`, and `docs/phase-2.md` says what each setting means and allows.

**Mistakes are caught.** A wrong value stops `./dev.sh up` at once, instead of after a 3-minute
wait, with one line per wrong setting:

```
error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0
The control plane or the gateway did not start because of a setting in .env (allowed values: docs/phase-2.md). Fix it, then run ./dev.sh up again.
```

A name offserve does not read (a typo, or one of the fixed settings) gives
`warning: .env: CONTROLPLANE_GPU_MEMORY is not a setting offserve reads; ignored`, and the start
goes on.

**Upgrades keep them.** An upgrade only changes the version line of `.env`, so the settings stay,
and the new version uses them. A rollback puts back the `.env` from before the upgrade. The live
installer test (`tests/e2e/install-live.sh`, run before each release) now also writes two
settings before the upgrade and checks them after the upgrade, the rollback and the second
upgrade.

**Two older checks follow the new rule 2.** An empty value is no longer refused: the prompt cache
setting written as `CONTROLPLANE_LLAMACPP_CACHE_RAM_MB=` keeps its default 512, and the fake engine
switch arrives empty from Compose and stays off (its default).

**Checked live** on this laptop, as the temporary admin claude-temp10 (with its own login
folder, logged out afterwards):

- With `CONTROLPLANE_CPU_MEMORY_GB=1`, the control plane got the value, and deploying version 2
  was refused: `qwen3-0.6b-gguf:2 does not fit: needs 1.6 GB (...), but only 0 GB of the 1 GB CPU
  memory for models is free (qwen3-0.6b-gguf:1 uses 1.8 GB)`. Version 1 kept running.
- With the line removed, the budget was 4 GB again (a too-large deploy said "of the 4 GB CPU
  memory"), and nothing was deployed.
- With `CONTROLPLANE_GPU_MEMORY_GB=0`, `./dev.sh up` stopped after 11 s with exit code 1 and the
  line `error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0`; the running model was not
  touched.
- `.env` was then put back exactly as it was; the stack came up, version 1 was ready and the audit
  chain was intact (200 entries).

Before the fix, the new tests failed (all of the new checks in `settings-config.sh`, 41 of 82
new control plane tests, 20 of 36 new gateway tests, 2 installer checks); after it, they all
pass, as do the whole gateway (230), CLI (156) and control plane (509, 11 skipped) suites and
every offline check script.

### Files changed
- `deploy/settings.env.example`: new; the list of settings a site may change, each commented out with its default.
- `deploy/compose/compose.yaml`: passes each of those settings from `.env` to the control plane or the gateway, empty when `.env` leaves it out.
- `controlplane/src/controlplane/core/config.py`, `gateway/src/gateway/core/config.py`: the list of site settings, and an empty value keeps the default.
- `controlplane/src/controlplane/core/site_settings.py`, `gateway/src/gateway/core/site_settings.py`: new; turn a wrong value into one clear line naming the `.env` setting, and stop the start.
- `controlplane/src/controlplane/main.py`, `gateway/src/gateway/main.py`: read the settings that way at start.
- `dev.sh`: `init` adds the list to a new `.env`; `up` warns about unknown names and stops at once when a service refuses a value.
- `deploy/install/install.py`: a new install's `.env` gets the list (instead of the single fake-engine line).
- `cli/src/platform_cli/features/teams/commands.py`: the help of `teams create` says the default limits can be changed in `.env`.
- `.env.example`: points to the list of settings.
- `controlplane/tests/core/test_site_settings.py`, `gateway/tests/core/test_site_settings.py`: new; tests for rules 2, 5, 6, 8 and 10.
- `controlplane/tests/features/deployments/test_prompt_cache.py`: an empty value is no longer expected to be refused (rule 2).
- `tests/e2e/settings-config.sh`: new; offline checks for rules 1 to 5, 8, 9, 10 and 13.
- `tests/e2e/install-config.sh`: the installer's new `.env`, the upgrade's change to it, and the rollback (rules 7 and 8).
- `tests/e2e/install-live.sh`: the live upgrade test keeps and uses two settings (rule 7).
- `tests/e2e/rollouts-config.sh`: the fake engine switch may arrive empty from Compose (rule 2).
- `.github/workflows/ci.yaml`: runs the new check.
- `docs/phase-2.md`: the settings tables, with ranges, for the control plane and the gateway, and how to change them.
- `docs/install.md`: a "Settings" section for sites.
- `docs/known-limits.md`: the limit is marked fixed; a new line says the gateway's settings have no range checks.
- `docs/gpu-runbook.md`, `docs/decisions/eval-gate-margin.md`, `README.md`: no longer say the settings cannot be changed.

---

## offserve's code is under the Apache License 2.0

**Date and time:** 2026-12-24 20:27 IST

### What the user wanted
The repository had no licence, so nobody else could know whether they may use, copy or change
offserve's code. Before the v1.0.0 release, the user wanted it put under the Apache License 2.0,
with the copyright line "Harshita Prasad, 2026", and the README to say so.

No rules list was needed: a licence file and a README section change nothing about how offserve
behaves.

### What changed
The project now has a `LICENSE` file with the Apache License 2.0 (a common open-source licence:
anyone may use, change and share the code, also commercially, if they keep the licence and the
copyright notice, and say what they changed). The text is the official one, copied unchanged
from the copy Ubuntu ships; only the copyright line at the end is filled in:
`Copyright 2026 Harshita Prasad`. The README has a new last section, "Licence", which says
this, and that the models, llama.cpp, vLLM and the other images offserve runs keep their own
licences.

### Files changed
- `LICENSE`: new; the Apache License 2.0 with the copyright line filled in.
- `README.md`: the new "Licence" section.

---

## The reader's documents: README, GPU runbook, demo, blog outlines, decision records (Phase 7, steps 2 to 5b)

**Date and time:** 2026-12-24 20:17 IST

### What the user wanted
Someone who has never seen offserve should understand it in 5 minutes, see that it works and
trust its numbers. The user asked for the documents that do that, all together in one commit:
a final README; a runbook for one session on a rented GPU, clearly marked as not yet run, with
the expected cost and time; a 5-to-10-minute demo walkthrough with a section on recording the
video (which the user records); outlines of blog posts; and short decision records for the
other big choices (Docker Compose and the CPU llama.cpp path, the rules for metric labels, the
eval gate's margin, and how bundles are signed).

No rules list was needed: these are documents only, and nothing about how offserve behaves
changed.

### What changed
- **The README** now tells the whole story on one page: the problem in two sentences, what
  offserve does, a picture of how the parts fit together, a quick start whose commands can be
  copied as they are, the measured CPU numbers, the zero-outbound result, the biggest known
  limits and links to everything else. Before, it was a single title line.
- **A GPU runbook** plans one rented-GPU session: what to rent (a full virtual machine with one
  24 GB NVIDIA GPU), every command, and the expected time (about 4 hours, stop at 6) and cost
  (about $1.30 to $3.60 for 4 hours, from public price lists of October 2026). It starts with a
  banner saying that nothing in it has been run. It also lists the work needed at home first,
  because writing it showed that the benchmark script handles only llama.cpp, and that the
  GPU memory setting cannot be changed from `.env`.
- **A demo walkthrough**: eight short steps with Wi-Fi off (check and install the signed
  bundle, the model, an app's chat, a bad version refused by the eval gate, the dashboard and the
  audit log), then the zero-outbound test with Wi-Fi on. It ends with how to record the video
  and what must never be on screen (passwords, keys, personal details).
- **Three blog outlines**: proving zero outbound connections, eval-gated rollouts, and what the
  CPU benchmark found. Each lists the measured evidence to quote and what not to claim.
- **Four new decision records**, each with the options weighed and what the choice costs: the
  CPU path with llama.cpp, the metric labels, the 10-point eval margin, and bundle signing. A
  new index page lists them with the existing Compose-or-k3s record.
- **Known limits** has one more line: most control plane settings (GPU and CPU memory, the
  prompt cache size, the eval margin, the drain time) cannot be changed from `.env`; only
  editing the Compose file changes them.

### Files changed
- `README.md`: the full front page described above.
- `docs/gpu-runbook.md`: new; the plan for the rented-GPU session, marked untested.
- `docs/demo.md`: new; the demo walkthrough and how to record it.
- `docs/blog/README.md`, `docs/blog/zero-outbound.md`, `docs/blog/eval-gated-rollouts.md`, `docs/blog/cpu-benchmark-findings.md`: new; the post outlines and their index.
- `docs/decisions/README.md`, `docs/decisions/cpu-llamacpp.md`, `docs/decisions/metric-labels.md`, `docs/decisions/eval-gate-margin.md`, `docs/decisions/bundle-signing.md`: new; the index and four decision records.
- `docs/known-limits.md`: the new line about settings that `.env` does not reach.

---

## llama.cpp's prompt cache is bounded and counted by the fit check

**Date and time:** 2026-12-24 18:55 IST (re-run added 20:01 IST)

### What the user wanted
The first full benchmark showed llama.cpp's memory growing to 4 GiB for a model of 0.3 GB,
because llama.cpp keeps a prompt cache whose default limit (8,192 MiB) is larger than this
laptop's memory. The user wanted llama.cpp started with a bounded prompt cache, with a value
chosen for this machine. The cache had to be counted by the deploy fit check, so that two
versions still fit during a rollout, and its effect on repeated prompts explained. After the
fix, the full benchmark is to be run again so that the published numbers describe v1.0.0.

### Agreed rules
1. Bug fix: llama.cpp's memory stays bounded. Model containers start with `--cache-ram 512`. The test checks the container's command: it fails before the fix and passes after. (you; suggestion: 512 MiB, the largest round value that keeps two versions inside the 4 GB budget)
2. A new setting, `CONTROLPLANE_LLAMACPP_CACHE_RAM_MB` (MiB), defaults to 512; 0 turns the cache off. A negative or non-whole value makes the control plane refuse to start with a clear error. llama.cpp's own `-1` (unlimited) is refused because it can't be fit-checked. (suggestion)
3. It applies to llama.cpp containers started after the change: deploy, redeploy and crash restart. Containers already running keep the old behaviour until they're redeployed. vLLM and the fake engine are unchanged; vLLM keeps its prefix cache inside its GPU share. (suggestion)
4. Fit check: for llama.cpp versions, memory needed = weights + KV cache + overhead + prompt cache (the setting). This counts both for the version being deployed and for every CPU deployment already holding memory. The fake engine has no prompt cache. (you)
5. The "does not fit" message names the cache, for example `needs 1.8 GB (weights 0.6 GB + KV cache 0.2 GB + overhead 0.5 GB + prompt cache 0.5 GB)`. The GPU message is unchanged. (suggestion)
6. With the defaults, deploying v2 or v3 while v1 is deployed (as a rollout does) still fits. With the setting at 1024, the second version is refused with the message from rule 5. (you)
7. What the cache does, explained in a code comment, `docs/benchmarks.md` and known limits: when a slot starts a new chat, llama.cpp saves that slot's previous prompt state into this cache. A later chat whose prompt starts the same way (the same system prompt, the next turn of a conversation, a repeated question) reloads that state instead of reading the prompt again, so its first token comes sooner. When the cache is full, older states are dropped (to be confirmed in the live check, rule 10). With 0, only the prompt still held in a slot can be reused. (you)
8. Control-plane pytest tests cover rules 1–6: the container command, the setting's checks, the fit arithmetic, the messages, and the rollout pairs. (standard: CLAUDE.md)
9. You run `./dev.sh up`, which rebuilds the control plane from cached layers; if a download starts, stop it. (you: no downloads without asking)
10. Live check: redeploy `:1`, measure llama.cpp's own memory (cgroup `anon`) idle, then after every 48 direct chats at 4 users. It passes if growth stays at most 512 MiB + 10% and the memory levels off (48 chats add less than 32 MiB) within 240 chats. Before the fix, 48 chats added 292 MiB. (suggestion: proves the bound and the dropping of old states; amended by the user after the live check: it first said "after 48, 96 and 144 chats", and 144 was an estimate)
11. Re-run the full benchmark as claude-temp9, under a separate `XDG_CONFIG_HOME`. The re-run replaces all tables and numbers in `docs/benchmarks.md`. The earlier run's two files stay in `docs/benchmarks/data/`, quoted only in one short "before the cache limit" memory comparison. (you: re-run and update; suggestion: keep the before/after memory evidence)
12. Known limits: the "prompt cache can use gigabytes" line becomes "bounded at 512 MiB per llama.cpp model and counted by the fit check; changing the setting needs a redeploy". Plus one change-log entry. (suggestion)

### What changed
**The prompt cache.** When llama.cpp starts a new chat in one of its 4 *slots* (places where
it writes an answer), it saves what it had worked out for that slot's previous prompt. A later
chat whose prompt starts the same way reloads it instead of reading the whole prompt again.
That happens with the same system prompt, the next turn of a conversation, or a repeated
question, and its first token then comes sooner. llama.cpp's own limit for this cache is
8,192 MiB, more than the whole laptop has. offserve now starts every llama.cpp model with
`--cache-ram 512`; when the cache is full, llama.cpp drops the oldest saved prompt.

The limit is a new control plane setting, `CONTROLPLANE_LLAMACPP_CACHE_RAM_MB` (default 512,
0 = no cache). A value that is negative or not a whole number stops the control plane at start,
naming the setting. A changed value applies to model containers started afterwards (deploy a
running model again to apply it).

**The fit check** (the check before a deploy that the model fits in the memory set aside for
models, 4 GB by default) now counts the 0.5 GB prompt cache for every llama.cpp model. For
example, a model that is too big now says:

```
qwen3-0.6b-gguf:1 does not fit: needs 5.4 GB (weights 0 GB + KV cache 4.4 GB + overhead 0.5 GB + prompt cache 0.5 GB), but the CPU memory for models is 4 GB. Try a smaller --max-model-len.
```

Two versions during a rollout still fit: version 1 with 2 or 3 needs 3.4 or 3.3 GB of the 4 GB.
With a 1 GiB cache, version 2 next to version 1 would be refused, which is why 512 was chosen.

**Checked live** after `./dev.sh up`, with version 1 deployed again (its container now shows
`--cache-ram 512`), by measuring llama.cpp's own memory (not counting the model file) while
sending chats directly at 4 users. All 240 chats succeeded:

| Chats | llama.cpp's own memory | Growth over idle | Added by the last 48 |
| --- | --- | --- | --- |
| 0 (idle) | 283.4 MiB | | |
| 48 | 564.4 MiB | 281.0 MiB | 281.0 MiB |
| 96 | 719.0 MiB | 435.6 MiB | 154.6 MiB |
| 144 | 800.9 MiB | 517.5 MiB | 81.9 MiB |
| 192 | 832.0 MiB | 548.6 MiB | 27.5 MiB |
| 240 | 829.4 MiB | 546.0 MiB | -2.6 MiB |

Results, exactly as measured:

- **The bound passed:** at most +549 MiB (548.6) of the 563 MiB allowed (512 MiB + 10%).
  llama.cpp's log showed it dropping the oldest saved prompts (`removing oldest entry`, about
  17 MiB each).
- **The plateau check at 144 chats failed:** the 144-chat point of the rule as first written was
  an estimate, and the last 48 chats before it still added +81.9 MiB (more than 32 MiB).
- **The plateau came between 192 and 240 chats:** the batches ending there added +27.5 MiB,
  then -2.6 MiB. The user accepted this result and amended rule 10 to "levels off within 240
  chats", which it does.

Before the fix, the first 48 chats alone added 292 MiB, and growth went on to 4 GiB in the
benchmark.

**The full benchmark was run again** (rule 11) with the limit in place, on a clean copy of
the committed code, so `docs/benchmarks.md` now describes the code to be released. All 1,440
chats succeeded. Measured, as reported there:

- The model container's peak memory was 851 / 1,119 / 950 MiB for versions 1 / 2 / 3, against
  1,156 / 2,981 / 4,011 MiB in the first run. The lowest free memory on the laptop was
  4,653 MiB, against 2,195 MiB before.
- With one user the gateway adds 27 / 45 / 13 ms to the median time to the first token.
- In 3 of the 15 gateway-or-direct pairs the gateway's median answer time was higher than
  direct beyond the spread of the repeats (version 1 at 4 and 16 users, version 2 at 16 users).
  The first run had none; the cause was not looked into, and the page says so.
- At 8 and 16 users the median time to the first token is 4.0 to 17.1 s (it was up to 11.5 s),
  because only 4 chats are written at once and the others wait.

The first run's data stays in the repository, but is used only for the before-and-after memory
comparison. The raw data was checked before it was added: it holds only the fixed test prompts'
names and the measurements, no key, password, user name or answer text.

### Files changed
- `controlplane/src/controlplane/core/config.py`: the new setting, with what the cache does.
- `controlplane/src/controlplane/runtime/engines.py`: llama.cpp containers start with `--cache-ram`.
- `controlplane/src/controlplane/main.py`: passes the setting to the containers and to the fit check.
- `controlplane/src/controlplane/features/deployments/fit_check.py`: the memory needed can include a prompt cache.
- `controlplane/src/controlplane/features/deployments/service.py`: the fit check counts the prompt cache for llama.cpp models, new and already deployed.
- `controlplane/src/controlplane/features/deployments/errors.py`: the "does not fit" message names the prompt cache.
- `controlplane/tests/features/deployments/test_prompt_cache.py`: new; tests for rules 1 to 6.
- `controlplane/tests/features/deployments/test_deploy.py`, `test_draining.py`, `controlplane/tests/features/fake_engine/test_fake_engine.py`: the expected memory numbers now include the 0.5 GB prompt cache.
- `docs/phase-2.md`: the new setting in the settings table.
- `docs/known-limits.md`: the prompt cache line now describes the bound, the fit check and the measured numbers.
- `docs/benchmarks.md`: all numbers and tables now come from the re-run, with a short before-and-after memory comparison.
- `docs/benchmarks/data/bench-20261224-132946.jsonl`, `.md`: new; the re-run's raw data (one line per chat) and its report.

---

## CPU benchmark of the model through the gateway and direct (Phase 7, step 1)

**Date and time:** 2026-12-24 17:37 IST

### What the user wanted
The user wanted honest, repeatable speed numbers that a reviewer can trust: a script that
measures `qwen3-0.6b-gguf` versions 1, 2 and 3 on this laptop, one at a time, through the
gateway and straight to the model server, to show what the gateway costs. It had to measure time
to first token, time between tokens, writing speed, p50 and p95 latency, throughput at 1 to 16
parallel users, and memory. It had to use fixed prompts, a warm-up, several repeats and
temperature 0, and show the spread, not only the best run. The numbers had to be measured, never
estimated, and say plainly that they are CPU-only. The script must never load more than two
model versions, must stop below 1.5 GiB of free memory, and must never show or keep an API key.
The results go in `docs/benchmarks.md` (from the full run only, after a short trial run), with
the raw data copied into a folder that git keeps.

### Agreed rules
1. `bench/run.sh` measures `qwen3-0.6b-gguf` versions 1, 2 and 3 one at a time. Each version is measured through the gateway and directly to the model server, at 1, 2, 4, 8 and 16 parallel users. (you)
2. Each row (version, path, users) shows: time to first token p50/p95, time between tokens p50/p95 (the gap between streamed chunks, measured by the client), total latency p50/p95, median tokens/s per request, and throughput (completion tokens/s over all users together). (you)
3. p50 and p95 are taken over all requests of all repeats, using the nearest-rank percentile. Each row also shows the spread: the min and max of each repeat's p50 latency and throughput. (standard: nearest-rank percentile; you: report the spread)
4. The prompts are 8 fixed prompts in `bench/prompts.jsonl`, sent with temperature 0, thinking off, streamed, max_tokens 128. Each repeat sends 16 requests (each prompt twice) through N workers that each start a new request when the last one finishes. (you: fixed prompts, temperature 0; suggestion: 128 tokens × 16 requests keeps a full run near 45 min)
5. Each version gets 2 warm-up requests per path, which are not counted. Default 3 repeats. Gateway and direct take turns going first in each repeat. (you: warm-up, repeats; suggestion: taking turns evens out laptop speed drift)
6. Both paths are measured from one client container on the internal model network, using an existing image and no download. So the gateway's extra time includes its TLS, key check and rate limit, while direct is plain HTTP. (suggestion: a fair comparison)
7. Tokens are counted from the server's `usage` numbers. A request with an HTTP error, a broken stream or no usage counts as failed and is shown in its row. Any failure makes the run exit 1, but the numbers are still saved. (suggestion: no silent gaps)
8. Memory per version is reported as two numbers. The first is the model container's peak from `docker stats`, sampled each second, which leaves out the memory-mapped model file (the doc says so). The second is WSL2 MemAvailable before deploy, idle with the model loaded, and lowest during the run. (you: memory; suggestion: each number's meaning stated)
9. Before starting, any ready `qwen3-0.6b-gguf` version is undeployed. Each benchmarked version is undeployed and waited on until stopped before the next one is deployed, so at most one is loaded. At the end, the versions that were ready before are deployed again and waited on until ready, even after a failure or Ctrl-C. (you: never more than two; suggestion: one at a time, restore)
10. MemAvailable is checked before each version and before each user level. Below 1.5 GiB the script prints `stopped: only X GiB free (need 1.5 GiB)` and exits 1, keeping what it measured and still restoring the models. (you)
11. The script needs an admin's `platform login`. It makes one key for team `bench`, which it creates if missing with burst 64 and refill 64/s so rate limits never slow the bench. The key goes to the client only on standard input: never printed, written to a file, or put in environment variables or command arguments. It is revoked on every exit. (you: no stored keys, revoke; suggestion: team and limits)
12. The script writes `reports/bench-<UTC time>.jsonl` (one line per request) and `reports/bench-<UTC time>.md` (tables). The report header lists: CPU model and cores/threads, WSL2 memory, kernel, Docker version, llama.cpp image, llama.cpp slot count (from `/props`), git commit plus "uncommitted changes" if any, each version's file and SHA-256, the date, and "CPU only, no GPU". (you)
13. `docs/benchmarks.md` explains how to run the benchmark and what each number means. It copies the full run's tables unchanged, with no rounding or picking the best run. The full run's `.jsonl` and `.md` are copied into `docs/benchmarks/data/` (a folder git keeps; `reports/` is ignored) and linked from there, after checking that the `.jsonl` holds no key, token or user data. The short run is reported but not used in the doc. (you)
14. The options `--versions`, `--users`, `--repeats`, `--requests` and `--max-tokens` allow shorter runs. `--help` lists them, and a bad value is refused with exit 2. (suggestion: quick re-checks)
15. `tests/e2e/bench-config.sh` is offline, runs in CI and checks every rule above with stand-ins. (standard: build-plan "a test for every rule")
16. Known limits gets three notes: the numbers are CPU-only; llama.cpp's slot count caps how many of the 8 users run at once, so the rest wait in its queue; the gateway path includes TLS and the direct path does not. (suggestion)
17. After each deploy, before the warm-up, the script sends one short request through the gateway every second, for up to 30 s, until one succeeds. That request isn't counted. If none succeeds in 30 s, it stops with `error: the gateway did not serve qwen3-0.6b-gguf:N within 30 s`, exit 1, and still cleans up. The offline test checks both the wait and the timeout. (suggestion: allows for the gateway's 2 s route refresh and 5 s key refresh)

The user also asked for a known-limits line: for up to about 2 s after a deploy or redeploy, the
gateway can still use its previous route list, so chats can get 502 (or 404); a future fix is to
refresh routes right after the control plane changes a deployment, or to retry once.

### What changed
There is now a benchmark script. With the stack up and an admin logged in:

```bash
bench/run.sh                 # the full run: 3 versions, 1-16 users, 3 repeats, about 55 min
bench/run.sh --repeats 1     # a quick check, about 20 min
```

It deploys each version on its own, waits until the gateway really serves it, warms it up, and
then sends 16 chats per measurement through the gateway and directly to the model server,
taking turns. It checks free memory before each step, and at the end (or after an error or
Ctrl-C) it revokes its key and puts back the model versions that were ready before. It writes
the raw data (one line per chat: only the prompt's id and the times, never a prompt's text, an
answer or a key) and a report with the tables.

**What it found on the way.** The first quick run stopped at once with a 502, because the
gateway had not yet picked up the freshly deployed model; the script now waits for that (rule
17). The second quick run found 4 chats out of 480 failing with 502 through the gateway; that
was a gateway bug, found, fixed and committed separately ("Streamed chats no longer fail with
502", below). After the fix the quick run had 0 failures out of 480.

**The full run** (2026-12-24, 11:05 to 12:00 UTC, gateway at commit `aca34e5`): all 1,440 chats
succeeded. Some of the measured numbers:

- One user: about 30, 41 and 38 tokens/s per answer for versions 1, 2 and 3.
- Throughput peaks at 4 users (55.9 / 58.0 / 48.4 tokens/s), because llama.cpp writes only 4
  answers at once. At 8 and 16 users only the waiting grows (median time to first token 4 to
  11.5 s).
- The gateway adds 12 to 46 ms to the median time to first token with one user. For whole
  answers the gateway-minus-direct differences are inside the spread of the repeats.

It also found that **llama.cpp's prompt cache grows the model container's memory**, to 4.0 GiB
for version 3, because its default limit (8,192 MiB) is larger than this laptop's memory. A
check by hand with the cache turned off showed the memory staying flat. That is now a known limit;
changing how llama.cpp is started is left for a decision.

One wording from rule 8 turned out wrong when measured: `docker stats` does not leave out the
memory-mapped model file, only the part of the file cache Linux has not used lately (the idle
container showed 280 MiB of its own memory plus 86 MiB of recently used file cache). The report
says this correctly.

`docs/benchmarks.md` explains every number in plain words, gives the hardware and versions, and
copies the tables unchanged. The full run's raw data (3.1 MiB) and report are kept in
`docs/benchmarks/data/`. CI runs the new offline test. The known-limits page has new notes on
CPU-only numbers, llama.cpp's 4 slots, HTTPS in the gateway path, the 2 s after a deploy, and
the prompt cache's memory, and its title now says "Phase 2 to Phase 7".

### Files changed
- `bench/run.sh`: new; runs the benchmark: versions one at a time, memory checks, the key, the waits, the reports, the cleanup.
- `bench/client.py`: new; the client that sends the chats and times them, run in a throwaway container on the internal network.
- `bench/summarize.py`: new; turns the raw data into the report's tables.
- `bench/prompts.jsonl`: new; the 8 fixed prompts.
- `tests/e2e/bench-config.sh`: new; the offline test for rules 1 to 17, with a fake model server and stand-ins for Docker and the CLI.
- `.github/workflows/ci.yaml`: CI runs the new test.
- `docs/benchmarks.md`: new; what was measured, how to read it, the results and how to run it.
- `docs/benchmarks/data/bench-20261224-110555.jsonl` and `.md`: new; the full run's raw data and report.
- `docs/known-limits.md`: the new notes listed above, and the title.

---

## Streamed chats no longer fail with 502 when the model server closes its connection

**Date and time:** 2026-12-24 16:14 IST

### What the user wanted
The first short run of the new CPU benchmark showed a few chats through the gateway failing with
502 (`upstream_error`, "model server error"), while the same chats sent straight to the model
server never failed. The user wanted the real cause found and proven first: the exact error and
where it happened, with nothing guessed. Then they wanted it fixed so that a chat is sent once
more only when that is safe. That means at most one retry, only when the connection broke before
any answer came back, and never after an answer had started. The fix also had to log each
failure without any prompt, answer or key, count retries in a metric, and be checked live with
0 failures before the full benchmark.

### Agreed rules
1. Bug fix: two streamed chats back to back through the gateway both get 200 with a complete answer, even when the model server closes the connection after each stream. The test uses a fake model server that behaves like llama.cpp: before the fix the second chat gets 502 `upstream_error`, after the fix it gets 200. (you; standard: CLAUDE.md bug-fix rule)
2. For streamed chats the gateway sends `Connection: close` to the model server, so it never reuses a connection llama.cpp is about to close. Non-streamed chats keep reusing connections as now. (suggestion: removes the cause; the cost is one new TCP connection per streamed chat, on the internal network)
3. A retry happens at most once, to the same model copy. It happens only when sending fails with a connection error before any response byte arrived: `RemoteProtocolError` (disconnected without a response), `ConnectError` (refused), or `ReadError`/`WriteError` before the status line. (you)
4. Never retried: any timeout, since the server may still be working; any answer that has a status code, 5xx included; and anything after the response started. A stream that breaks midway ends with the error event, as it does today. (you: never after streaming started; suggestion: timeouts and status codes)
5. If the retry also fails, the client gets the same error as today: 503 `upstream_unavailable` for a refused connection, 502 `upstream_error` for the rest. (suggestion: no change for clients)
6. Each failed attempt is logged once as a warning, `upstream request failed`, with: the request id, the model, the error type (such as `RemoteProtocolError`), the stage (`before_response` or `during_stream`) and `retried` true/false. The existing mid-stream warning moves to this format. Never the prompt, the answer, the key, or the error's message text. (you; suggestion: no message text, because it can carry the model server's data)
7. A new counter, `gateway_upstream_retries_total{model}`, counts retries, with the model as the only label. Unknown model names become `other`, as in the other metrics. (you)
8. The keep-alive expiry is not changed, because the cause isn't stale idle connections (measured above). (you: only if stale)
9. Gateway pytest tests check rules 1–7 against two raw-socket fake model servers: one that behaves like llama.cpp, and one that drops a connection without answering. They include that a timeout, a 500 and a mid-stream break are not retried. (standard: CLAUDE.md)
10. Live check: rebuild only the gateway image with `./dev.sh up`. The dependency layers are cached, so nothing new should be downloaded; if a download starts, I stop and ask. Then rerun the gateway reproduction (3 × 48 chats on v2, 9 failures before) and the short benchmark; both must show 0 failures. I also read the retry counter. (you)
11. Known limits gets a new line: a retry after the model server already received the request can make it work on the same chat twice, which wastes CPU time but changes no data. (suggestion)

The user also asked for a known-limits note explaining that llama.cpp advertises keep-alive on
streamed answers but closes the connection, and how the gateway works around it.

### What changed
**The cause, as measured.** A *connection* is the open line between the gateway and the model
server; reusing one for the next chat ("keep-alive") saves setting up a new one. llama.cpp's
streamed answers say `Keep-Alive: timeout=5, max=100` ("you may reuse this connection"), but
llama.cpp closes the connection right after the last chunk. The gateway put such a connection
back in its pool. When the next chat took it before the close arrived, the chat went out on a
dying connection, and the gateway's HTTP library (httpx) raised `RemoteProtocolError: Server
disconnected without sending a response` while sending, before any answer came back. A
temporary instrumented copy of the gateway logged this error 7 times out of 7.

Several checks ruled out other explanations. Non-streamed chats reused one connection 24 times
in a row, while every streamed chat needed a new one. The failing connections had been idle
for only 5 to 13 milliseconds, so this was not the 5-second idle limit: 42 tries at 4.990 to
5.010 s of idle time never failed. Through the gateway, 9 of 144 streamed chats at 4 to 8
parallel users failed this way.

**The fix.** For streamed chats the gateway now tells the model server `Connection: close`, so
it never reuses those connections. Normal chats still reuse theirs. As a safety net, if the
model server drops a chat before any byte of an answer comes back, the gateway sends it once
more to the same model server. It never retries after a timeout, after an error status, or
once an answer has started. Each failed try is logged like this (no prompt, answer, key or
error text):

```
{"level": "warning", "logger": "gateway.chat", "msg": "upstream request failed", "request_id": "…", "model": "qwen3-0.6b-gguf", "error": "RemoteProtocolError", "stage": "before_response", "retried": true}
```

Retries are counted in the new metric `gateway_upstream_retries_total` (label `model` only).

**Checked live** after `./dev.sh up` rebuilt the gateway: the same reproduction (3 × 48
streamed chats on version 2 at 4, 8 and 4 users) had **0 failures out of 144** (9 before), no
`upstream request failed` warning, and no retries. So `Connection: close` alone removed the
cause; the retry is only a safety net.

### Files changed
- `gateway/src/gateway/features/chat/service.py`: streamed chats send `Connection: close`; one retry when the connection broke before any answer; the new warning for every failed try, mid-stream failures included.
- `gateway/src/gateway/core/request_context.py`: each request remembers how many times it was retried.
- `gateway/src/gateway/features/metrics/service.py`: the new `gateway_upstream_retries_total` counter.
- `gateway/tests/fakes/closing_server.py`: new; a fake model server on a real socket that closes connections the way llama.cpp does, or drops, breaks, delays or fails requests on purpose.
- `gateway/tests/features/chat/test_upstream_retry.py`: new; tests for rules 1 to 7, including the 502 reproduction.
- `docs/known-limits.md`: what llama.cpp does and how the gateway works around it, and that a retried chat can make the model server work twice. (It also has the "chats can fail for about 2 s after a deploy" line, written for the benchmark's wait.)

---

## Time between tokens, in the gateway's numbers and on the dashboard

**Date and time:** 2026-12-24 14:31 IST

### What the user wanted
Before Phase 7 step 1 (a benchmark), the user wanted one more number about how a streamed answer
(an answer sent piece by piece as it is written) feels to a user: how long each pause between two
pieces is. Writing speed (Phase 3 step 5) gives one average per answer; the pauses show whether
an answer flows evenly or stutters. They wanted the gateway (the program every request passes
through) to measure it and Grafana (the dashboard program) to show it next to time to first token.
What clients receive must not change at all.

### Agreed rules
1. New histogram `gateway_time_between_tokens_seconds{team, model}`: for each streamed chat, one observation per gap between two consecutive content chunks the gateway sends. (you)
2. A "content chunk" is the same as in step 5: any chunk except the usage-only chunk, `[DONE]` and the gateway's own error event. Gaps to or from those are not recorded. (suggestion: keeps it consistent with time to first token and writing speed)
3. Each gap is measured at the moment the gateway passes a chunk on, and is added to the histogram right away. A long answer shows up while it is still being written. (you: "as they are sent")
4. Only streamed chats with a 200 and at least 2 content chunks record anything. Non-streamed chats, errors before the stream starts, and streams with 0 or 1 content chunks record nothing. (suggestion: a single chunk has no gap)
5. If a stream breaks or the client disconnects, the gaps already sent stay recorded. Nothing is recorded after the break. (suggestion: those gaps really happened)
6. Buckets: 0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05, 0.075, 0.1, 0.25, 0.5 and 1 s, plus +Inf. (you: 26–49 tok/s is 20–38 ms, so the steps are finest there)
7. Labels follow step 5 rule 9: `team` or `none`, and the model or `other` or `none`. There are no other labels, and no prompts, answers, keys or request IDs. (you)
8. No rollout (stable/canary) version of this metric. (suggestion: nothing uses it)
9. Clients receive exactly the same bytes as before, the usage chunk is still hidden unless they asked for it, and the access log is unchanged. (you)
10. The series appears in `/metrics` only after the first recorded gap. (standard: prometheus-client behaviour)
11. Prometheus collects it with no config change. (standard)
12. New Grafana panel **"Time between tokens by model (p50 and p95)"**: `histogram_quantile(0.5 / 0.95, sum by (le, model) (rate(gateway_time_between_tokens_seconds_bucket[5m])))`, unit seconds, legend `p50 <model>` / `p95 <model>`. (you)
13. Layout: TTFT and the new panel side by side at row 4. Below them, "p95 request duration by team" and "Median writing speed". Then "Tokens written per second" at full width. The control plane panels and alerts move down one row. The dashboard has 16 panels. (suggestion: a row holds only 2 panels, so something has to move to put the new panel next to TTFT)
14. `tests/e2e/monitoring-config.sh` expects the 16 panels in the new order. (suggestion: it checks every panel offline and would fail otherwise)
15. `tests/e2e/monitoring.sh`, after a streamed chat: the new histogram has 14 buckets, p95 per model can be queried, and the dashboard has 16 panels. With no gap recorded yet it prints `SKIP`. (you)

### What changed
The gateway's `/metrics` page has one new number, **`gateway_time_between_tokens_seconds`**. It
is a histogram (a set of counters that say how many values fell below each limit): for every
streamed chat, each pause between two pieces of the answer is added to it the moment the next
piece is sent on to the client. An answer in 60 pieces adds 59 pauses. A long answer therefore
shows up while it is still being written, and a broken or abandoned answer keeps the pauses it
already had. Normal (non-streamed) chats add nothing. Answers look exactly as before, byte for
byte.

The Grafana dashboard has a 16th panel, "Time between tokens by model (p50 and p95)", beside
"p95 time to first token by model". p50 is the typical pause (half the pauses are shorter); p95
is the slow end (95% are shorter). To make room, the panels below it moved down one row; nothing
was removed.

To look at it yourself at `http://127.0.0.1:9090` after a few streamed chats:

```
histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_between_tokens_seconds_bucket[5m])))
```

The pieces are chunks, not exactly tokens (word pieces): llama.cpp sends about one token per
chunk, but vLLM may send several, so the numbers from different engines are not directly
comparable. `docs/known-limits.md` says so.

**Live check (on this laptop, as temporary admin `claude-temp9`, which stays active for the
benchmark).** A temporary key was made for the existing team `metrics-test`. One streamed chat
(60 chunks) added 59 pauses, about 26 ms each on average (about 38 tokens/s), with no extra
labels. `tests/e2e/monitoring.sh` passed every check, including the two new ones and the 16
panels. After two more streamed chats, the panel's queries gave p50 22.5 ms and p95 24.7 ms. The
key was then revoked. Right after the revoke the key still worked once, which is the known
5-second key refresh.

### Files changed
- `gateway/src/gateway/features/metrics/service.py`: adds the new histogram and its buckets, and gives each request a small recorder that adds its pauses with the right team and model.
- `gateway/src/gateway/core/request_context.py`: each request can now carry that recorder, so the chat code can report a pause without knowing about metrics.
- `gateway/src/gateway/features/chat/service.py`: measures the pause each time it passes a content chunk on. What it sends is unchanged.
- `gateway/tests/features/metrics/test_metrics_tbt.py`: new. Tests for rules 1 to 10, each named after its rule.
- `deploy/compose/grafana/dashboards/offserve.json`: the new panel, and the panels below it moved down one row.
- `tests/e2e/monitoring-config.sh`: expects the 16 panels in their new order and checks the layout (rules 12 to 14).
- `tests/e2e/monitoring.sh`: checks the new histogram in Prometheus and the 16 panels on the running stack (rules 11 and 15).
- `docs/known-limits.md`: notes that the pauses are between chunks, not tokens, so engines are not directly comparable.

---

## Decision record: Docker Compose now, k3s later (Phase 6, step 5)

**Date and time:** 2026-12-24 13:47 IST

### What the user wanted
The build plan's Phase 6 was meant to move offserve onto k3s (a small version of Kubernetes, the
system that runs containers across machines). The project instead spent Phase 6 on the offline
install, all on Docker Compose. The user wanted that choice written down as a decision record:
what was decided and when, why (with this laptop's real numbers), exactly what a real k3s move
would take, which options were weighed, what is given up for now, what would make the project
revisit it, and how much of the current design would carry over. It had to be linked from the
project's decisions log and the known-limits page, and kept under two pages. No code was to
change.

### What changed
There is now a decision record, `docs/decisions/k3s.md`, the first in a new `docs/decisions/`
folder. Its decision: offserve v1 stays on Docker Compose, and k3s is deferred. It gives this
laptop's numbers, measured that day:
- an Intel i5 with no NVIDIA GPU visible, so it runs on the CPU only;
- WSL2 with Docker Desktop, and 7.6 GiB of memory in WSL;
- the idle stack at about 0.67 GiB;
- a second full install at about 1.1 GiB, with 5.12–5.15 GiB still free during the live checks.

It compares three options: staying on Compose, k3s inside WSL2, and k3s on native Linux. k3s
itself needs about 1.6 to 2 GB of memory, according to the k3s documentation. The record lists
what a real move would need, from a Kubernetes driver and Helm charts to a changed bundle and
installer. It names the known limits that stay open, and three triggers for revisiting: a GPU
machine, a second node, or a site that requires Kubernetes. It also shows that almost all of the
logic would carry over: the gateway, the control plane's loop, rollouts, evals, audit, and bundle
signing.

The project's decisions log has a new row pointing to it, and its open question "k3s from the
start or Compose first?" is marked as decided. The "Docker only" known limit now links to the
record.

No rules were agreed for this change, because it changes documents only and nothing about how
offserve behaves.

### Files changed
- `docs/decisions/k3s.md`: new; the decision record.
- `docs/project-details.md`: a decisions-log row linking the record, the open question on k3s marked decided, and a line in its change history.
- `docs/known-limits.md`: the "Docker only" limit links to the record.

---

## `./dev.sh scan` works in an install folder (Phase 6, step 4)

**Date and time:** 2026-12-24 13:32 IST

### What the user wanted
The live check showed that `./dev.sh scan` fails at a site: after scanning the images, it looks
for secrets in "the files git tracks", and an installed folder is not a git repository. The
install guide tells sites to use this command, so the user wanted it to work in an install
folder too. There it should scan only the program files the install recorded, and never the
install's own settings and secrets (`.env`, `secrets/`, `certs/`, `backups/`). No new bundles were
to be built for this now: the fix reaches sites with the next bundle, and the final v1.0.0
bundle gets the full live check.

### Agreed rules
1. Bug fix: in an install folder (one with `.offserve-install.json`), `./dev.sh scan` doesn't use git. After the images, it scans for secrets in the program files listed in that file, and the report calls this part "installed program files" instead of "git-tracked files". The test fails before the fix (`fatal: not a git repository`) and passes after it. (you)
2. Never scanned, even if listed: `.env`, and anything under `secrets/`, `certs/` or `backups/`. (you)
3. A listed file that is missing from the folder is skipped, with one warning line that counts them; the scan goes on. (suggestion: a deleted file can't hold a secret, and the image scans are still useful)
4. A secret found in the installed program files makes the scan fail (exit 1), as it does for the git-tracked files today. (suggestion: they are the same files)
5. In the development folder (it has `.git` and no `.offserve-install.json`), nothing changes: the git-tracked files are scanned as now. (suggestion: your dev install must not change)
6. A folder with neither, or with an unreadable `.offserve-install.json`, stops at once with exit 1, before any image is scanned: `error: not a git repository or an offserve install folder; cannot list the program files to scan`. (suggestion: no point scanning images for minutes and then failing)
7. Tests: an offline test with a stand-in `docker` and no daemon, added to CI. It checks the exact list of files handed to the scanner in an install folder, the exclusions, the missing-file warning, the dev folder unchanged, and the error case. (standard: build-plan 7.8)
8. One real run on this laptop: the fixed `./dev.sh scan` in a temporary folder made to look like an install (the program files, a `.offserve-install.json`, and an `.env` naming your images), using your existing scanner database read-only. Then the folder is deleted. Nothing of your install changes. (suggestion: proves it with real Trivy without new bundles; the full proof comes with the v1.0.0 bundle)
9. The "scan blocks only on our own images and git files" known limit also mentions the installed program files. The rc.6/rc.7 limit stays as written. (suggestion)

### What changed
In an install folder, `./dev.sh scan` now works without git. Before:

```
$ ./dev.sh scan          # in ~/offserve, installed from a bundle
...
fatal: not a git repository (or any of the parent directories): .git
```

Now it scans the images as before. Then, instead of the git-tracked files, it scans the program
files that the install wrote down in `.offserve-install.json` when it was installed or upgraded.
Even if that list names them, it never scans `.env` or anything in `secrets/`, `certs/` or
`backups/`, nor any file outside the folder. The summary table calls this line
`installed program files`. A secret found in those files makes the scan fail, just as a secret in
the git-tracked files does. A recorded file that has since disappeared is skipped with one line,
`warning: 1 program file listed in .offserve-install.json is missing; it was skipped`. A
folder that is neither a git repository nor an install, or whose install record cannot be read,
is refused at once, before minutes are spent scanning images. In the development folder nothing
changes: it still scans the git-tracked files. The scan now works out which files to check at the
very start, which is how it can refuse at once.

**Checked for real on this laptop**, in a temporary folder made to look like an install: today's
program files, a record of them, and an `.env` naming the `1.0.0-rc.7` images. The record also
deliberately named `.env`, made-up files in `secrets/`, `certs/` and `backups/`, and one file that
did not exist. The file in `secrets/` held a fake, AWS-style key. With the real scanner and its
database (read-only), the scan finished with exit 0, "Nothing blocks". The `installed program
files` line showed 0 secrets, and the missing file gave the one warning line. Scanned on its own,
the fake key is found by the scanner (`aws-access-key-id`), so the 0 proves that `secrets/` was
left out. The temporary folder was then deleted. The user's own install was not touched.

The signed rc.6 and rc.7 bundles still have the old scan; that stays a known limit of those two
bundles. The fix reaches sites with the next bundle.

### Files changed
- `dev.sh`: `scan` lists the files to check for secrets first (the install's recorded program files, or the git-tracked files, or stops), and its help line mentions the install case.
- `tests/e2e/scan-config.sh`: new checks for a stand-in install folder (exact files scanned, exclusions, the missing-file warning, a secret blocks, the refusals) and for the dev folder staying the same.
- `docs/known-limits.md`: the "scan blocks only on" limit now names the installed program files too.

---

## Live check of the installer with the signed rc.6 and rc.7 (Phase 6, step 4)

**Date and time:** 2026-12-24 13:20 IST

### What the user wanted
The user wanted the installer's live check finished with real, signed bundles, without ever
signing bundles that would then be thrown away. So first a rehearsal: test copies of 1.0.0-rc.6
and rc.7, signed with a throwaway test key, run through the real verifier and installer. Only
if that passed were the real bundles to be built and signed, then installed, upgraded and rolled
back with Wi-Fi off (to prove none of it needs the internet), and finally checked with Wi-Fi on
by the zero-outbound test, uninstalled and purged. When the last part could not run its
zero-outbound test against a new install, the user wanted that fixed without any risk to their own
install, including when this laptop is short of memory. The results were to be written down as
they came out, including a bug the check found in `./dev.sh scan`. That bug was to be recorded as
a limit of these two bundles and fixed separately. Every future rehearsal was to include the
zero-outbound test and the scan, so that a bug like this is found before signing. The final
v1.0.0 bundle at the end of the project gets the full live check again.

### Agreed rules
1. Bug fix: before zero-outbound, `install-live.sh finish` deploys `qwen3-0.6b-gguf:2` until ready, then undeploys it until stopped, then the same for `:3`, printing PASS or FAIL for each step. The failing "before" is today's report; the rerun must pass. (suggestion: gives zero-outbound what it expects, and leaves `:2`/`:3` in the same state zero-outbound leaves them at the end)
2. If a version is already stopped (e.g. on a rerun), that step is skipped. (suggestion: so `finish` can be run again)
3. `zero-outbound.sh` itself is not changed. (suggestion: accepting "never deployed" would also need its end-of-test comparison changed, since those versions end "stopped")
4. Rerun: Claude makes a fresh install of rc.7 from the signed bundle as `offserve-t`, through its real verifier, with Wi-Fi on and the same options as the offline run (`claude-temp8` as first admin), then runs `install-live.sh finish`. (suggestion: installing without internet was already proven by the 53/53 run; this install is only what zero-outbound checks)
5. The bundles are not rebuilt or re-signed: the live check runs zero-outbound from the repo, not from the bundle. (suggestion: the signed rc.6 and rc.7 stay valid)
6. After the rerun passes: the change-log entry with the live results (53/53 offline, the first `finish` failure and why, the fix, the rerun result), then the commit message; then `claude-temp8` is disabled and its password file deleted. (standard: CLAUDE.md)
7. Before each deploy in rule 1, and before zero-outbound starts, the free memory in WSL is checked; if less than 1.5 GiB is available, it stops with a clear message instead of deploying, and never undeploys anything of the user's install to make room. The free memory seen is reported in the change log. (you)

### What changed
**The rehearsal passed.** The test key from the day before was gone, so a new throwaway one was
made (with openssl, in a temporary folder). The test copies of rc.6 and rc.7, both built from the
commit with the rollback fix (d0f3cb8), were signed with it. The user's real verifier refused
them, as it should. Through the real verifier and installer, the install, a chat with a new
team's key, the upgrade, the rollback, the second upgrade, uninstall and purge all passed (53
checks and 7). The rollback waited for the model (`Ready again: qwen3-0.6b-gguf:1`) before it
said `Rolled back`, and the user's own install was unchanged at every step. The rehearsal skipped
the zero-outbound test. The test key and test copies were then deleted, and the real rc.6 and
rc.7 were built from the same commit, using the very same images, and signed by the user.

**Wi-Fi off (run by the user): 53 of 53 checks passed.** Every step used the real signing key
(fingerprint `79cc736b…c7b9`, verifier `8fbeb125…5495`). The install of rc.6, the chat, the
upgrade to rc.7, the rollback to rc.6 (which waited for the model) and the second upgrade all
worked with no internet. Users, the team, the key, the models and the audit chain survived each
step, and the user's own install was unchanged.

**Wi-Fi on, first try: the zero-outbound test could not start.** It needs `qwen3-0.6b-gguf:2`
and `:3` to be "stopped", that is, deployed once and stopped again. A new install only registers
them, so it stopped at once with `qwen3-0.6b-gguf:2 must be registered and stopped (it is:
none)`. Uninstall and purge still ran and passed, so the test install was gone.

**The fix.** Before the zero-outbound test, `install-live.sh finish` now deploys `:2` until it
is ready and undeploys it until it is stopped, then does the same for `:3`, and skips a version
that is already stopped. Before each deploy, and before the zero-outbound test, it looks at how
much memory WSL has free ("MemAvailable", the memory Linux can still hand out). Below 1.5 GiB
it stops with a message such as:

```
error: only 1.40 GiB of memory is available in WSL before deploying qwen3-0.6b-gguf:2; at least 1.5 GiB is needed. Nothing was deployed, and nothing of yours was stopped to make room. ...
```

It never stops anything to make room, and it only undeploys a version it has just deployed
itself. If this preparation stops, the whole `finish` part stops and keeps the test install for a
look. The zero-outbound test itself is unchanged, and the signed bundles were not rebuilt.

**Wi-Fi on, second try (a new install of rc.7 from the signed bundle).**
- Free memory in WSL: 5.12 GiB before deploying `:2`, 5.14 GiB before `:3`, 5.15 GiB before
  the zero-outbound test. The four preparation steps passed.
- **Zero-outbound: 0 outbound attempts from 8 containers in 10 minutes.** The watcher saw both
  test probes, so it was really watching. 19 of its 20 checks passed.
- **One failure: `./dev.sh scan` in the install folder.** The scan looks for secrets in "the
  git-tracked files", which it lists with git. An install folder is not a git repository, so it
  stopped with `fatal: not a git repository`. This is a real bug in rc.6 and rc.7: a site
  following `docs/install.md` would hit it. The rehearsal had skipped the zero-outbound test,
  which is the only step that runs the scan, so it was missed. The user chose to keep rc.6 and
  rc.7, record the bug as a known limit of these two bundles only, and fix it as a separate change.
- Uninstall, purge, "the images are kept" and "the user's own install is unchanged" all passed.

**Afterwards:** the temporary admin `claude-temp8`, used by the live check, was disabled in the
user's own install (a new login with it is refused), and its password file was deleted.

**Rehearsals now include the zero-outbound test and the scan.** `docs/signing.md` describes the
rehearsal before signing. No step of the live check may be skipped in it, except the check that
Wi-Fi is off.

### Files changed
- `tests/e2e/install-live-prepare.sh`: new; gets a new test install ready for the zero-outbound test (deploys and undeploys `:2` and `:3`), and checks the free memory before each deploy and before the zero-outbound test.
- `tests/e2e/install-live-prepare-check.sh`: new offline test of the above, with a stand-in CLI and a stand-in memory file (rules 1, 2 and 7).
- `tests/e2e/install-live.sh`: `finish` now runs the preparation and the memory check before the zero-outbound test, and stops (keeping the test install) if either fails.
- `.github/workflows/ci.yaml`: runs the new offline test.
- `docs/known-limits.md`: the scan bug, as a limit of the rc.6 and rc.7 bundles only.
- `docs/signing.md`: the rehearsal before signing, now with the zero-outbound test and the scan required.

---

## Installing, upgrading and removing offserve from a bundle (Phase 6, step 4)

**Date and time:** 2026-12-23 22:22 IST

### What the user wanted
A site with no internet should be able to install offserve from the signed bundle with one
command, upgrade it later to a newer bundle without losing users, keys, models or the audit
trail (with a way back if the upgrade goes wrong), and remove it again. The user also wanted to
test all of this on their own laptop in a second, separate install (`~/offserve-test-install`,
project `offserve-t`, ports 18xxx) without any risk to the install they already use: its images,
volumes, networks, secrets and certificates must stay untouched. And they wanted to know which
parts they must run themselves with Wi-Fi off.

### Agreed rules
**A. Keeping installs apart.** Your install's names and behaviour stay exactly as now.
1. Bug fix: a control plane lists, removes, restarts and re-networks only its own install's model containers. They get the label `offserve.install=<project>`, and unlabelled ones count as install `offserve` (your existing ones). The test fails before the fix. (you: never touch my install)
2. Model container names start with the project: `offserve-model-…` stays as it is for you; the test install gets `offserve-t-model-…`. (suggestion: no name clash)
3. Networks are named `<project>_backend` and `<project>_models`. For project offserve that's today's names, so your networks aren't recreated (tested with compose). (you)
4. Our three images get `image: offserve-<service>:${OFFSERVE_VERSION:-latest}`. `./dev.sh up` keeps building and using `:latest`; an install uses only its bundle's version tags. (you)
5. Ports come from `.env`: GATEWAY_PORT, CONTROLPLANE_PORT, PROMETHEUS_PORT, GRAFANA_PORT and GATEWAY_LISTEN. The defaults are today's values: 8000 on all interfaces, 8080, 9090, 3000. (you)
6. dev.sh reads the project name, ports and version from `.env` and uses them in compose, URLs, health waits, setup lines and `scan` (which uses the `<project>_trivy-cache` volume). Your `.env` sets none of these, so every command behaves exactly as today. (you)

**B. Install:** `bash offserve-X.verify.sh --install DIR [options] offserve-X.tar`

7. The verifier runs every step 3 check. Only if all pass does it run the installer from the verified copy (`repo/deploy/install/install.sh`). (suggestion; amends step 3 rule 8; the user chose one command)
8. Options: `--project` (default offserve), the four port options, `--listen IP`, `--python PATH` (a Python 3.12 for the CLI), `--admin NAME [--password-stdin]`, and `--deploy NAME:VERSION` / `--no-deploy`. (suggestion; `--deploy` and `--no-deploy`: you)
9. Prechecks run before anything changes, and any failure exits 2: Docker and Compose v2 work; DIR is new or empty; the project name is unused by any container, volume or network; the ports are free; Python 3.12 is found; there is enough free disk space; no tag in the bundle points to a different image on this machine. (standard: no partial changes)
10. Same-named images: a tag already on this machine with the same image ID is left as it is (on this machine every tag will match, because the bundles are built here); a tag that points to a different image stops the install before any image is loaded, and names the tag; `:latest` and all other tags are never moved, and nothing is pulled or deleted. (you)
11. DIR gets: the repo files and `bin/platform`; `models/`, each file checked against its SHA-256; `.env` with the project, ports, version and models folder; its own `secrets/` (new random values, modes 700/600) and `certs/` with its own CA; `.offserve-install.json`, recording the version, project, ports and program file list. (standard: build-plan 7.4)
12. Trivy's image is loaded and its database goes into `<project>_trivy-cache`. The installer prints `Trivy database: DATE`, or "not included". (you)
13. It starts the stack with `./dev.sh up --no-build --pull never`: no build, no download. It waits until all four services are healthy. (standard)
14. It creates the first admin, asking for the name and password (or `--password-stdin`); the password is kept in memory only. It logs in with a temporary CLI config, registers :1, :2 and :3, deploys qwen3-0.6b-gguf:1 by default (the eval baseline; `--deploy NAME:VERSION` chooses another, `--no-deploy` skips it) and waits until it's ready, then logs out and deletes the temporary config. (you)
15. It ends with the setup lines: the URLs, the CA file to trust, how to run the CLI and log in, how to make a team and a key, and `Installed offserve X in DIR (project P)`. During an install, an upgrade or a rollback, `./dev.sh up`'s own developer setup text ("create the first admin", "register a model", the Windows certificate hint) is not shown; the installer's lines are the only setup text. (you; added after the first rehearsal, rollback included as a suggestion: the same text would mislead there)
16. If a step fails after changes began, it exits 1 naming the step and pointing to `uninstall --purge`. Nothing outside DIR, the project's containers, volumes and networks, and the image tags it loaded has been touched. (suggestion)

**C. Upgrade:** the same command, with DIR already holding an install.

17. It refuses (exit 2) a lower or equal version, a DIR with no `.offserve-install.json`, or a `--project` that differs from the recorded one. (standard: SemVer)
18. Before changing anything, it checks that the stack is healthy, the admin can log in, and `audit verify` passes. It then records the counts of users, teams, keys, models, deployments and audit entries. (you)
19. Backup: a `pg_dump` of the database plus a tar of the old program files go into `DIR/backups/<old version>-<time>/`, folder mode 700 and files 600, because they hold password and key hashes. (standard: back up before migrating)
20. Then it loads the new images (with rule 10's check), adds the new model files, replaces the program files and changes only the version line in `.env`. It keeps `.env`, `secrets/`, `certs/` and the CA; `models/`, `backups/` and `reports/`; and every volume. (you)
21. It runs `./dev.sh up --no-build`: `migrate` applies the new migrations, and deployed models start again by themselves. (standard)
22. After the upgrade it checks: services are healthy; the admin can log in; `audit verify` passes over the whole chain, old entries plus the upgrade's; counts are the same or higher; every deployment that was running is running again. If any check fails, it exits 1 and prints the backup path and the rollback command. (you)
23. `install.sh rollback DIR` restores the program files, the version and the database from the last backup. With `--admin`, it then waits until the models that were ready before the upgrade are ready again (the same time limit as an upgrade, 10 minutes), and only then says "Rolled back"; otherwise it exits 1 naming the models that are not ready. Without `--admin` it says clearly that the models were not checked. (suggestion: a failed upgrade needs a tested way back; the waiting: you, added after a rehearsal)

**D. Uninstall:** `DIR/deploy/install/install.sh uninstall DIR`

24. It removes the project's containers, networks and model containers, found by label. It keeps the volumes (your data), DIR and all images, and prints what remains. (you)
25. `--purge` also deletes the project's volumes and DIR, including backups. It runs only after you type the project name. It never removes images; it prints the tags the install used and the command to remove them yourself. (you)
26. It refuses (exit 2) a DIR without `.offserve-install.json`, so it can never be pointed at `~/offserve`. (you)

**E. Test install and live check**

27. The test install: DIR `~/offserve-test-install`, project offserve-t; ports 18000, 18080, 18090 and 18030, all on 127.0.0.1; its own secrets, CA and certs, and its own models copy; volumes, networks and model containers all named `offserve-t…`; images shared with your install, using the same image IDs; the CLI uses a temporary config, so your own `platform` login is untouched. (you)
28. `tests/e2e/install-live.sh` first snapshots your install, then fails if anything differs at the end. The snapshot covers: container IDs and start times, and model containers; volumes, networks, and image tags with their IDs; the names and SHA-256 of the files in `~/offserve/secrets` and `certs`, compared in memory and never printed. (you)
29. Live check steps: build and sign 1.0.0-rc.6 and rc.7 (both from the same commit; amended twice, from rc.2/rc.3 and then rc.4/rc.5, which were built before a rehearsal found a bug and were deleted); install rc.6 as offserve-t, with claude-temp8 as first admin, using `--password-stdin < ~/.offserve-test/claude-temp8.pw`; chat with the deployed model, and create a team and a key; upgrade to rc.7 and check that the data, the login, the key and the audit chain survived; roll back, then upgrade again; uninstall, then purge. Before the Wi-Fi-off run, Claude rehearses the whole sequence with Wi-Fi on, first with bundles built from the same commit and signed by a throwaway test key; only when that passes are the real bundles built for the user to sign. (you)
30. **Wi-Fi off** (the user runs it): the install, the upgrade and the rollback, to prove none of them needs the internet. **Wi-Fi on** (Claude runs it): `zero-outbound.sh --dir ~/offserve-test-install` against offserve-t, which needs Wi-Fi on so an attempt could be seen; then uninstall and purge. (you)
31. Tests: `tests/e2e/install-config.sh`, offline and in CI, with a stand-in docker: refusals, tag conflicts, separation, and nothing changed before the checks; control plane pytest for rule 1, on os-test-pg. (standard: build-plan 7.8)
32. In known-limits, "a rebuild needs internet" and "datasets read from the repo folder" are marked fixed: installs need no build, and datasets arrive in the signed bundle. Known-limits also says that two release candidates from the same commit tests the upgrade path but not a real schema migration, and that a test bundle must never be built from an older commit. (you)

### What changed
**Installing at a site** is now one command. The verifier checks the bundle first and starts the
installer only if every check passes:

```
bash offserve-1.0.0.verify.sh --install ~/offserve offserve-1.0.0.tar
```

The installer checks Docker, the ports, the disk space, Python and the images before it changes
anything. Then it copies the program files and models into the folder, makes the install's own
passwords and certificates, loads the images and the scanner's database (printing its date),
starts the stack without building or downloading anything, creates the first admin, registers
the bundle's three models and deploys `qwen3-0.6b-gguf:1`. It ends by printing the addresses and
how to log in. `docs/install.md` explains every step and option for the site's admin.

**Upgrading** is the same command with the folder of an existing install. It first checks that
everything works and counts users, teams, keys, models, deployments and audit entries; then it
backs up the database (a *dump*: a file holding the whole database) and the old program files;
then it swaps in the new version, keeping settings, passwords, certificates, models and data.
Afterwards it checks that nothing was lost, the audit chain is still intact and the same models
are running. If something is wrong, `install.sh rollback DIR` brings back the old version and
its database. **Uninstalling** (`install.sh uninstall DIR`) removes the containers but keeps the
data; `--purge` deletes the data and the folder too, after you type the install's name. Images
are never removed by the installer.

**Two installs on one machine now stay apart.** Before, any control plane removed every model
container it did not know about, so a second install would have deleted the first one's models
within seconds; the two installs would also have shared networks. Now each install's model
containers carry its name (`offserve.install=offserve-t`) and start with it
(`offserve-t-model-…`), its networks are `offserve-t_backend` and `offserve-t_models`, and a
control plane touches only its own model containers. Existing model containers with no such label
count as the first install, `offserve`. Ports, the project name and the image version can be set
in `.env`; with none of them set, `./dev.sh` behaves exactly as before.

**Rehearsal on this laptop (2026-12-23, Wi-Fi on).** 1.0.0-rc.2 and rc.3 were built from the
same commit and signed. The rc.2 verifier checked the bundle and handed it to the installer, which
then stopped at its first check: this machine has Docker Compose **v5.8.1**, and the installer
accepted only version 2.x. "Compose v2" means the `docker compose` plugin, version 2 or newer, so
that was a bug; now any version from 2 up is accepted and v1 or no plugin is still refused. With
that fix, a test install of rc.2 (`offserve-t`, ports 18xxx, `claude-temp8` as first admin) took
about 2 minutes: five services up, its own CA, `offserve-t-model-qwen3-0.6b-gguf-1` ready on
`offserve-t_models` only, the gateway on 127.0.0.1:18000 only, the audit chain intact, three
models registered. `uninstall --purge` then left no container, volume, network or folder of
`offserve-t`, kept the images, and the user's own install was unchanged after the install and at
the end (containers, model container, volumes, networks, image tags, `secrets/`, `certs/`). Two
smaller fixes came out of it: the purge message now names every volume it deleted (it used to
name only one), and the live-check script stops with a clear error, instead of crashing, when
the test install's folder is missing.

**Full rehearsal (Wi-Fi on), before building the final bundles.** The whole live check (install,
upgrade, rollback, upgrade again, uninstall, purge) was run on unpacked copies of rc.2 and rc.3
with the newest installer. It found one real bug: an upgrade replaced the program files while
Prometheus was still running, so Prometheus kept looking at the deleted copy of its settings
folder, never became ready, and the upgrade stopped (the rollback worked). Now an upgrade stops
the old version after the backup and before replacing the files, as a rollback already did;
offserve is down for those few minutes either way, and deployed models start again by
themselves. It also found two mistakes in the live-check script itself: its first chat came
before the gateway's 5-second key refresh (a known limit) and got 401, so it now retries a 401
for 15 seconds; and one uninstall check compared the wrong value. Also, at the user's request,
dev.sh's developer setup text is now hidden during an install, an upgrade or a rollback (rule 15),
and the final bundles are named rc.4 and rc.5 (rule 29); the first rc.2 and rc.3 were deleted.

**Rehearsal through the real signed bundles (rc.4 and rc.5, Wi-Fi on).** The earlier rehearsals
had unpacked the bundles with a plain `tar`; this one went through the real verifiers, and the
install stopped because Prometheus could not read its own settings file. The verifier unpacks
into a private folder, so every file there is readable only by its owner, and the installer
copied those private modes into the install folder; Prometheus runs as another user and was
refused. Now the installer gives the program and model files the usual modes (folders and
programs readable and runnable by everyone, other files readable by everyone), while `secrets/`,
`.env` and the backups stay private. A second small bug came up while repeating the run: right
after an install was removed, its ports were briefly reported as "in use" because their last
connections were still closing; the port check now treats such a port as free, as Docker does,
and still refuses a port another program listens on.

**Rehearsing before the user signs.** So that the user no longer signs bundles that are then
thrown away, each rehearsal now starts with test bundles built from the same commit and signed
by a throwaway test key (made with openssl in a temporary folder, never committed, deleted
afterwards), checked by a verifier that trusts only that test key, and installed through the real
verifier and installer. Only when the whole sequence passes are the real bundles built for the
user to sign. The first such rehearsal (rc.6 and rc.7 from one commit) passed everything except
one step: straight after a rollback the model was still starting, because a rollback, unlike an
upgrade, did not wait for the models. Now, given an admin, it waits until the models that were
ready before the upgrade are ready again (up to 10 minutes) before it says "Rolled back", or
fails naming them; without an admin it says plainly that the models were not checked. For the
offline tests the 10 minutes can be shortened with `OFFSERVE_READY_MINUTES` (a suggestion: a
test-only setting, so the "not ready in time" case can be tested without waiting 10 minutes).

### Files changed
- `controlplane/src/controlplane/runtime/docker_driver.py`: labels each model container with its install and acts only on its own install's containers (the rule 1 bug fix).
- `controlplane/src/controlplane/runtime/engines.py`: model container names now start with the install's name.
- `controlplane/src/controlplane/core/config.py`: the new `CONTROLPLANE_INSTALL_ID` setting (default `offserve`).
- `controlplane/src/controlplane/main.py`: passes the install's name to the engines and the Docker driver.
- `controlplane/tests/integration/test_two_installs.py`: new; proves with real Docker that one install never sees, removes or moves another's model containers.
- `controlplane/tests/runtime/test_install_names.py`: new; checks the container names and the new setting.
- `controlplane/tests/integration/test_docker_driver.py`: its test containers now belong to a test install of their own, so they can never touch a real one.
- `deploy/compose/compose.yaml`: image names with a version tag, network names from the project name, ports and the gateway's address from `.env`, and the install's name for the control plane.
- `dev.sh`: reads the project name, ports and version from `.env`; `down` removes only its own install's model containers; never builds when a bundle version is set; prints only `offserve is up.` when the installer runs it.
- `deploy/install/install.sh`, `deploy/install/install.py`: new; the installer (install, upgrade, rollback, uninstall). After the rehearsals: accepts Docker Compose v2 or newer (this machine has v5.8.1), the purge message names every deleted volume, an upgrade stops the old version before replacing the program files, `./dev.sh up`'s developer setup text is hidden while it runs, installed program and model files get the usual modes (not the verifier's private ones), and a port whose connections are still closing counts as free, and a rollback (given an admin) waits for the models that were ready before the upgrade.
- `bundle/verify-template.sh`: the new `--install DIR` option, which runs the installer only after every check passed.
- `tests/e2e/install-config.sh`: new offline test (also in CI) for keeping installs apart, every refusal, and nothing changed before the checks; now also checks that Compose v5 is accepted and v1 refused, that installed files get the usual modes after a real verifier hand-over, that a port just freed counts as free, and (with a stand-in install folder, CLI and HTTPS server) that a rollback waits for its models, fails naming one that is not ready, and says when it did not check.
- `tests/e2e/install-live.sh`: new live check: a test install from rc.2, upgrade to rc.3, rollback, upgrade again, then uninstall and purge, comparing the user's own install before and after. It now stops cleanly when the test install's folder is missing, uses rc.6 and rc.7, checks that a rollback waited for the model, checks that dev.sh's setup text is hidden, waits out the key refresh before its first chat, and checks the uninstall correctly.
- `tests/e2e/zero-outbound.sh`: the new `--dir` option runs the zero-outbound check against another install.
- `tests/e2e/monitoring-config.sh`: expects our image names with their `:latest` tag now.
- `.github/workflows/ci.yaml`: runs the new installer test.
- `.env.example`: explains the new optional settings.
- `docs/install.md`: new; how a site installs, upgrades, rolls back and uninstalls (including that an upgrade stops offserve for a few minutes, and that a rollback with an admin waits for the models).
- `docs/known-limits.md`: two limits marked fixed; new limits on the same-commit upgrade test (rc.6 to rc.7) and on images never being removed.
- `docs/signing.md`: records the verifier's new SHA-256, which changed because the verifier gained `--install`.

---

## Signing the offline bundle (Phase 6, step 3)

**Date and time:** 2026-12-23 21:28 IST

### What the user wanted
A site with no internet must be able to tell, before installing, that the bundle it received is
exactly the one we built, signed by us, and not changed on the way. The check must not trust
anything inside the bundle itself. The user also wanted to know where the private key lives and
how it is protected, what happens when a check fails, and what to do if the key leaks.

### Agreed rules
1. cosign v3.1.7 is pinned in `bundle/inventory.toml` with its SHA-256. `./dev.sh bundle --fetch-cosign` (internet) downloads it to `~/.cache/offserve-bundle/cosign-3.1.7` and keeps it only if the SHA-256 matches; every use re-checks the hash, and a wrong or missing file stops with that command. (you; standard: pin by hash; suggestion: not installed system-wide)
2. `./dev.sh signing-key init` makes the key pair with `cosign generate-key-pair`: an ECDSA P-256 key, the private key encrypted by cosign with a password you type twice. It refuses if a key already exists. (standard: build-plan 7.2)
3. The private key is `~/.offserve-signing/cosign.key`, folder mode 700, file mode 600, outside the repo; `.gitignore` and the bundle's forbidden-content check both refuse it. The password is never written to disk, `.env` or logs by any script; cosign asks for it each time, and it is kept in a password manager. Backup: the encrypted `cosign.key` on an offline USB stick, the password kept separately. On every use the script checks the modes and refuses a key file others can read. (you; standard: build-plan 7.2)
4. The public key `bundle/signing-key.pub` is committed. `init` prints its fingerprint (the SHA-256 of the key in DER form), which is also recorded in a new `docs/signing.md`. (standard: build-plan 7.2)
5. `./dev.sh sign BUNDLE` signs the bundle's MANIFEST and adds the signature to the tar as `offserve-X/MANIFEST.sigstore.json` (the file's SHA-256 changes), checks its own signature with the openssl method of rule 8, and prints the new SHA-256 and the key fingerprint. (suggestion: signing is separate, so the 6-minute build needn't wait for a password)
6. cosign runs in a throwaway container with no network; the private key is mounted read-only; the password goes to cosign's prompt. Nothing about our bundles can reach Sigstore's public log (Rekor) or any other service. (suggestion: a private signature stays private, and signing must work offline)
7. `./dev.sh sign` also writes `offserve-X.verify.sh` next to the bundle: a standalone script with the public key and the revoked-key list built in, which step 4's installer will reuse. `./dev.sh sign` also prints the SHA-256 of `offserve-X.verify.sh`, and `docs/signing.md` says the site admin must check both the key fingerprint and the verifier's SHA-256 through the separate channel before trusting the result. The verifier's first output line repeats the fingerprint it trusts, as in rule 8. (suggestion; the addition: you)
8. The verifier trusts nothing inside the bundle: it runs no file from the bundle and reads the trusted key only from itself; it uses only the site's own `tar`, `openssl`, `sha256sum`, `base64` and `python3 -I`; it prints the fingerprint it trusts, so the admin can compare it with the one given separately. (you; standard: the trust anchor comes through a separate channel)
9. Verification order, stopping at the first failure: (1) refuse an unsafe archive: absolute paths, `..`, links, device files, anything outside `offserve-X/`, the same name twice; (2) unpack into a private temporary folder (mode 700); (3) check the signature against MANIFEST with `openssl dgst -sha256 -verify`, and that the digest recorded in the signature file matches MANIFEST; (4) `sha256sum -c --strict MANIFEST`; (5) every file in the bundle is listed in MANIFEST and every listed file is present. (you; standard: archive-path safety)
10. If verification fails, the verifier exits 1 with one line naming the reason: "not signed" / "signature does not match the offserve signing key (fingerprint …)" / "signed with a revoked key (fingerprint …, revoked on DATE)" / "changed files: …" (named) / "files not in MANIFEST: …" or "files missing: …" / "unsafe path: …". It deletes its temporary folder and changes nothing else on the machine. Success prints `Verified: offserve-X, signed by <fingerprint>, N files` and exits 0. (you)
11. If the key leaks, `./dev.sh signing-key rotate` makes a new key pair (new password), moves the old public key to `bundle/revoked-keys/<date>-<fingerprint>.pub` (the verifier then refuses anything it signed), renames the old private key `cosign.key.revoked-<date>` (deleting it is up to you), and prints the new fingerprint. You re-sign the bundles you still want with `./dev.sh sign --resign`, and send sites the new verifier and fingerprint through the separate channel, telling them old copies are no longer trusted. A lost key is rotated the same way. `docs/signing.md` explains all of this. (you)
12. Tests: `tests/e2e/signing-config.sh`, offline and in CI, with a throwaway key made by openssl (no cosign or password): rules 5 and 7 to 11, including one changed byte, another key, a revoked key, unsigned, unsafe, duplicate, extra and missing entries, and nothing left behind. The live check signs the real bundle with cosign and verifies it. (standard: build-plan 7.8; suggestion)
13. `./dev.sh bundle` stays the same, except its last line now says to run `./dev.sh sign`. Nothing else changes for the stack. (you)
14. The verifier unpacks into a private temporary folder next to the bundle, or in `--tmp DIR`, after checking there is room (this machine's `/tmp` is a 3.9 GB memory disk, too small for the bundle). When it cannot run at all (no bundle given or found, a tool missing, not enough space) it prints `Could not check: …` and exits 2; exit 1 always means "not verified". (you, agreed while building)

### What changed
Bundles can now be signed, and every signed bundle comes with a small checking script for the
site. On the machine that builds bundles:

```
./dev.sh bundle --fetch-cosign       # once, with internet: the signing tool, cosign
./dev.sh signing-key init            # once: make the key; cosign asks for a new password
./dev.sh bundle --version 1.0.0      # as before; its last line now says to sign it
./dev.sh sign ~/offserve-bundles/offserve-1.0.0.tar   # cosign asks for the password
```

`sign` adds the signature to the bundle and writes `offserve-1.0.0.verify.sh` next to it. It
prints the bundle's new SHA-256 (a *hash*: a short code that changes if even one byte changes),
the signing key's fingerprint (a short code for the key) and the verifier's SHA-256. At the site,
after checking the fingerprint and the verifier's SHA-256 with us by phone or on paper:

```
$ bash offserve-1.0.0.verify.sh offserve-1.0.0.tar
Trusted signing key: <fingerprint>
Verified: offserve-1.0.0, signed by <fingerprint>, 345 files
```

A changed, added or missing file, a signature by anyone else, a key we have revoked, or an
archive that tries to write outside its folder is refused with one line saying why, and nothing
is installed or left behind. If the key ever leaks, `./dev.sh signing-key rotate` replaces it.
The whole process, including where the key is kept and how to back it up, is in
`docs/signing.md`. cosign runs with no network at all, so nothing about our bundles is sent to
Sigstore's public signature log.

Live check (2026-12-23): the user made the key and signed the real bundle
`offserve-1.0.0-rc.1.tar` with cosign v3.1.7, typing the password themselves. Key fingerprint
`79cc736b58dfc384ed7db5df78ba3c3c2651b1955a8f3c3ea62cde57ee82c7b9`; the key folder has mode 700
and the key mode 600. The signed bundle's new SHA-256 is
`b41936650f7b6562d591dd1dfd4c220e8b376d0a38d00f8a02068e2c3fade7c1`, and the verifier's is
`60b48f76ed11d5bd130fcf6f34ea09f74d3cd8320c0cc55cc6b2a7f6cfcd62bc`. Run from an empty folder
with nothing from the project, the verifier printed `Verified: offserve-1.0.0-rc.1, signed by
79cc…c7b9, 345 files` in 19 seconds and left nothing behind. A copy built from the real signature
with one byte of `bundle.json` changed was refused: `Not verified: changed files:
offserve-1.0.0-rc.1/bundle.json`. The signature file holds no entry from the public log.

One limit is written down rather than fixed: the key file sits on the development machine, where
any program running as the user (development tools, an AI assistant) can read it, so only its
password protects it. A production setup would sign on a dedicated offline machine or with a
hardware key; `docs/signing.md` and the known limits say so.

### Files changed
- `bundle/signing-key.pub`: new; the public half of the signing key, which sites' verifiers trust.
- `bundle/sign.py`: new; makes and rotates the signing key, signs a bundle, and writes its verifier.
- `bundle/verify-template.sh`: new; the verifier sites run, before the key is written in.
- `bundle/build.py`: downloads cosign (`--fetch-cosign`), refuses the signing key folder and revoked key files, and ends by pointing to `./dev.sh sign`.
- `bundle/inventory.toml`: pins cosign v3.1.7 (address, size, SHA-256) and the image it runs in.
- `dev.sh`: the new `signing-key` and `sign` commands and their help lines.
- `.gitignore`: keeps signing key files out of git.
- `docs/signing.md`: new; the key, signing, checking at the site, and rotation, in plain words, and what the key's protection does not cover.
- `docs/inventory.md`: the signed 1.0.0-rc.1 bundle's new SHA-256 and its verifier's.
- `docs/known-limits.md`: the key sits on the development machine, protected only by its password; signing needs a person; revocation reaches a site only with a new verifier; the verifier needs free space.
- `tests/e2e/signing-config.sh`: new; checks all the rules offline with a stand-in for cosign.
- `tests/e2e/bundle-config.sh`: checks the build's new last line and the new refused files.
- `.github/workflows/ci.yaml`: runs the new signing test.

---

## Offline bundle build (Phase 6, step 2)

**Date and time:** 2026-12-23 20:36 IST

### What the user wanted
A site with no internet at all must be able to receive offserve as one file and install it. The
user wanted a command that packs everything needed into one archive: every pinned image, the three
models (so rollouts and the eval gate can be shown at the site), the eval datasets, the compose
files, the scripts, the CLI with all its Python packages, the Trivy scanner and its database, and a
list of SHA-256 checksums of every file. The bundle must never contain secrets, certificates,
`.env`, CLI logins, reports, scratch files or private keys.

### Agreed rules
1. `./dev.sh bundle --version X.Y.Z` writes `offserve-X.Y.Z.tar` to `~/offserve-bundles/`, or to `--out DIR`. A missing or malformed version (anything not like `1.0.0` or `1.0.0-rc.1`) stops with exit 2. (you: `./dev.sh bundle`; standard: SemVer 2.0.0; suggestion: a bundle kept outside the repo can never be committed)
2. It never overwrites: if that file already exists, it stops with exit 2 and asks you to remove it or pick another version. (you: ask before deleting)
3. `--plan` writes nothing. It prints every item with its size, the expected bundle size and the free space at the output folder. (you: size and free space before building)
4. Before writing anything it checks there's at least twice the expected size plus 2 GB free. Otherwise it stops and shows both numbers. (suggestion: staging folder plus archive)
5. It never downloads anything and never pulls an image. Anything missing stops it with the exact command that fetches it, for example `docker pull NAME@DIGEST` or `./dev.sh bundle --fetch-wheels`. (you: ask before downloads)
6. Everything that goes in is listed in a checked-in file, `bundle/inventory.toml`: each image with its tag and digest, each model file with name:version, size, SHA-256 and licence, and the CLI's wheels as pinned in `cli/uv.lock`. The builder reads only this list. If anything on this machine differs from it, it stops and names the item. (standard: build-plan step 7.1)
7. Images: postgres, prometheus, grafana, llama.cpp, python, and our gateway, controlplane and migrate, all in one gzip-compressed `docker save` archive. Third-party images are pinned by registry digest; ours by image ID, tagged `offserve-*:X.Y.Z` in the bundle. vLLM is left out, and `bundle.json` says so. Changed by the user: the build stops (exit 2) if our three images were not built from the current commit, and the message says to commit and run `./dev.sh up` first. (you)
8. Models: the three GGUF files for `qwen3-0.6b-gguf` versions 1, 2 and 3, plus `models.json` (name, version, file, size, SHA-256, licence). The fake model and `qwen3-0.6b-gguf-b` are left out. (you)
9. Files: every git-tracked file at the current commit, taken with `git archive HEAD`, never the working folder. Changed by the user: the build stops (exit 2) if tracked files have uncommitted changes, with a message to commit and run `./dev.sh up` first. `--allow-dirty` overrides this check and rule 7's, for testing only, and `bundle.json` then records `"dirty": true`. The live-check bundle must not use it. (you; suggestion: git-ignored secrets and scratch files can't be in HEAD)
10. CLI: the 15 dependency wheels from `cli/uv.lock`, each SHA-256-checked against the lock, plus a ready-to-run `bin/platform`, a Python zip app that needs only `python3` 3.12. (you; standard: hashes from the lock file; suggestion: Ubuntu 24.04 ships python3.12 but not pip or venv)
11. `./dev.sh bundle --fetch-wheels` needs internet. It downloads those 15 wheels once into `~/.cache/offserve-bundle/wheels/`, keeps only those whose SHA-256 matches the lock, and changes nothing else. (suggestion)
12. Trivy is in by default: its image (by digest) and its database, with the database date in `bundle.json` and printed at the end. `--no-trivy` leaves both out. A database older than 7 days gives a warning, not a stop. (you)
13. `MANIFEST`, in `sha256sum` format, lists every file in the bundle with its SHA-256, and `sha256sum -c MANIFEST` passes inside the unpacked bundle. `bundle.json` records the version, git commit, build time, every file's size, every image's tag, digest and ID, the models and the Trivy date. (you; standard: GNU coreutils `sha256sum` format)
14. A forbidden-content check runs before packing. It stops with exit 1 and writes nothing if any staged path is in `secrets/`, `certs/` or `reports/`; a `.env` file (only `.env.example` is allowed); CLI credentials (`credentials.json`, `.offserve-test/`, `*.pw`); a scratch file (`.venv`, `__pycache__`, `.ruff_cache`, `.pytest_cache`, `.trivy-cache`, `*.partial`); or any file containing a private-key marker, or named `*.key`. It names the file. (you)
15. A Trivy secret scan runs offline over the staged files and inside every image before packing. Any finding stops the build and names the file and the rule. Changed by the user: the only allowed finding is `/etc/ssl/private/ssl-cert-snakeoil.key` in the postgres image, matched by its SHA-256 as well, and listed in `bundle.json`; anything else stops the build. (you)
16. The outer archive is a plain `.tar`. It's written as `NAME.tar.partial` and renamed only once complete. A failure or Ctrl-C removes the partial file and the staging folder. (suggestion: never leave a half-written bundle that looks whole)
17. At the end it prints the bundle path, size and SHA-256, and the Trivy database date. It prints no secret. (suggestion)
18. Tests: `tests/e2e/bundle-config.sh` runs offline and in CI, builds a tiny bundle from stand-ins and checks rules 1 to 17; the live check builds the real bundle and runs `sha256sum -c`. (suggestion)
19. `./dev.sh up` and every existing feature work as before. The bundle starts no services and adds no metrics. (you)

### What changed
There is a new command that packs offserve into one file for a site without internet:

```
./dev.sh bundle --fetch-wheels                    # once, with internet: the CLI's Python packages
./dev.sh bundle --version 1.0.0-rc.1 --plan       # what would go in, its size, the free space
./dev.sh bundle --version 1.0.0-rc.1              # builds ~/offserve-bundles/offserve-1.0.0-rc.1.tar
./dev.sh bundle --version 1.0.0-rc.1 --no-trivy   # the same without the scanner (about 220 MB less)
```

The bundle is a plain tar archive (one file that holds many files) of about 2.8 GB. Inside it:
the container images (the packaged programs Docker runs) in one compressed archive, the three
model files, every file of the project at the current commit, the admin CLI as one program that
needs only Python 3.12, the scanner and its database, `bundle.json` (a description of everything
inside) and `MANIFEST` (a SHA-256 checksum, a fingerprint, of every file, so a changed or damaged
file can be found with `sha256sum -c MANIFEST`).

What may go in is written down in `bundle/inventory.toml`, with an exact fingerprint (digest or
SHA-256) for every image and model. If anything on the machine differs, the build stops and says
what. It also stops if the project has uncommitted changes, or if our own images were built from
an older commit: `./dev.sh up` now labels each of our images with the commit it was built from.
So the order is: commit, `./dev.sh up`, then `./dev.sh bundle`. The build never downloads anything;
only `--fetch-wheels` uses the internet, and it keeps a package only if its fingerprint matches the
lock file.

Before packing, two safety checks run: one refuses any file that looks like a secret, a certificate,
a report, a login, a scratch file or a private key, and Trivy's secret scan looks through all the
files and inside every image. The one allowed finding is Debian's placeholder key in the Postgres
image, checked by its exact fingerprint. The archive is written under a temporary name and renamed
only when complete, so a stopped build never leaves something that looks like a finished bundle.

A trial build on this laptop (with `--allow-dirty`, before this change was committed) took 4 min
51 s and gave a 2.8 GB bundle whose 342 files all matched `MANIFEST`; its `bin/platform` ran on
Python 3.12 with nothing installed.

The live check, after the commit: `./dev.sh up` rebuilt and labelled our three images with the
commit (25 s), then `./dev.sh bundle --version 1.0.0-rc.1`, without `--allow-dirty`, built
`~/offserve-bundles/offserve-1.0.0-rc.1.tar` in 6 min 10 s: 2,810,030,080 bytes (2.8 GB), SHA-256
`69dcfb040268d196b5b8df920c8073a0f390a781613721d3409b4ccc2b308e82`, Trivy database of 2026-12-23.
Unpacked, `sha256sum -c MANIFEST` said OK for all 345 files; `bundle.json` says `"dirty": false`,
our three images were built from that commit, and the only secret exception used is the Postgres
placeholder key.

### Files changed
- `bundle/build.py`: the new bundle builder (checks, packing, forbidden-content check, secret scan, manifest).
- `bundle/inventory.toml`: the list of everything the bundle carries, with digests, sizes and SHA-256 hashes, and the one allowed secret.
- `dev.sh`: the new `bundle` command and its help lines; `./dev.sh up` now passes the current commit to the image build.
- `deploy/compose/compose.yaml`: our three images get the label `offserve.git-commit` when they are built.
- `tests/e2e/bundle-config.sh`: checks rules 1 to 19 offline, with stand-ins for Docker and Trivy.
- `.github/workflows/ci.yaml`: runs the new check in CI.
- `docs/known-limits.md`: new limits (rebuild after each commit, version tags left on the machine, no vLLM, the CLI needs Python 3.12, the size is an estimate).
- `docs/inventory.md`: the bundle's measured sizes and build time.

## The chat example's test passes on newer Python too

**Date and time:** 2026-12-23 19:36 IST

### What the user wanted
CI (the automatic checks GitHub runs on every push) failed at the step that tests
`examples/chat.py`: almost every check said "the gateway's certificate is not trusted". The user
wanted it fixed, in the test or CI only unless `chat.py` itself was wrong.

### What changed
Nothing changed in offserve itself, so this change had no rules list: `chat.py` and the real local
CA made by `./dev.sh` were already right (the real certificates pass the strict check below).

The test runs the real `chat.py` against a small stand-in gateway with a throwaway certificate
authority (CA: the file that vouches for the gateway's certificate). Those throwaway certificates
took some of their details from each machine's OpenSSL settings, and the CA was missing one field,
"key usage", which says it may sign certificates. Python 3.13 and newer check certificates
strictly by default and refuse such a CA. On this laptop `uv` ran `chat.py` on Python 3.12, which
does not check that, so the test passed here; in CI it ran on a newer Python and failed.

Now the test writes every certificate field itself, with no machine defaults, and it first checks
that a client with Python's strict checks turned on trusts the stand-in gateway. If that ever
breaks again, the test says so in one line instead of failing every other check.

### Files changed
- `tests/e2e/chat-example.sh`: the throwaway certificates now carry every field strict checks need, and a new first check proves a strict client trusts them.

## Zero-outbound test (Phase 6, step 1)

**Date and time:** 2026-12-23 16:24 IST

### What the user wanted
Phase 6 makes offserve installable at a site with no internet at all. Its main promise is that
nothing in the platform tries to reach outside. The user wanted proof of that: with the whole
stack running and in use (chats, streaming, deploy, eval, rollout, monitoring, scan), and with
Wi-Fi on so that a program that phones home really could, show that no container makes or even
tries a connection outside the stack's Docker networks over a set period.

### Agreed rules
1. `tests/e2e/zero-outbound.sh` runs against the running stack, prints one PASS or FAIL line per check, and exits 0 only if every check passes. (suggestion: same shape as `egress.sh`)
2. It watches for a set period: 10 minutes by default, `--minutes N` to change it (at least 1), and it prints the start and end times. (you: a set period; suggestion: 10 minutes covers many 5-second loop passes and a full rollout)
3. Watched: every container with an address in `offserve_default`, `offserve_backend` or `offserve_models`, including model containers started during the period. (you)
4. Allowed: connections to addresses inside those three networks, and connections coming in through the published ports (8000, 8080, 9090, 3000). (you)
5. Everything else counts as an outbound attempt, whether it got an answer or not: any other address, the Docker host (192.168.65.x), IPv4 or IPv6, TCP, UDP or ICMP. A name lookup that Docker forwards outside also counts as an attempt, and fails the test even though the container cannot be named. (you; suggestion for the Docker host and name lookups, because each is a way out)
6. The watcher runs as a throwaway `python:3.12.16-slim-bookworm` container (already on this machine) on Docker's host network, with NET_ADMIN, to read the connection-tracking table, and NET_RAW, to read DNS questions leaving the VM, and nothing else. It reads the table every second, blocks nothing and is removed at the end. (suggestion: failed attempts stay in that table for 30 to 120 seconds, so reading every second misses none; NET_RAW is the only way to see lookups)
7. During the period the script runs, in this order, then stays idle until the time is up: normal and streamed chats; a deploy and an undeploy; an eval run; a rollout of version 3, which the eval gate rolls back; monitoring reads (a Prometheus query, a Grafana dashboard, the gateway's `/metrics`); `platform audit verify`; `./dev.sh scan`, offline. (you)
8. Proof that the watcher can see: during the period, a throwaway container on `offserve_default` tries one TCP connection to 192.0.2.1:443 and looks up one reserved name, `zero-outbound-probe.example`. If the watcher does not report the connection, the test fails with "watcher blind"; if it does not report the lookup, with "watcher blind (DNS)". Both probes are left out of the verdict. The watcher stores only time, name and type for lookups, never anything else from the packets. (suggestion and you; standard: RFC 5737 reserves 192.0.2.1 as an address that reaches nobody, RFC 2606 reserves `.example`)
9. PASS prints `0 outbound attempts from N containers in M minutes`. FAIL lists each attempt with time, container name, protocol, destination address and port, never any content. For a forwarded lookup, it shows the time, the name and its type, and "container: unknown (Docker asks for every container)", with the containers that were running then. Both are also saved to `reports/zero-outbound-<time>.txt`, which git ignores. (suggestion)
10. Containers that are not part of the stack are ignored, but they are counted in one line. (suggestion: other projects should not fail this test)
11. Before starting, it checks Wi-Fi is on by looking up one outside name from Ubuntu, never from a container. If that fails, or the stack is not up, or no model is ready, it stops with exit 2 and a message saying what to do. (you: Wi-Fi on)
12. It logs in as the temporary admin from `~/.offserve-test/` and prints no key, password or token. Any API key it creates is revoked at the end, even after a failure. (you)
13. It leaves the stack as it found it: same models deployed, same traffic split, watcher and probe containers removed. It never removes images or volumes, and never runs `monitoring.sh`. (you)

### What changed
There is a new test that proves the running platform does not talk to the outside world:

```
tests/e2e/zero-outbound.sh                      # 10 minutes, the temporary admin in ~/.offserve-test/
tests/e2e/zero-outbound.sh --minutes 20 --user claude-temp7
```

While it runs, a small helper container (the "watcher") sits inside the virtual machine that
Docker Desktop uses to run containers. It reads two things there:

- the kernel's **connection-tracking table**, a list Linux keeps of every network connection that
  passes through, including attempts that never got an answer;
- every **DNS question** leaving the machine (DNS turns a name like `example.org` into an
  address; asking for one is the first step of almost any phone-home).

It blocks nothing, so with Wi-Fi on, anything that tried to reach outside would really get through
and would be recorded. During the period, the test uses every feature: a normal and a streamed
chat, a deploy and an undeploy of version 2, an eval run, a rollout of the bad version 3 (which
the eval gate rejects), Prometheus, Grafana and the gateway's numbers, the audit log check, and
the offline image scan. To prove the watcher is not blind, a throwaway container deliberately
connects to an address that reaches nobody (192.0.2.1) and looks up a name that cannot exist
(`zero-outbound-probe.example`); the watcher must see both.

At the end it prints, for example, `PASS  rule 9: 0 outbound attempts from 7 containers in 10
minutes`, or one FAIL line per attempt, with the time, the container, the protocol and where it
tried to go. The same lines are saved in `reports/zero-outbound-<time>.txt`. A name lookup is
made by Docker on behalf of the container, so its line says the container is unknown and lists
the containers that were running. The test uses its own login (yours stays as it is), revokes the
API key it makes, and leaves the same models deployed as before.

Measured on this laptop on 2026-12-23, with Wi-Fi on: `0 outbound attempts from 8 containers in
10 minutes`, both probes seen, every feature step passed (the whole run takes about 10 minutes;
the steps themselves about 4).

`tests/e2e/zero-outbound-config.sh` checks the same rules without a running stack, on a recorded
connection table and recorded DNS packets; it also runs in CI.

### Files changed
- `tests/e2e/zero-outbound.sh`: the new test: checks the stack and Wi-Fi, starts the watcher and the probes, uses every feature, then prints and saves the verdict and puts everything back.
- `tests/e2e/zero_outbound.py`: the watcher (reads the connection table and DNS questions, stores only the fields the rules allow) and the report that turns what it saw into PASS or FAIL lines.
- `tests/e2e/zero-outbound-config.sh`: checks the rules offline, with recorded inputs.
- `.github/workflows/ci.yaml`: runs the offline check in CI.
- `docs/known-limits.md`: two new limits: a looked-up name cannot be tied to one container, and the test only watches the containers, for a set period.

## The chat example picks a model that is ready

**Date and time:** 2026-12-23 15:53 IST

### What the user wanted
`examples/chat.py` always asked for a model named `qwen3-0.6b`, written into the script. The
model actually deployed here is `qwen3-0.6b-gguf`, so the example failed with "model does not
exist" (found during the Phase 5 step 6 live check). The user wanted the example to take the
model from a setting, `OFFSERVE_MODEL`, and otherwise use the first model the gateway offers.

### Agreed rules
1. If `OFFSERVE_MODEL` is set, chat.py uses that model and does not ask the gateway for its list. (you)
2. If it is not set, chat.py calls `GET /v1/models` (with the API key, over HTTPS, trusting the CA) and uses the first model. The gateway's list holds only models that are ready and that this key may use, sorted by name. (you)
3. Its first line names the model it uses and why: `Model: qwen3-0.6b-gguf (first ready model; set OFFSERVE_MODEL to choose)`, or `Model: X (from OFFSERVE_MODEL)`. (suggestion: so a surprise choice is visible)
4. An empty list exits with code 1 and sends no chat: `No model is ready for this key; deploy one (platform deploy MODEL:VERSION --wait) or set OFFSERVE_MODEL`. (suggestion)
5. If the list cannot be read, chat.py exits with code 1 and a one-line reason: `Cannot list models at URL: invalid API key (401)`, or the connection or certificate error, with no traceback. (suggestion: matches the CLI's one-line errors)
6. `OFFSERVE_MODEL` is documented in chat.py's opening notes. dev.sh's printed `OFFSERVE_API_KEY=<key> uv run examples/chat.py` line stays the same and now works with your deployed model. (suggestion)
7. Tests: a new tests/e2e/chat-example.sh runs the real chat.py against a small local HTTPS stand-in gateway with a throwaway CA, offline, one check per rule. It is also added to CI's scripts job. (suggestion)

### What changed
The same command as before now works with whatever model is deployed:

```bash
OFFSERVE_API_KEY=<key> uv run examples/chat.py
# Model: qwen3-0.6b-gguf (first ready model; set OFFSERVE_MODEL to choose)
# Normal: Hello! How can I assist you today?
# Stream: ...
```

To pick a model yourself, set it: `OFFSERVE_MODEL=qwen3-0.6b-gguf OFFSERVE_API_KEY=<key> uv run
examples/chat.py`. Without the setting, the example asks the gateway which models this key may
use and that are ready (the list is sorted by name) and takes the first.

If no model is ready, it stops before sending anything and says how to deploy one. If the list
cannot be read (a wrong or revoked key, nothing listening, an untrusted certificate), it stops
with one line, for example `Cannot list models at https://localhost:8000/v1: invalid API key
(401)`, instead of a long Python error.

### Files changed
- `examples/chat.py`: takes the model from `OFFSERVE_MODEL` or the gateway's list, says which
  on its first line, and explains a failed list in one line.
- `tests/e2e/chat-example.sh`: new; runs the real example against a small stand-in gateway on
  this machine (HTTPS with a throwaway CA) and checks each rule.
- `.github/workflows/ci.yaml`: installs uv in the scripts job and runs the new check.

---

## HTTPS with a local CA, and the image and secret scan (Phase 5, step 6)

**Date and time:** 2026-12-23 15:13 IST

### What the user wanted
Everything the platform serves (the gateway, the control plane, Prometheus and Grafana) still
travelled as plain HTTP, so logins, passwords and tokens could be read on the way. The user
wanted HTTPS everywhere, with certificates made offline on this machine by a local CA
(certificate authority: the one key that vouches for all the others), whose private key never
leaves `secrets/` and is never committed. The CLI, the test scripts, the example, Prometheus
and the calls between services must always check certificates, never turn the check off.
Certificates must be renewed and rotated with one command each.

They also wanted every image scanned for known vulnerabilities and every image and git file
for secrets, with Trivy (a free scanner) pinned to an exact version. The scan must work
offline from a downloaded database, block only on problems we can fix in our own images, and
run in CI on every push and every week, with the database cached between runs.

After the live check, they also wanted the known limits to name what the scan found (unfixed
Debian 12 findings in our images, a placeholder key in the Postgres image) and the 5 minutes
after a Prometheus restart when monitoring.sh's count check can fail, with monitoring.sh
saying so itself.

### Agreed rules
Files (git ignores both folders):

| File | Mode | Purpose |
|---|---|---|
| `secrets/ca.key` | 600 | CA private key |
| `secrets/{gateway,controlplane,prometheus,grafana}_tls.key` | 600 | service keys |
| `certs/ca.crt` | 644 | CA certificate |
| `certs/{gateway,controlplane,prometheus,grafana}.crt` | 644 | service certificates |

1. init, and up when files are missing, create the CA and certs with the host's openssl (3.5.5). No network, no image, no key printed. (you)
2. ECDSA P-256 with SHA-256. The CA lasts 5 years (1826 days), is CA-only, with pathlen 0. Leaf certs last 365 days. (standard: CA/Browser Forum and NIST key sizes)
3. The CA is name-constrained to gateway, controlplane, prometheus, grafana, localhost, 127.0.0.1 and the `TLS_EXTRA_NAMES` entries. (suggestion: a leaked CA key cannot vouch for any other site)
4. Each cert covers its service DNS name, localhost and IP 127.0.0.1. The optional `.env` setting `TLS_EXTRA_NAMES` (for example `myhost,192.168.1.20`) adds names; changing it needs `./dev.sh rotate ca`. (suggestion)
5. ca.key is used only by dev.sh on the host and is on no service's copy list. A config check fails if any service mounts it, or if git does not ignore secrets/ and certs/. (you)
6. Each service gets only its own TLS key, copied by the secrets service (mode 400, owned by its user). `certs/` is mounted read-only. (standard: least privilege)
7. The four published services serve HTTPS only, TLS 1.2 or newer: gateway and control plane via uvicorn; Prometheus via `--web.config.file`; Grafana via `GF_SERVER_PROTOCOL=https`. Ports are unchanged. Plain HTTP fails, with no redirect. (you; TLS 1.2 minimum: standard, RFC 8996)
8. URLs: `https://localhost:8000/v1`, `https://127.0.0.1:8080`, `https://127.0.0.1:9090`, `https://127.0.0.1:3000`; internal: `https://controlplane:8080`, `https://gateway:8000`, `https://prometheus:9090`; model containers and Postgres are unchanged. (you)
9. Health checks use HTTPS with the CA: Python urllib with the CA file (gateway, control plane); `promtool check healthy` (Prometheus); `curl --cacert` (Grafana). (suggestion)
10. New setup line: `export PLATFORM_URL="https://127.0.0.1:8080" PLATFORM_CA_FILE="/home/hp_13/offserve/certs/ca.crt"; alias platform='uv run --project cli platform'` (real path filled in). (you)
11. CLI: trusts PLATFORM_CA_FILE if set, otherwise the system store; refuses http with "PLATFORM_URL must start with https://"; an untrusted certificate gives "the control plane's certificate is not trusted; set PLATFORM_CA_FILE to certs/ca.crt"; no option to skip the check. (you)
12. After the upgrade the user runs `platform login` once; a saved login made for http is never sent to the https address. (suggestion)
13. smoke.sh, monitoring.sh, egress.sh and dev.sh's wait loop use https with `curl --cacert certs/ca.crt`. egress.sh's probe mounts ca.crt read-only. (you)
14. examples/chat.py passes the OpenAI SDK an httpx client trusting `OFFSERVE_CA_FILE` (default certs/ca.crt). Its default URL becomes `https://localhost:8000/v1`. (you)
15. Prometheus scrapes with `scheme: https` and `tls_config ca_file /etc/offserve/certs/ca.crt`. Grafana reaches `https://prometheus:9090` and trusts the CA. (you)
16. Gateway → control plane and control plane → gateway (metrics) use HTTPS, trust only certs/ca.crt, and check the name. (you)
17. A config check fails on `-k`, `--insecure`, `verify=False`, `insecure_skip_verify` or `CERT_NONE` anywhere. (you)
18. up renews a leaf with fewer than 30 days left, or whose names mismatch: "Renewed the TLS certificate of gateway (it had 21 days left); restarted gateway". It warns when the CA has fewer than 180 days left: "the local CA expires on DATE; run ./dev.sh rotate ca". (you; 30 days: suggestion)
19. `./dev.sh certs` prints names and expiry dates, never a key. (suggestion)
20. `./dev.sh rotate tls` makes new leaf keys and certs with the same CA and restarts the 4 services. It is part of `rotate all`. (you)
21. `./dev.sh rotate ca` makes a new CA and all leaves, restarts the 4 services, and reminds the user to re-import into Windows. It is not part of `rotate all`. Step 5's no-lockout rules apply (.new first), and it is audited as secrets.rotate with target tls or ca. (you)
22. Restarts cut chats for a few seconds. (suggestion)
23. One `./dev.sh up` upgrades an install; data, users, keys and models are kept; `up --no-build` stays offline. (you)
24. up prints the Windows command `certutil -user -addstore Root \\wsl$\...\certs\ca.crt`. dev.sh never changes a trust store itself. (suggestion)
25. Known limits: model containers and Postgres stay plain on internal networks; ca.key has no passphrase; there is no revocation list; Firefox has its own trust store; mark fixed: "logins and passwords travel as plain HTTP" and "No HTTPS". (you)
26. Trivy image `aquasec/trivy:0.77.0` (released 2026-12-01), pinned by digest `sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36` (amd64 image sha256:2549d88efbca87517ad102cbd43e741624b5ecd04cb86fa17798774f5a80844c); a 67.0 MB download, about 170 MB on disk (an estimate, to be confirmed after the pull). It is pulled only by `./dev.sh scan --update-db`. (you)
27. The database `ghcr.io/aquasecurity/trivy-db:2` is a 154.7 MB download, roughly 1 GB unpacked (an estimate). It goes into the volume `offserve_trivy-cache`. This is the only network step. (you)
28. `./dev.sh scan` runs Trivy offline: `--network none --skip-db-update --offline-scan`. It prints the database date and warns if the database is older than 7 days; it never blocks on age. With no database it stops: "no vulnerability database; run ./dev.sh scan --update-db once with internet". (you)
29. Images are exported with `docker save` into a mode-700 temporary folder, mounted read-only, and deleted after the scan. Trivy never gets the Docker socket. (suggestion: the socket would give Trivy full control of Docker)
30. Scanned: our three images (offserve-gateway, offserve-controlplane, offserve-migrate); the third-party images present on this machine (Postgres, Prometheus, Grafana, llama.cpp `ghcr.io/ggml-org/llama.cpp:server-b11977`, and `python:3.12.16-slim-bookworm`); vLLM `vllm/vllm-openai:v0.33.0` if present, otherwise "skipped (not on this machine)"; git-tracked files, for secrets. (you)
31. Blocks (exit 1): in our images, CRITICAL or HIGH vulnerabilities that have a fixed version; any secret in our images or in git files. Everything else is report-only. (you)
32. Exceptions go in `.trivyignore.yaml`. Each entry needs a reason (statement) and `expired_at` at most 90 days ahead. (suggestion)
33. Output: a per-image summary table, and the JSON report in `reports/scan-YYYYMMDD-HHMM.json` (git-ignored). Secrets are shown masked. No new metrics. (you; no metrics: the label rules)
34. Tests: dev.sh with stand-ins (creation, modes, names, lifetimes, name constraints, never overwritten, renewal, rotate tls/ca, setup line); unit tests against a real local TLS server (CLI, gateway route loader, control plane metrics reader: CA accepted, unknown CA and wrong name refused, http refused); config checks for rules 5, 7, 9, 15 and 17, and the scan's block/report decisions on fixture reports. (you)
35. Live check: the user's upgrade with `./dev.sh up`, then `platform login`; `openssl s_client -verify_return_error` succeeds on the 4 ports with the CA and fails with another CA; plain HTTP fails; smoke, monitoring once, chat.py, a rollout and rollback with chats; `rotate tls` while chats run; `scan --update-db`, then a scan with Wi-Fi off (the user toggles Wi-Fi); no key in any log. (you)

The user's answers: Q1, pull `aquasec/trivy:0.77.0` by its digest and download the database, and
record the real sizes in `docs/inventory.md`. Q2, keep CRITICAL and HIGH with a fix, as in rule
31. Q3, add a CI scan job with a fresh database, blocking on rule 31; cache the Trivy database
between runs (keyed by date) to avoid 155 MB on every push, and also run it on a weekly
schedule, so new vulnerabilities show up even when the code doesn't change.

While building, the user also approved: Prometheus's health check uses `promtool check ready`
instead of rule 9's `check healthy` (it still asks `/-/ready`, as Phase 3 requires); up refuses a
`TLS_EXTRA_NAMES` entry that is not a host name or IPv4 address; and up stops with "run
./dev.sh rotate ca" if the local CA has expired.

After the live check, the user added (you):

36. Known limits: our images inherit unfixed Debian 12 (bookworm) findings from the Python base image, and moving to a trixie-based image is a future option; the Postgres image's Debian snakeoil key (placeholder, unused, report-only); for 5 minutes after Prometheus restarts, old gateway series can make monitoring.sh's count check differ.
37. When that count check fails, monitoring.sh prints a hint saying so.

### What changed
**Every address is HTTPS now.** After one `./dev.sh up`, the gateway is
`https://localhost:8000/v1`, the control plane `https://127.0.0.1:8080`, Prometheus
`https://127.0.0.1:9090` and Grafana `https://127.0.0.1:3000`. The ports are the same; a plain
`http://` request fails. TLS (the encryption behind HTTPS) 1.2 or newer is required.

**Where the certificates come from.** `./dev.sh init`, or `./dev.sh up` when something is
missing, makes a local CA and one certificate per service with this machine's `openssl`, with
no internet and no new image:

- the CA's private key is `secrets/ca.key` (mode 600) and its certificate `certs/ca.crt`;
- each service has `secrets/NAME_tls.key` and `certs/NAME.crt`;
- the CA may only vouch for gateway, controlplane, prometheus, grafana, localhost, 127.0.0.1
  and anything in the optional `TLS_EXTRA_NAMES` setting in `.env`;
- the CA's key is used only by `./dev.sh`: no container ever sees it (the one service that
  reads `secrets/` sees an empty file in its place), and git ignores `secrets/` and `certs/`.

**What trusts what.** Nothing turns certificate checks off anywhere; a check fails the CI if
anything tries (`curl -k`, `verify=False` and the like).

- The CLI checks the control plane's certificate against `PLATFORM_CA_FILE`, refuses `http://`
  addresses, and says "the control plane's certificate is not trusted; set PLATFORM_CA_FILE to
  certs/ca.crt" when the check fails, before sending anything.
- The gateway and the control plane call each other over HTTPS, trusting only `certs/ca.crt`.
  Prometheus does the same when it reads their numbers, and Grafana when it reads Prometheus.
- `smoke.sh`, `monitoring.sh`, `egress.sh`, the wait in `./dev.sh up` and `examples/chat.py`
  all trust `certs/ca.crt` only.

**The new terminal setup line**, printed by `./dev.sh up`:

```bash
export PLATFORM_URL="https://127.0.0.1:8080" PLATFORM_CA_FILE="/home/hp_13/offserve/certs/ca.crt"; alias platform='uv run --project cli platform'
```

A login saved before the upgrade was for the old `http://` address, so it is never used: the
CLI says "not logged in to https://127.0.0.1:8080; run platform login". Log in once again.

On WSL, `./dev.sh up` also prints the Windows command that makes browsers trust the CA
(`certutil -user -addstore Root "\\wsl$\...\certs\ca.crt"`); `./dev.sh` never changes a trust
store by itself.

**Expiry and rotation.**

- `./dev.sh certs` shows the CA and each certificate with their names and expiry dates.
- `./dev.sh up` renews a certificate that has fewer than 30 days left, has the wrong names, or
  no longer matches its key or the CA, then restarts that service and says so, for example
  "Renewed the TLS certificate of gateway (it had 21 days left); restarted gateway". It warns
  when the CA (5 years) has fewer than 180 days left.
- `./dev.sh rotate tls` gives the four services new keys and certificates from the same CA.
  `./dev.sh rotate all` now does it after the seven secrets.
- `./dev.sh rotate ca` makes a new CA and new certificates; import the new `certs/ca.crt` into
  Windows again.
- Both make everything new first and change nothing if that fails. Both restart the four
  services (chats pause for a few seconds) and are recorded in the audit log as
  `secrets.rotate` with target `tls` or `ca`.

**The scan.** `./dev.sh scan --update-db` (internet) downloads Trivy, pinned by its digest, and
its vulnerability database. After that, `./dev.sh scan` works with no internet:

- it saves each image to a private temporary folder and scans it there, with no network and no
  access to Docker itself;
- it scans our three images, the other images we use that are on this machine (others are
  shown as "skipped (not on this machine)"), and the files git tracks (for secrets);
- it prints a table per image, saves a JSON report in `reports/`, and exits 1 only if one of
  our images has a CRITICAL or HIGH vulnerability with a fix available, or a secret turns up
  in our images or in git files;
- it warns when the database is more than 7 days old;
- exceptions go in `.trivyignore.yaml`, each with a reason and an end date at most 90 days
  ahead.

CI runs the same scan on every push and every Monday, with a fresh database that is kept for
the day.

The first scan (2026-12-23) blocked nothing. Our three images show the same findings as their
Python base image (2 CRITICAL and 87 HIGH, none with a fix yet), and the Postgres image holds
Debian's unused placeholder key, which is only reported.

**monitoring.sh after a restart.** For 5 minutes after Prometheus restarts it still shows the
gateway's numbers from before, so the check "gateway_requests_total matches /metrics" can fail
right after `./dev.sh up` or a rotation. When it does, monitoring.sh now adds a line: wait 5
minutes and run it again.

### Files changed
- `dev.sh`: makes, checks and renews the CA and certificates; adds `certs`, `rotate tls`,
  `rotate ca` and `scan`; waits over HTTPS and prints the new addresses, setup line and Windows
  command.
- `deploy/compose/compose.yaml`: the four services serve HTTPS with their own certificate and
  key, call each other over HTTPS trusting the CA, mount `certs/` read-only, and check their
  health over HTTPS; the secrets service copies each TLS key and sees an empty file in place
  of the CA's key.
- `deploy/compose/prometheus/prometheus.yml`: Prometheus reads both pages over HTTPS, trusting
  only the CA.
- `deploy/compose/prometheus/web.yml`: new; makes Prometheus serve HTTPS.
- `deploy/compose/prometheus/promtool.yml`: new; lets Prometheus's health check trust the CA.
- `deploy/compose/grafana/provisioning/datasources/prometheus.yaml`: Grafana reaches
  Prometheus over HTTPS, trusting the CA.
- `deploy/scan/evaluate.py`: new; decides what the scan blocks, prints the table, writes the
  report, and checks the exceptions file.
- `.trivyignore.yaml`: new; the (empty) list of scan exceptions, with how to add one.
- `.gitignore`: ignores `certs/`, `reports/` and CI's copy of the scan database.
- `.env.example`: documents `TLS_EXTRA_NAMES`, the new key files, and the https address for a
  changed port.
- `gateway/src/gateway/core/config.py`, `gateway/src/gateway/main.py`,
  `gateway/src/gateway/features/routing/repository.py`: the gateway reads the model list over
  HTTPS, trusting only the CA file it is given.
- `controlplane/src/controlplane/core/tls.py`: new; builds "trust only this CA" for HTTPS calls.
- `controlplane/src/controlplane/core/config.py`, `controlplane/src/controlplane/main.py`: the
  control plane reads the gateway's numbers over HTTPS, trusting only the CA.
- `controlplane/src/controlplane/features/audit/rotation.py`: records `tls` and `ca` rotations.
- `cli/src/platform_cli/core/config.py`, `cli/src/platform_cli/core/client.py`: the CLI uses
  HTTPS only, trusts `PLATFORM_CA_FILE`, and explains an untrusted certificate.
- `examples/chat.py`: uses HTTPS and trusts the local CA.
- `tests/e2e/smoke.sh`, `tests/e2e/monitoring.sh`, `tests/e2e/egress.sh`: use HTTPS and trust
  only the local CA; monitoring.sh also prints the 5-minute hint when its count check fails.
- `tests/e2e/tls-config.sh`: new; checks certificate creation, names, lifetimes, renewal,
  rotation, the Compose and Prometheus and Grafana settings, and that nothing turns checks off.
- `tests/e2e/scan-config.sh`: new; checks what the scan blocks, the exceptions file, how Trivy
  is run offline, and the CI job.
- `tests/e2e/secrets-config.sh`, `tests/e2e/hardening-config.sh`,
  `tests/e2e/monitoring-config.sh`, `tests/e2e/users-config.sh`, `tests/e2e/dev-up-no-build.sh`:
  expect the HTTPS addresses, the new setup line, the TLS keys and `rotate all` ending with tls;
  monitoring-config.sh also checks that monitoring.sh prints the 5-minute hint on failure.
- `cli/tests/test_https.py`, `gateway/tests/test_https.py`,
  `controlplane/tests/core/test_https.py` and a `tls_helpers.py` beside each: new; test against
  a real local HTTPS server with throwaway certificates.
- `cli/tests/conftest.py`, `cli/tests/features/keys/test_commands.py`,
  `cli/tests/features/users/test_commands.py`: use https addresses.
- `controlplane/tests/core/test_rotation_support.py`: checks that tls and ca rotations are
  recorded.
- `.github/workflows/ci.yaml`: runs the two new checks, adds the scan job with a daily database
  cache, and runs every Monday too.
- `docs/known-limits.md`: marks plain-HTTP logins and "no HTTPS" fixed; adds the new limits
  (plain model and database connections, no passphrase on the CA key, no revocation, Firefox,
  renewal only by `up`, `TLS_EXTRA_NAMES` needs a new CA, scan database age and scope, the
  Debian 12 findings in our images, the Postgres placeholder key, and monitoring.sh right after
  a Prometheus restart).
- `docs/inventory.md`: records the Trivy image and database with their real sizes, and how long
  a scan took.
- `docs/phase-1.md`, `docs/phase-2.md`: show the https setup line.

---

## Secret files, rotation, and locked-down containers (Phase 5, step 5)

**Date and time:** 2026-12-23 13:55 IST

### What the user wanted
The platform's seven secrets (database passwords, internal tokens, the admin token and the Grafana password) were lines in `.env` and were handed to the containers as environment variables, where anyone allowed to run `docker inspect` could read them. The user wanted them moved into secret files, a safe way to change ("rotate") each one, and every container to run as a normal user on a read-only filesystem. An existing install had to upgrade with one command, with nothing lost and nobody locked out, and the printed setup lines had to stay correct.

### Agreed rules
*Secret files*
1. The seven secrets in the table move from `.env` into `secrets/`, one value per file with no newline. `.env` keeps only the non-secret settings. (you; suggestion: a folder next to `.env`)
2. `./dev.sh init` creates `.env` (settings only) and the seven files with random values. It never overwrites anything and never prints a value. (you)
3. `./dev.sh up` refuses to start if `secrets/` or a file in it can be read by other users, with for example `secrets/admin_token can be read by other users; run chmod 600 secrets/admin_token`. (standard: like ssh's key-file check)
4. `up` adds a missing file with a random value only where a new value takes effect by itself: `admin_token`, `routes_token`, `metrics_token` and `grafana_admin_password`. It never makes up a database password, because that would lock the service out. A missing database password file stops `up` with `secrets/NAME is missing; restore it, or set a new one with ./dev.sh rotate NAME`. (suggestion: no lockout)

*Inside the containers*

5. No secret is in any container's environment, command or labels, so `docker inspect` shows none, for the services and the model containers alike. Each app reads its secrets from files in `/run/secrets/`. This fixes the step 3 limit. (you)
6. Each service gets only its own secrets from the table, as files owned by its own user, mode 400, on a read-only mount. For example, the gateway can't read `admin_token` or `postgres_password`. (suggestion: least privilege)
7. A one-shot `secrets` service replaces `prometheus-token`. At each `./dev.sh up`, before anything else starts, it copies the files into one small Docker volume per service.
   - It uses the Prometheus image already here, so no new image.
   - It has no network and a read-only root.
   - It runs as root only to set file owners, with just the `CHOWN`, `DAC_OVERRIDE` and `FOWNER` capabilities.

   (suggestion: I tested this on your Docker; Compose's own secrets keep your user and mode 600, so other users can't read them)
8. If a file is missing or empty, `secrets` fails with `missing secrets/NAME; run ./dev.sh up`, and nothing that needs that secret starts. An app whose secret file is missing, empty or too short refuses to start, with an error naming the file but never its contents. (standard: fail closed)

*Upgrading with one command*

9. On an install whose secrets are still in `.env`, `./dev.sh up` moves each value, unchanged, into its file, then removes those lines from `.env`. It says `Moved 7 secrets from .env to secrets/ (values unchanged)`. Because the values are the same, database users, logins, sessions, API keys, the CLI and Grafana all keep working, and no data is touched. An old `.env` with `ADMIN_TOKEN` starts this way. (you)
10. The move is safe to interrupt: all files are written and read back before any `.env` line is removed, and a rerun finishes the job. If a value is in both places and they differ, `up` stops and changes nothing: `ADMIN_TOKEN in .env differs from secrets/admin_token; keep one and delete the other`. No other copy of a secret is made. (suggestion)
11. The upgrade removes the old `prometheus-token` container and its volume, and restarts Postgres, migrate, the gateway, the control plane, Prometheus and Grafana once (a few seconds). Model containers keep running as they are until their next start. (you)

*Rotation*

12. `./dev.sh rotate NAME` sets a new random value for one secret, applies it, and restarts only what reads it. It never prints the value, and says for example `Rotated routes_token; restarted gateway and controlplane`. `./dev.sh rotate all` does all seven, in an order that can't lock anything out. (you)
13. How each secret is rotated:
    - **`postgres_password`, `gateway_db_password`, `controlplane_db_password`:** first the database user's password is changed, from inside the Postgres container over its local socket. So the old value isn't needed, which is also how a lost one is replaced. Then the file is written, then the service that uses it restarts. The new password never appears on a command line or in a log, including Postgres's own logs. (standard: PostgreSQL's ALTER ROLE warning)
    - **`admin_token`:** new file, then the control plane restarts. Once the first admin exists, this token opens nothing anyway.
    - **`routes_token`:** new file, then the gateway and control plane restart together. Meanwhile the gateway keeps its last route list.
    - **`metrics_token`:** new file, Prometheus's copy updated, then the gateway and control plane restart. At most one Prometheus scrape fails.
    - **`grafana_admin_password`:** new file, then Grafana is recreated. Dashboards come from files, so nothing is lost; open Grafana sessions end.
    - **Users' passwords and API keys** don't change here: `platform passwd`, `platform keys create` and `platform keys revoke` already cover them. (you)
14. A gateway restart (for `gateway_db_password`, `routes_token` or `metrics_token`) cuts chats in progress for a few seconds. The control plane restarting pauses the CLI for a few seconds. (you: the restarts are acceptable for an admin-run rotation; keep a known-limits line)
15. No lockout:
    - The new value is written to `secrets/NAME.new` first, and replaces the file only once the change has worked.
    - If it fails, the old value stays in use, the `.new` file is deleted, and the command exits with 1 and the reason.
    - If a rotation was interrupted, the next `rotate` or `up` finishes or undoes it. For a database password, it keeps whichever value the database accepts. (you)
16. Each rotation is recorded in the audit log as `secrets.rotate`, with user `local:<your OS user>`, role `local`, and the secret's name as the target. The value is never recorded. (suggestion: same as reset-admin)

*Non-root and read-only*

17. Every service runs as a non-root user:
    - gateway, control plane and migrate: 10001;
    - Postgres: 999;
    - Prometheus: 65534;
    - Grafana: 472.

    Only the one-shot `secrets` runs as root (rule 7). (you; standard: CIS Docker Benchmark 4.1)
18. Every service has a read-only root filesystem. Each one writes only to its data volume (Postgres, Prometheus) and to small in-memory folders: `/tmp` everywhere, plus `/var/run/postgresql` for Postgres and `/var/lib/grafana` for Grafana, which rebuilds it at every start anyway. (you; standard: CIS 5.12)
19. Every service also gets `no-new-privileges` and drops all Linux capabilities. The only exception is `secrets` (rule 7). (suggestion; standard: CIS 5.3 and 5.25)
20. llama.cpp and fake-engine model containers run as uid 10001, with a read-only root filesystem, an in-memory `/tmp`, `no-new-privileges` and no capabilities. If that user can't read the model files, the deploy fails with `model files are not readable by the model server's user (uid 10001); run chmod -R a+rX <folder>`. (suggestion)
21. vLLM model containers stay as they are, with the known-limits line "vLLM model containers still run as root; untested without a GPU". No untested changes. (you)

*Scripts, docs, limits and checks*

22. `monitoring.sh` and the docs read secrets from the files. `smoke.sh` and `examples/chat.py` need no change. No new images and no new metrics. (you)
23. Known limits:
    - Mark fixed: "secrets in `.env` and environment variables", and step 3's "`docker inspect` shows the tokens".
    - New: each service's secrets also sit in a Docker volume, readable by anyone who can run Docker.
    - New: anyone who can run Docker can reset the database passwords (Docker access already means root).
    - New: the restarts in rule 14. (suggestion)
24. Tests:
    - **Unit tests:** the apps read their secrets from files, errors never show a value, and the CLI's new option.
    - **`dev.sh` with stand-ins:** `init`; the upgrade, including an interrupted run and conflicting values; the permission check; `rotate` (its order, failure keeps the old value, nothing printed).
    - **A config check:** no secret in any service's environment; each service's user, read-only root and capabilities; which secrets each service gets.
    - **Real-Docker tests:** the user and read-only root of model containers. (you)
25. Printed hints from `./dev.sh up`:
    - First admin: `platform admin init --admin-token-file secrets/admin_token`. This is a new option; `PLATFORM_ADMIN_TOKEN` still works.
    - Grafana password: `cat secrets/grafana_admin_password`.

    (you; suggestion: a file option, so the token never sits in an environment variable)
26. The live check:
    - Your real upgrade with `./dev.sh up`.
    - No secret in `docker inspect` of any container.
    - Each container's user and read-only root (a write to `/` fails), and each service can read only its own secrets.
    - Every secret rotated once, each followed by a check that what uses it still works.
    - Then `smoke.sh`, `monitoring.sh` once, a short rollout and rollback, the audit entries, and a check that no secret appears in any log. (you)

27. On an upgrade from an `.env` made before Phase 5 step 2 (no `CONTROLPLANE_DB_PASSWORD` line), `./dev.sh up` adds a random `secrets/controlplane_db_password`, as step 2 did, because that database user does not exist yet; the migrate service creates it with this password. (you: approved while building, when it turned out rule 4 would otherwise stop such an install)

Added by the user when approving: a config check (also in CI) fails if `secrets/` is not ignored by git, and the live check confirms `git status` shows nothing from `secrets/` after the upgrade. (you)

### What changed
**Secrets are files now.** The seven secrets live in a `secrets/` folder next to `.env`, one value per file (the folder can only be opened by you: mode 700; each file can only be read by you: mode 600). git ignores the folder. `.env` keeps only settings such as `MODELS_DIR`.

| Before (line in `.env`) | Now (file) |
|---|---|
| `POSTGRES_PASSWORD` | `secrets/postgres_password` |
| `GATEWAY_DB_PASSWORD` | `secrets/gateway_db_password` |
| `CONTROLPLANE_DB_PASSWORD` | `secrets/controlplane_db_password` |
| `ADMIN_TOKEN` | `secrets/admin_token` |
| `ROUTES_TOKEN` | `secrets/routes_token` |
| `METRICS_TOKEN` | `secrets/metrics_token` |
| `GRAFANA_ADMIN_PASSWORD` | `secrets/grafana_admin_password` |

**Upgrading is one command.** On an install whose secrets are still in `.env`, `./dev.sh up` moves each value, unchanged, into its file, checks the files, and only then removes the lines from `.env`. It prints `Moved 7 secrets from .env to secrets/ (values unchanged)`. Because the values do not change, logins, API keys, data and Grafana keep working. If a value is in both places and they differ, it stops and changes nothing. An install so old that `.env` has no `CONTROLPLANE_DB_PASSWORD` (from before step 2) gets a random one, as before, because its database user does not exist yet.

**Each service gets only its own secrets.** A new one-shot helper, the `secrets` service, runs before everything else at each `./dev.sh up`. It copies each service's secrets into a small Docker volume of that service's own, as files only that service's user can read, and the service reads them from `/run/secrets`. For example, the gateway cannot read the admin token. No secret is in any container's environment, so `docker inspect` shows none. If a file is missing or empty, the helper stops with `missing secrets/NAME; run ./dev.sh up`, and the services that need it do not start.

**`./dev.sh up` checks the folder.** If `secrets/` or a file in it can be read by other users, it stops, for example: `secrets/admin_token can be read by other users; run chmod 600 secrets/admin_token`. A missing token or Grafana password is made up at random (`Added a random secrets/routes_token (read it with: cat secrets/routes_token)`). A missing database password is never made up, because the database still has the old one: `secrets/NAME is missing; restore it, or set a new one with ./dev.sh rotate NAME`.

**Rotating a secret.** `./dev.sh rotate NAME` gives one secret a new random value and restarts only what uses it, for example:

```
$ ./dev.sh rotate routes_token
Rotated routes_token; restarted gateway and controlplane
```

`./dev.sh rotate all` does all seven: database passwords first, Grafana last. A database password is changed in the database first, from inside the Postgres container. Postgres is given only a scrambled form of it (a "SCRAM hash", the form Postgres itself stores), so the new password never appears on a command line or in a log. If that step fails, nothing changes. The new value waits in `secrets/NAME.new` until everything has worked. If a rotation is cut off half way, the next `up` or `rotate` finishes or undoes it, keeping whichever database password the database accepts. Each rotation is written to the audit log as `secrets.rotate`, with your login name on this machine, never the value.

**Containers are locked down.** Every service runs as a normal user instead of root: the gateway, the control plane and migrate as 10001, Postgres as 999, Prometheus as 65534 and Grafana as 472. Each has a read-only root filesystem (it can write only to its data volume and small in-memory folders such as `/tmp`). Each also drops all Linux "capabilities" (special root powers) and cannot gain new ones. llama.cpp and fake-engine model containers run the same way, as 10001. If that user cannot read a model's files, the deploy fails with `model files are not readable by the model server's user (uid 10001); run chmod -R a+rX <path>`. vLLM containers are unchanged.

**New printed hints.** `./dev.sh up` now prints:

```
platform admin init --admin-token-file secrets/admin_token
```

and, for Grafana, `password: cat secrets/grafana_admin_password`. The one-line terminal setup (`export PLATFORM_URL=...; alias platform=...`) is unchanged. `PLATFORM_ADMIN_TOKEN` still works for `platform admin init`.

### Files changed
- `dev.sh`: `init` writes `secrets/`; `up` moves secrets out of an old `.env`, checks the folder's permissions, adds missing tokens, finishes interrupted rotations, removes the old `prometheus-token` container and volume, and prints the new hints; the new `rotate` command.
- `deploy/compose/compose.yaml`: the `secrets` service replaces `prometheus-token`; every service reads its secrets from files in its own volume, runs as a normal user with a read-only root, no capabilities and `no-new-privileges`.
- `.gitignore`: ignores `secrets/`.
- `.env.example`: settings only, with a list of the secret files.
- `gateway/src/gateway/core/secret_files.py`, `controlplane/src/controlplane/core/secret_files.py`: read a secret from the file named by a `*_FILE` setting, and add the database password to the database address.
- `gateway/src/gateway/core/config.py`, `controlplane/src/controlplane/core/config.py`: use those secret files.
- `controlplane/migrations/versions/0001_initial.py`, `controlplane/migrations/versions/0009_audit_log.py`: read the gateway's and the control plane's database passwords from files.
- `controlplane/src/controlplane/core/scram.py`: makes the SCRAM hash that `rotate` gives Postgres.
- `controlplane/src/controlplane/core/db_login.py`: tells `dev.sh` which password the database accepts after an interrupted rotation.
- `controlplane/src/controlplane/features/audit/rotation.py`: writes the `secrets.rotate` audit entry.
- `controlplane/src/controlplane/runtime/driver.py`, `runtime/engines.py`, `runtime/docker_driver.py`: model containers can be started as a given user, read-only, with no capabilities; llama.cpp and the fake engine use it, vLLM does not.
- `controlplane/src/controlplane/features/deployments/reconciler.py`, `controlplane/src/controlplane/main.py`: the check that model files are readable before a model container starts.
- `cli/src/platform_cli/core/config.py`, `cli/src/platform_cli/features/users/commands.py`: the `--admin-token-file` option of `platform admin init`.
- `gateway/tests/test_secret_files.py`, `controlplane/tests/core/test_secret_files.py`, `controlplane/tests/core/test_rotation_support.py`, `controlplane/tests/runtime/test_hardening.py`, `controlplane/tests/integration/test_docker_driver.py`, `cli/tests/features/users/test_admin_token_file.py`: tests for the rules above.
- `tests/e2e/secrets-config.sh` (new): checks `init`, the upgrade, the permission check, `rotate` and its recovery with stand-ins for Docker, and that git ignores `secrets/`.
- `tests/e2e/hardening-config.sh` (new): checks the Compose file (users, read-only roots, which secrets each service gets) and runs the `secrets` service for real on throwaway volumes.
- `tests/e2e/dev-up-no-build.sh`, `monitoring-config.sh`, `users-config.sh`, `audit-config.sh`, `endpoints-config.sh`: their checks of secrets in `.env` now check the files instead.
- `tests/e2e/monitoring.sh`: reads the metrics token and the Grafana password from `secrets/`.
- `.github/workflows/ci.yaml`: runs the two new checks.
- `docs/known-limits.md`: marks "secrets in `.env`" and "changing the control plane's database password" fixed; adds the limits on Docker access, the root `secrets` service, restarts during rotation, vLLM, model file permissions and read-only containers.
- `docs/phase-1.md`, `docs/phase-2.md`: the new `platform admin init --admin-token-file` line.

---

## Model containers cannot reach the internet (Phase 5, step 4)

**Date and time:** 2026-12-23 13:09 IST

### What the user wanted
For a real offline site, the containers that run the models must not be able to reach the internet, even when the machine itself is online. The user wanted this blocked and proven by a test that runs with Wi-Fi on, without breaking chats, rollouts, evals or monitoring. They first asked for the options for the four published ports (control plane 8080, Prometheus 9090, Grafana 3000, gateway 8000) and chose option A: block what publishes no port, and keep the four published services as they are. Option B, everything internal behind one forwarder container, is written down as the future fix.

### Agreed rules
*Networks*
1. A new Docker network `offserve_models` is marked internal: containers on it can't reach the internet, look up outside names, or reach this machine. (you; standard: Docker internal networks)
2. Every model container (vLLM, llama.cpp, fake engine) starts on `offserve_models` only, under its usual name. The gateway and control plane join that network too, so chats, health checks, draining, evals and rollouts reach models as before. (you)
3. Postgres and migrate move to a second internal network, `offserve_backend`, which only the gateway and control plane also join. So Postgres has no internet, and model containers can't reach the database. (suggestion: same method, no cost)
4. From a model container, only the gateway (needs an API key) and the control plane (needs a login or token) can be reached. Postgres, Prometheus and Grafana can't. (suggestion: follows from 2 and 3)
5. The published ports don't change: gateway 8000 on all interfaces, and control plane 8080, Prometheus 9090 and Grafana 3000 on `127.0.0.1`. These four keep a normal network (option A). (you)

*Keeping it that way*

6. Every 5 seconds, the deployment loop checks each model container's networks. If one is also on another network (an older container, or one connected by hand), the loop moves it without a restart, so chats keep flowing. It connects the container to `offserve_models` under its usual name, then disconnects it from the others. It logs `model container NAME was on network X; moved to offserve_models`. (suggestion: covers the upgrade and keeps rule 2 true)
7. If `offserve_models` doesn't exist, a deploy fails with a reason naming the network and `run ./dev.sh up`. It never starts on another network. (suggestion)

*Upgrade and limits*

8. An existing install upgrades with one `./dev.sh up`. Compose creates both networks and restarts Postgres, migrate, the gateway and the control plane (a few seconds; data is kept). The running `qwen3-0.6b-gguf:1` container is moved by rule 6 within about 5 seconds, without a restart. (you)
9. `./dev.sh up`, `up --no-build`, `down` and `init` work as before. No new images and no new metrics. (you)
10. Known limits:
    - New line, marked fixed: "model containers could reach the internet".
    - New limit: the four published services can still reach the internet. Option B (everything internal behind one forwarder) is the future fix. (you: the option B note)
    - The Docker-socket line adds that the control plane could still start a container on any network. (suggestion)

*Tests*

11. Unit tests with a fake Docker cover rules 2, 6 and 7: model containers start only on the models network, a container found on another network is moved and the warning logged, and a missing network gives the deploy-failed reason. (you)
12. The new `tests/e2e/egress-config.sh` checks without starting anything: both networks are internal, which service is on which network, the ports are unchanged, the control plane's model-network setting, and no new images. (you)
13. The new `tests/e2e/egress.sh` is a live check:
    - It first proves Wi-Fi is on: from the gateway's container, `1.1.1.1:443` and `example.com` must connect. If not, it stops with `FAIL: no internet here, so the block cannot be proven; turn Wi-Fi on`. (you)
14. Then, for every running model container, `egress.sh` checks:
    - It is on `offserve_models` only.
    - From inside its network, these fail: `1.1.1.1:443`, `8.8.8.8:53`, looking up `example.com`, `host.docker.internal`, `postgres:5432`, `prometheus:9090` and `grafana:3000`.
    - `gateway:8000/healthz` answers 200.

    The probes run in a throwaway container that shares the model container's network, using the gateway image already here, so they work whatever tools the model image has. (you; suggestion: how)
15. The full live check:
    - `egress.sh`, then `smoke.sh` (chats) and `monitoring.sh` once.
    - A real rollout from `:1` to `:2` with the eval gate (so evals run), 30-second steps, `--min-requests 5`, and chats in the background.
    - `egress.sh` again while `:2` runs, so a newly started container is checked too.
    - Connect `:2` to `offserve_default` by hand and see it moved back within 10 seconds.
    - Roll back to `:1`. (you)

### What changed
Docker containers talk to each other over **Docker networks**. A network marked **internal** has no way out: a container on it can't reach the internet, can't look up outside names like `example.com`, and can't reach this machine. It can still talk to the other containers on the same network.

The stack now has three networks:

| Network | Internal | Who is on it |
|---|---|---|
| `offserve_models` | yes | every model container, the gateway, the control plane |
| `offserve_backend` | yes | Postgres, migrate, the gateway, the control plane |
| `offserve_default` | no | the gateway, the control plane, Prometheus, Grafana (the four with a published port) |

So a model server, or any code shipped inside a model's files, can now reach only the gateway and the control plane. Before this change the running model container could reach the internet, `example.com`, port 8000 on this machine, Postgres, Prometheus and Grafana. Now each of those attempts fails. Postgres has no internet either. The published ports are unchanged.

The deployment loop also checks every 5 seconds that each model container is on `offserve_models` and nowhere else. If one is found on another network, for example after `docker network connect` by hand, it is moved back without a restart. The control plane log then says, for example: `model container offserve-model-qwen3-0.6b-gguf-2 was on network offserve_default; moved to offserve_models`. If the `offserve_models` network is missing, a deploy fails with `network offserve_models not found; run ./dev.sh up` instead of starting somewhere else.

**Upgrading** needs only `./dev.sh up`. On this laptop the running `qwen3-0.6b-gguf:1` container was moved onto the new network by the loop, without a restart; it kept running for 31 minutes through the upgrade.

**Checking it.** Run `tests/e2e/egress.sh` on a running stack with Wi-Fi on. It first proves the internet is reachable from a normal network (otherwise it stops: the block can't be proven offline). Then it tries every forbidden place from inside each model container's network.

**Live check (as temporary admin claude-temp4, since disabled).**
- `egress.sh` passed every check for the moved container. Before the change, the same container failed 8 of them.
- `smoke.sh` passed 9 of 9, and `monitoring.sh` passed every check.
- A rollout from version 1 to 2 ran its eval gate and reached `complete`. While it ran, `egress.sh` passed for both containers (21 checks).
- Version 2, connected to the normal network by hand, was moved back in under 2 seconds, without a restart.
- A rollback returned to version 1, and its new container passed `egress.sh` too.
- All 252 background chats got a 200. No secret appeared in any log or in the audit log, and the audit chain was intact.

### Files changed
- `deploy/compose/compose.yaml`: adds the internal `offserve_models` and `offserve_backend` networks, puts each service on its networks, and tells the control plane to start models on `offserve_models`.
- `controlplane/src/controlplane/core/config.py`: the model network now defaults to `offserve_models`.
- `controlplane/src/controlplane/runtime/driver.py`: the driver can now move a model container onto its own network only, and reports what it moved.
- `controlplane/src/controlplane/runtime/docker_driver.py`: does that move with Docker (connect under the same name first, then disconnect), and gives a clear reason when the model network is missing.
- `controlplane/src/controlplane/features/deployments/reconciler.py`: the deployment loop checks every model container's networks each pass and logs each move.
- `docs/known-limits.md`: marks "model containers could reach the internet" fixed, adds that the four published services can still reach the internet (with option B as the future fix), and notes on the Docker-socket line that a container could still be started on any network.
- `.github/workflows/ci.yaml`: runs the new `egress-config.sh`.
- `tests/e2e/egress-config.sh`: new; checks the networks, ports, images and known limits without starting anything.
- `tests/e2e/egress.sh`: new; the live proof on a running stack.
- `controlplane/tests/runtime/test_egress.py`: new; the deployment loop's move and warning, and the default network setting.
- `controlplane/tests/fakes/runtime.py`: the fake Docker now keeps each container's networks and can connect one by hand.
- `controlplane/tests/integration/test_docker_driver.py`: new tests on real Docker. A container on an internal network can't reach the internet while a normal network can, and moves keep the container's name without a restart. A missing network gives the clear reason. These tests use their own label, so a running stack's control plane doesn't remove their containers.

---

## Tokens for the internal endpoints (Phase 5, step 3)

**Date and time:** 2026-12-23 12:37 IST

### What the user wanted
Some of the platform's pages could be read by anyone who could reach them. The gateway got the list of models from the control plane's `/internal/routes` with no password, and both `/metrics` pages (the numbers Prometheus collects) were open. The control plane also showed its API description at `/docs`, `/redoc` and `/openapi.json`. The user wanted those pages closed, with a token for the gateway's requests to the control plane and one for Prometheus's requests to both services. The only pages left open without a token would be chat, models and health. The token must never be written in `prometheus.yml` in git. Grafana, `monitoring.sh` and Phase 4 rollouts (which read the gateway's numbers) had to keep working, and an existing install had to upgrade with one `./dev.sh up`.

### Agreed rules
*Tokens*
1. Two new random secrets in `.env`: `ROUTES_TOKEN` (for `/internal/routes`) and `METRICS_TOKEN` (for both `/metrics` pages). `./dev.sh init` writes them, `./dev.sh up` adds missing ones, and neither is ever printed. (you: tokens; suggestion: two tokens, so each opens only its own page)
2. Each protected endpoint checks `Authorization: Bearer <token>` with a constant-time comparison. A missing or wrong token gets 401 `missing or wrong token`, without naming the token it expected. (standard: HTTP 401, OWASP)
3. No token value ever appears in a log line, error message, metric label or audit row. (you)
4. Compose refuses to start without them, with `set ROUTES_TOKEN in .env (./dev.sh up adds it)` (and the same for `METRICS_TOKEN`). (suggestion: same as the other secrets)

*Endpoints*

5. The control plane's `/internal/routes` needs `ROUTES_TOKEN`, and the gateway sends it on every 2-second refresh. (you)
6. If the control plane refuses the gateway's token, the gateway keeps its last route list, as when the control plane is down, so chats keep working. It logs a warning, at most once a minute and never with the token: "control plane refused the routes token; using the last route list". (suggestion: a mistake shouldn't stop traffic; you: the warning)
7. The gateway's `/metrics` and the control plane's `/metrics` need `METRICS_TOKEN`. (you)
8. The control plane's `/docs`, `/redoc` and `/openapi.json` answer 404. (you)
9. Only these stay open without a token:
   - gateway: `/healthz`, `/v1/models` and `/v1/chat/completions` (these need an API key);
   - control plane: `/healthz`, `/admin/login`, and `/admin/init` (needs `ADMIN_TOKEN`).

   A test walks every route of both services and fails on any other open one. (you; suggestion: the test)

*Prometheus*

10. `prometheus.yml` in git names only a file path for both jobs: `authorization: {credentials_file: /run/secrets/metrics_token}`. A config check fails if any token value appears in it. (you; the path was changed from `/etc/prometheus/secrets/metrics_token` with your approval, because Docker cannot mount the token volume inside Prometheus's read-only config folder)
11. A one-shot Compose service, `prometheus-token`, runs once before Prometheus starts, using the Prometheus image already on disk and no network. It writes `METRICS_TOKEN` into a small named volume, as a file owned by `nobody` with mode 400, and Prometheus mounts that volume read-only. No token file is created on the host. (suggestion: no new image; "no network" added with your approval)
12. Prometheus reads that file on every scrape, so a changed token is used after the next `./dev.sh up` without a restart. Both targets stay `up`. (standard: Prometheus `credentials_file`)

*Existing readers keep working*

13. When the control plane reads the gateway's `/metrics` for the canary checks, it sends `METRICS_TOKEN`. If the gateway refuses it, the rollout neither advances nor rolls back on numbers (Phase 4 rule 18, unchanged), and the dead-canary check still works. (you)
14. Grafana is unchanged: it reads only Prometheus, which stays without a login on `127.0.0.1:9090`. (you)
15. `monitoring.sh` reads `METRICS_TOKEN` from `.env` into a variable, never printed, for its direct `/metrics` checks. The old check "the control plane's `/metrics` answers without the admin token" becomes "401 without `METRICS_TOKEN`, 200 with it", for both pages. (you)
16. `smoke.sh`, `examples/chat.py` and the CLI need no change. (suggestion)

*Upgrade, limits and checks*

17. An existing install upgrades with one `./dev.sh up`: the tokens are added to `.env` and the token volume is filled, with nothing done by hand. (you)
18. No new metrics and no new images. (you)
19. In `docs/known-limits.md`:
    - The route-list and both `/metrics` lines are marked fixed.
    - New: the tokens are still plain environment variables, shown by `docker inspect` (including the one-shot container's) until step 5.
    - New: one metrics token is shared by Prometheus and the control plane.
    - New: Prometheus itself still has no login (`127.0.0.1` only). (suggestion)
20. The live check:
    - Calls each endpoint without and with its token.
    - Checks that both Prometheus targets are `up`.
    - Runs `monitoring.sh` once, which covers Grafana.
    - Runs a short real rollout from `qwen3-0.6b-gguf:1` to `:2` (30-second steps, `--min-requests 5`, chats running in the background) to `complete`, then rolls back to `:1`. This proves the control plane still reads the gateway's numbers. It ends with the same model deployed as before. (you: confirm rollouts; suggestion: a real rollout)

### What changed
Three kinds of pages now need a **token** (a long random password that one program sends to another, in an `Authorization: Bearer ...` header):

| Page | Before | Now |
|---|---|---|
| Control plane `/internal/routes` (the model list the gateway reads every 2 s) | open | needs `ROUTES_TOKEN` |
| Gateway `/metrics` and control plane `/metrics` (numbers for Prometheus) | open | need `METRICS_TOKEN` |
| Control plane `/docs`, `/redoc`, `/openapi.json` (API description) | open | gone (404) |

Without the right token the answer is `401` with `missing or wrong token`. Each token opens only its own pages, and an API key or a login opens neither. For example:

```
curl http://127.0.0.1:8080/metrics                → 401 {"detail":"missing or wrong token"}
curl -H @header-file http://127.0.0.1:8080/metrics → 200 (the numbers)
```

**Upgrading.** `./dev.sh up` adds a random `ROUTES_TOKEN` and `METRICS_TOKEN` to an older `.env`. It prints only "Added a random ROUTES_TOKEN to .env (read it with: grep ROUTES_TOKEN .env)", never the value. `./dev.sh init` writes both for a new install. Compose refuses to start if either is missing, and the gateway and control plane refuse to start if either is shorter than 32 characters.

**Prometheus.** `prometheus.yml` names only a file, `/run/secrets/metrics_token`, never the token. A new one-shot container, `prometheus-token`, runs at each `./dev.sh up` before Prometheus starts. It uses the Prometheus image already on the machine and has no network. It copies `METRICS_TOKEN` from `.env` into a small Docker **volume** (storage that Docker manages, not a folder in the project), as a file that only Prometheus's user (`nobody`) can read. Prometheus mounts that volume read-only and reads the file at each scrape. No token file is left on the machine itself. Grafana is unchanged.

**If the tokens don't match.** If the control plane refuses the gateway's `ROUTES_TOKEN`, chats keep working with the last list of models. The gateway log then shows `control plane refused the routes token; using the last route list`, at most once a minute. For rollouts, the control plane sends `METRICS_TOKEN` when it reads the gateway's numbers. If that is refused, the rollout waits instead of moving on, as when the gateway is down.

**Tests and checks.** `tests/e2e/monitoring.sh` now reads `METRICS_TOKEN` from `.env` and sends it from a private header file, never on a command line. It checks that both `/metrics` pages answer 401 without the token and 200 with it. The new `tests/e2e/endpoints-config.sh` checks `.env`, Compose and `prometheus.yml`. It also runs the token writer for real in a throwaway volume.

**Live check (on this laptop, as temporary admin claude-temp3, since disabled).** Every endpoint answered as in the table. Both Prometheus targets were `up`, and the token file was owned by `nobody` with mode 400 on a read-only mount. `smoke.sh` passed 9 of 9 and `monitoring.sh` passed every check. A real rollout of `qwen3-0.6b-gguf` from version 1 to 2 (30 s steps, at least 5 canary chats) reached `complete` in about 2 minutes, and a rollback returned to version 1. All 458 background chats got a 200. No token, key or password appeared in any container log or in the audit log, and the audit chain was intact.

### Files changed
- `gateway/src/gateway/core/config.py`: the gateway needs `GATEWAY_ROUTES_TOKEN` and `GATEWAY_METRICS_TOKEN` (32 characters or more) to start, and never shows a bad value in its error.
- `gateway/src/gateway/core/tokens.py`: new; checks a `Bearer` token in constant time.
- `gateway/src/gateway/features/metrics/router.py`: `/metrics` answers 401 without `METRICS_TOKEN`.
- `gateway/src/gateway/features/routing/repository.py`: sends `ROUTES_TOKEN` when asking for the model list, and recognises a refused token.
- `gateway/src/gateway/features/routing/service.py`: keeps the last model list when the token is refused, and logs the warning at most once a minute.
- `gateway/src/gateway/main.py`: passes the token and a clock (replaceable in tests) to the route list.
- `controlplane/src/controlplane/core/config.py`: the control plane needs `CONTROLPLANE_ROUTES_TOKEN` and `CONTROLPLANE_METRICS_TOKEN` to start.
- `controlplane/src/controlplane/core/security.py`: the check for the internal tokens.
- `controlplane/src/controlplane/features/metrics/router.py`: `/metrics` needs `METRICS_TOKEN`.
- `controlplane/src/controlplane/features/rollouts/gateway_metrics.py`: sends `METRICS_TOKEN` when reading the gateway's numbers for rollouts.
- `controlplane/src/controlplane/main.py`: `/internal/routes` needs `ROUTES_TOKEN`; `/docs`, `/redoc` and `/openapi.json` are turned off; the rollout reader gets the token.
- `deploy/compose/compose.yaml`: passes both tokens to the gateway and the control plane; adds the one-shot `prometheus-token` service and its `promsecrets` volume, which Prometheus mounts read-only and waits for.
- `deploy/compose/prometheus/prometheus.yml`: both scrape jobs read the token from `/run/secrets/metrics_token`.
- `dev.sh`: `init` writes both tokens; `up` adds them to an older `.env`.
- `.env.example`: shows the two new lines.
- `docs/known-limits.md`: marks the open route list and both open `/metrics` pages as fixed, and adds three new limits: tokens visible with `docker inspect` until step 5, one shared metrics token, and Prometheus without a login.
- `.github/workflows/ci.yaml`: runs the new `endpoints-config.sh`.
- `tests/e2e/endpoints-config.sh`: new; checks rules 1, 4, 5, 7, 10 to 12, 15, 17, 18 and 19 without starting the stack.
- `tests/e2e/monitoring.sh`: sends `METRICS_TOKEN` from a private header file; the open-metrics check became 401 without and 200 with the token, for both pages.
- `tests/e2e/monitoring-config.sh`: dummy token values for Compose, a dummy token file for `promtool`, and the image and volume checks allow the new service and volume.
- `tests/e2e/rollouts-config.sh`, `tests/e2e/audit-config.sh`: dummy token values for Compose; the image list counts each image once.
- `gateway/tests/test_internal_tokens.py`, `gateway/tests/fakes/tokens.py`: new gateway tests for rules 2 to 7 and 9, and the fake tokens.
- `gateway/tests/conftest.py`, `gateway/tests/support.py`, `gateway/tests/features/metrics/*.py`, `gateway/tests/features/routing/test_split.py`: the test gateway starts with both tokens, and tests read `/metrics` with the token.
- `controlplane/tests/core/test_internal_tokens.py`: new control plane tests for rules 2 to 5, 7 to 9 and 13.
- `controlplane/tests/conftest.py`, `controlplane/tests/support.py`, `controlplane/tests/core/test_config.py`: the test control plane starts with both tokens.
- `controlplane/tests/features/metrics/test_metrics.py`, `controlplane/tests/features/deployments/test_draining.py`, `controlplane/tests/features/evals/test_evals.py`, `controlplane/tests/features/traffic/test_traffic.py`: read `/metrics` with the token.
- `controlplane/tests/features/users/test_users.py`: the old "route list and `/metrics` stay open" test now checks only `/healthz`.

---

## Audit log (Phase 5, step 2)

**Date and time:** 2026-12-23 11:57 IST

### What the user wanted
With named users in place (step 1), the platform should keep a record of every admin action:
who did it, what, to what, with what result, and when. A security reviewer must be able to
trust that record. It is stored in the database, it can never be changed through the API, and
a change made behind the platform's back must show up. A `platform audit` command should read
it. The platform's own rollout decisions (eval gate, automatic rollback, completion) belong in
it too, as user `system`. An existing install must upgrade by itself, with no hand-written SQL.

### Agreed rules
*What is recorded*
1. Every `/admin` request that changes something (POST, PUT, PATCH or DELETE) writes one audit entry, whether it succeeds, is refused or fails. (you; standard: build-plan 5.3)
2. These are recorded too: logins (success, wrong password, blocked with 429), `admin init` and `./dev.sh reset-admin`. (you: reset-admin; standard: OWASP Logging Cheat Sheet)
3. Read-only requests are not recorded, except refused ones (403). (suggestion: `--wait` asks every second and would flood the log)
4. Requests with no token or an unknown one (401) are not recorded, except failed logins. (suggestion: no person to name, and anyone could flood the log)
5. Each entry has a number, time (UTC), user, role, action (like `deploy` or `keys.revoke`), target (like `qwen3-0.6b-gguf:1`, a key id or a username), result (`ok`, `denied` or `failed`), HTTP status and details. (you: who, what, target, result, time)
6. Details hold the request's settings (for example canary 10) and, for `failed`, the error message. (suggestion)
7. Never stored: passwords, login tokens, API keys or `ADMIN_TOKEN`; a key appears only as its id and its short display prefix. A test checks every row after every action. (you)
8. A failed login for a username that doesn't exist is stored as `(unknown user)`, not the typed text. (standard: OWASP Logging Cheat Sheet: a password typed into the name field)

*Never editable*

9. An action and its entry are saved in one database transaction, so an action is never saved without its entry. (standard: build-plan 5.3)
10. The API offers no way to change or delete entries; such requests get 405. (you)
11. The control plane connects to the database as a new limited user, `offserve_controlplane`, which may add and read audit entries but not change or delete them. It can no longer change any table's structure either. (standard: build-plan 5.3)
12. `./dev.sh up` adds a random `CONTROLPLANE_DB_PASSWORD` to `.env` if it's missing, as it does for Grafana's password, so an old `.env` needs no hand editing. An existing stack upgrades with no hand-written SQL, and a test covers an old `.env` without `CONTROLPLANE_DB_PASSWORD`. (you: existing installs and the test; suggestion: how)

*Tamper check*

13. Each entry stores a SHA-256 hash of the previous entry's hash plus its own contents. A lock makes simultaneous entries line up one after the other. (standard: build-plan 5.4)
14. `platform audit verify` prints `ok: N entries, chain intact, last hash H` and exits 0, or prints `broken at entry #57 (TIME): changed or removed` and exits 1. (standard: build-plan 5.4)
15. A test changes one old row as the database owner, and `verify` names that entry; a deleted middle row is caught too. (standard: build-plan 5.4)

*Reading*

16. `platform audit list [--user U] [--action A] [--since 1h] [--limit 50]` shows TIME, USER, ACTION, TARGET and RESULT, newest first, 50 by default. (you: the command; suggestion: the filters)
17. Only admins may run `audit list` and `audit verify`; reading the audit isn't recorded. (suggestion)
18. No new metrics and no new images. (you)
19. Known limits gain lines for: deleting the newest entries isn't caught, because nothing comes after them (the printed last hash, kept elsewhere, shows it); the log grows with no cleanup; and the database owner (`POSTGRES_PASSWORD`) could rewrite the whole chain consistently. (suggestion)

The user also decided:
- **Question 1** (you): the platform's own rollout decisions are recorded as user `system`, role `system`: eval gate passed (`rollouts.gate-passed`), eval gate failed (`rollouts.gate-failed`), automatic rollback (`rollouts.auto-rollback`) and rollout complete (`rollouts.complete`).

### What changed
Every admin action now leaves a line in an audit log that only grows:

```
$ platform audit list --user claude-temp2
TIME                 USER          ACTION        TARGET               RESULT
2026-12-23 06:26:05  claude-temp2  keys.revoke   c62d50f1-0877-...    ok
2026-12-23 06:26:05  claude-temp2  keys.create   c62d50f1-0877-...    ok
2026-12-23 06:26:05  claude-temp2  teams.create  claude-audit-175e46  failed
2026-12-23 06:26:04  claude-temp2  teams.create  claude-audit-175e46  ok
2026-12-23 06:26:04  claude-temp2  login         claude-temp2         denied

$ platform audit verify
ok: 7 entries, chain intact, last hash 71545ced...
```

Each entry is saved together with the action it describes, so one never exists without the
other. Each entry also carries a "hash": a fingerprint of its own contents plus the previous
entry's fingerprint. Changing or removing any entry later breaks every fingerprint after it,
and `platform audit verify` then names the first broken entry and exits with code 1. A
reviewer can check this without the platform. Each hash is the SHA-256 of the previous hash
(64 zeros for the first entry) followed by the entry's id, time, user, role, action, target,
result, status and details, written as JSON with sorted keys and no spaces.

The control plane no longer uses the database's owner account. It now logs in as its own
database user, `offserve_controlplane`, which can add and read audit entries but not change
or delete them, and cannot change the shape of any table. The rollout controller's own
decisions appear as user `system`. A forgotten-password reset with `./dev.sh reset-admin`
appears as `local:<your login name on this machine>`.

**Upgrading an existing install:** run `./dev.sh up` once (with internet, to rebuild the
control plane image). It adds a random `CONTROLPLANE_DB_PASSWORD` to `.env` and prints `Added a
random CONTROLPLANE_DB_PASSWORD to .env`. The migrate service, which runs as the database owner,
then creates the new database user with that password, once, and the control plane connects
as it. No SQL by hand. Existing logins, teams, keys and models stay as they were.

Live check (as the temporary admin `claude-temp2`, disabled afterwards):
- The database is at migration 0009, and the control plane connects as `offserve_controlplane`.
- That user has only INSERT and SELECT on the audit log. Changing or deleting an entry was
  refused (`permission denied`), and so was changing a table (`must be owner`).
- A login, a wrong login, a team created and then created again, and a key created and revoked
  gave 7 entries with the right results; the key's entry names its id.
- `audit verify` said intact (exit 0).
- `smoke.sh` and `monitoring.sh` passed.
- No password, login token or API key appeared in the audit log or the control plane log.
- No successful read was recorded.
- Disabling `claude-temp2` was itself recorded (`users.disable`, ok 200), and it can no longer
  log in.

### Files changed
- `controlplane/migrations/versions/0009_audit_log.py`: new. The audit table, and the `offserve_controlplane` database user with its limited rights (only add and read on the audit log).
- `controlplane/src/controlplane/core/audit.py`: new. Writes chained entries (with a lock), drops secret fields, and checks the chain.
- `controlplane/src/controlplane/core/db.py`: a request's entry is written just before the action is saved, in the same transaction.
- `controlplane/src/controlplane/features/audit/`: new. The action names and targets, the middleware that records refusals and failures, and the read-only `/admin/audit` and `/admin/audit/verify` endpoints.
- `controlplane/src/controlplane/core/security.py`, `core/permissions.py`, `main.py`: start each changing request's entry, record refused requests, and let only admins read the audit log.
- `controlplane/src/controlplane/features/users/router.py`, `users/service.py`, `users/reset_admin.py`: record logins (naming only users who exist), `admin init` and `./dev.sh reset-admin`.
- `controlplane/src/controlplane/features/keys/router.py`, `keys/service.py`: the key's id and display prefix are known before it is saved, so its entry names it.
- `controlplane/src/controlplane/features/deployments/service.py`, `deployments/router.py`, `rollouts/service.py`, `rollouts/controller.py`: a rollout's deploy and undeploy steps are saved together with the rollout and its entry; the controller records its decisions as `system`.
- `controlplane/src/controlplane/features/teams/service.py`: a duplicate team or an unknown team to update no longer saves an empty change (so no "ok" entry appears before the refusal).
- `cli/src/platform_cli/features/audit/`, `cli/src/platform_cli/main.py`: new `platform audit list` and `platform audit verify`.
- `deploy/compose/compose.yaml`: the control plane logs in as `offserve_controlplane`; the migrate service gets its password.
- `dev.sh`: `init` and `up` add `CONTROLPLANE_DB_PASSWORD`; `reset-admin` passes who ran it.
- `.env.example`: the new password line.
- `controlplane/tests/features/audit/test_audit.py`, `cli/tests/features/audit/test_commands.py`, `tests/e2e/audit-config.sh`: new. Tests for rules 1 to 19 and question 1.
- `controlplane/tests/conftest.py`, `controlplane/tests/features/users/test_users.py`: the tests' control plane now connects as the limited user, as in Compose, and the role grid includes the audit endpoints.
- `tests/e2e/monitoring-config.sh`, `tests/e2e/rollouts-config.sh`, `tests/e2e/users-config.sh`, `.github/workflows/ci.yaml`: a dummy value for the new password when reading the Compose file; the reset-admin call may now carry an option; CI runs the new check.
- `docs/known-limits.md`: new lines for unnoticed removal of the newest entries, the growing log, the database owner's power, what is and is not recorded, and changing `CONTROLPLANE_DB_PASSWORD`.

---

## Smoke test uses a model that is already ready

**Date and time:** 2026-12-23 11:33 IST

### What the user wanted
The end-to-end smoke test (`tests/e2e/smoke.sh`) only worked with one fixed model,
`qwen3-0.6b`, which needs a GPU. It tried to register and deploy that model itself, so it
could not run on this CPU-only laptop. The user wanted it to work with any ready model, such as
`qwen3-0.6b-gguf`, and never to change what is deployed.

### Agreed rules
1. `MODEL=NAME tests/e2e/smoke.sh` tests that model; without `MODEL`, it uses the first `ready` model in `platform status`. (you)
2. With no ready model, it stops with exit 1 and `no ready model; deploy one or set MODEL=NAME`. (suggestion)
3. A `MODEL` with no ready version stops with exit 1 and `MODEL has no ready version; run platform deploy NAME:VERSION --wait first`. The built-in registration and deploy of `qwen3-0.6b` is removed: `smoke.sh` never deploys anything and only uses a ready model. (suggestion: the script cannot know another model's file path; you: never deploy)
4. It prints `using model NAME:VERSION` first. (suggestion)
5. Every check stays as it is, and every chat sends `enable_thinking: false`, so it passes with `qwen3-0.6b-gguf` on this CPU laptop. (you)
6. A new offline check runs `smoke.sh` with stand-ins for the CLI and `curl` to prove rules 1 to 4; then `smoke.sh` runs once in full on the live stack. (you)

### What changed
The smoke test now works with whichever model is already running, and never deploys or
registers one. Before, it always used `qwen3-0.6b` and tried to start it (which fails without a
GPU). Now:

```
$ tests/e2e/smoke.sh
using model qwen3-0.6b-gguf:1
PASS  gateway /healthz
...
Smoke test passed

$ MODEL=qwen3-0.6b tests/e2e/smoke.sh
qwen3-0.6b has no ready version; run platform deploy NAME:VERSION --wait first
```

A new offline check (run in CI too) proves how the model is chosen, using stand-in programs
instead of the real CLI and network. Live run on this laptop, as a temporary admin: all 9
checks passed with `qwen3-0.6b-gguf:1` in 15 seconds.

### Files changed
- `tests/e2e/smoke.sh`: picks a ready model (or a ready version of `MODEL`), names it, and no longer registers or deploys `qwen3-0.6b`.
- `tests/e2e/smoke-config.sh`: new. Checks rules 1 to 5 with stand-ins, so nothing is deployed or sent.
- `.github/workflows/ci.yaml`: runs the new check.

---

## Monitoring check expects 8 deployment states

**Date and time:** 2026-12-23 11:25 IST

### What the user wanted
The live monitoring check (`tests/e2e/monitoring.sh`) failed two checks on a healthy stack.
It still counted 7 deployment states, but Phase 4 added an eighth one, `draining` (a model
that gets no new chats and finishes the ones in progress before it stops). The user wanted the
check to match the platform again.

### Agreed rules
1. `tests/e2e/monitoring.sh` expects 8 deployment states, including `draining`. (you)

### What changed
The monitoring check now expects one count per deployment state, 8 in all, and passes on a
healthy stack again. Before: `FAIL step 6 rules 2 and 4: each model shows all 7 states
(expected 7, got 8)`. After: all checks pass. The offline config check now also compares the
number the live check expects with the states the control plane really has. So the next time
a state is added, it fails at once instead of only on a live run.

### Files changed
- `tests/e2e/monitoring.sh`: expects 8 states instead of 7 in its two state checks.
- `tests/e2e/monitoring-config.sh`: new check that the expected number matches the control plane's list of states.

---

## Named users, login and roles (Phase 5, step 1)

**Date and time:** 2026-12-23 11:20 IST

### What the user wanted
The platform should be safe for a real offline site. Until now everyone shared one admin
password-like value (`ADMIN_TOKEN`), so there was no way to tell who did what or to give
someone less power than full control. The user wanted named people, each with their own
login and a role (admin, deployer or user), checked on every management request. The first
admin should be created safely from the existing `ADMIN_TOKEN`, there should be commands to
create, list and disable users, and an old install must keep starting. A forgotten admin
password should be fixable from the machine itself. Every script and guide that used
`ADMIN_TOKEN` should be updated, and `./dev.sh up` should print the new one-line terminal
setup.

### Agreed rules
*First admin and upgrade*
1. An old `.env` starts unchanged; teams, keys, models and deployments are kept, and API keys keep working. (you)
2. `platform admin init` asks for a username and password and creates the first `admin`; it needs `ADMIN_TOKEN`, passed as `PLATFORM_ADMIN_TOKEN`. (you)
3. If any user exists, it gets 409 `an admin already exists; use platform login`; of two simultaneous runs, only one succeeds. (you: build-plan)
4. `ADMIN_TOKEN` works only for `admin init`; every other endpoint answers it with 401. (you: build-plan)

*Login*

5. `platform login` asks for username and password and gets a random token that expires after 12 hours; only its hash is stored. (you: build-plan)
6. Passwords are stored as argon2id hashes, and never printed, logged or returned. (you: build-plan)
7. Passwords have 15 to 128 characters; others get 422 without echoing the password. (standard: NIST SP 800-63B-4 for the minimum; suggestion: 128)
8. Passwords come from a hidden prompt or `--password-stdin`, never an argument. This also applies to `users create`, `passwd` and `users reset-password`. (suggestion: arguments show in shell history; you: the other commands)
9. A wrong password, unknown user or disabled user gets the same 401 `wrong username or password`. (standard: OWASP Authentication)
10. After 5 failed logins for one username in 5 minutes, further tries get 429 with `Retry-After`; a control plane restart resets the count. (standard: OWASP; suggestion: the numbers)
11. The CLI saves the token in `~/.config/offserve/credentials.json` with mode 600, refuses a file others can read, and sends the token only to the URL it came from. (you: file and mode; suggestion: the rest)
12. A missing, unknown or expired token gets 401 `not logged in or session expired; run platform login`. (standard: HTTP 401)
13. `platform logout` ends the session on the server and deletes the file. (suggestion: shared machines)

*Users*

14. `platform users create NAME --role ROLE [--team TEAM]` asks for a first password; a duplicate name gets 409, a bad role or name 422, an unknown team 404. (you; suggestion: the codes)
15. `--team` is required for `deployer` and refused for other roles. (suggestion: only deployers are tied to a team)
16. `platform users list` shows name, role, team, state and created time, never hashes. (you)
17. `platform users disable NAME` ends that user's sessions at once; `users enable NAME` reverses it. (you: disable; suggestion: enable)
18. Disabling the last active admin gets 409; users can't be deleted. (suggestion: no lockout, names stay traceable)
19. `platform passwd` changes your own password, and an admin can run `platform users reset-password NAME`; both end that user's other sessions. (suggestion: the admin knows the first password)

*Roles*

20. `admin` may do everything; only admins manage users and create or change teams. (you: roles; suggestion: the split)
21. `deployer` may use every model, deploy, logs, eval, traffic and rollout command, and list teams. (suggestion)
22. A `deployer` may create, list and revoke keys only for their own team: creating for another team gets 403, revoking another team's key gets 404. (you: create; suggestion: list and revoke)
23. `user` may only read models, deployment status, eval results, traffic and rollouts, not logs, keys or teams. (suggestion: logs may hold sensitive text)
24. A forbidden action gets 403 `your role (user) may not do this` and changes nothing. (standard: HTTP 403)
25. One permission table covers every `/admin` endpoint; a test tries every role on each and fails if one is missing from it. (you: build-plan)

*Existing features*

26. `ADDED BY` shows the real username for new models; old ones keep `admin`, so that username is refused. (suggestion: no mix-up)
27. `./dev.sh up` prints the `admin init` and `login` lines instead of the permanent `PLATFORM_ADMIN_TOKEN` export, and prints the new one-line terminal setup. (you)
28. `smoke.sh` uses your saved login, and stops with `run platform login first` without one. Every script and guide that used `PLATFORM_ADMIN_TOKEN` is updated. (suggestion: no password in scripts; you: update them all)
29. `/healthz`, `/internal/routes` and `/metrics` stay as they are until step 3; no new metrics or images. (you)

*Forgotten admin password*

30. `./dev.sh reset-admin NAME` asks for a new password with a hidden prompt (or reads it with `--password-stdin`), changes it straight in the database through the control plane container, and ends that user's sessions. It is recorded in the audit log once step 2 exists. (you)
31. It exits 1 with `error: ...` for an unknown user, a user who is not an admin, a disabled admin, or a password of the wrong length, and changes nothing. (suggestion)
32. `./dev.sh help` lists it. (suggestion)

### What changed
Each person now has their own user and logs in. Before, everyone exported the same secret
from `.env`:

```
export PLATFORM_ADMIN_TOKEN="$(grep '^ADMIN_TOKEN=' .env | cut -d= -f2-)"
platform teams create demo
```

Now the terminal setup is one line (`./dev.sh up` prints it):

```
export PLATFORM_URL="http://127.0.0.1:8080"; alias platform='uv run --project cli platform'
```

The first time only, an admin is created with the `ADMIN_TOKEN` from `.env`. This works once,
and the token opens nothing else afterwards:

```
PLATFORM_ADMIN_TOKEN="$(grep '^ADMIN_TOKEN=' .env | cut -d= -f2-)" platform admin init
platform login            # asks for username and password; lasts 12 hours
```

A "token" here is a long random value the CLI receives at login and sends with each request.
It is kept in `~/.config/offserve/credentials.json`, which only you can read (file mode 600).
The control plane keeps only a fingerprint (hash) of it, and of each password a slow,
deliberately expensive hash (argon2id), so a copy of the database gives away neither.

Admins manage people with `platform users create / list / disable / enable / reset-password`.
Anyone can change their own password with `platform passwd` or end their login with `platform
logout`. A disabled user is logged out at once. Every management request now checks the
person's role. An admin may do everything. A deployer may work with models, deployments,
evals, traffic and rollouts, and with API keys of their own team only. A user may only look.
Anything else gets 403 `your role (user) may not do this`. Five wrong passwords for one
username within 5 minutes block that username for the rest of the 5 minutes (429).

If the only admin forgets their password, someone on this machine can run `./dev.sh reset-admin
NAME`. New models now show who added them (`added ... by harshita`); older ones still say
`admin`.

**Upgrading an existing install:** nothing to change in `.env`. One `./dev.sh up` (with
internet, to install the password library) adds the user tables, and then `platform admin
init` and `platform login` are needed once. A `PLATFORM_ADMIN_TOKEN` still exported in an old
terminal no longer works for normal commands.

Live check (as a temporary admin `claude-temp` with its own login folder, disabled
afterwards): login and the mode-600 file worked; no token, a wrong token and the real
`ADMIN_TOKEN` on `/admin/models` all got 401; a second `admin init` got 409; 5 wrong logins
then 429 with `Retry-After: 300`; a new team and key chatted through the gateway (200), and the
revoked key got 401; `./dev.sh reset-admin` ended the old login and only the new password
worked; neither password nor any login token appeared in the control plane log; both users are
stored as `$argon2id$` hashes. `tests/e2e/monitoring.sh` gave two failures that were there
before this change: it still expects 7 deployment states, but Phase 4 added `draining` (8).
`smoke.sh` was not run in full: it registers the `qwen3-0.6b` safetensors model, which needs a
GPU and is not on this laptop. The same key, chat and revoke steps were checked by hand with
the GGUF model.

### Files changed
- `controlplane/migrations/versions/0008_users.py`: new. Adds the `users` and `user_sessions` tables (the gateway's database user cannot read them).
- `controlplane/src/controlplane/features/users/`: new. Users, login, logout, passwords, the failed-login limit, and the `reset_admin` command used by `./dev.sh reset-admin`.
- `controlplane/src/controlplane/core/permissions.py`: new. The one table saying which role may use which endpoint.
- `controlplane/src/controlplane/core/security.py`: checks the login and the role on every `/admin` request; `ADMIN_TOKEN` is now only for creating the first admin.
- `controlplane/src/controlplane/main.py`, `core/http_errors.py`: wire in the new endpoints and checks; new error codes; error answers no longer repeat what was sent, so a password is never echoed.
- `controlplane/src/controlplane/features/keys/router.py`, `keys/service.py`: deployers see, create and revoke keys of their own team only.
- `controlplane/src/controlplane/features/registry/router.py`: records the real username as "added by".
- `controlplane/pyproject.toml`, `controlplane/uv.lock`: the `argon2-cffi` password library.
- `cli/src/platform_cli/features/users/`, `cli/src/platform_cli/core/passwords.py`: new. `admin init`, `login`, `logout`, `passwd` and `users ...`; passwords come from a hidden prompt or stdin only.
- `cli/src/platform_cli/core/config.py`, `core/client.py`, `main.py`: use the saved login (mode 600, only sent to its own address) instead of `PLATFORM_ADMIN_TOKEN`; never follow a redirect.
- `dev.sh`: prints the new one-line setup, `admin init` and `login`; adds `reset-admin`.
- `.env.example`: says `ADMIN_TOKEN` is used once, for the first admin.
- Scripts and guides that used `PLATFORM_ADMIN_TOKEN`: `tests/e2e/smoke.sh` (uses your login), `docs/phase-1.md` and `docs/phase-2.md` (new setup). Checked and needing no change: `tests/e2e/monitoring.sh`, `tests/e2e/rollouts-config.sh`, `tests/e2e/monitoring-config.sh` and `tests/e2e/dev-up-no-build.sh` (only a dummy `ADMIN_TOKEN` for reading the Compose file), and `examples/chat.py` (uses an API key). `docs/phase-1-and-2-verification.md` keeps the old line because it records a past run.
- `tests/e2e/users-config.sh` (new) and `.github/workflows/ci.yaml`: checks for rules 27, 28 and 30 to 32, run in CI.
- `controlplane/tests/features/users/test_users.py`, `cli/tests/features/users/test_commands.py`: new. Tests for rules 1 to 31, including every role on every endpoint.
- `controlplane/tests/conftest.py`, `support.py` and the tests that built their own client (`test_draining.py`, `test_traffic.py`, `test_rollouts.py`, `test_evals.py`, `test_metrics.py`, `test_register.py`), `cli/tests/conftest.py`, `support.py`, `features/keys/test_commands.py`: existing tests now act as a logged-in admin instead of using `ADMIN_TOKEN`.
- `docs/known-limits.md`: the shared admin token is marked fixed; new lines for `ADMIN_TOKEN` staying in `.env`, logins over plain HTTP until step 4, the in-memory failed-login limit, argon2's memory use, users that cannot be deleted, and the 12-hour login.

---

## Eval gate and automatic rollback (Phase 4, step 5)

**Date and time:** 2026-12-23 00:35 IST

### What the user wanted
A new model version should be checked for quality before any user talks to it, and a rollout
should undo itself when the new version misbehaves during its trial period (the "canary": a
small share of real chats sent to the new version first). The demo: version 2 (Q4_K_M, score
47.5) passes the check and is rolled out; version 3 (Q2_K, score 12.5) is refused; a version
that fails during the canary is rolled back on its own. To show the error check live without
downloading anything, a small "fake engine" (a stand-in model server that fails on purpose) can
be registered as a test version, but only when a setting turns it on. During the live check the
speed check wrongly rolled back the good version 2, so the user also asked for that check to be
made less jumpy.

### Agreed rules
1. A rollout gets a new state between `pending` and `canary`: `evaluating`. When NEW is `ready`, the rollout starts a step 2 eval run on it. NEW gets no traffic until the run passes. (you; standard: build-plan 4.6)
2. The dataset is `--dataset NAME:VERSION`, by default the newest `general`. (suggestion: same default as `platform eval run`)
3. Pass mark = the old version's latest finished score on that same dataset version, minus the margin. NEW passes when its score is at or above the pass mark. (you: margin; you: compare with the old version actually serving)
4. The margin is 10 points by default, set with `CONTROLPLANE_EVAL_GATE_MARGIN`. (you)
5. If the old version has no finished score on that dataset, the rollout is refused at the start with 409 `NAME:1 has no eval score on general v1; run platform eval run NAME:1 first`. (suggestion: never guess a baseline)
6. A score below the pass mark ends the rollout in `failed_eval` with the reason `NAME:3 scored 12.5 on general v1, below the pass mark 45.0 (NAME:1 scored 55.0, margin 10)`. NEW is undeployed and the split is never set. (you; standard: build-plan 4.6)
7. A passing score goes on to `canary`. The step 2 eval run id, NEW's score and the pass mark are stored, and the reason line shows `eval passed: 47.5 ≥ 45.0`. (suggestion)
8. If the eval run itself fails, the rollout ends in `failed_eval` with `the eval of NAME:3 failed: <reason>`. The only exception is a control plane restart: then the rollout starts a new eval run. (suggestion: a restart should not fail a rollout)
9. The gateway gets three new metrics with the labels `model` and `state` (`stable` or `canary`), counted only while a rollout is at `canary` or `finishing`: `gateway_rollout_requests_total`, `gateway_rollout_server_errors_total` (5xx answers), and `gateway_rollout_request_duration_seconds` (histogram). (you: labels; standard: build-plan 4.5)
10. The control plane tells the gateway which version is the canary in `/internal/routes`. Neither version appears as a metric label. (you)
11. The control plane reads these counts from the gateway's `/metrics` directly, not from Prometheus. It compares the counts since the current step began, and stores the step's starting counts in the database. (suggestion: exact counts per step, survives restarts, works when Prometheus is down)
12. A check runs on every loop pass once the canary side has at least `--min-requests` chats in the current step. The default is 20, which is about 200 chats in total at 10%. (standard: build-plan 4.6 minimum count; suggestion: 20 on the canary side)
13. Error check: the canary's 5xx rate above the stable side's rate plus 5 percentage points means an automatic rollback. (suggestion: one unlucky error in 20 doesn't trigger it)
14. Speed check: an automatic rollback happens only when the canary's p95 chat duration is above 1.5 × the stable side's p95 AND at least 0.25 s slower. p95 is estimated inside its histogram bucket the way Prometheus's `histogram_quantile` does. `gateway_rollout_request_duration_seconds` gets finer buckets (0.15, 0.2, 0.3, 0.4, 0.75 s); the step 4 histogram's buckets stay as they were. The reason reads `auto rollback: canary p95 X s vs stable p95 Y s, limit 1.5x and +0.25 s`. The check is on by default, `--no-speed-check` turns it off, and the setting is stored and shown in `rollout status`. (standard: build-plan 4.6 and 4.9; you: the 0.25 s minimum, the in-bucket estimate, the finer buckets and the reason wording)
15. A canary deployment that is `restarting` or `failed` during `canary` means an immediate automatic rollback, with the reason `auto rollback: NAME:2 is restarting during the canary`. (you)
16. An automatic rollback does what the hand rollback does (old version at 100% at once, NEW draining, then `rolled_back`), with a reason that starts `auto rollback:` and gives the numbers, for example `auto rollback: canary error rate 15.0% (3/20) vs stable 0.0% (0/180), limit +5 points`. (you; standard: build-plan 4.7)
17. A step advances only after the step time and once the canary has at least `--min-requests` chats in it. Until then it waits, and `rollout status` shows `waiting for N more canary chats` in NEXT STEP. (standard: build-plan 4.6)
18. If the gateway's `/metrics` can't be read, the rollout neither advances nor rolls back on numbers; the dead-canary check of rule 15 still works. If the gateway's counts dropped (it restarted), the step's starting counts are reset. (suggestion)
19. `platform rollout --wait` also prints `  evaluating`, and exits 1 for `failed_eval` with its reason. (suggestion)
20. The labels stay `model` and `state` only. Nothing else is added to the gateway's existing metrics. (you)
21. No new images. Known limits get a line each for: the min-requests wait on a quiet system, a speed check that compares two CPU versions on the same cores, the gateway metrics being read only by the control plane, the baseline that can drift down by up to 10 points per release (a fixed reference score is a future option), a speed check that is rough with few canary chats, and up to about 2 s of failed chats when a canary dies (a gateway retry on another copy is a future option). (you; suggestion)
22. Demo: `:1` → `:2` passes the gate (47.5 ≥ 45.0) and reaches `complete`. Then a rollback to `:1`. Then `:1` → `:3`, refused by the gate (12.5 < 45.0); `:3` loads next to `:1` only, never with `:2`. Then the fake `:4` as the faulty canary (error check, rule 13), and `:1` → `:2` with `docker kill` on the canary (rule 15). (you)
23. A third engine, `fake`, runs `python:3.12.16-slim-bookworm` (already on disk) with a small built-in HTTP server: `/health`, `/metrics`, `/v1/chat/completions`. (standard: build-plan 2.14 and 4.10 case 3)
24. A model file ending in `.fake.json` registers as format `fake`. Registration is refused with 422 unless the control plane setting `CONTROLPLANE_ALLOW_FAKE_ENGINE=true`; the default is false. The refusal says `fake engines are turned off (CONTROLPLANE_ALLOW_FAKE_ENGINE)`. When the setting is false, deploying, rolling out to or evaluating an already registered fake version is refused with the same 422, and the reconciler never starts a fake container. The setting is in `.env.example` as `CONTROLPLANE_ALLOW_FAKE_ENGINE=false` with a one-line comment. (suggestion: a test double must never slip into a real install; you: the addition and `.env.example`)
25. The file holds `error_percent` (0–100) and `answers` (question text → answer). The fake answers a chat by looking up the last user message, and answers `I don't know` when the question isn't in the table. (suggestion)
26. Every chat whose running count is a multiple of 100 ÷ `error_percent` gets 500 `{"error": {"message": "fake engine: injected failure"}}`. At 20%, that is every 5th chat. This is deterministic, so the demo repeats. (standard: build-plan 4.10 "20% of requests"; suggestion: every Nth)
27. A script, `evals/make_fake_model.py DATASET OUT --error-percent 20`, writes the file from a golden dataset. It never edits the dataset. (suggestion)
28. The fit check counts a fake deployment as 0.1 GB of CPU memory. It is still a "version" for the "never three loaded" rule, so it runs next to `:1` only. (suggestion)
29. For the demo, it is registered as `qwen3-0.6b-gguf:4` (`--license apache-2.0`) and undeployed afterwards. It stays registered (but cannot run while the setting is off), so the demo can be repeated. (suggestion; you: keep it registered)
30. Known limits get a line: the fake engine exists only for testing rollouts, is off by default, and passes the gate only because its answers come from the golden dataset itself. (suggestion)

### What changed
A rollout now has a quality gate. Before the new version gets any chats, the platform scores it
on the golden dataset (the fixed set of test questions from step 2) and compares that with the
score of the version currently serving. If the new version scores more than 10 points lower, the
rollout stops with the state `failed_eval` and the new version is stopped:

```
$ platform rollout qwen3-0.6b-gguf:3 --wait
  pending
  evaluating
  failed_eval
error: rollout of qwen3-0.6b-gguf failed the eval gate: qwen3-0.6b-gguf:3 scored 12.5 on general v1, below the pass mark 45.0 (qwen3-0.6b-gguf:1 scored 55.0, margin 10)
```

If it passes, the canary starts as before, but now the platform watches it. The gateway (the
front door that all chats go through) counts chats, server errors and chat times separately for
the "stable" (old) and "canary" (new) side. The control plane reads those counts and rolls back
on its own when the canary has clearly more errors, is clearly slower, or its container has
crashed. The reason always starts with `auto rollback:` and gives the numbers. New options:
`--dataset`, `--min-requests` (canary chats needed per step, default 20) and
`--no-speed-check`. `platform rollout status` has a SPEED column, and NEXT STEP can say
`waiting for N more canary chats`.

The speed check only fires when the canary's p95 (the time 95% of chats finish within) is
both more than 1.5 times the old version's and at least 0.25 s slower, and the p95 is now
estimated more precisely. Before this fix, one slow chat out of 14 made the good version 2 look
twice as slow and rolled it back.

For testing, a "fake engine" can be registered: a tiny Python server, run from an image that is
already on the machine, that answers from a table and fails every 5th chat on purpose. It only
works when `CONTROLPLANE_ALLOW_FAKE_ENGINE=true` is set in `.env`; otherwise registering,
deploying, evaluating or rolling it out is refused with 422.

Live check (on this laptop, 30 s steps, `--min-requests 5`, about one chat per second running
in the background):
- `:1` → `:2`: gate passed (47.5 ≥ 45.0), went 10% → 50% → 100%, `complete` in about 2 minutes;
  all chats got 200 apart from the first 12, sent before the gateway had loaded the brand-new
  test key (401).
- Rollback by hand: `rolled_back`, "rolled back by hand after completion", `:1` back in 21 s;
  44 of 44 chats got 200.
- `:1` → `:3`: `failed_eval` with the reason shown above.
- `:1` → fake `:4`: gate passed (65.0 ≥ 45.0), then `rolled_back` with "auto rollback: canary
  error rate 16.7% (1/6) vs stable 0.0% (0/46), limit +5 points"; 100 chats got 200, 1 got 502.
- `:1` → `:2`, then `docker kill` on the canary: `rolled_back` 11 s later with "auto rollback:
  qwen3-0.6b-gguf:2 is restarting during the canary"; 72 chats got 200, 1 got 503.
- With the setting back to false, registering a fake file and deploying, evaluating or rolling
  out `:4` were all refused with 422.

### Files changed
- `controlplane/migrations/versions/0007_rollout_gate.py`: new. Adds the `evaluating` and `failed_eval` states and the columns for the dataset, scores, pass mark, options and step counts.
- `controlplane/src/controlplane/features/rollouts/controller.py`: runs the eval gate, reads the gateway's counts each step, and makes the error, speed and dead-canary checks.
- `controlplane/src/controlplane/features/rollouts/gateway_metrics.py`: new. Reads the gateway's rollout counts and estimates p95 inside its bucket.
- `controlplane/src/controlplane/features/rollouts/service.py`, `models.py`, `schemas.py`, `router.py`, `errors.py`: the new options, the baseline score and pass mark, and the 409 when the old version has no score.
- `controlplane/src/controlplane/runtime/fake_engine_server.py`: new. The fake engine's small server.
- `controlplane/src/controlplane/runtime/engines.py`, `controlplane/src/controlplane/core/engines.py`: the `fake` engine and its on/off refusal.
- `controlplane/src/controlplane/features/registry/inspection/fake.py`, `inspection/__init__.py`, `inspection/facts.py`, `registry/service.py`, `registry/router.py`: recognise and check `.fake.json` files; refuse them when the setting is off.
- `controlplane/src/controlplane/features/deployments/service.py`, `schemas.py`, `reconciler.py`: refuse to deploy or start a fake version when the setting is off; count a fake as 0.1 GB; tell the gateway which version is the canary.
- `controlplane/src/controlplane/features/evals/service.py`, `router.py`: refuse to evaluate a fake version when the setting is off.
- `controlplane/src/controlplane/core/config.py`, `core/http_errors.py`, `main.py`: the new settings (margin, fake switch, gateway address), the new error codes, and wiring the gate into the deployment loop.
- `gateway/src/gateway/features/metrics/service.py`: the three rollout metrics, with finer buckets for the rollout chat times only.
- `gateway/src/gateway/features/routing/models.py`, `routing/repository.py`, `chat/router.py`, `core/request_context.py`: learn the canary version from the routes and count each chat on the right side.
- `cli/src/platform_cli/features/rollouts/commands.py`: the new options, the SPEED column, the wait message and the `failed_eval` exit.
- `deploy/compose/compose.yaml`, `.env.example`: pass the fake-engine switch (off by default) and the gateway address to the control plane.
- `evals/make_fake_model.py`: new. Writes a fake model file from a golden dataset.
- `controlplane/tests/features/rollouts/test_gate_and_auto_rollback.py`, `controlplane/tests/features/fake_engine/`, `gateway/tests/features/metrics/test_rollout_metrics.py`: new. Tests for rules 1 to 30.
- `controlplane/tests/rollout_helpers.py`, `controlplane/tests/fakes/gateway_metrics.py`, `controlplane/tests/fakes/model_server.py`, `controlplane/tests/conftest.py`: shared test helpers, a stand-in for the gateway's counts, and per-version answers for the fake model server.
- `controlplane/tests/features/rollouts/test_rollouts.py`, `test_draining.py`, `test_routes_and_restarts.py`, `cli/tests/features/rollouts/test_commands.py`: the step 4 tests now pass through the eval gate, and the routes include the canary field.
- `tests/e2e/rollouts-config.sh`: checks for rules 21, 24 and 30.
- `docs/known-limits.md`: new lines for the drifting baseline, the min-requests wait, the rough speed check (shared CPU, few chats), the gateway counts read only by the control plane, a dying canary failing chats for about 2 s, and the fake engine.

---

## Canary rollouts and rollback (Phase 4, step 4)

**Date and time:** 2026-12-22 23:35 IST

### What the user wanted
Changing a model to a new version should be safe. The new version should first get a small
share of the real chats, then more, and finally all of them, with the old version stopped
only after its running answers have finished. Going back to the old version should be one
command, at any time, even after the change is complete. The user wanted this built on the
traffic split (step 3) and draining (step 1), stored so that it survives a control plane
restart, with no new metrics or images. The eval gate and automatic rollback come in step 5.

### Agreed rules
1. `platform rollout NAME:NEW [--canary 10] [--then 50] [--step-time 10m]` starts a rollout and prints `rollout of NAME from version 1 to version 2 started: 10%, then 50%, then 100%, 10m per step`. (you; standard: build-plan 4.9)
2. The old version is the one other version of NAME that is `ready`. With none: 409 `NAME has no ready version to roll out from; deploy one first`. With more than one: 409 `NAME has more than one ready version (1, 3); undeploy all but one first`. (suggestion: never three loaded; a clear "from")
3. `--canary` is 1 to 99, and `--then` must be above `--canary` and below 100. `--step-time` is 10s to 24h. Anything else gets a usage error, and the API answers 422. (suggestion)
4. Only one rollout per model name at a time. A second one gets 409 `a rollout of NAME is already in progress (state: X)`. (suggestion)
5. NEW must be registered (404 otherwise) and must not be the old version (422). If NEW is not deployed, the rollout deploys it with the usual memory fit check. A deploy that doesn't fit is refused with the existing 422, and no rollout is stored. (suggestion)
6. States: `pending` (NEW starting) → `canary` (at the `--canary` %, then the `--then` %) → `finishing` (NEW at 100%, old draining) → `complete`. Rolling back goes from `pending` or `canary` → `rolling_back` (old at 100%, NEW draining) → `rolled_back`. Step 5 adds `evaluating` and `failed_eval`. (standard: build-plan 4.4, adapted)
7. When NEW becomes `ready`, the traffic split becomes NEW `--canary`% / old the rest. After each `--step-time` it moves to `--then`%, then to 100%. (you; standard: build-plan 4.6, without the checks, which are step 5)
8. At 100%, the old version is undeployed with step 1 draining: answers in progress finish, and it stops after at most 60 s. When it is `stopped`, the split is cleared and the rollout becomes `complete`. (you)
9. If NEW turns `failed` while `pending`, the rollout rolls back with the reason `NAME:2 failed to start: <deploy reason>`. (suggestion: nothing to wait for)
10. `platform rollback NAME` during `pending` or `canary` sets old to 100% at once and undeploys NEW with draining. It prints `rolling back NAME to version 1`. When NEW is `stopped`, the split is cleared and the state is `rolled_back` with the reason `rolled back by hand`. (you)
11. `platform rollback NAME` when NAME has no rollout at all: 409 `NAME has no rollout to roll back`. (suggestion; changed by the user to match the rollback after completion)
12. `platform rollout status [NAME]` shows the latest rollout per name: MODEL, FROM, TO, STATE, TRAFFIC (NEW's %), NEXT STEP (time left in the current step, or `-`), REASON. (standard: build-plan 4.7)
13. While a rollout is in progress, `traffic set/clear` on that name, and undeploying either of its two versions, get 409 `a rollout of NAME is in progress; use platform rollback NAME`. (suggestion: one owner for the split)
14. A rollout is stored in the database and continues after a control-plane restart. A step's time counts from when the step began, which is stored. (standard: build-plan 4.4)
15. Steps change on the deployment loop's pass (every 5 s), so a step can start up to 5 s late, and the gateway follows within 2 s more. (suggestion)
16. `platform rollout ... --wait` prints each state or percent change as it happens and returns when the rollout ends. It exits 0 for `complete` and 1 for `rolled_back`, with the reason. (suggestion: one-line demo)
17. The rollout endpoints need the admin token. No new metrics, no new images. (standard: existing admin API; you)
18. Known limits gain a line: on this laptop both versions run on the CPU at once, so each one is slower during a rollout. (suggestion)

The user also decided:
- **Rollback after completion** (you): after a rollout is `complete`, `platform rollback NAME` brings the previous version back. It deploys it (with the fit check), waits until it is ready, moves 100% to it, then drains the new one. This works only for the latest complete rollout of that name, and only if the previous version is still registered. The state becomes `rolled_back` with the reason `rolled back by hand after completion`.
- **`--then`** takes one value, as in build-plan 4.9.
- **Edge case 1** (suggestion, approved): rollback during `finishing` gets 409 `the rollout of NAME is finishing; roll back when it is complete`.
- **Edge case 2** (suggestion, approved): rollback when the latest rollout is already `rolling_back` or `rolled_back` changes nothing and exits 0, with `NAME is already rolling back` or `NAME's latest rollout is already rolled back`.
- **Edge case 3** (suggestion, approved): if, during a rollback after completion, the previous version fails to start, the new version keeps 100%, and the rollout returns to `complete` with the reason `rollback failed: NAME:1 failed to start: <reason>`. The failed copy is stopped.

While building, one wording came up that the rules did not fix: the 422 of rule 5 says
`NAME:1 is already the version serving NAME`. The user accepted it afterwards.

### What changed
**Rolling out a new version.** With version 1 serving:

```
$ platform rollout qwen3-0.6b-gguf:2 --step-time 30s --wait
rollout of qwen3-0.6b-gguf from version 1 to version 2 started: 10%, then 50%, then 100%, 30s per step
  pending
  canary 10%
  canary 50%
  finishing 100%
  complete
rollout of qwen3-0.6b-gguf to version 2 is complete
```

The platform starts version 2 (after the usual memory check), waits until it is ready, and then
uses the traffic split from step 3: 10% of the chats to version 2 (the "canary", a small first
group that tries the new version), then 50%, then 100%. Each share lasts the step time (10
minutes by default). At 100%, version 1 is "drained" as in step 1: it gets no new chats, its
running answers finish, and then it is stopped. The rollout is then `complete` and the split is
removed. Without `--wait`, the command returns at once and the rollout carries on in the
background. A control plane restart in the middle continues it from the same step.

**Watching it.** `platform rollout status` shows the latest rollout of each model: from and to
which version, its state, the new version's share, the time left before the next step, and the
reason it ended. While a rollout runs, `platform traffic set/clear` for that model and
`platform undeploy` of its two versions are refused with
`a rollout of qwen3-0.6b-gguf is in progress; use platform rollback qwen3-0.6b-gguf`.

**Going back.** `platform rollback qwen3-0.6b-gguf` prints
`rolling back qwen3-0.6b-gguf to version 1`.
- **During the rollout:** all chats go to version 1 at once, and version 2 drains and stops.
- **After a complete rollout:** version 1 is started again first. Version 2 keeps every chat
  until version 1 is ready, then version 2 drains. If version 1 cannot start, version 2 keeps
  serving and the rollout says `rollback failed: ...`.
- **Again:** running rollback a second time changes nothing.
- **When finishing:** while version 1 is already draining at the end of a rollout, a rollback
  is refused until the rollout is complete.
- **New version won't start:** the rollout rolls back by itself, with the reason.

**Checked on the laptop** (30 s steps, a chat sent every second during each check, with a
temporary key):
1. `:1` → `:2` with `--wait`: `complete` after 84 s. `:2` was ready, `:1` was stopped and there
   was no split. All 68 chats got 200.
2. `platform rollback` after completion: `:1` was ready again after about 11 s, `:2` drained,
   and the rollout was `rolled_back` 16 s after the command, with the reason
   `rolled back by hand after completion`. All 14 chats got 200. A second rollback said
   `qwen3-0.6b-gguf's latest rollout is already rolled back`.
3. `:1` → `:2` again, then a rollback by hand during the 10% canary: `traffic clear` and
   `undeploy qwen3-0.6b-gguf:2` were refused with 409 during the canary. The rollout was
   `rolled_back` (`rolled back by hand`) 9 s after the rollback. All 20 chats got 200.

At the end only `:1` was ready and there was no split. `:3` was never loaded. The key was
revoked and its file deleted.

### Files changed
- `controlplane/migrations/versions/0006_rollouts.py`: new. The table of rollouts, with at most one in progress per model name.
- `controlplane/src/controlplane/features/rollouts/`: new. Starting and rolling back rollouts and their checks (`service.py`), the steps taken on each loop pass (`controller.py`), the table and its states (`models.py`), the API (`router.py`, `schemas.py`) and the error messages (`errors.py`).
- `controlplane/src/controlplane/features/deployments/reconciler.py`: after each pass over the deployments, the loop now also moves the rollouts on.
- `controlplane/src/controlplane/features/deployments/router.py`: undeploying a version that a running rollout uses is refused.
- `controlplane/src/controlplane/features/traffic/service.py`: changing the split by hand is refused during a rollout, and the rollout can write and remove the split itself.
- `controlplane/src/controlplane/core/http_errors.py`: the status codes of the rollout errors.
- `controlplane/src/controlplane/main.py`: adds the rollout API and connects the rollout steps to the loop.
- `cli/src/platform_cli/features/rollouts/`: new. `platform rollout`, `platform rollout status` and `platform rollback`.
- `cli/src/platform_cli/main.py`: adds the rollout commands.
- `controlplane/tests/features/rollouts/test_rollouts.py`, `cli/tests/features/rollouts/test_commands.py`: new. Tests for rules 1 to 17, the rollback after completion and the three edge cases.
- `controlplane/tests/conftest.py`: empties the new table between tests.
- `tests/e2e/rollouts-config.sh`: checks rules 17 and 18.
- `docs/known-limits.md`: two new lines: both versions share the CPU during a rollout on this laptop, and steps can start a few seconds late.

---

## Traffic split: share a model's chats between two versions (Phase 4, step 3)

**Date and time:** 2026-12-22 23:17 IST

### What the user wanted
A safe rollout gives a new model version a small share of the real chats first, and more
later. The user wanted the building block for that: one platform command that sends a chosen
percentage of a model's chats to one version and the rest to another. It had to keep serving
users if one of the two versions goes down, survive restarts, add no new metrics or images,
and work offline. Two documentation fixes came with it: the known limit about sums that the
`general` v1 dataset marks wrong also covers `math-09` for version 2.

### Agreed rules
1. `platform traffic set NAME:VERSION PERCENT --rest OTHER` sends PERCENT% of NAME's chats to VERSION and the rest to OTHER. It prints `qwen3-0.6b-gguf: 10% to version 2, 90% to version 1`. (you)
2. PERCENT is a whole number from 0 to 100. Anything else gets the CLI's usage error, and the API answers 422. (suggestion: whole percents are enough for 10/50/100 stages)
3. VERSION and OTHER must be different. The same version twice gets 422 `the two versions must be different`. (suggestion)
4. An unregistered version gets 404 with the existing "not registered" message. (standard: HTTP; existing registry message)
5. Both versions must be `ready` when the split is set. If not, 409 `NAME:VERSION is not ready (state: X); deploy it and wait until it is ready`. (suggestion: same wording as the eval rule 17)
6. A model name has at most one split. Setting it again replaces the old one. (suggestion)
7. Within 2 s (the gateway's route refresh), new chats follow the split. Over 1,000 chats at 10/90, version 2 gets between 7% and 13% of them. (standard: build-plan 4.5; suggestion: the tolerance)
8. Within the chosen version, the gateway picks the least busy ready copy, as today. (standard: build-plan 4.5)
9. If one version in the split has no ready copy (crashed, draining, stopped), its whole share goes to the other version, with no errors. If neither is ready, the existing 404/503 rules apply. (suggestion: keep serving rather than fail a share of users)
10. While a split is set, other ready versions of that name get no chats. Evals still reach them directly. (suggestion)
11. With no split set, nothing changes: chats go to the least busy ready copy of any version. (suggestion: no surprise for existing setups)
12. `platform traffic show NAME` prints a table VERSION / PERCENT / STATE. With no split it prints `NAME: no split; chats go to the least busy ready version`. (suggestion)
13. `platform traffic clear NAME` removes the split and prints `NAME: split removed`. If there is no split it prints `NAME: no split to remove` and exits 0. (suggestion)
14. `platform status` gets a TRAFFIC column: `10%` / `90%` for versions in a split, `-` otherwise. (suggestion: the demo shows the split at a glance)
15. The split is stored in the database. It survives a control-plane restart, and the gateway keeps the last good split while the control plane is down (existing rule 57). (standard: build-plan 4.4)
16. Deleting a model version also deletes any split it is in. (suggestion: same as eval runs, rule 26 of step 2)
17. The traffic endpoints need the admin token. (standard: the existing admin API)
18. No new metrics or labels in this step. (you: label rule)
19. No new images. The stack starts offline with `./dev.sh up --no-build` after one rebuild. (you)
20. `docs/known-limits.md` gets a line saying the split is random per chat, so a small number of chats can be off from the exact percentages. (suggestion)

The user also chose to keep rule 9 (users first). Step 5 will instead treat a canary version
that is `restarting` or `failed` as a reason to roll back. The 1,000-chat check of rule 7 is a
unit test; on the laptop, 40 short chats at 25/75 were enough. Build-plan 4.5 asks for a
`version` label on the gateway's numbers; the user's label rule (model and state only) replaces
it, and step 5 will use a `state` label with the values `stable` and `canary`. While building,
one detail came up that the rules did not fix, and it was chosen without asking: `traffic show`
and `traffic clear` for a model name that is not registered answer as for "no split".

### What changed
**Splitting a model's chats.** When two versions of a model are deployed and `ready`:

```
$ platform traffic set qwen3-0.6b-gguf:2 25 --rest 1
qwen3-0.6b-gguf: 25% to version 2, 75% to version 1

$ platform traffic show qwen3-0.6b-gguf
VERSION  PERCENT  STATE
2        25%      ready
1        75%      ready

$ platform status
MODEL            VERSION  ENGINE    STATE    TRAFFIC  RESTARTS  SINCE   REASON
qwen3-0.6b-gguf  1        llamacpp  ready    75%      0         3h 33m  -
qwen3-0.6b-gguf  2        llamacpp  ready    25%      0         5s      -
```

Apps change nothing: they still ask for `qwen3-0.6b-gguf`. For each chat, the gateway draws a
version with those odds, like a weighted coin toss, and then sends the chat to the least busy
copy of that version. It learns about a new split within about 2 seconds. Versions outside the
split get no chats. If one of the two versions stops serving (it crashed, is draining or was
stopped), the other version gets all the chats, so users see no errors. `platform traffic
clear qwen3-0.6b-gguf` removes the split, and chats again go to the least busy ready version
of any version, as before.

A split is refused if a version is not ready
(`qwen3-0.6b-gguf:3 is not ready (state: stopped); deploy it and wait until it is ready`), is
not registered, or is the same version twice (`the two versions must be different`). The
percent must be a whole number from 0 to 100. The split is kept in the database, so a control
plane restart keeps it. Deleting a model version removes any split it is in. There are no new
metrics.

**Checked on the laptop:** after `./dev.sh up`, version 2 was deployed next to version 1, the
split was set to 25/75, and 40 short chats (5 tokens each) went through the gateway with a
temporary key: all 40 got 200, 13 went to version 2 and 27 to version 1. The counts came from
each model server's own log. With random draws, 13 of 40 is within normal chance of 10 (the
exact 25%). Afterwards the split was cleared, the key revoked and its file deleted, and
version 2 undeployed (drained, then stopped).

**Known limits.** The split is random per chat and counts chats, not tokens. A version that
stops serving gives its share away without a warning. The line about sums now also names
`math-09`, which version 2 answers as `2^10 = 1024`.

### Files changed
- `controlplane/migrations/versions/0005_traffic_splits.py`: new. The table that stores one split per model name; it is removed together with either of its versions.
- `controlplane/src/controlplane/features/traffic/`: new. Setting, showing and clearing a split, its checks and error messages, and the admin API for it.
- `controlplane/src/controlplane/features/deployments/service.py`, `controlplane/src/controlplane/features/deployments/schemas.py`, `controlplane/src/controlplane/features/deployments/router.py`: the model list the gateway reads now carries each model's split, and the deployment list carries each version's percent for the TRAFFIC column.
- `controlplane/src/controlplane/core/http_errors.py`: the status codes of the two new errors.
- `controlplane/src/controlplane/main.py`: adds the traffic API behind the admin token.
- `gateway/src/gateway/features/routing/models.py`, `gateway/src/gateway/features/routing/repository.py`, `gateway/src/gateway/features/routing/service.py`: the gateway reads the split and draws a version for each chat before picking the least busy copy.
- `cli/src/platform_cli/features/traffic/`: new. `platform traffic set`, `show` and `clear`.
- `cli/src/platform_cli/main.py`: adds the `traffic` commands.
- `cli/src/platform_cli/features/deployments/commands.py`: the TRAFFIC column in `platform status`.
- `controlplane/tests/features/traffic/test_traffic.py`, `gateway/tests/features/routing/test_split.py`, `cli/tests/features/traffic/test_commands.py`: new. Tests for rules 1 to 18.
- `controlplane/tests/conftest.py`: empties the new table between tests.
- `controlplane/tests/features/deployments/test_draining.py`, `controlplane/tests/features/deployments/test_routes_and_restarts.py`, `cli/tests/features/deployments/test_commands.py`: the model list now has a `split` field, and `platform status` has the TRAFFIC column.
- `tests/e2e/rollouts-config.sh`: checks rules 19 and 20.
- `docs/known-limits.md`: two new lines (the split is random per chat; a version that stops serving gives its share away silently), and `math-09` added to the line about sums.

---

## Evals: score a model version on a golden dataset (Phase 4, step 2)

**Date and time:** 2026-12-22 20:38 IST

### What the user wanted
Before a new model version gets any real traffic, the platform must be able to tell whether it
answers worse than the old one. The user wanted a "golden dataset": a fixed file of questions
whose answers a program can check (short facts, sums, yes/no, JSON), and a command that sends
those questions to one deployed version, scores the answers and stores the result. The score
of the current version (v1) becomes the baseline that later steps compare new versions with.
They also wanted the two extra model files that steps 2 to 5 need (a slightly worse Q4 version
and a much worse Q2 version of the same model) downloaded once, checked against the hashes
Hugging Face shows, and all three versions scored, so the pass mark for step 5 can be chosen
from real numbers. The user reviewed the 40 questions before the first run, because a dataset
may never change once it has been used.

### Agreed rules
1. `evals/general/v1.jsonl` holds about 40 cases, one JSON object per line, with `id`, `messages`, `check` and `expected`, and an optional `max_tokens`. There are about 10 each of short facts, sums, yes/no questions, and JSON or format answers. (standard: build-plan 4.1)
2. `check` is one of `exact`, `contains`, `regex` or `json`. (standard: build-plan 4.1)
3. `exact`: the answer equals `expected` after trimming spaces at both ends and one final period, ignoring case. (suggestion: small models add a period or a capital letter, which is not a wrong answer)
4. `contains`: the answer contains `expected`, ignoring case. (suggestion)
5. `regex`: Python `re.search` of `expected` in the answer. (suggestion)
6. `json`: the answer, with any code fences around it removed, parses as a JSON object, and every field in `expected` has an equal value in it. (suggestion)
7. Any `<think>…</think>` block is removed from an answer before it is checked. (suggestion: the score is about the answer, not the reasoning)
8. A dataset version is frozen at its first stored run, because the run stores the file's SHA-256. If the file later differs, `platform eval run` is refused with 409: `dataset general v1 has changed since it was first used; make a new version instead`. (standard: build-plan 4.1; suggestion: enforced by hash)
9. An invalid dataset file (bad JSON, unknown `check`, duplicate `id`, a missing field) is refused with 422, naming the line number. (suggestion)
10. `platform eval run NAME:VERSION [--dataset general:1] [--wait]` starts a background run and returns at once. It prints `eval <run id> started on NAME:VERSION (dataset general v1, N cases)`. `--dataset` defaults to the newest version of `general`. (you; standard: build-plan 4.2 and 4.3)
11. With `--wait`, it returns when the run ends and prints `NAME:VERSION scored 85.0 (34/40) on general v1 in 42 s`. A failed run prints the reason to stderr and exits with code 1. (suggestion: matches `deploy --wait`)
12. Each case goes straight to that version's model server, not through the gateway: no API key, no rate limit, and nothing counted in the gateway's metrics. (standard: build-plan 4.2)
13. Each case is sent with `temperature: 0`, thinking off (`chat_template_kwargs: {"enable_thinking": false}`) and `max_tokens` of 64, or the case's own value up to 256. (standard: build-plan 4.2; Qwen3's documented switch for thinking; suggestion: 64)
14. Cases run one at a time, with a 60 s limit each. A case that times out or gets an HTTP error fails, and the error is stored with it. (suggestion: CPU laptop)
15. The score is passed cases ÷ all cases × 100, shown with one decimal. (suggestion)
16. Running the same version twice gives the same score. The live check proves this on v1. (standard: build-plan 4.1)
17. A run is refused with 409 if the version is not `ready`: `NAME:VERSION is not ready (state: X); deploy it and wait until it is ready` (or `is not deployed`). (suggestion)
18. A run is refused with 409 if one is already running on that version: `an eval of NAME:VERSION is already running (run <id>)`. (suggestion)
19. An unknown version or dataset gives 404 with the existing "not registered" message, or `dataset 'x' version N does not exist`. (standard: HTTP)
20. If the deployment stops being `ready` during a run, the run ends `failed` with the reason `NAME:VERSION stopped being ready during the eval (state: X)`, and no score is stored. (suggestion: a partial score would mislead)
21. A run still `running` when the control plane starts is marked `failed` with `interrupted by a control plane restart`. (suggestion: simpler than resuming)
22. Each run stores the model version, the dataset name, version and SHA-256, the state (`running`, `finished` or `failed`), score, passed/total, start and end times, the duration, the reason, and the request settings. (standard: build-plan 4.2)
23. Each run also stores a result per case: id, check, pass or fail, the answer (first 500 characters) and any error. (standard: build-plan 4.2; suggestion: the 500 characters; these are answers to golden prompts, never user data)
24. `platform eval show NAME:VERSION` shows the latest run: id, state, dataset, score, passed/total, started, duration and reason. A running run shows `N/M cases done`. A table follows with ID, CHECK, RESULT (`pass` or `FAIL`) and ANSWER (first 60 characters). With no runs, it exits 1 with `error: no eval runs for NAME:VERSION`. (you; standard: build-plan 4.3)
25. `platform model show NAME:VERSION` gains the line `eval score: 85.0 (general v1, 2026-12-22 19:50)` from the latest finished run, or `eval score: -`. (standard: project-details B, where the registry stores the eval score)
26. Deleting a model version deletes its eval runs. (suggestion)
27. The eval endpoints need the admin token, like the other admin endpoints. (standard: the existing admin API)
28. No new metrics, because a per-version label is not allowed by the label rules. (you)
29. There are no new images. The stack still starts offline with `./dev.sh up --no-build` once rebuilt. (you)
30. The `general` v1 baseline for `qwen3-0.6b-gguf:1` is stored during the live check. The v2 and v3 scores are recorded in `docs/inventory.md`. (standard: build-plan 4.3)
31. `docs/known-limits.md` gets three lines: a restart fails runs in progress, cases run one at a time, and the dataset is read from the repo folder (not from the bundle until Phase 7). (suggestion)

The user also confirmed that `qwen3-0.6b-gguf:2` is the Q4_K_M file (the good new version) and
`:3` the Q2_K file (the bad one), and reviewed `evals/general/v1.jsonl` before the first run.
While building, two details came up that the rules did not fix, and the user accepted both
afterwards: every check (not only `exact`) trims spaces after the think block is removed, and
`--dataset general` (without a version) means the newest version.

### What changed
**A golden dataset.** `evals/general/v1.jsonl` has 40 questions: 10 facts ("What is the
capital of France? Answer with one word."), 10 sums, 10 yes/no questions and 10 JSON or format
tasks. Each says how its answer is checked: exactly (ignoring capitals and one final full
stop), by containing a word, by a pattern (a "regular expression"), or as JSON with the right
fields. Once a dataset version has been used, it is frozen: if the file changes, a new run is
refused with `dataset general v1 has changed since it was first used; make a new version
instead`. A changed dataset goes in a new file, `v2.jsonl`.

**Scoring a version.**

```
$ platform eval run qwen3-0.6b-gguf:1 --wait
eval 9ad53118-… started on qwen3-0.6b-gguf:1 (dataset general v1, 40 cases)
qwen3-0.6b-gguf:1 scored 55.0 (22/40) on general v1 in 16 s
```

Without `--wait` it returns at once and the run carries on in the background. The questions go
straight to that version's own model server, not through the gateway, so the score belongs to
exactly that version, needs no API key, and does not appear in the gateway's numbers. Each
question is asked one at a time, with temperature 0 (the model always picks its most likely
word, so answers repeat) and with Qwen3's "thinking" switched off. The version must be `ready`;
otherwise the run is refused, for example
`qwen3-0.6b-gguf:2 is not ready (state: stopped); deploy it and wait until it is ready`. If the
model stops during a run, or the control plane restarts, the run is marked `failed` with the
reason and gets no score.

**Looking at the results.** `platform eval show qwen3-0.6b-gguf:1` shows the latest run (its
score, dataset, start time and duration) and a table of every question: its check, `pass` or
`FAIL`, and the start of the model's answer. `platform model show qwen3-0.6b-gguf:1` now has
the line `eval score:   55.0 (general v1, 2026-12-22 15:06)`.

**The scores.** v1 (Q8_0) scored 55.0 (22/40) twice in a row, with the same answer to every
question. v2 (Q4_K_M) scored 47.5 (19/40): it misses 3 questions v1 gets right. v3 (Q2_K)
scored 12.5 (5/40). One question is worth 2.5 points. Most of v1's misses are real mistakes of
a very small model with thinking off (for example `Tokyo` for "In which country is Tokyo?"),
and a few are right answers in the wrong form (`7 + 8 = 15` instead of `15`).
Three math questions are marked wrong this way; a later version of the dataset should accept
the right number anywhere in the answer. From these scores the user set the step 5 pass mark:
at most 10 points below the baseline (45.0 for now), which v2 passes and v3 fails.

**New files on disk** (not in git): `Qwen3-0.6B-Q4_K_M.gguf` and `Qwen3-0.6B-Q2_K.gguf` in
`~/models/qwen3-0.6b-gguf/`, from `unsloth/Qwen3-0.6B-GGUF`. Their SHA-256 matched the hashes
Hugging Face shows; sizes and hashes are in `docs/inventory.md`.

### Files changed
- `evals/general/v1.jsonl`: new. The 40-question golden dataset.
- `controlplane/src/controlplane/features/evals/`: new. Reading and checking datasets (`dataset.py`), checking answers (`checks.py`), sending one question to a model server (`asker.py`), starting and reading runs (`service.py`), running the questions in the background (`runner.py`), the tables (`models.py`), the API (`router.py`, `schemas.py`) and its error messages (`errors.py`).
- `controlplane/migrations/versions/0004_eval_runs.py`: new. The two tables for runs and per-question results, with at most one running eval per version.
- `controlplane/src/controlplane/main.py`: adds the eval API and the background runner, and marks runs left running by a stopped control plane as failed at start-up.
- `controlplane/src/controlplane/core/config.py`: the `CONTROLPLANE_EVALS_DIR` setting (default `/evals`).
- `controlplane/src/controlplane/core/http_errors.py`: the status codes of the eval errors.
- `controlplane/src/controlplane/features/registry/router.py`, `controlplane/src/controlplane/features/registry/schemas.py`: a model version's details include its latest eval score.
- `cli/src/platform_cli/features/evals/`: new. `platform eval run` and `platform eval show`.
- `cli/src/platform_cli/main.py`: adds the `eval` commands.
- `cli/src/platform_cli/features/models/commands.py`: the `eval score` line in `platform model show`.
- `deploy/compose/compose.yaml`: gives the control plane the `evals` folder, read-only, at `/evals`.
- `controlplane/tests/features/evals/test_evals.py`, `controlplane/tests/features/evals/test_asker.py`, `cli/tests/features/evals/test_commands.py`: new. Tests for rules 1 to 15 and 17 to 28.
- `controlplane/tests/fakes/model_server.py`: new. A stand-in model server that answers each question from a table.
- `controlplane/tests/conftest.py`, `controlplane/tests/support.py`: the stand-in, a datasets folder per test, and helpers to write datasets and start runs.
- `tests/e2e/rollouts-config.sh`: checks rules 29 to 31 (the read-only folder, no new images, the scores in the inventory, the known limits).
- `docs/known-limits.md`: a restart fails runs in progress, one question at a time, datasets read from the repository folder, and the three math questions that fail right answers.
- `docs/inventory.md`: the two new model files (source, size, hash), the three scores, memory with v1 and v2 loaded, and the 10-point gate margin for step 5.

---

## Draining: undeploy lets running answers finish (Phase 4, step 1)

**Date and time:** 2026-12-22 19:42 IST

### What the user wanted
Phase 4 is about changing a model version in production without dropping answers. Until now,
`platform undeploy` stopped the model's container at once, so anyone still receiving an answer
got a broken one (a known limit since Phase 2). The user wanted "draining": a model being
stopped gets no new requests, the requests it is already working on are allowed to finish
(with a time limit), and only then is it stopped. This must apply to every stop the control
plane makes, including the switch from an old version to a new one that rollouts will do in
step 4. They also wanted a model that has failed for good to answer 503 without `Retry-After`
(a header that tells apps to try again after some seconds), because it will not come back by
itself.

### Agreed rules
1. `platform undeploy NAME:VERSION` on a `ready` deployment moves it to a new state, `draining`, which `platform status` shows. (standard: build-plan 4.8)
2. Within 2 s (the gateway's route refresh), the gateway sends no new requests to a draining copy. A new chat for that model gets 404 `model_not_found`, the same as an undeployed model today, or goes to another ready version of the same name. (you)
3. Requests already running on it finish normally: a 200 with the full answer, and streams end with `[DONE]`. (you)
4. The container is stopped once the model server reports 0 requests running or queued, and no sooner than 5 s after draining began. Then it goes `stopping` → `stopped` as today. (you; the 5 s is a suggestion: it is longer than the gateway's 2 s refresh, so no late request slips in)
5. The model server itself reports how busy it is. llama.cpp is started with `--metrics` and the control plane reads its processing and queued counts. vLLM reports running and waiting counts on its own `/metrics`. (suggestion: only the model server sees queued requests; the vLLM part cannot be tested on this laptop)
6. The time limit is 60 s by default, set with `CONTROLPLANE_DRAIN_TIMEOUT_SECONDS` (0 means stop at once). When the limit runs out, the container is stopped anyway, and `platform status NAME:VERSION` shows the reason `stopped after the 60 s drain limit with N request(s) still running`. (you: the limit; standard: 60 s from build-plan 4.8; suggestion: the reason text)
7. If the model server cannot report how busy it is (no answer, or a container started before this change without `--metrics`), the control plane keeps waiting until the time limit. (suggestion: errs on the side of keeping answers)
8. If the container exits while draining, the deployment goes straight to `stopped`. This does not count as a crash or restart. (suggestion)
9. Undeploying a `pending`, `loading` or `restarting` deployment skips draining and stops it at once. A `failed` one goes to `stopped` as today. Undeploying again while it is draining changes nothing and is not an error. (suggestion: these have no answers to protect)
10. `platform deploy` of the same version while it is draining is refused with 409: `NAME:VERSION is still draining; try again when it has stopped`. (suggestion: same as today's "still stopping")
11. Draining continues after a control-plane restart. The time limit counts from when draining began, which is stored in the database. (standard: build-plan 4.4, which asks that rollouts survive restarts)
12. A draining deployment still counts in the memory fit check. (suggestion: its container still holds memory)
13. `platform undeploy` prints `draining NAME:VERSION; running answers may finish first (at most 60 s)`. With `--wait`, it returns when the deployment is `stopped` and prints `NAME:VERSION is stopped`. The help text no longer says answers are cut off. (suggestion)
14. `controlplane_deployments{model,state}` gets an 8th state, `draining`. Labels are unchanged and there are no new metrics. `DeploymentNotReady` does not fire for `draining`. (you: label rules)
15. If every running deployment of a model name is `failed`, the gateway answers 503 `model_failed` with `model 'X' has failed and will not come back by itself; an admin must deploy it again`, and no `Retry-After`. (you; suggestion: the code and message)
16. If any deployment of that name is `pending`, `loading` or `restarting`, the gateway keeps today's 503 `model_not_ready` with `Retry-After: 5`. (suggestion: one failed copy should not hide a copy that is still coming up)
17. In `docs/known-limits.md`, the "undeploy cuts off answers" limit is marked fixed. A new line says `./dev.sh down` still stops model containers at once. The verification doc gets a note on the new 503 for failed models. (you)

The user also confirmed that "replace" means any stop the control plane makes, including the
version swap in step 4, and that the Phase 4 steps keep the user's order (draining first) with
the full scope of the build plan. While building, one detail came up that the rules did not
fix, and the wording was chosen without asking: when the model server never says how busy it
is (rule 7), the reason reads `stopped after the 60 s drain limit; the model server did not
say whether requests were still running`.

### What changed
**Undeploy waits for running answers.** Before:

```
$ platform undeploy qwen3-0.6b-gguf:1
stopping qwen3-0.6b-gguf:1          # the container was stopped at once
```

Now, for a model that is serving:

```
$ platform undeploy qwen3-0.6b-gguf:1
draining qwen3-0.6b-gguf:1; running answers may finish first (at most 60 s)
```

`platform status` shows the new state `draining`. During draining, new chats for that model
get 404 (as for any model that is not deployed), or go to another ready version of the same
name. Answers already being written carry on to the end. The control plane asks the model
server every 5 seconds how many requests it is still working on, both those being answered and
those waiting in its queue. It reads this from the model server's own numbers page
(`/metrics`), which llama.cpp now always switches on. When the count is 0, and at least 5
seconds have passed, the container is stopped and the state becomes `stopped`.

There is a time limit: 60 seconds by default, changed with the control plane setting
`CONTROLPLANE_DRAIN_TIMEOUT_SECONDS` (0 stops at once). When it runs out, the model is stopped
anyway, and `platform status qwen3-0.6b-gguf:1` says why, for example
`stopped after the 60 s drain limit with 2 request(s) still running`. A model container started
before this change has no numbers page, so its first undeploy always waits the full 60 seconds.

A model that is not serving yet (pending, loading or restarting) is still stopped at once.
Deploying a version again while it is draining is refused with
`qwen3-0.6b-gguf:1 is still draining; try again when it has stopped`. Draining continues
correctly if the control plane restarts in the middle, because the time it began is stored in
the database. `./dev.sh down` still stops every model at once.

**A failed model says so.** Before, a model that had crashed 3 times and given up answered
`503 model 'qwen3-0.6b-gguf' is not ready yet (state: failed)` with `Retry-After: 5`, telling
apps to try again in 5 seconds for something that would never come back. Now it answers 503
with code `model_failed`, the message `model 'qwen3-0.6b-gguf' has failed and will not come
back by itself; an admin must deploy it again`, and no `Retry-After`. If another version of the
same name is still starting, the old "not ready yet" answer with `Retry-After: 5` stays.

**Numbers.** The control plane's deployment count per state now has an 8th state, `draining`.
The "deployment not ready" alert does not fire for it.

**Checked on the laptop:** undeploying the old container took 64.7 s with the "did not say"
reason. After deploying again, an undeploy 4 s into a 500-token streamed answer let the answer
finish whole (`[DONE]`), a new chat 3 s later got 404, and the container stopped 1.7 s after the
stream ended. After 3 crashes, a chat got the new 503 `model_failed` without `Retry-After`; a
model still loading got `model_not_ready` with `Retry-After: 5`.

### Files changed
- `controlplane/src/controlplane/features/deployments/states.py`: the new `draining` state and the moves allowed into and out of it; draining still holds memory.
- `controlplane/src/controlplane/features/deployments/service.py`: undeploy moves a ready model to `draining`; a deploy while draining is refused; the route list reports `failed` only when every copy has failed.
- `controlplane/src/controlplane/features/deployments/reconciler.py`: the deployment loop drains: it asks the model server how busy it is, and stops the container when it is idle or out of time, recording the reason.
- `controlplane/src/controlplane/features/deployments/errors.py`, `controlplane/src/controlplane/core/http_errors.py`: the 409 "still draining" error.
- `controlplane/src/controlplane/features/deployments/schemas.py`, `controlplane/src/controlplane/features/deployments/router.py`: the undeploy answer includes the drain time limit, for the CLI's message.
- `controlplane/src/controlplane/runtime/health.py`: reads how many requests a model server is working on from its metrics page.
- `controlplane/src/controlplane/runtime/engines.py`: llama.cpp is started with `--metrics`; each engine says which of its numbers count running and queued requests.
- `controlplane/src/controlplane/core/config.py`: the `CONTROLPLANE_DRAIN_TIMEOUT_SECONDS` setting.
- `controlplane/src/controlplane/main.py`: connects the busy check and the time limit to the deployment loop.
- `controlplane/src/controlplane/features/metrics/service.py`: comment updated to 8 states.
- `controlplane/migrations/versions/0003_draining_state.py`: new. Lets the database store the `draining` state (a downgrade turns draining rows into `stopping`).
- `gateway/src/gateway/features/routing/dependencies.py`: the 503 `model_failed` answer without `Retry-After`.
- `cli/src/platform_cli/features/deployments/commands.py`: the undeploy message and help text.
- `controlplane/tests/features/deployments/test_draining.py`, `controlplane/tests/runtime/test_busy_probe.py`, `gateway/tests/features/routing/test_draining.py`: new. Tests for rules 1 to 16.
- `controlplane/tests/fakes/runtime.py`, `controlplane/tests/conftest.py`: a stand-in for the model server's busy count, used by the tests.
- `controlplane/tests/features/deployments/test_status_logs_undeploy.py`, `controlplane/tests/features/metrics/test_metrics.py`, `gateway/tests/features/routing/test_routing.py`, `cli/tests/features/deployments/test_commands.py`: older tests changed to the new behaviour (undeploy drains first, 8 states, a failed model's new 503), plus the CLI tests for rule 13.
- `tests/e2e/prometheus/alerts.test.yml`: a test that `draining` never fires the not-ready alert.
- `tests/e2e/rollouts-config.sh`: new. Checks the Phase 4 docs (rule 17).
- `.github/workflows/ci.yaml`: runs `tests/e2e/rollouts-config.sh`.
- `docs/known-limits.md`: the "undeploy cuts off answers" limit marked fixed; new limits for `./dev.sh down`, old containers without `--metrics`, and the 5-second check.
- `docs/phase-1-and-2-verification.md`: note on the new 503 for failed models.
- `docs/phase-2.md`: the new setting in the settings table.
- `docs/inventory.md`: the measured drain times.

---

## Full dashboard and two alerts (Phase 3, step 7)

**Date and time:** 2026-12-22 19:07 IST

### What the user wanted
Steps 4 to 6 added many numbers, but the Grafana dashboard (a page of graphs) still showed only
one graph, and nothing warned anyone when things went wrong. The user wanted the one dashboard
to show the numbers from those steps: p95 request time, errors and requests by model and by
team, plus the stream and control plane numbers. They also wanted two alerts on Prometheus's
alerts page: a high error rate for 2 minutes, and a deployment that is not ready. There was to
be no Alertmanager (the separate program that sends alerts by email or chat), no new images,
and the stack had to keep starting offline. They also wanted `./dev.sh up` to make Prometheus
reload its settings by itself, so that changes are never left waiting for a manual reload.

### Agreed rules
1. The existing `offserve` dashboard (uid `offserve`) stays the one provisioned dashboard and gets more panels. This replaces step 3 rule 7's "one graph", and that rule's checks change to match. It still cannot be saved over from the UI, refreshes every 30 s and shows the last hour. (you)
2. The panels, in order, each by model or team as named: requests per second by model; requests per second by team; errors per second by model; errors per second by team (each error panel shows server errors (5xx) and client errors (4xx) as separate lines); server error rate (%) by model, with a line at the 5% alert threshold; p95 request duration by model; p95 request duration by team. (you: step 4 metrics)
3. The panels continue: p95 time to first token by model; median writing speed (tokens/s) by model; tokens written per second by model (from `gateway_completion_tokens_total`). (suggestion: shows the step 5 metrics)
4. The panels continue: deployments by state (stacked); restarts by model (over 5 minutes); deployment loop errors per second and p95 loop round time; firing alerts (a table from Prometheus's built-in `ALERTS` series). (suggestion: shows step 6 and step 7 without Alertmanager)
5. Rates use a 1-minute window and percentiles use 5 minutes. Units are requests/s, %, seconds and tokens/s. A panel with no data says "No data" and does not fail. (suggestion: matches the 15 s scrape)
6. The build plan's panels for requests in progress, KV cache and GPU memory are left out, because nothing measures them yet (build plan steps 3.3 and 3.4 are not in this phase's list). (suggestion)
7. Alert rules live in `deploy/compose/prometheus/alerts.yml`, mounted read-only and loaded by `prometheus.yml` through `rule_files`. They are checked every 15 s, the existing evaluation interval. (standard: Prometheus alerting rules)
8. Alert `GatewayHighErrorRate`: for some model, server errors divided by requests (rate over 1 minute) is above 5% continuously for 2 minutes. The formula is `sum by (model) (rate(gateway_server_errors_total[1m])) / sum by (model) (rate(gateway_requests_total[1m])) > 0.05`. (you: 2 minutes; the 5% comes from build plan step 3.7)
9. Alert `DeploymentNotReady`: some model has a deployment in `pending`, `loading`, `restarting` or `failed` continuously for 2 minutes. `stopping` and `stopped` are left out, because nobody asked those to run. (you; the 2 minutes comes from build plan step 3.7's "model down")
10. Both alerts carry only the `model` label plus `alertname`, with a one-line summary that names the model. They carry no team, deployment ID, reason or secret. (you: labels limited)
11. Alerts appear only on Prometheus's alerts page (`http://127.0.0.1:9090/alerts`), first as pending, then firing after 2 minutes, and are resolved when the condition stops. There is no Alertmanager and nothing is sent anywhere. (you)
12. `promtool test rules` (Prometheus's own rule test tool, run from the image already on the machine, offline) proves that each alert fires after 2 minutes, does not fire before that or below its threshold, and clears afterwards. (standard: Prometheus rule unit tests)
13. The live check confirms that Prometheus loaded both rules with no errors, and that every dashboard query runs through Grafana without errors. It logs in to Grafana once, as before. (suggestion)
14. There are no new images or containers, and the stack still starts offline with `./dev.sh up --no-build`. The Prometheus container is recreated once because its mounts change. (you)
15. `docs/known-limits.md` gets a line: if the gateway or the control plane itself is down, its alert has no data and stays silent (nothing alerts on `up == 0` yet). (suggestion: an honest gap)
16. `./dev.sh up` and `./dev.sh up --no-build` make Prometheus reload its config and rule files (with the same HUP signal used by hand in step 6), so it never has to be reloaded by hand, and the live check confirms that the rules are loaded after a plain `up`. (you)

The user also asked for two more known-limits notes: the error-rate alert has no minimum
traffic, which is fine because one failed request cannot keep the 1-minute rate above 5% for 2
minutes; and the 2 minutes of `DeploymentNotReady` should be raised in `alerts.yml` for large
GPU models that load slowly.

While building, two details came up that the rules did not cover. The user confirmed both:
Prometheus gets its whole settings folder instead of the single file, and `./dev.sh up` stops
with an error if it cannot tell Prometheus to reload.

### What changed
**The dashboard.** Open `http://127.0.0.1:3000`, log in, and open the `offserve` dashboard.
Instead of one graph it now has 15 panels, two per row:

- requests per second, by model and by team;
- errors per second, by model and by team, with server errors (5xx) and refused requests
  (4xx) as separate lines;
- the server error rate per model, with a red line at 5%, where the alert starts;
- p95 request time by model and by team, and p95 time to first token by model ("p95" means 95%
  of requests were faster than this);
- the typical (median) writing speed and the total tokens written per second, by model;
- deployments in each state, restarts per model, and the deployment loop's errors and round
  time;
- a table of the alerts firing right now.

A panel without data yet (for example, no streamed chats) shows "No data". GPU memory, KV
cache and requests in progress are not shown yet, because nothing measures them.

**The alerts.** Prometheus now checks two alerts every 15 seconds. You can see them at
`http://127.0.0.1:9090/alerts`:

- `GatewayHighErrorRate`: more than 5% of a model's requests failed on the platform's side,
  for 2 minutes in a row.
- `DeploymentNotReady`: a model has a deployment that should be running but is pending,
  loading, restarting or failed, for 2 minutes in a row.

An alert first shows as "pending", turns "firing" after 2 minutes, and disappears when things
are fine again. Nothing is sent anywhere. Each alert says which model it is about, for example
`Model qwen3-0.6b-gguf has 1 deployment(s) not ready (pending, loading, restarting or failed)
for 2 minutes`.

The alerts have their own automatic tests. They feed made-up numbers to Prometheus's test
tool and check, for example, that 10% errors fires after 2 minutes but not before, that 4%
never fires, and that a single failed request on a quiet system never fires.

**No more manual reload.** Prometheus reads its settings only when it starts or is told to
reload. `./dev.sh up` and `./dev.sh up --no-build` now tell it to reload every time, so a
changed config or alert file is picked up without the extra `docker kill -s HUP` command needed
in step 6. If that fails, `up` stops with
`error: could not tell Prometheus to reload its config; check ./dev.sh logs prometheus`.
Prometheus now gets its whole settings folder instead of the single file, because a file that
git or an editor replaces would otherwise stay at its old version inside the container.

### Files changed
- `deploy/compose/prometheus/alerts.yml`: new. The two alert rules.
- `deploy/compose/prometheus/prometheus.yml`: loads `alerts.yml`.
- `deploy/compose/compose.yaml`: gives Prometheus the whole `prometheus` folder (config and alert rules), read-only, instead of one file.
- `deploy/compose/grafana/dashboards/offserve.json`: the 15 panels.
- `dev.sh`: after the stack is up, tells Prometheus to reload its config and alert rules.
- `tests/e2e/prometheus/alerts.test.yml`: new. The alert rules' own tests (rules 8 to 12), run with Prometheus's `promtool`.
- `tests/e2e/monitoring-config.sh`: checks the dashboard's panels, the folder mount, the alert rules (and runs their tests), that there is no Alertmanager, and the known-limits notes. The step 2 and step 3 checks that expected one file and one graph now expect the folder and the 15 panels.
- `tests/e2e/dev-up-no-build.sh`: checks that both kinds of `up` send Prometheus the reload signal after starting the stack (rule 16).
- `tests/e2e/monitoring.sh`: checks on the running stack that the last reload succeeded, that both rules are loaded without errors, that the alerts page answers, and that every dashboard query runs through Grafana without an error.
- `.github/workflows/ci.yaml`: clearer names for the two CI steps that run these checks.
- `docs/known-limits.md`: alerts stay silent when their own source is down, the error-rate alert at low traffic, raising the 2 minutes for slow GPU models, and alerts that are only shown, never sent.

---

## Control plane numbers: deployment states, restarts and the deployment loop (Phase 3, step 6)

**Date and time:** 2026-12-22 18:54 IST

### What the user wanted
The control plane (the program that starts, watches and restarts model containers) had no
numbers Prometheus could read. The user wanted to see how many deployments are in each state
(for example `ready` or `failed`) and how often models crash and are restarted, so that the
step 7 dashboard and its "deployment not ready" alert have data. They also wanted the original
build plan for this step in full, not a reduced version: a count of errors in the deployment
loop (the background job that runs every 5 seconds and makes the containers match what was
asked for) and how long each round of that loop takes. As before, labels were to stay small
(model, plus the deployment state here), with no secrets, no new images, and the stack still
starting offline.

### Agreed rules
1. The control plane answers `GET /metrics` in Prometheus text format, with no admin token needed, the same as the gateway. (you; standard: Prometheus exposition format)
2. A new gauge, `controlplane_deployments{model, state}`, shows how many deployments of each model are in each of the 7 states: pending, loading, ready, restarting, failed, stopping and stopped. (you)
3. It is read from the database each time Prometheus asks, so it always matches `platform status` at that moment. (suggestion: the numbers stay correct even if the deployment loop is stuck)
4. Every model with at least one deployment shows all 7 states, with 0 for the states it is not in. A model with no deployments shows nothing. (suggestion: lets the step 7 alert and graphs work without gaps; standard: kube-state-metrics, Kubernetes' own exporter, does the same)
5. A new counter, `controlplane_restarts_total{model}`, goes up by 1 for each crash the deployment loop counts: a container exited, failed to start, or was not ready within 10 minutes. These are the same events that raise RESTARTS in `platform status`. A container removed from outside (for example by `./dev.sh down`) is not counted. (you; same meaning as the existing RESTARTS column)
6. Unlike RESTARTS, the counter does not go back to 0 on a new deploy. It starts again at 0 only when the control plane restarts. (standard: Prometheus counters only go up)
7. Each model with a deployment shows its restart counter at 0 from the first scrape, before any crash. (suggestion: otherwise Prometheus's `increase()` misses the first crash)
8. The only labels are `model` (the registered model name, with all its versions added together) and `state`. There are no teams, versions, deployment IDs, failure reasons, logs, paths or tokens. (you; adding versions together is a suggestion, because labels are limited to model)
9. If the database cannot be read, `/metrics` answers 503, so Prometheus shows the control plane as down instead of showing zeros. (suggestion: zeros would look like "no deployments"; the user chose 503)
10. Prometheus scrapes it as job `controlplane` at `http://controlplane:8080/metrics` every 15 s, and `up{job="controlplane"}` is 1. The step 2 rule "only the gateway is scraped" becomes "the gateway and the control plane", and its live check changes to match. (you)
11. Queries like `sum by (state) (controlplane_deployments)` and `sum by (model) (increase(controlplane_restarts_total[1h]))` work in Prometheus. (standard)
12. The control plane gets the `prometheus-client` package, which the gateway already uses. No new image is needed, but one `./dev.sh up` with internet is needed to rebuild; after that, `./dev.sh up --no-build` works offline. (you: no new images)
13. `docs/known-limits.md` gets a line: the control plane's `/metrics` is open without the token on `127.0.0.1:8080`, holds only model names and counts, and is to be restricted in Phase 5. (suggestion: same as the gateway's entry)
14. A new counter with no labels, `controlplane_reconcile_errors_total`, goes up by 1 for each deployment whose step fails with an unexpected error in a pass (the `reconcile failed` log line), and by 1 for each pass that fails as a whole (the `reconcile pass failed` log line). A model crash is not a loop error (it is a restart, rule 5). (you: name and no labels, from build plan step 3.2; suggestion: an error is exactly what the loop already logs as one)
15. A new histogram with no labels, `controlplane_reconcile_duration_seconds`, times each pass of the deployment loop, failed passes included. A pass skipped because another control plane holds the loop's lock is not timed. (you: name and no labels, from build plan step 3.2; suggestion: what is timed)
16. Its buckets are 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10 and 30 s, plus +Inf. (suggestion: a pass checks each container in milliseconds; starting one or saving its logs can take seconds)
17. Both loop numbers show from the first scrape (errors 0, no passes timed yet), and start again at 0 when the control plane restarts. (standard: how `prometheus-client` shows metrics without labels)

Rules 14 to 17 were written after the user asked for the build plan's loop metrics. The user
asked for them in the same message that approved rules 1 to 13, without seeing their wording
first.

### What changed
The control plane now has a `/metrics` page, and Prometheus reads it every 15 seconds as a
second target, next to the gateway. It shows:

- **`controlplane_deployments`**: how many deployments of each model are in each state. Every
  model that has a deployment shows all 7 states, most of them 0. The numbers are read from the
  database each time, so they match `platform status`.
- **`controlplane_restarts_total`**: how many times each model crashed and was restarted (it
  stopped, did not start, or did not get ready within 10 minutes). Unlike RESTARTS in
  `platform status`, it does not go back to 0 when you deploy again.
- **`controlplane_reconcile_errors_total`**: how many times the deployment loop itself hit an
  error, for example because Docker did not answer. A crashing model does not count here.
- **`controlplane_reconcile_duration_seconds`**: how long each round of the deployment loop
  took.

If the control plane cannot read its database, the page answers 503 and Prometheus shows the
control plane as down. The page needs no token, like the gateway's; it is only reachable from
this machine, and holds no secrets.

Examples to type at `http://127.0.0.1:9090`:

```
sum by (state) (controlplane_deployments)                 deployments in each state
controlplane_deployments{state="ready"}                   ready deployments per model
sum by (model) (increase(controlplane_restarts_total[1h]))  restarts per model in the last hour
rate(controlplane_reconcile_errors_total[5m])             loop errors per second
histogram_quantile(0.95, rate(controlplane_reconcile_duration_seconds_bucket[5m]))
                                                          95th percentile loop round time
```

### Files changed
- `controlplane/src/controlplane/features/metrics/service.py`: new. The four numbers, and the database query that counts deployments per model and state.
- `controlplane/src/controlplane/features/metrics/router.py`: new. The `/metrics` page, which answers 503 when the database cannot be read.
- `controlplane/src/controlplane/features/metrics/__init__.py`: new, empty; marks the folder as a Python package.
- `controlplane/src/controlplane/features/deployments/reconciler.py`: the deployment loop counts restarts and its own errors, and times each round.
- `controlplane/src/controlplane/main.py`: creates the metrics and adds the `/metrics` page.
- `controlplane/pyproject.toml`, `controlplane/uv.lock`: add the `prometheus-client` package (0.27.0, the same version as the gateway).
- `controlplane/tests/features/metrics/test_metrics.py`: new. Tests for rules 1 to 9 and 14 to 17, each named after its rule.
- `controlplane/tests/fakes/runtime.py`: the stand-in for Docker can now act as if Docker were not answering.
- `deploy/compose/prometheus/prometheus.yml`: adds the `controlplane` scrape job.
- `tests/e2e/monitoring-config.sh`: checks rules 10 and 12 without starting anything.
- `tests/e2e/monitoring.sh`: checks rules 1, 2, 4, 10, 11 and 14 to 17 on the running stack; the step 2 target check now expects both targets.
- `docs/known-limits.md`: the control plane's open `/metrics` page, no numbers while its database is down, and numbers that start again at 0 on restart.

---

## Time to first token, writing speed and token counts (Phase 3, step 5)

**Date and time:** 2026-12-22 18:34 IST

### What the user wanted
Users notice two things when they chat with a model: how long they wait before the first word
appears, and how fast the rest of the answer is written. The user wanted the gateway (the
program every request passes through) to measure both for streamed chats (answers sent piece by
piece as they are written). They also wanted a running total of the tokens (word pieces) the
models write, so that the step 7 dashboard can show all three. As before, the only labels (extra
names attached to a number in Prometheus) are team and model, and no prompts, answers or keys
may appear.

### Agreed rules
1. A new histogram, `gateway_time_to_first_token_seconds{team, model}`, measures from when a request reaches the gateway to when the gateway sends the first content chunk. This is the same moment as `ttft_ms` in the access log. (you; standard: Prometheus histograms use seconds)
2. It is recorded only for streamed chats (`"stream": true`) that get a 200 and at least one content chunk. It is not recorded for non-streamed chats, for errors before the stream starts, or for streams with no content chunk. (suggestion: a non-streamed answer has no first token the user can see. The user confirmed that non-streamed chats stay out.)
3. If a stream breaks, or the client disconnects, after the first chunk, the time to first token is still recorded. (suggestion: the user really did wait that long)
4. Its buckets are 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10 and 30 s, plus +Inf. (suggestion: a whole short chat took 0.3 s on this laptop; long prompts take seconds)
5. A new histogram, `gateway_tokens_per_second{team, model}`, measures how fast one streamed answer was written: (completion_tokens − 1) divided by the time from the first to the last content chunk. (you; standard: vLLM's benchmark measures time per output token without the first token in the same way)
6. The number of tokens is the `completion_tokens` the model server reports at the end of the stream, which the gateway already asks for. The gateway does not count chunks as tokens. (suggestion: one chunk is not always one token)
7. The speed is recorded only for streams that finish normally, report their usage, have at least 2 completion tokens and took more than 0 seconds. Broken streams, disconnected streams and one-token streams record no speed. (suggestion: avoids dividing by zero and recording numbers that mean nothing)
8. Its buckets are 1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 200 and 300 tokens/s, plus +Inf. (suggestion: this laptop writes 26 to 49 tokens/s; a GPU later writes hundreds)
9. The labels follow step 4 rules 7 to 9: `team` or `none`, the model name or `other` or `none`. There are no other labels, and no prompts, answers or keys. (you)
10. What clients receive does not change: the stream is byte-for-byte the same, the usage chunk is still hidden unless the client asked for it, and the access log is unchanged. (suggestion: measuring must not change answers)
11. Each new metric appears in `/metrics` only after the first request that records it. (standard: how `prometheus-client` behaves)
12. Prometheus collects both with no config change, so a query like `histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_to_first_token_seconds_bucket[5m])))` works. (standard)
13. A new counter, `gateway_completion_tokens_total{team, model}`, adds up `completion_tokens` for both streamed and non-streamed chats whenever the model server reports usage, with the same label rules as the other metrics. (you)

### What changed
The gateway's `/metrics` page has three new numbers:

- **`gateway_time_to_first_token_seconds`**: for each streamed chat, how long the user waited
  between sending the request and receiving the first piece of the answer. It is a histogram:
  it counts how many chats got their first piece within 0.025 s, within 0.05 s, and so on up
  to 30 s.
- **`gateway_tokens_per_second`**: for each streamed chat that finished normally, how fast the
  answer was written once it had started. The token count comes from the model server's own
  report at the end of the answer. Answers of one token, and answers that broke or were
  abandoned, are left out, because a speed for them would mean nothing.
- **`gateway_completion_tokens_total`**: the total number of tokens the models wrote, for
  streamed and normal chats. Prometheus can turn it into "tokens written per second, across all
  users".

Non-streamed chats get no time to first token and no speed, because their users see the whole
answer at once. Answers look exactly as they did before; only the counting is new.

Examples to type at `http://127.0.0.1:9090` after a few streamed chats:

```
histogram_quantile(0.95, sum by (le, model) (rate(gateway_time_to_first_token_seconds_bucket[5m])))
                                                   95th percentile wait for the first token
histogram_quantile(0.5, sum by (le, model) (rate(gateway_tokens_per_second_bucket[5m])))
                                                   typical writing speed per model
sum by (model) (rate(gateway_completion_tokens_total[1m]))
                                                   tokens written per second per model
```

The live check script now checks these too, if there has been a streamed chat since the
gateway started (the smoke test makes one). Otherwise it prints `SKIP` for them.

### Files changed
- `gateway/src/gateway/features/metrics/service.py`: adds the two new histograms and the token counter, and decides when each one is recorded.
- `gateway/src/gateway/core/request_context.py`: each request now remembers when its first and last streamed pieces passed through, and whether its stream ended normally.
- `gateway/src/gateway/features/chat/service.py`: notes those times while passing a stream on. What the client receives is unchanged.
- `gateway/tests/features/metrics/test_metrics_stream.py`: new. Tests for rules 1 to 11 and rule 13, each named after its rule.
- `gateway/tests/fakes/fake_vllm.py`: the stand-in model server can now send an evenly paced answer, a one-token answer, an answer with no content, and answers without a usage report.
- `gateway/tests/support.py`, `gateway/tests/features/metrics/test_metrics_labels.py`: the helpers that read `/metrics` moved into the shared test helpers, so the step 4 and step 5 tests both use them.
- `tests/e2e/monitoring.sh`: checks rules 12 and 13 on the running stack.
- `docs/known-limits.md`: notes that time to first token and writing speed cover streamed chats only.

---

## Request times, error counts, and numbers per team and model (Phase 3, step 4)

**Date and time:** 2026-12-22 14:34 IST

### What the user wanted
Until now the gateway counted only the total number of requests. The user wanted to see how
long requests take, how many fail, and how the traffic splits between teams and models, so
that slow or failing models can be spotted, and so that the alert for a high error rate in
step 7 has numbers to work with. Labels (the extra names attached to a number in Prometheus)
were to be limited to team and model, and must never hold prompts, answers or keys. The
dashboard graphs for these numbers are left for step 7; for now the user checks them with
Prometheus queries.

### Agreed rules
1. `gateway_requests_total` gets the labels `team` and `model`. This replaces step 1 rule 5 ("no labels yet"), and the step 1 test for it changes. Summed over all labels, it is still the total from step 1. (you)
2. A new histogram, `gateway_request_duration_seconds{team, model}`, measures the time from a request's arrival to the last byte of its response; for a stream, until it ends or the client disconnects. It covers the same requests as the counter, so not `/metrics` or `/healthz`. (you; standard: Prometheus histograms, with seconds as the unit)
3. Its buckets are 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60 and 120 s, plus +Inf. (suggestion: chats on this laptop took from 0.3 s to 39 s)
4. Two error counters, both labelled `{team, model}`: `gateway_client_errors_total` counts 4xx responses (400, 401, 403, 404, 413, 429), and `gateway_server_errors_total` counts 5xx responses (500, 502, 503 including "model not ready", 504). (suggestion: a user's bad key shouldn't look like a platform failure; since labels are limited to team and model, the kind of error goes into the name. The user confirmed that 503 "model not ready" is a server error.)
5. A streamed chat that fails after its 200 header (the model breaks mid-answer and the gateway sends an error event) counts as a server error. (suggestion: the user saw a failure even though the status was 200)
6. A client that disconnects mid-stream is not counted as an error. (suggestion: not the platform's fault)
7. The `team` label is the team of a valid API key, or `none` when there is no valid key (401, unknown paths, keys not loaded yet). (suggestion)
8. The `model` label is the requested model if the gateway knows it (in its model list, ready or not). It is `other` for unknown names and `none` when there is no model (`/v1/models`, a 401 before the body is read, an unreadable body). (suggestion: user-typed text never becomes a label, which keeps the label set small and private)
9. There are no other labels, and label values never contain prompts, answers, keys, key prefixes, request IDs, paths or status codes. (you)
10. All the new metrics start at 0 when the gateway restarts and live in its one process, as in step 1 rules 6 and 12. (standard: Prometheus counters)
11. A `team`/`model` pair shows up in `/metrics` only after its first request; nothing is pre-filled with zeros. (standard: how `prometheus-client` behaves)
12. Prometheus collects the new metrics with no config change, so queries like `sum by (model) (rate(gateway_requests_total[1m]))` work. (standard)

### What changed
The gateway's `/metrics` page now splits every number by team and by model, and has three new
numbers:

- **`gateway_request_duration_seconds`**: how long requests take, from arrival until the
  answer (or the whole stream) has been sent. It is a histogram: it counts how many requests
  finished within 0.05 s, 0.1 s, 0.25 s, and so on up to 120 s. From that, Prometheus can work
  out values like "95% of requests finished within X seconds".
- **`gateway_client_errors_total`**: requests the gateway refused because of the request
  itself, such as a wrong key, an unknown model, a bad body or too many requests (4xx).
- **`gateway_server_errors_total`**: requests that failed on the platform's side, such as a
  model error, a model that is not ready yet, or a timeout (5xx). This also counts a streamed
  answer that broke halfway, even though it had started with "200 OK". A user hanging up
  mid-answer is not an error.

Each number carries only two labels: `team` (or `none` without a valid key) and `model` (the
model's name if the gateway knows it, `other` for an unknown name, `none` when the request
names no model). A name someone types into a request therefore never becomes a label unless
it is a real model.

Examples to type at `http://127.0.0.1:9090`:

```
sum by (model) (rate(gateway_requests_total[1m]))          requests per second per model
sum by (team) (increase(gateway_requests_total[1h]))       requests per team in the last hour
histogram_quantile(0.95, sum by (le, model) (rate(gateway_request_duration_seconds_bucket[5m])))
                                                           95th percentile time per model
sum by (model) (rate(gateway_server_errors_total[5m]))     server errors per second per model
```

The Grafana graph from step 3 still works, because it adds up all labels.

### Files changed
- `gateway/src/gateway/features/metrics/service.py`: adds the time histogram, the two error counters and the team and model labels, and decides which label a request gets.
- `gateway/src/gateway/main.py`: tells the metrics which model names are known (the gateway's model list).
- `gateway/tests/features/metrics/test_metrics_labels.py`: new. Tests for rules 1 to 11, each named after its rule.
- `gateway/tests/features/metrics/test_metrics.py`: the step 1 tests now add up the counter over its labels; the step 1 "no labels" test is removed, because rule 1 replaces it.
- `tests/e2e/monitoring.sh`: checks rule 12 on the running stack, and adds up the labelled counter in the step 2 check.

---

## Start the stack offline with `./dev.sh up --no-build`

**Date and time:** 2026-12-22 14:18 IST

### What the user wanted
The user tested the stack with Wi-Fi off and `./dev.sh up` failed. Plain `up` rebuilds the
gateway and control plane images (packages of software that Docker runs). Even when everything
is already on the laptop, the rebuild asks an online image store (a "registry", here ghcr.io)
about the image it starts from, and with no internet that fails with `dial tcp: lookup ghcr.io
... i/o timeout`. The user wanted a way to start the stack offline from the images that are
already on the machine, without changing how plain `./dev.sh up` works.

### Agreed rules
1. `./dev.sh up --no-build` starts the stack only from images already on this machine. It builds nothing and contacts no image registry. (you)
2. Otherwise it works like `./dev.sh up`: it adds a missing Grafana password, waits for every service, and prints the same addresses. (suggestion: one start-up path, one output)
3. If an image is missing, it stops before starting anything with `error: image <name:tag> is not on this machine; run ./dev.sh up once with internet first` and exits with code 1. It names the first missing image. (suggestion: clearer than Docker's own network timeout)
4. Plain `./dev.sh up` is unchanged: it still rebuilds and may need internet. (you)
5. An unknown option, such as `./dev.sh up --fast`, prints the usage text to stderr and exits with code 1. Nothing starts. (suggestion: same as an unknown command today)
6. `./dev.sh help` lists `up --no-build` with a one-line description. (suggestion: so it can be found)
7. `docs/known-limits.md` gets: "A rebuild needs internet; use `./dev.sh up --no-build` offline; the offline bundle in Phase 6 removes this." (you)
8. Under `--no-build`, the Docker-group lookup (`docker run postgres:17.11-bookworm stat`) and the `compose up` both use `--pull never`. The missing-image check from rule 3 covers `postgres:17.11-bookworm` and every image the Compose file builds or pulls: gateway, controlplane, migrate, postgres, prometheus and grafana. (you)

### What changed
There is a new way to start the stack, for when there is no internet:

```
./dev.sh up --no-build
```

It starts the stack from the images already on the laptop. It builds nothing and never asks an
image registry for anything, so it works with Wi-Fi off. Apart from that it does the same as
`./dev.sh up`: it waits until everything is ready and prints the same addresses.

Before starting anything, it checks that all six images the stack needs are on the laptop. If
one is missing, it stops at once and says which, for example:

```
error: image prom/prometheus:v3.17.0 is not on this machine; run ./dev.sh up once with internet first
```

Plain `./dev.sh up` has not changed. It still rebuilds the gateway and control plane, so it
still needs internet. An unknown option such as `./dev.sh up --fast` now prints the usage text
and stops, instead of being ignored. `./dev.sh help` lists the new option, and the known-limits
page explains why a rebuild needs internet.

A new check script tests all of this with a copy of `dev.sh` and stand-ins for Docker, so
nothing is started and the real `.env` is not touched. It also runs in CI (the automatic checks
on GitHub). Starting with Wi-Fi really off is still checked by hand.

### Files changed
- `dev.sh`: adds the `--no-build` option to `up`: checks that every image is present, then starts without building or downloading. Unknown options to `up` now print the usage text.
- `tests/e2e/dev-up-no-build.sh`: new. Checks rules 1 to 8 without starting anything.
- `.github/workflows/ci.yaml`: runs the new check script.
- `docs/known-limits.md`: adds "A rebuild needs internet", pointing to `./dev.sh up --no-build`.

---

## Grafana added to the stack, with a requests-per-second graph (Phase 3, step 3)

**Date and time:** 2026-12-22 14:06 IST

### What the user wanted
Prometheus now collects the gateway's numbers, but only shows them as query results. The user
wanted Grafana (a program that draws dashboards, pages of graphs, from Prometheus's numbers) in
the stack, already connected to Prometheus and with one graph, so nothing has to be set up by
clicking. It had to stay offline (no update checks, usage reports or plugin downloads), be
reachable only from the laptop, keep its admin password in `.env` and never in files saved in
Git, and use little memory.

### Agreed rules
1. `./dev.sh up` also starts a `grafana` service from the pinned image `grafana/grafana:13.4.0`; `./dev.sh down` stops it. (you)
2. Grafana is reachable at `http://127.0.0.1:3000` from this machine only. (you)
3. Login is `admin` with the password from `GRAFANA_ADMIN_PASSWORD` in `.env`; the default `admin`/`admin` is refused. If it is missing, Compose stops with `set GRAFANA_ADMIN_PASSWORD in .env`. (you; the stop is a suggestion, matching the other secrets)
4. `./dev.sh init` generates a random `GRAFANA_ADMIN_PASSWORD`; `.env.example` gets a placeholder; no real password is in any committed file. (you)
5. If an existing `.env` has no `GRAFANA_ADMIN_PASSWORD`, `./dev.sh up` adds a random one and says so without printing it (you read it with `grep GRAFANA_ADMIN_PASSWORD .env`). (suggestion: your current `.env` lacks it; avoids a manual edit)
6. A data source named `Prometheus` (`http://prometheus:9090`) is loaded from a file in the repo; it is the default and cannot be changed in the UI. (you; file loading is the standard: Grafana provisioning)
7. A dashboard named `offserve`, loaded from a JSON file in the repo, has one graph, "Gateway requests per second" (`sum(rate(gateway_requests_total[1m]))`); UI edits cannot be saved over the file. (you)
8. Grafana contacts no one on the internet: analytics, update checks (Grafana and plugins), plugin downloads and preinstalls, the news feed and Gravatar are all off. (you)
9. Anonymous access and sign-up are off. (standard: security practice)
10. Grafana has no data volume, because everything it needs comes from repo files. Anything clicked together in the UI is lost when the container is recreated, and a changed `.env` password always takes effect. (suggestion: Grafana only sets the admin password when it first creates its database, so a kept database would keep the old password)
11. The container's memory is capped at 384 MiB. (you: keep memory small; the number is a suggestion: Grafana typically uses about 100–200 MiB)
12. Grafana has a Docker health check on `/api/health`; `./dev.sh up` waits for it and prints its URL. (suggestion: same pattern as the other services)
13. It restarts by itself unless stopped, like the other services. (suggestion: consistent with the stack)
14. It works with Wi-Fi off once the image is pulled. (you)
15. `docs/inventory.md` lists the image with its download size, size on disk and measured memory. (you)

### What changed
`./dev.sh up` now also starts Grafana, waits until it is ready, and prints where to find it:

```
  Prometheus:           http://127.0.0.1:9090 (this machine only)
  Grafana:              http://127.0.0.1:3000 (this machine only; user admin,
                        password: grep GRAFANA_ADMIN_PASSWORD .env)
```

Open `http://127.0.0.1:3000` on the laptop and log in as `admin`. The password is in `.env`.
New setups get a random one from `./dev.sh init`. If an older `.env` has none, `./dev.sh up`
adds one and prints `Added a random GRAFANA_ADMIN_PASSWORD to .env`, never the password
itself. Under Dashboards there is one dashboard, `offserve`, with the graph "Gateway requests
per second". Grafana is already connected to Prometheus, so the graph fills in as requests come
in.

The connection to Prometheus and the dashboard come from files in the project, loaded by
Grafana when it starts ("provisioning"). They cannot be changed or overwritten from the Grafana
screens; to change them, edit the files. Grafana keeps no data between container rebuilds, so
anything made by clicking in Grafana is lost when its container is recreated. A new password in
`.env` always takes effect at the next `./dev.sh up`.

Grafana is set not to contact the internet: no usage reports, update checks, plugin
downloads, news feed or Gravatar profile pictures, and no public snapshots. Nobody can view it
without logging in, and nobody can sign up. Its memory is capped at 384 MiB; it used about
257 MiB on this laptop. The image takes 2.02 GB of disk.

The two monitoring check scripts now also check Grafana. The file check runs a copy of
`dev.sh` in a scratch folder, so it never touches the real `.env`. The live check logs in
without putting the password on a command line, and never prints it.

### Files changed
- `deploy/compose/compose.yaml`: adds the `grafana` service (pinned image, port on `127.0.0.1` only, admin password from `.env`, internet features off, no data volume, 384 MiB memory cap, health check).
- `deploy/compose/grafana/provisioning/datasources/prometheus.yaml`: new. Connects Grafana to Prometheus as the default data source, not editable in the UI.
- `deploy/compose/grafana/provisioning/dashboards/offserve.yaml`: new. Tells Grafana to load dashboards from the JSON files and not to let the UI save over them.
- `deploy/compose/grafana/dashboards/offserve.json`: new. The `offserve` dashboard with the "Gateway requests per second" graph.
- `dev.sh`: `init` creates a Grafana password; `up` adds one to older `.env` files, waits for Grafana and prints its address.
- `.env.example`: adds a placeholder `GRAFANA_ADMIN_PASSWORD`.
- `tests/e2e/monitoring-config.sh`: adds the Grafana file checks (rules 1–13 and 15), and labels the Prometheus checks "step 2".
- `tests/e2e/monitoring.sh`: adds the live Grafana checks (rules 2–9 and 12), and labels the Prometheus checks "step 2".
- `docs/inventory.md`: lists the Grafana image (2.02 GB on disk, 493 MB download) and its measured memory.

---

## Prometheus added to the stack, collecting the gateway's numbers (Phase 3, step 2)

**Date and time:** 2026-12-22 13:46 IST

### What the user wanted
Step 1 gave the gateway a `/metrics` page with a count of requests. A page like that only shows
the number at this moment. The user wanted Prometheus (a program that reads such pages every
few seconds and keeps the history, so it can be graphed later) running as part of the stack.
It should read the gateway's page, use little memory and disk on the laptop, be reachable only
from the laptop itself, and work with Wi-Fi off once its image (a ready-made software package
that Docker runs) has been downloaded. The image version had to be fixed (pinned) and recorded
in the inventory.

### Agreed rules
1. `./dev.sh up` also starts a `prometheus` service from the pinned image `prom/prometheus:v3.17.0`; `./dev.sh down` stops it. (you)
2. Prometheus is reachable at `http://127.0.0.1:9090` from this machine only, not from other machines. (you)
3. Its config lives in the repo at `deploy/compose/prometheus/prometheus.yml`, mounted read-only. (standard: build plan step 3.3, config kept as files)
4. It scrapes `http://gateway:8000/metrics` over the Docker network every 15 s, job name `gateway`. (you; 15 s is a suggestion: common default, light on CPU)
5. With the gateway running, Status → Targets shows `gateway` as UP; the query `up{job="gateway"}` returns 1. (standard: Prometheus `up` metric)
6. The query `gateway_requests_total` returns the same value as the gateway's `/metrics`, within one scrape (15 s). (you)
7. If the gateway is stopped, the target shows DOWN and `up{job="gateway"}` is 0; Prometheus keeps running and picks the gateway up again when it returns. (standard: Prometheus `up` metric)
8. Only the gateway is scraped for now; the control plane comes in step 6. (you)
9. Collected data is kept in a Docker volume `promdata`, so it survives `./dev.sh down` / `./dev.sh up`. (suggestion: graphs keep their history across restarts)
10. Data older than 7 days is deleted, and storage is capped at 1 GB. (suggestion: keeps disk use small on a laptop)
11. The container's memory is capped at 256 MiB. (you: keep memory small; the number is a suggestion: Prometheus needs about 50–100 MiB with this few series)
12. Prometheus has a Docker health check on `/-/ready`; `./dev.sh up` waits for it too and prints its URL. (suggestion: same pattern as gateway and control plane)
13. It restarts by itself unless stopped, like the other services. (suggestion: consistent with the stack)
14. It works with Wi-Fi off: no setting makes it contact the internet. (you)
15. `docs/inventory.md` lists `prom/prometheus:v3.17.0` with its download size and size on disk, plus its measured memory. (you)

### What changed
`./dev.sh up` now starts Prometheus along with the rest of the stack, waits until it is ready,
and prints its address:

```
offserve is up.
  Gateway (OpenAI API): http://localhost:8000/v1
  Control plane:        http://127.0.0.1:8080
  Prometheus:           http://127.0.0.1:9090 (this machine only)
```

Every 15 seconds Prometheus reads the gateway's `/metrics` page and stores the numbers. Open
`http://127.0.0.1:9090` in a browser on the laptop and type a query, for example
`gateway_requests_total` (the request count) or `up{job="gateway"}` (1 if Prometheus can reach
the gateway, 0 if not). Status → Targets shows whether the gateway is UP or DOWN. If the gateway
stops, Prometheus keeps running and sees it again within one read once it is back.

The stored numbers are kept in a Docker volume (a storage area Docker keeps outside the
container), so they survive `./dev.sh down` and `./dev.sh up`. Numbers older than 7 days are
deleted, or sooner if they would take more than 1 GB. Prometheus may use at most 256 MiB of
memory; it used about 35 MiB on this laptop. It can only be opened from the laptop itself.

Two new check scripts test this. `tests/e2e/monitoring-config.sh` checks the setup files without
starting anything (it also runs in CI, the automatic checks on GitHub).
`tests/e2e/monitoring.sh` checks the running stack. It stops the gateway for about half a
minute to see Prometheus notice, then starts it again.

### Files changed
- `deploy/compose/compose.yaml`: adds the `prometheus` service (pinned image, port on `127.0.0.1` only, read-only config, data volume, 7 days / 1 GB limits, 256 MiB memory cap, health check).
- `deploy/compose/prometheus/prometheus.yml`: new. Tells Prometheus to read the gateway's `/metrics` every 15 seconds.
- `dev.sh`: `up` also waits for Prometheus to be ready and prints its address.
- `tests/e2e/monitoring-config.sh`: new. Checks rules 1–3, 9–13 and 15 from the setup files.
- `tests/e2e/monitoring.sh`: new. Checks rules 2, 4–8 and 12 on the running stack.
- `.github/workflows/ci.yaml`: runs the setup-file checks on every push.
- `docs/inventory.md`: lists the Prometheus image (401 MB on disk, 113 MB download) and its measured memory.

---

## Gateway metrics page with a total-requests counter (Phase 3, step 1)

**Date and time:** 2026-12-22 13:38 IST

### What the user wanted
Phase 3 is about monitoring: seeing the speed, errors and health of the platform on a dashboard,
on a laptop without a GPU and with no internet once everything is downloaded. Monitoring is
split into seven small steps. This first step gives the gateway (the front door every request
goes through) a page that Prometheus (a program that collects numbers from other programs
every few seconds) can read, with one number on it: how many requests the gateway has handled.
The user also wanted to stop the gateway log from filling with one line every 2 seconds, and to
write down the limits this brings: the page is open to anyone who can reach the gateway, and
it only works with one gateway worker (one copy of the gateway program).

### Agreed rules
1. `GET /metrics` on the gateway returns 200 in Prometheus text format (`Content-Type: text/plain; version=0.0.4…`). (standard: Prometheus exposition format)
2. It contains the counter `gateway_requests_total`: the number of finished requests since the gateway started. (you; name follows Prometheus naming rules, standard)
3. Every request counts once, whatever its path or status (200, 401, 404, 429, 5xx); a streamed chat counts once, when it ends. (suggestion: "total" should include failures)
4. Requests to `/metrics` and `/healthz` are not counted. (suggestion: Prometheus scrapes every 15 s and Docker checks health every 10 s, which would hide real traffic)
5. The counter has no labels yet; `team` and `model` come in step 4. (you)
6. The counter starts at 0 when the gateway restarts. (standard: Prometheus counter behaviour)
7. `/metrics` needs no API key, like `/healthz`. (standard: Prometheus scrape convention)
8. `/metrics` output never contains prompts, answers, API keys, key prefixes, request IDs or paths. (you)
9. Requests to `/metrics` write no access-log line. (suggestion: otherwise scrapes would add 240 lines an hour)
10. The gateway log stops showing httpx's per-call `HTTP Request:` lines (the one every 2 s for the model list, and the extra one per chat); httpx warnings and errors still appear. (you)
11. `docs/known-limits.md` marks the log flooding as fixed. (you)
12. The metrics registry assumes a single gateway worker, as today; this is noted in `docs/known-limits.md`. (you)

### What changed
The gateway has a new page, `/metrics`. It needs no API key and shows one counter: the number
of requests the gateway has finished since it last started. Failed requests count too: wrong
key, unknown model, rate-limited, or a model error. A streamed answer counts once, when it ends.
Visits to `/metrics` itself and to the health check `/healthz` are not counted, and visits to
`/metrics` write no log line.

```
$ curl -s localhost:8000/metrics | grep gateway_requests_total
# HELP gateway_requests_total Requests the gateway finished, whatever their status.
# TYPE gateway_requests_total counter
gateway_requests_total 3.0
```

The gateway log is now much quieter. The line every 2 seconds for the model list (about 1,800
an hour) and the extra line for each chat are gone. Each request still gets its one JSON line.

The known-limits page now says the log flooding is fixed. It also has two new limits: `/metrics`
is open to anyone who can reach port 8000 (to be restricted in Phase 5), and the counts are kept
in the memory of one gateway worker, so they start again at 0 when the gateway restarts.

### Files changed
- `gateway/src/gateway/features/metrics/`: new. Keeps the counter, counts each finished request, and serves the `/metrics` page.
- `gateway/src/gateway/main.py`: switches on the counting and the `/metrics` page when the gateway starts.
- `gateway/src/gateway/core/request_context.py`: writes no access-log line for `/metrics`.
- `gateway/src/gateway/core/logging.py`: keeps only warnings and errors from httpx, so the routine call lines stop.
- `gateway/pyproject.toml`, `gateway/uv.lock`: add the `prometheus-client` package (0.27.0), which formats the counter the way Prometheus expects.
- `gateway/tests/features/metrics/test_metrics.py`: new. One or more tests for each of rules 1 to 10.
- `.github/workflows/ci.yaml`: two checks for rules 11 and 12 (the known-limits text, and one gateway worker).
- `docs/known-limits.md`: marks the log flooding as fixed, and adds the open `/metrics` page and the one-worker limit.

---

## Record of checking Phase 1 and Phase 2 on a laptop without a GPU

**Date and time:** 2026-12-22 13:27 IST

### What the user wanted
The user's laptop has no NVIDIA graphics card, so the GPU parts of the project (vLLM) cannot run
on it. They wanted to know whether Phase 1 and Phase 2 really work there, using the CPU path
instead: a GGUF model file (a compact, single-file model format) served by llama.cpp (a program
that runs models on the processor). The Phase 1 features (teams, API keys, logins, rate limits,
request limits, streamed answers) were to be checked through a model started with the Phase 2
commands, by hand, without the GPU-only smoke test script. Every result was to be written down,
with the exact error for anything that failed. Afterwards they also wanted the "give up after 3
crashes" behaviour tested, the test API keys cleaned up, and the four small surprises found
during the check written down as known limits, without changing any code. Finally they wanted a
short list of what was downloaded and what was measured, so the numbers are easy to find later.

### What changed
Nothing about how offserve works changed with this entry. A new document now records the whole
check, step by step: the command run, what was expected, what actually happened, and PASS, FAIL
or SKIPPED. In short:

- 91 result rows passed.
- 3 rows failed, and each was passed after it was dealt with. Two were the model file and the
  engine images, which were not on the laptop yet; the user approved downloading them. One was
  a real bug: `./dev.sh` could not be started after a fresh download. That was fixed separately
  (see the entry "Make dev.sh and smoke.sh runnable after a fresh clone").
- 1 row was skipped: stopping and starting the stack while offline, which the user did not try.
- The offline test (Wi-Fi off) was run by the user by hand and is recorded as reported.
- The "give up after 3 crashes in 10 minutes" test was run with the user's approval. The model
  was killed 3 times: it restarted after 10 s, then after 30 s, and after the third crash it
  showed `failed` with the reason `failed 3 times in 10 minutes; last: the container exited
  with code 137`. Its saved log lines could still be read, and one `platform deploy … --wait`
  brought it back in 7.3 seconds.
- Not run: the 60 s restart wait, and everything that needs a GPU.
- The test API keys were revoked, and the temporary files that held them were deleted.

The list of known limits now has four more entries, found during this check. The gateway's log
has extra lines besides the one line per request (about 1,800 an hour even when idle). The CLI
puts `request failed (<status>):` in front of error messages. Two different hashes are both
labelled `sha256`. And `platform status` can show a crash a few seconds after the gateway already
notices it. The verification document also explains that Qwen3's "thinking" mode can give an
empty answer when `max_tokens` is small, and records what the model really costs on this
laptop: about 0.9 GB of memory and about 26 tokens per second on 4 CPU cores.

A new inventory page lists the Docker images (ready-made packages of software that Docker
runs) and the model file that were downloaded, with their sizes and the model's SHA-256
fingerprint. It also has one table of the measured numbers (memory, start-up times, speed and
restart times), each marked with the hardware it was measured on.

### Files changed
- `docs/phase-1-and-2-verification.md`: new. The step-by-step record of the check, with every
  command, expected and actual result, exact error texts, and notes.
- `docs/known-limits.md`: four new entries for things the check found (log noise, the CLI error
  prefix, the two `sha256` labels, and the short delay before `platform status` shows a crash).
- `docs/inventory.md`: new. The downloaded images and model file (name, size, SHA-256) and the
  measured numbers, each labelled with the hardware.

---

## Make dev.sh and smoke.sh runnable after a fresh clone

**Date and time:** 2026-12-22 12:50 IST

### What the user wanted
While checking Phase 1 and Phase 2 on a laptop without a GPU, the very first step of bringing
the stack up, `./dev.sh init`, stopped with `Permission denied`. The docs and `dev.sh` itself tell
people to run `./dev.sh` like this, so anyone who downloads the project hits the same wall. The
user wanted the scripts to run directly, as the docs say, on any machine, and a check that keeps
it from breaking again.

### Agreed rules
1. On a fresh clone, `./dev.sh help` and every other `./dev.sh` command run directly, instead of failing with `Permission denied` (exit 126). `./dev.sh help` prints `Usage: ./dev.sh <command>` and exits 0. **(you)**: you asked me to run `./dev.sh init` and `up`, and `docs/phase-1.md`, `docs/phase-2.md` and `dev.sh` itself tell users to.
2. Git records `dev.sh` as executable (mode `100755`), so the fix survives cloning on any machine. A `chmod` on this laptop alone wouldn't do that. **(standard: git keeps the execute permission as the file mode 100755)**
3. `tests/e2e/smoke.sh` gets the same permission-only fix, with its contents untouched, because `docs/phase-1.md` tells people to run it as `tests/e2e/smoke.sh`. **(suggestion)**: you said not to edit `smoke.sh`, so I'll only do this if you say a permission change is allowed.
4. Nothing inside `dev.sh` changes, and its commands behave exactly as before. **(suggestion: keeps the fix small)**

The user approved all four, allowed the permission change for `smoke.sh` (contents unchanged),
and asked for one CI check covering exactly two things: `./dev.sh help` exits 0 and prints the
`Usage:` line, and `tests/e2e/smoke.sh` is executable.

### What changed
On Linux and macOS, a file can only be started as a program (`./name`) if it has the "execute"
permission. Git saves this permission with each file as its *mode*: `100644` means a normal file
and `100755` means a program. Both scripts were saved as normal files, so after downloading the
project:

```
$ ./dev.sh init
bash: ./dev.sh: Permission denied
```

Both scripts are now saved as programs, so the same command works on a fresh copy:

```
$ ./dev.sh help
Usage: ./dev.sh <command>
...
```

The text inside both scripts did not change at all. GitHub's automatic checks (CI, the tests that
run on every push) now include a small `scripts` job that runs `./dev.sh help` and checks that
`tests/e2e/smoke.sh` can be run. Before the fix this job failed (`Permission denied`, exit code
126); after the fix it passes. That was checked by running the job's own steps, with the same
shell settings GitHub uses, on a copy of the project taken straight from git.

### Files changed
- `dev.sh`: permission only. Git now stores it as a program (mode `100644` → `100755`), so
  `./dev.sh` works right after a clone. The contents are unchanged.
- `tests/e2e/smoke.sh`: permission only, for the same reason. The contents are unchanged.
- `.github/workflows/ci.yaml`: a new `scripts` job checks that `./dev.sh help` runs and prints
  its usage, and that `tests/e2e/smoke.sh` is executable, so this cannot break again unnoticed.

---

## Phase 2: model registry and deployment manager

**Date and time:** 2026-11-14 20:28 IST

### What the user wanted
After Phase 1, the only model was written by hand into the Compose file, so adding or changing
a model meant editing that file and restarting the stack. The user wanted the Phase 2 goal of
the build plan: manage models with commands that a real person would find easy to use. Register
the model files they downloaded, start a model with one command, have the platform check first
that it fits in memory, restart it by itself when it crashes, and have the gateway find the
running models without a restart. They also asked for tests written from the agreed rules (not
from the code), clean code where changing one part does not affect the others, clear names, and
the work done on its own branch.

### Agreed rules

**A. Where models live**

1. You download model files yourself into your models folder (`MODELS_DIR` in `.env`, for example `~/models`). Putting files there does nothing by itself: the platform only knows about models you register with `platform model add`. **(you)**
2. The control plane can read the models folder but can never change or delete anything in it. **(you)**
3. When you register a model, you give its path *relative to the models folder*, for example `qwen3-0.6b` or `qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf`. A path that tries to leave the models folder (for example `../secret` or `/etc/passwd`) is refused with `error: path must be inside the models folder`. **(standard: OWASP path traversal protection)**

**B. Registering a model: `platform model add`**

4. Command: `platform model add <path> --name <name> --version <version> --license <license> [--description <text>]`. **(you)**
5. A model name may use small letters, numbers, `.`, `-` and `_`, and be up to 64 characters (for example `qwen3-0.6b`). A version follows the same characters, up to 32 (for example `1`, `2`, `2026-11`). Anything else is refused with a message showing the allowed characters. **(suggestion: names appear in URLs, container names and the OpenAI `model` field, so they must be safe in all of them)**
6. The platform detects the format by itself: a **folder** containing `config.json` and `.safetensors` files → format `safetensors`; a **single `.gguf` file** → format `gguf`; anything else is refused: `error: <path> is not a model: expected a folder with config.json and .safetensors files, or a .gguf file`. **(you)**
7. If the path doesn't exist: `error: nothing found at <path> in the models folder`. **(suggestion: says exactly what's wrong)**
8. The platform reads the model's details from its files (layers, KV heads, head size, max context, parameter count, size in bytes). If a needed value is missing (for example a broken `config.json`), the model is refused and the message names the missing value. **(you)**
9. The platform calculates a SHA-256 hash for every file, reading each file in small chunks so memory use stays low even for big models. **(you)**
10. Hashing a large model takes time (about 1 to 2 seconds per GB). While it runs, the CLI prints `Reading and hashing files...` and waits for as long as hashing takes, instead of giving up after the CLI's usual 10 seconds. **(suggestion: otherwise registering anything bigger than about 5 GB would always time out)**
11. On success it prints one summary: name, version, format, size, parameter count, max context, and the hash. Exit code 0. **(you)**
12. Registering a name and version that already exist is refused: `error: qwen3-0.6b:1 is already registered`, HTTP **409**. This happens even if the files are the same. To register changed files, use a new version. **(you, standard: HTTP 409 Conflict)**
13. The licence belongs to the model, not to each version. `--license` is required the first time a name is registered. For a new version of an existing model it can be left out. If you give a different licence than the stored one, the version is refused: `error: qwen3-0.6b is registered with license apache-2.0, not mit`. **(suggestion: one model shouldn't silently change its licence between versions)**
14. The engine comes from the format: `safetensors` runs on **vLLM (GPU)** and `gguf` runs on **llama.cpp (CPU)**. There is no engine option to choose. **(suggestion: there's only one sensible engine per format right now, so a flag would only make mistakes possible)**

**C. Seeing and checking models**

15. `platform model list` shows a table with one row per version: NAME, VERSION, FORMAT, ENGINE, SIZE, LICENSE, ADDED. With nothing registered, it prints only the header. **(you)**
16. `platform model show <name>:<version>` shows every stored detail, including each file's hash, and whether the version is deployed and in which state. **(you)**
17. `platform model verify <name>:<version>` hashes the files again and compares: all the same → `ok: all files match`, exit code 0; a file changed → `changed: <file>`, exit code 1; a file is missing → `missing: <file>`, exit code 1. It lists every bad file, not only the first one. **(you)**
18. Any command given a name or version that isn't registered prints `error: qwen3-0.6b:9 is not registered` (HTTP **404**), exit code 1. **(standard: HTTP 404 Not Found)**

**D. Deleting a model: `platform model delete`**

19. `platform model delete <name>:<version>` removes the version from the platform's records. **It never deletes the files on disk.** The message says so: `deleted qwen3-0.6b:1 from the registry (files in the models folder were not touched)`. **(you; the message is a suggestion, so nobody worries their files are gone)**
20. Delete is refused while that version is deployed in any state except `stopped`: `error: qwen3-0.6b:1 is deployed (state: ready); run platform undeploy qwen3-0.6b:1 first`, HTTP **409**. **(you)**
21. When a model's last version is deleted, the model name is removed too, so `model list` no longer shows it. **(suggestion: no empty leftovers)**

**E. Deploying: `platform deploy`**

22. Command: `platform deploy <name>:<version> [--max-model-len N] [--gpu-share F] [--wait] [--timeout DURATION]`. **(you)**
23. You always refer to a deployment by `<name>:<version>`, for example `platform logs qwen3-0.6b:1`. You never need to copy an ID. **(suggestion: each version has at most one deployment, so the name is enough and easier to type)**
24. `--max-model-len` (the longest prompt plus answer, in tokens) defaults to 2048, or to the model's own maximum if that's smaller. A value above the model's maximum is refused: `error: qwen3-0.6b:1 supports at most 40960 tokens`. **(suggestion: 2048 is what works on your 4 GB GPU today; the model's own maximum would never fit)**
25. Before anything starts, the deploy checks that the model's files are still there. If they're missing, it's refused at once and the message names the missing file. **(suggestion: quick, and avoids a confusing crash inside the container)**
26. For a vLLM deploy, the platform calculates the memory needed: weights + KV cache for `--max-model-len` tokens + fixed overhead. It compares this with the memory this deployment may use: GPU memory (a setting, 4 GB on your laptop) × `--gpu-share` (default 0.6, the value used in Phase 1). **(you)**
27. If it doesn't fit, the deploy is refused within about a second, with HTTP **422** and a message showing the numbers, for example: `error: qwen3-0.6b:1 does not fit: needs 3.1 GB (weights 1.2 GB + KV cache 1.5 GB + overhead 0.4 GB), but its share of the GPU is 2.4 GB (4 GB × 0.6). Try a smaller --max-model-len or a bigger --gpu-share.` No container is started. **(you; status 422 and the hint are suggestions: 422 means "valid request, can't be done")**
28. The fit check also counts other GPU deployments that are running. If the shares of all GPU deployments would add up to more than 0.9 of the GPU, the deploy is refused: `error: not enough GPU memory left: qwen3-0.6b:1 already uses 0.6 of the GPU`. **(suggestion: your GPU fits one vLLM model; without this check, a second deploy would pass the fit check and then crash while loading)**
29. llama.cpp (CPU) models skip the GPU check. They're checked the same way against a CPU memory setting (default 4 GB), and refused with the same kind of message if they don't fit. **(suggestion: a too-big CPU model can use up all of WSL's memory and freeze the whole stack)**
30. Without `--wait`, the command returns at once with `deploying qwen3-0.6b:1 (state: pending)`, exit code 0. The model keeps starting in the background. **(you)**
31. With `--wait`, the command waits and shows each new state as it happens (`pending → loading → ready`): `ready` → prints `qwen3-0.6b:1 is ready`, exit code 0; `failed` → prints the reason and the last log lines, exit code 1; still not ready after `--timeout` (default 15 minutes) → `still loading after 15m; it keeps starting in the background. Check: platform status`, exit code 1. **(you; the exit codes and timeout are suggestions, so scripts and the demo can tell success from failure)**
32. Pressing Ctrl+C during `--wait` only stops the waiting. The deployment keeps starting. **(suggestion: what users expect from tools like `docker compose up -d`)**
33. Running the same deploy again with the same settings doesn't start a second copy. It prints `qwen3-0.6b:1 is already deployed (state: ready)`, exit code 0. With `--wait`, it waits on the existing deployment. **(you)**
34. Running the same deploy with **different** settings (for example another `--max-model-len`) is refused: `error: qwen3-0.6b:1 is already deployed with --max-model-len 2048; undeploy it first`, HTTP **409**. **(suggestion: silently ignoring the new value, or silently restarting a working model, would both surprise you)**
35. Deploying a version that is `stopped` or `failed` starts it again with the given settings and resets its crash count to zero. This is how you retry after fixing a problem. **(suggestion: one clear way to retry)**

**F. States you can see**

36. A deployment is always in exactly one of these states: `pending` (accepted, container not created yet), `loading` (container running, model not answering yet), `ready` (health check passes, receives requests), `restarting` (crashed, waiting before the next try), `failed` (gave up after repeated crashes), `stopping` (being stopped), `stopped` (not running). **(you)**
37. A deployment becomes `ready` only when its health URL returns HTTP 200. Before that it gets no requests. **(you)**
38. A deployment that stays in `loading` for more than 10 minutes counts as one failed start (its container is stopped and the restart rules apply). **(suggestion: a model stuck while loading would otherwise show `loading` forever)**
39. `failed` never changes to `ready` by itself. Only a new `platform deploy` (rule 35) starts it again. **(you)**

**G. Crashes and restarts**

40. If a model's container exits or is killed (for example with `docker kill`), the platform notices within about 5 seconds, shows `restarting`, and starts it again after 10 seconds, then 30, then 60 for the next crashes. **(you)**
41. After 3 failures within 10 minutes, the deployment becomes `failed`. The last 50 log lines are saved, so you can read them even after the container is gone. **(you)**
42. A model that runs without crashing for 10 minutes has its crash count reset, so a crash a week later doesn't count toward old ones. **(suggestion: follows from "3 failures in 10 minutes")**

**H. Status and logs**

43. `platform status` shows one row per deployment: MODEL, VERSION, ENGINE, STATE, RESTARTS, SINCE (how long it's been in that state), and REASON (one short line, for `failed` only). With no deployments, it prints only the header. **(you)**
44. `platform status <name>:<version>` shows one deployment in full, including its settings and, if `failed`, the 50 saved log lines. **(you)**
45. `platform logs <name>:<version> [--tail N]` prints the model container's last N lines (default 100). For a `failed` deployment whose container is gone, it prints the saved lines and says they are saved lines. For a deployment that was never started: `error: qwen3-0.6b:1 is not deployed`. **(you; `--tail` is a suggestion, because model logs are very long)**

**I. Undeploying: `platform undeploy`**

46. `platform undeploy <name>:<version> [--wait]` stops the model. It prints `stopping qwen3-0.6b:1`. With `--wait`, it returns when the state is `stopped`. **(you)**
47. Undeploying stops the container right away. Answers still in progress are cut off. This is listed in the known-limits doc. **(suggestion: graceful stopping is Phase 4 work, so this phase only documents it)**
48. Undeploying something already `stopped` prints `qwen3-0.6b:1 is already stopped`, exit code 0. Undeploying a registered version that was never deployed: `error: qwen3-0.6b:1 is not deployed`, exit code 1. **(suggestion: repeating a stop is harmless; a version never deployed is likely a typo)**

**J. Sending requests through the gateway**

49. Apps still send requests to the same gateway address with the same API keys. Nothing changes for them. **(you)**
50. The gateway learns about models that become ready, or stop, within about 2 seconds, without restarting. **(you)**
51. The `model` field in a request is the **registered model name** (for example `qwen3-0.6b` or `qwen3-0.6b-gguf`), not `name:version`. **(you)**
52. A name with no deployment at all (not registered, or only `stopped`) → HTTP **404** `model_not_found`, as today. **(standard: OpenAI API error format)**
53. A name that is deployed but has no `ready` copy (for example still loading) → HTTP **503** with code `model_not_ready`, the message `model 'qwen3-0.6b' is not ready yet (state: loading)`, and a `Retry-After: 5` header. **(standard: HTTP 503 and Retry-After, RFC 9110; the code name is a suggestion)**
54. If two versions of the same name are both `ready`, each request goes to the one with fewer requests in progress. **(you)**
55. `/v1/models` lists only models with at least one `ready` copy that the API key is allowed to use. **(you)**
56. The API key rules from Phase 1 still apply: a key may only use its allowed models (otherwise **403**), and team rate limits still apply (**429**). **(you)**
57. If the control plane stops answering, the gateway keeps serving with the last model list it received. If the gateway starts while the control plane is down, it answers **503** until it gets a first list. **(you)**

**K. Running the stack**

58. `compose.yaml` no longer starts any model. `./dev.sh up` starts the gateway, the control plane and PostgreSQL, and waits only for those. After `up`, it prints the next steps: register a model and deploy it. **(you)**
59. Registered models and deployments are kept when the stack restarts. After `./dev.sh down` and `./dev.sh up`, every deployment that was running before starts again by itself. Stopped ones stay stopped. **(suggestion: follows from "decisions come from the database")**
60. `./dev.sh down` also stops and removes all model containers. **(suggestion: model containers aren't part of Compose, so without this they keep running and using the GPU after "down", and Docker can't remove the network they're attached to)**
61. Restarting only the control plane (`docker restart offserve-controlplane-1`) doesn't stop running models, doesn't start duplicates, and doesn't lose any deployment. The gateway keeps serving while it's down. **(you)**
62. Model containers are named `offserve-model-<name>-<version>`, so `docker ps` shows clearly what is running. **(suggestion: easy to recognise in `docker ps`)**
63. Model containers publish no port on your machine. Only the gateway can reach them, over the Compose network. **(suggestion: requests must always go through the gateway's key check)**
64. Model containers run with the offline settings from Phase 1 (`HF_HUB_OFFLINE=1` and the others), and mount their model files read-only. **(you)**

**L. The second model**

65. A GGUF copy of Qwen3-0.6B (the `Q8_0` file) can be registered as `qwen3-0.6b-gguf` and deployed on the CPU at the same time as the GPU model. Requests reach the right one based on the `model` field. **(you)**

### What changed
Models are now managed with commands instead of being written into the Compose file.

Before, the stack always started one model, and changing it meant editing `compose.yaml`:

```
./dev.sh up      # started vLLM with qwen3-0.6b, nothing else possible
```

Now `./dev.sh up` starts only the platform (gateway, control plane and PostgreSQL), and you
choose which models run:

```
platform model add qwen3-0.6b --name qwen3-0.6b --version 1 --license apache-2.0
platform deploy qwen3-0.6b:1 --wait
platform status
```

- **The registry** (the platform's record of models) stores each model version: where its
  files are, its format, size, parameter count, maximum context, licence, and a SHA-256 hash
  (a fingerprint of a file's contents) for every file. `platform model verify` checks the
  fingerprints again later.
- **The fit check** works out the memory a model needs before anything starts: weights, plus the
  KV cache (memory the model uses to remember the conversation while answering), plus some
  overhead. A model that cannot fit is refused at once, with the numbers.
- **Two engines.** Models in Hugging Face format run on vLLM on the GPU. `.gguf` files run on
  llama.cpp on the CPU. Both can run at the same time; the `model` field of a request picks one.
- **The deployment manager** is a loop inside the control plane that runs every 5 seconds. It
  compares what should run (saved in the database) with what really runs (Docker containers),
  and takes one step to fix any difference. It marks a model `ready` only when its health check
  answers, restarts crashed models after 10, 30 and then 60 seconds, and gives up after 3
  crashes in 10 minutes (state `failed`, with the last 50 log lines saved). It finds its
  containers by labels, not from memory, so restarting the control plane loses nothing.
- **The gateway** asks the control plane every 2 seconds which models are ready and where. New
  models get requests without a restart. A model that is deployed but not ready answers 503
  with `Retry-After: 5`. If the control plane is down, the gateway keeps using the last list.
- **`./dev.sh down`** now also removes model containers, and `./dev.sh up` brings back every
  model that was running before.
- The platform **never downloads images**, because it must work offline. A missing image makes
  the deploy fail with the `docker pull` command to run.

A few small details came up while building that the rules did not cover. They follow the
spirit of the rules and are waiting for the user's confirmation:

- Names and versions must also *start* with a letter or number (so `..` or `-x` are refused).
- Deploying a version that is still `stopping` is refused (409): "try again in a few seconds".
- `--gpu-share` on a CPU model is refused instead of ignored, and a share above 0.9 gets its own
  message.
- Path and format problems on `model add`, and a missing licence, use HTTP 400.
- Ctrl+C during `--wait` exits with code 130, the usual code for "stopped by Ctrl+C".
- A model that is not ready does not use up the team's rate limit.
- The failed reason reads `failed 3 times in 10 minutes; last: <what happened>`.
- A model container removed from outside (not crashed) is started again without counting as a
  crash. This is what makes rule 59 work after `./dev.sh down`.
- Containers left over from deleted models are removed by the loop.

All tests pass: 49 gateway, 112 control plane (3 of them use real Docker) and 53 CLI tests. The
whole flow was also checked on the real stack: register, fit check, deploy with `--wait`, chat
with both models, `docker kill` recovery, control plane restart, `./dev.sh down` and `up`, and
the smoke test.

### Files changed
- `controlplane/src/controlplane/features/registry/`: new. The model registry: tables, reading
  model files (Hugging Face folders and `.gguf` files), hashing, and the add, list, show,
  verify and delete endpoints.
- `controlplane/src/controlplane/features/deployments/`: new. Deployments and their states, the
  fit check, deploy, undeploy, status and logs endpoints, the route list for the gateway, and
  the loop that keeps containers in line with the database.
- `controlplane/src/controlplane/runtime/`: new. The one interface for running containers, the
  Docker version of it, one adapter per engine (vLLM, llama.cpp), and the health check.
- `controlplane/src/controlplane/core/names.py`, `core/engines.py`, `core/http_errors.py`: new.
  The allowed spelling of names, which engine runs which format, and one table that turns
  errors into HTTP status codes.
- `controlplane/src/controlplane/core/config.py`: new settings for the models folder, memory
  limits, engine images and the loop.
- `controlplane/src/controlplane/core/security.py`: a name (`admin`) to record who added a model
  until named users exist.
- `controlplane/src/controlplane/main.py`: connects the new parts and starts the loop.
- `controlplane/migrations/versions/0002_registry_and_deployments.py`: new. Creates the tables
  for models, versions, files and deployments.
- `controlplane/pyproject.toml`, `controlplane/uv.lock`: add the `docker` package (to start
  containers) and `httpx` (for health checks).
- `controlplane/tests/`: new tests for every rule, a fake Docker, fake health checks, a fake
  clock and small real model files; the existing fixtures and migration test now cover the new
  tables.
- `gateway/src/gateway/features/routing/`: new. The route list from the control plane, and
  picking the least busy ready copy.
- `gateway/src/gateway/features/chat/`, `features/models/router.py`, `core/config.py`,
  `core/upstream.py`, `main.py`: requests go to the copy the route list names instead of one
  fixed vLLM address; `/v1/models` lists only ready models.
- `gateway/tests/`: tests for the routing rules; the existing tests use a fake route list.
- `cli/src/platform_cli/features/models/`, `features/deployments/`: new. The `platform model`
  commands and `deploy`, `status`, `logs`, `undeploy`.
- `cli/src/platform_cli/core/`: helpers for `name:version`, durations and sizes, and a client
  option to wait as long as hashing takes.
- `cli/src/platform_cli/main.py`: adds the new commands, in the order people use them.
- `cli/tests/`: tests for the new commands.
- `deploy/compose/compose.yaml`: vLLM is removed. The control plane gets read-only access to the
  models folder and access to Docker.
- `dev.sh`: `up` waits only for the platform and prints the next steps; `down` also removes
  model containers; the Docker socket's group is found by itself.
- `.env.example`: explains the models folder and the optional `DOCKER_GID`.
- `tests/e2e/smoke.sh`: registers and deploys the model before testing, since a fresh stack has
  none now.
- `docs/phase-2.md`: new. How to use Phase 2.
- `docs/known-limits.md`: updated for Phase 2.

---

## Fix the failing gateway checks

**Date and time:** 2026-11-14 16:34 IST

### What the user wanted
The automatic checks that GitHub runs on every push (CI) were failing for the gateway. The user
wanted them fixed, so the project shows a green check again and real problems are not hidden
behind an old failure.

### What changed
Nothing changes for anyone using the project: the gateway answers exactly as before. The failures
came from the code-style checker ("lint"), not from the tests. One test file loaded many pieces of
code it never used (probably copied from another test file), and one line of code was one
character longer than the project's limit of 100. The unused pieces were removed and the long line
was split in two. All gateway checks now pass: style, formatting and all 38 tests.

No rules list was needed, because the gateway's behaviour did not change.

### Files changed
- `gateway/tests/features/models/test_router.py`: removed 22 unused imports (code the file loaded
  but never used), which the style checker reports as errors.
- `gateway/src/gateway/features/models/router.py`: split one line that was over the 100-character
  limit into two shorter lines. The `/v1/models` answer is the same as before.

---

## Project rule: agree on the rules before building

**Date and time:** 2026-11-14 16:22 IST

### What the user wanted
The user noticed a problem with having an AI write both the code and its tests: the tests tend to
check what the code happens to do, not what it should do, so a wrong idea can pass its own tests.
They also asked who decides how every small detail should behave. They wanted a way of working
where they stay in control of the behaviour, and where tests are built from the agreed behaviour
instead of from the code or the request.

### What changed
There is now a fixed order for any change that affects how the project behaves:

1. Claude first writes a short numbered list of **rules**: plain sentences about what a user will
   see happen, including the unusual cases (duplicates, missing things, bad input). Each rule is
   marked as coming from the user, from an outside standard, or as Claude's own suggestion.
2. The user approves the list or changes it. Nothing is built until then, so even the small
   details become the user's decisions.
3. Tests are written from the approved rules, at least one per rule, and they check what a user
   could see from outside.
4. Only then is the code written, until those tests pass.

Bug fixes start with a rule describing the correct behaviour, and a test that fails before the
fix. Changes that do not change behaviour, like formatting fixes or docs, skip the list.

Each change-log entry now also has an "Agreed rules" section with the approved list, so the
reason behind every behaviour can be looked up later.

### Files changed
- `CLAUDE.md`: added the "agree on the rules before building" steps, and an "Agreed rules"
  section to the change-log entry format.

---

## Separate commands for teams and keys

**Date and time:** 2026-11-13 21:06 IST

### What the user wanted
Creating a key was confusing. One command made a key, but it also quietly made a team and
set that team's rate limit (how many requests the team may send). The rate limit options only
did something when the team was brand new. For a team that already existed, they were silently
ignored, and nothing said so. It was also unclear which team a limit belonged to. The user wanted
the command-line tool to be easier to understand and to follow how production tools are usually
designed: each command should do one clear job, and nothing should be ignored without a message.

### What changed
Teams and keys are now managed with **separate commands**, and you make a team before you make
its keys.

Before:
```bash
platform keys create --team demo --burst 5      # made the team (only if new) AND a key
```

Now:
```bash
platform teams create demo --burst 5 --refill-per-second 1   # make the team and set its limit
platform teams list                                          # see all teams, their limits and how many active keys each has
platform teams update demo --burst 50                        # change a team's limit at any time
platform keys create --team demo                             # make a key for a team that already exists
```

What you will notice:
- `platform teams create` makes a team. If you leave out the limits, it uses the defaults
  (20 requests at once, 2 more allowed every second).
- Creating a team that already exists gives a clear error ("team 'demo' already exists") instead
  of quietly doing nothing.
- `platform teams update` changes a team's limit. You can change one value or both. If you give
  no values, it tells you there is nothing to change. The gateway starts using the new limit
  within about 5 seconds, without a restart.
- `platform teams list` shows a table of teams with their limits and the number of keys that
  still work (revoked keys are not counted).
- `platform keys create` now only makes keys. If the team does not exist, it says so
  ("team 'ghost' does not exist; create the team first") and nothing is created. It no longer
  accepts `--burst` or `--refill-per-second`, so a limit can never be silently ignored again.
- The control plane (the service the CLI talks to) has matching new web addresses for teams:
  create, list and update.
- Teams cannot be renamed or deleted yet; this is noted in the known-limits doc.

### Files changed
- `controlplane/src/controlplane/features/teams/schemas.py` (new): describes what a "create team"
  and "update team" request must contain, and what a team looks like in an answer. It also holds
  the team-name rule (small letters, numbers, `-` and `_`).
- `controlplane/src/controlplane/features/teams/router.py` (new): the new web addresses for
  creating, listing and updating teams, with clear errors for "already exists" and "does not exist".
- `controlplane/src/controlplane/features/teams/service.py`: the database work for teams. It now
  creates, finds, lists (with key counts) and updates teams. The old "find or quietly create" step
  was removed.
- `controlplane/src/controlplane/features/keys/schemas.py`: a key request no longer accepts rate
  limits, and it uses the shared team-name rule.
- `controlplane/src/controlplane/features/keys/service.py`: making a key now needs an existing
  team, and reports clearly when the team is missing.
- `controlplane/src/controlplane/features/keys/router.py`: turns "team is missing" into a clear
  "not found" answer.
- `controlplane/src/controlplane/main.py`: switches on the new team web addresses, protected by
  the same admin token as the key ones.
- `controlplane/tests/features/teams/test_router.py` (new): tests every team rule: defaults, custom
  limits, duplicates, bad input, listing with key counts and updating.
- `controlplane/tests/features/keys/test_router.py`: key tests now create the team first, check
  the new "team does not exist" error, and check that rate limits are refused on keys.
- `controlplane/tests/support.py`: shared test helpers for making a team and a key.
- `controlplane/tests/test_migrations.py`: this test makes a key, so it now makes the team first.
- `cli/src/platform_cli/features/teams/commands.py` and `__init__.py` (new): the new
  `platform teams create | list | update` commands.
- `cli/src/platform_cli/features/keys/commands.py`: `keys create` lost `--burst` and
  `--refill-per-second`, and its help now says the team must exist.
- `cli/src/platform_cli/main.py`: adds the `teams` group to the `platform` command.
- `cli/src/platform_cli/core/client.py`: one shared helper for calling the control plane and
  printing errors as a single line, used by both `keys` and `teams`.
- `cli/src/platform_cli/core/output.py` (new): shared helpers for printing tables and dates, used
  by both `keys list` and `teams list`.
- `cli/tests/features/teams/test_commands.py` (new): tests for the new team commands.
- `cli/tests/features/keys/test_commands.py`: updated for the simpler `keys create`, plus checks
  that `--burst` is refused and that a missing team shows a clear message.
- `cli/tests/conftest.py` and `cli/tests/support.py` (new): the fake control plane the CLI tests
  use, moved here so both test files can share it.
- `tests/e2e/smoke.sh`: the end-to-end check now creates each team before creating its key.
- `dev.sh`: the "how to get started" message it prints now creates a team first.
- `examples/chat.py`: its help message now mentions creating a team first.
- `docs/phase-1.md`: the "run it" steps now show the team commands.
- `docs/known-limits.md`: notes that teams cannot be renamed or deleted yet.

---

## Project rule: keep a change log

**Date and time:** 2026-11-13 21:01 IST

### What the user wanted
The user is learning while building this project. They wanted a simple, readable history of
every change, so they can always look back and understand what was asked for, how the project
behaves differently afterwards, and which files were touched and why, without having to read code
or Git history.

### What changed
There is now a standing rule for Claude: after every change to the project, add an entry to this
change log. Each entry has a title, the date and time, what the user wanted, how things work now
(in simple words, without file names), and a list of the files that changed with the reason for
each. The newest entry always goes at the top.

### Files changed
- `CLAUDE.md` (new): the instructions Claude reads at the start of every session. It holds the
  change-log rule and the exact format for entries.
