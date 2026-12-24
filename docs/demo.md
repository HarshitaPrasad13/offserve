# Demo: offserve in 5 to 10 minutes, with no internet

This is the script for showing offserve to someone, live or on video. It follows one story: a
site with no internet installs offserve from a signed file, serves a model to an app, refuses a
bad model update, and shows that nothing left the machine.

Every command can be copied as it is. The install goes into `~/offserve-demo` under the project
name `offdemo`, so it never touches a development stack.

## Before you start (not part of the demo)

1. **The release files** in `~/demo/`: `offserve-1.0.0.tar` and `offserve-1.0.0.verify.sh`
   (see [signing.md](signing.md)), and the two codes to check: the key fingerprint and the
   verifier's SHA-256.
2. **Free ports and memory.** Stop any other offserve stack (`./dev.sh down` in its folder): the
   demo uses ports 8000, 8080, 9090 and 3000. Check that at least 1.5 GiB is free:
   `free -m` (the "available" column). Two versions of the model are loaded at once in step 5.
3. **A temporary admin for the zero-outbound test** (step 7): after the install, create one
   (`platform users create NAME --role admin`, which asks for its first password) and put that
   password in `~/.offserve-test/NAME.pw` (mode 600).
   Disable it and delete the file after the demo.
4. **Wi-Fi off.** Steps 1 to 6 run with no network at all.
5. **A clean screen.** A short prompt (`PS1='$ '`), a large terminal font, and no window that
   shows names, e-mail addresses, keys or passwords.

## The walkthrough

### 1. No internet (30 s)

```bash
curl -sS --max-time 5 https://huggingface.co >/dev/null || echo "no internet"
```

Say: this machine cannot reach anything outside. Everything that follows comes from one file.

### 2. Check and install the bundle (1 to 2 min, plus the wait)

```bash
cd ~/demo
sha256sum offserve-1.0.0.verify.sh
bash offserve-1.0.0.verify.sh --install ~/offserve-demo --project offdemo offserve-1.0.0.tar
```

Show the two codes: the verifier's SHA-256 and the `Trusted signing key:` line must equal what
was given separately. Then `Verified: offserve-1.0.0, signed by …, N files`. The installer asks
for the first admin's name and password, loads the images, starts the stack and deploys
`qwen3-0.6b-gguf:1`. On video, cut the wait.

Say: the verifier trusts nothing inside the bundle, and a single changed byte stops the install.

### 3. The model (1 min)

Use the two lines the installer printed at the end, then:

```bash
export PLATFORM_URL=https://127.0.0.1:8080 PLATFORM_CA_FILE=$HOME/offserve-demo/certs/ca.crt
alias platform="python3.12 $HOME/offserve-demo/bin/platform"
platform login
platform status
platform model show qwen3-0.6b-gguf:1
platform model verify qwen3-0.6b-gguf:1
```

Say: every file of the model is recorded with its SHA-256 and licence, and can be checked again
at any time. Before deploying, offserve checked that the model fits in memory.

### 4. An app calls the API (1 min)

```bash
platform teams create demo
export OFFSERVE_API_KEY="$(platform keys create --team demo)"
curl -sN --cacert ~/offserve-demo/certs/ca.crt https://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer $OFFSERVE_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"qwen3-0.6b-gguf","stream":true,"max_tokens":60,"messages":[{"role":"user","content":"In one sentence, why do banks keep data on site?"}],"chat_template_kwargs":{"enable_thinking":false}}'
```

The key goes straight into a variable and is never shown. Say: this is the OpenAI chat API; an
app built for OpenAI changes only its address and key.

### 5. A bad update is refused (1 to 2 min)

Version 3 is the same model squeezed to 2 bits per number: smaller, and much worse.

```bash
platform eval run qwen3-0.6b-gguf:1
platform eval show qwen3-0.6b-gguf:1
platform rollout qwen3-0.6b-gguf:3 --wait
```

Version 1 scores 55.0 on the 40 fixed questions. The rollout starts version 3, scores it
before it gets a single chat, and stops:

```
error: rollout of qwen3-0.6b-gguf failed the eval gate: qwen3-0.6b-gguf:3 scored 12.5 on general v1, below the pass mark 45.0 (qwen3-0.6b-gguf:1 scored 55.0, margin 10)
```

Say: no user ever talked to version 3. A version that passes this check still goes to 10%, then
50% of the chats first, and is rolled back on its own if it fails more, is much slower or crashes.

### 6. The dashboard and the audit log (1 to 2 min)

Open Grafana at `https://127.0.0.1:3000` (user `admin`). To paste its password without showing
it, copy it to the Windows clipboard:

```bash
clip.exe < ~/offserve-demo/secrets/grafana_admin_password
```

Show the "offserve" dashboard: requests per second, time to first token, deployments by state,
firing alerts. The browser warns about the certificate unless `~/offserve-demo/certs/ca.crt` was
trusted first (the installer prints how).

```bash
platform audit list
platform audit verify
```

Say: every change and every refusal, including the rollout that just failed, is in the audit
log, and each entry is chained to the one before, so a changed or deleted entry is found.

### 7. Nothing left the machine (1 min, plus the wait)

Turn Wi-Fi **on**: the test is only convincing if a program that tried to phone home could.

```bash
~/offserve-demo/tests/e2e/zero-outbound.sh --dir ~/offserve-demo --minutes 2
```

It watches every container while it uses every feature, and proves it can see by making two
deliberate test connections. On video, cut the wait and show the last line:

```
PASS  rule 9: 0 outbound attempts from N containers in M minutes
```

(It needs `qwen3-0.6b-gguf:2` and `:3` deployed once and stopped; after step 5, `:3` is. For
`:2`: `platform deploy qwen3-0.6b-gguf:2 --wait`, then `platform undeploy qwen3-0.6b-gguf:2`.)

### 8. Close (30 s)

Say what was shown, and that it all ran on a laptop CPU. Point to the measured numbers
([benchmarks.md](benchmarks.md)), the honest list of what does not work yet
([known-limits.md](known-limits.md)) and the decisions behind it ([decisions/](decisions/README.md)).

### After the demo

```bash
platform users disable NAME              # the temporary admin from "Before you start"
rm ~/.offserve-test/NAME.pw
platform logout
~/offserve-demo/deploy/install/install.sh uninstall ~/offserve-demo --purge
```

## Recording the video

**Length:** aim for 5 to 7 minutes; cut every wait (the install, the eval, the zero-outbound
test). Rehearse twice with the script above before recording.

**Tools:** any screen recorder. OBS Studio is free and common; on Windows 11 the Snipping Tool
can also record the screen. Installing either is a download: decide before the day.

**Settings:**

- 1920 × 1080, 30 frames per second; record the terminal and the browser windows only.
- Terminal font 18 pt or more, dark background, window wide enough that no command wraps.
- Microphone: record the voice at the same time, or add it after; keep notifications off
  (Windows "Do not disturb").

**What must never be on screen:**

- passwords (they are typed at hidden prompts; never `cat` a password file);
- API keys (keep them in the variable; never `echo $OFFSERVE_API_KEY`);
- the signing key's password, or `~/.offserve-signing/`;
- your name, e-mail address or other personal details in the prompt, the window titles or the
  browser's bookmarks bar.

**Before publishing:** watch the whole video once only to look for any of the above, then put
its link in the README's "Demo" section.
