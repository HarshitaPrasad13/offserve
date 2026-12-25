#!/usr/bin/env bash
# Checks ./dev.sh bundle (Phase 6 step 2, rules 1 to 19) without Docker, Trivy or the internet:
# it builds small bundles in a throwaway git repository from stand-ins. A stand-in `docker` (on
# PATH) knows a few fake images, saves them as small tar files, and plays Trivy: its secret scan
# reports any file containing FAKE-SECRET-TOKEN, plus the image findings this test plants. Models
# and wheels are small fake files; the wheels are "downloaded" from file:// addresses.
set -euo pipefail

cd "$(dirname "$0")/../.."
SRC="$PWD"
FAILED=0
TMP="$(mktemp -d)"
trap 'chmod -R u+w "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT

pass() { echo "PASS  $1"; }
fail() {
  echo "FAIL  $1"
  FAILED=1
}
# check NAME EXPECTED ACTUAL
check() {
  if [[ "$3" == "$2" ]]; then pass "$1"; else fail "$1 (expected $2, got $3)"; fi
}
# has NAME TEXT PATTERN: a line of TEXT matches the extended regex PATTERN.
has() {
  if grep -qE -- "$3" <<<"$2"; then pass "$1"; else fail "$1 (no line matches: $3)"; fi
}
# lacks NAME TEXT PATTERN: no line of TEXT matches PATTERN.
lacks() {
  if grep -qE -- "$3" <<<"$2"; then fail "$1 (a line matches: $3)"; else pass "$1"; fi
}
sha() { { sha256sum "$1" 2>/dev/null || echo none; } | cut -d' ' -f1; }

R="$TMP/repo"
FAKE="$TMP/fake"
OUT="$TMP/out"
CACHE="$TMP/cache"
mkdir -p "$R/bundle" "$R/cli/src/platform_cli" "$R/evals/general" "$TMP/bin" "$FAKE" "$TMP/models/m" "$TMP/wheel-src"
cp "$SRC/dev.sh" "$R/dev.sh"
cp "$SRC/bundle/build.py" "$R/bundle/build.py" 2>/dev/null || true

# ---- the fake project ----
printf 'model one\n' >"$TMP/models/m/one.gguf"
printf 'model two, a little longer\n' >"$TMP/models/m/two.gguf"
printf 'not in the bundle\n' >"$TMP/models/m/faulty.fake.json"
printf 'MODELS_DIR=%s\n' "$TMP/models" >"$R/.env"
printf 'MODELS_DIR=/home/you/models\n' >"$R/.env.example"
printf '.env\nsecrets/\ncerts/\nreports/\n' >"$R/.gitignore"
printf '{"id": "q-01", "prompt": "1+1?", "check": "exact", "answer": "2"}\n' >"$R/evals/general/v1.jsonl"
printf '# fake offserve\n' >"$R/README.md"
cat >"$R/cli/pyproject.toml" <<'EOF'
[project]
name = "platform-cli"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = ["alpha>=1"]

[project.scripts]
platform = "platform_cli.main:app"
EOF
printf '' >"$R/cli/src/platform_cli/__init__.py"
cat >"$R/cli/src/platform_cli/main.py" <<'EOF'
import alpha


def app():
    print("fake platform CLI, using", alpha.NAME, alpha.beta_name())
EOF
# Two pure-Python wheels: alpha needs beta. A third (pytest) is only a dev dependency.
python3 - "$TMP/wheel-src" <<'EOF'
import sys, zipfile
folder = sys.argv[1]
def wheel(name, files):
    path = f"{folder}/{name}-1.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as z:
        for inner, text in files.items():
            z.writestr(inner, text)
        z.writestr(f"{name}-1.0.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
        z.writestr(f"{name}-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{name}-1.0.dist-info/RECORD", "")
wheel("alpha", {"alpha/__init__.py": "NAME = 'alpha'\ndef beta_name():\n    import beta\n    return beta.NAME\n"})
wheel("beta", {"beta/__init__.py": "NAME = 'beta'\n"})
wheel("pytest", {"pytest/__init__.py": ""})
EOF
lock_entry() { # NAME: a uv.lock package entry for the wheel in wheel-src
  local f="$TMP/wheel-src/$1-1.0-py3-none-any.whl"
  printf '{ url = "file://%s", hash = "sha256:%s", size = %s }' "$f" "$(sha "$f")" "$(stat -c %s "$f")"
}
cat >"$R/cli/uv.lock" <<EOF
version = 1
requires-python = ">=3.12, <3.13"

[[package]]
name = "alpha"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
dependencies = [{ name = "beta" }]
wheels = [$(lock_entry alpha)]

[[package]]
name = "beta"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
wheels = [$(lock_entry beta)]

[[package]]
name = "platform-cli"
version = "0.1.0"
source = { editable = "." }
dependencies = [{ name = "alpha" }]

[package.dev-dependencies]
dev = [{ name = "pytest" }]

[[package]]
name = "pytest"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
wheels = [$(lock_entry pytest)]
EOF

D_DB="sha256:$(printf db | sha256sum | cut -d' ' -f1)"
D_ENGINE="sha256:$(printf engine | sha256sum | cut -d' ' -f1)"
D_TRIVY="sha256:$(printf trivy | sha256sum | cut -d' ' -f1)"
SNAKEOIL_SHA="$(printf 'placeholder key\n' | sha256sum | cut -d' ' -f1)"
write_inventory() {
  cat >"$R/bundle/inventory.toml" <<EOF
[[image]]
ref = "example/db:1"
digest = "$D_DB"
used_for = "the database"

[[image]]
ref = "example/engine:2"
digest = "$D_ENGINE"
used_for = "runs models"

[[own_image]]
name = "offserve-gateway"
[[own_image]]
name = "offserve-controlplane"
[[own_image]]
name = "offserve-migrate"

[[excluded_image]]
ref = "vllm/vllm-openai:v0.33.0"
reason = "needs an NVIDIA GPU; not on this machine"

[[model]]
name = "tiny"
version = 1
file = "m/one.gguf"
size = $(stat -c %s "$TMP/models/m/one.gguf")
sha256 = "$(sha "$TMP/models/m/one.gguf")"
license = "apache-2.0"

[[model]]
name = "tiny"
version = 2
file = "m/two.gguf"
size = $(stat -c %s "$TMP/models/m/two.gguf")
sha256 = "${MODEL2_SHA:-$(sha "$TMP/models/m/two.gguf")}"
license = "apache-2.0"

[wheels]
lock = "cli/uv.lock"
project = "platform-cli"

[trivy]
image = "aquasec/trivy:0.77.0"
digest = "$D_TRIVY"
volume = "offserve_trivy-cache"

[[secret_exception]]
image = "example/db:1"
path = "/etc/ssl/private/ssl-cert-snakeoil.key"
sha256 = "$SNAKEOIL_SHA"
reason = "Debian's placeholder key, the same in every copy of the image; not used"
EOF
}
write_inventory
git -C "$R" init -q
git -C "$R" -c user.name=t -c user.email=t@example.invalid add -A
git -C "$R" -c user.name=t -c user.email=t@example.invalid commit -qm one
HEAD_SHA="$(git -C "$R" rev-parse HEAD)"
commit() { # MESSAGE: commit everything in the fake repo; HEAD_SHA follows
  git -C "$R" -c user.name=t -c user.email=t@example.invalid add -A
  git -C "$R" -c user.name=t -c user.email=t@example.invalid commit -qm "$1"
  HEAD_SHA="$(git -C "$R" rev-parse HEAD)"
}

# ---- the stand-in docker ----
# images.json: what `docker image inspect` knows. Own images carry the commit they were built from.
write_images() { # COMMIT_OF_OWN_IMAGES
  python3 - "$FAKE/images.json" "$1" "$D_DB" "$D_ENGINE" "$D_TRIVY" <<'EOF'
import json, sys
path, commit, d_db, d_engine, d_trivy = sys.argv[1:]
def image(ident, tags, digests, labels=None, size=4000):
    return {"Id": "sha256:" + ident * 64, "RepoTags": tags, "RepoDigests": digests, "Size": size,
            "Config": {"Labels": labels or {}}}
own = {"offserve.git-commit": commit}
images = [
    image("a", ["example/db:1"], ["example/db@" + d_db]),
    image("b", ["example/engine:2"], ["example/engine@" + d_engine]),
    image("c", [], ["aquasec/trivy@" + d_trivy]),
    image("d", ["offserve-gateway:latest"], ["offserve-gateway@sha256:" + "d" * 64], own),
    image("e", ["offserve-controlplane:latest"], ["offserve-controlplane@sha256:" + "e" * 64], own),
    image("f", ["offserve-migrate:latest"], ["offserve-migrate@sha256:" + "f" * 64], own),
]
json.dump(images, open(path, "w"))
EOF
}
cat >"$TMP/bin/docker" <<'EOF'
#!/usr/bin/env python3
import io, json, os, sys, tarfile, time
fake = os.environ["FAKE"]
args = sys.argv[1:]
with open(fake + "/calls", "a") as log:
    log.write(" ".join(args) + "\n")
images = json.load(open(fake + "/images.json"))
def find(ref):
    for img in images:
        if ref in img["RepoTags"] or ref in img["RepoDigests"] or ref == img["Id"]:
            return img
        if "@" in ref and ref.split("@", 1)[1] in [d.split("@", 1)[1] for d in img["RepoDigests"]] \
                and ref.split("@", 1)[0].split(":")[0] in [d.split("@", 1)[0] for d in img["RepoDigests"]]:
            return img
    return None
def save(refs, out):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = ("\n".join(refs) + "\n").encode() + b"x" * 2000
        info = tarfile.TarInfo("refs.txt"); info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    out.write(buf.getvalue())
if args[:2] == ["image", "inspect"]:
    found = [find(r) for r in args[2:] if not r.startswith("-")]
    if None in found:
        print("Error: No such image", file=sys.stderr); sys.exit(1)
    print(json.dumps(found)); sys.exit(0)
if args[0] == "tag":
    img = find(args[1])
    if img is None:
        sys.exit(1)
    img["RepoTags"].append(args[2]); json.dump(images, open(fake + "/images.json", "w")); sys.exit(0)
if args[0] == "save":
    if os.path.exists(fake + "/slow-save"):
        open(fake + "/saving", "w").close(); time.sleep(60)
    if args[1] == "-o":
        refs = args[3:]
        if any(find(r) is None for r in refs): sys.exit(1)
        with open(args[2], "wb") as f: save(refs, f)
    else:
        refs = args[1:]
        if any(find(r) is None for r in refs): sys.exit(1)
        save(refs, sys.stdout.buffer)
    sys.exit(0)
if args[0] == "pull":
    sys.exit(1)
if args[0] == "run":
    mounts, entry, i, rest = {}, None, 1, []
    while i < len(args):
        a = args[i]
        if a in ("-v", "--volume"):
            host, inner = args[i + 1].split(":")[:2]; mounts[inner] = host; i += 2; continue
        if a == "--entrypoint":
            entry = args[i + 1]; i += 2; continue
        if a in ("--pull", "--network", "--user", "--tmpfs", "--security-opt", "--cap-drop", "-e", "--name", "-w"):
            i += 2; continue
        if a.startswith("-"):
            i += 1; continue
        rest = args[i:]; break
    image, cmd = rest[0], rest[1:]
    if entry == "sha256sum":
        hashes = json.load(open(fake + "/files.json"))
        key = image.split("@")[0] + " " + cmd[0]
        if key not in hashes: sys.exit(1)
        print(f"{hashes[key]}  {cmd[0]}"); sys.exit(0)
    if entry == "cat":
        meta = fake + "/trivy-metadata.json"
        if not os.path.exists(meta) or "/cache" not in mounts: sys.exit(1)
        sys.stdout.write(open(meta).read()); sys.exit(0)
    if entry == "tar":
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            tar.add(fake + "/trivydb", arcname="db")
        sys.exit(0)
    # Trivy: a secret scan of a folder (fs) or of a saved image (image --input).
    results = []
    if "fs" in cmd:
        target = mounts[[m for m in mounts if cmd[cmd.index("fs") + 1].startswith(m)][0]]
        for root, _, files in os.walk(target):
            for name in files:
                path = os.path.join(root, name)
                with open(path, "rb") as f:
                    if b"FAKE-SECRET-TOKEN" in f.read():
                        rel = os.path.relpath(path, target)
                        results.append({"Target": rel, "Class": "secret", "Secrets": [
                            {"RuleID": "fake-token", "Title": "Fake token", "Severity": "HIGH",
                             "StartLine": 1, "Match": "FAKE-SECRET-TOKEN=****"}]})
    elif "--input" in cmd:
        inner = cmd[cmd.index("--input") + 1]
        mount = [m for m in mounts if inner.startswith(m)][0]
        host = mounts[mount] + inner[len(mount):]
        with tarfile.open(host) as tar:
            ref = tar.extractfile("refs.txt").read().decode().split("\n")[0]
        planted = json.load(open(fake + "/image-secrets.json")) if os.path.exists(fake + "/image-secrets.json") else {}
        for finding in planted.get(ref.split("@")[0].rsplit(":", 1)[0], []):
            results.append({"Target": finding["path"], "Class": "secret", "Secrets": [
                {"RuleID": finding["rule"], "Title": "planted", "Severity": "HIGH", "StartLine": 1,
                 "Match": "THE-SECRET-VALUE****"}]})
    print(json.dumps({"SchemaVersion": 2, "Results": results})); sys.exit(0)
if args[0] == "volume":
    sys.exit(0)
print("stand-in docker: unexpected " + " ".join(args), file=sys.stderr)
sys.exit(3)
EOF
chmod +x "$TMP/bin/docker"
mkdir -p "$FAKE/trivydb"
printf 'fake trivy db\n' >"$FAKE/trivydb/trivy.db"
write_metadata() { # UPDATED_AT
  printf '{"Version":2,"UpdatedAt":"%s","DownloadedAt":"%s"}' "$1" "$1" >"$FAKE/trivy-metadata.json"
  cp "$FAKE/trivy-metadata.json" "$FAKE/trivydb/metadata.json"
}
write_metadata "$(date -u -d '-1 day' +%Y-%m-%dT%H:%M:%SZ)"
write_images "$HEAD_SHA"
printf '{"example/db /etc/ssl/private/ssl-cert-snakeoil.key": "%s"}' "$SNAKEOIL_SHA" >"$FAKE/files.json"
printf '{"example/db": [{"path": "/etc/ssl/private/ssl-cert-snakeoil.key", "rule": "private-key"}]}' >"$FAKE/image-secrets.json"

# bundle ARGS...: runs ./dev.sh bundle in the fake repo; OUTPUT (both streams) and CODE.
bundle() {
  CODE=0
  OUTPUT="$(cd "$R" && PATH="$TMP/bin:$PATH" FAKE="$FAKE" OFFSERVE_BUNDLE_CACHE="$CACHE" \
    OFFSERVE_BUNDLE_FREE_BYTES="${FREE_BYTES:-}" ./dev.sh bundle "$@" 2>&1)" || CODE=$?
}
calls() { cat "$FAKE/calls" 2>/dev/null || true; }
leftovers() { find "$OUT" -mindepth 1 -maxdepth 1 ! -name '*.tar' 2>/dev/null | wc -l; }

# ---- rule 11: --fetch-wheels ----
bundle --fetch-wheels
check "rule 11: --fetch-wheels exits 0" 0 "$CODE"
check "rule 11: it fetches the runtime wheels only (alpha, beta; not the dev-only pytest)" \
  "alpha-1.0-py3-none-any.whl beta-1.0-py3-none-any.whl" "$(ls "$CACHE/wheels" 2>/dev/null | paste -sd' ')"
has "rule 11: it names each wheel with its version and size" "$OUTPUT" 'alpha 1\.0 .*[0-9]+ (bytes|B|kB)'
cp "$TMP/wheel-src/beta-1.0-py3-none-any.whl" "$TMP/beta.whl"
printf 'tampered' >>"$TMP/wheel-src/beta-1.0-py3-none-any.whl"
rm -f "$CACHE/wheels/beta-1.0-py3-none-any.whl"
bundle --fetch-wheels
check "rule 11: a wheel whose SHA-256 does not match the lock fails the fetch (exit 1)" 1 "$CODE"
has "rule 11: it names the wheel that did not match" "$OUTPUT" 'beta.*(SHA-256|sha256)'
check "rule 11: the wrong wheel is not kept" "no" "$([[ -e "$CACHE/wheels/beta-1.0-py3-none-any.whl" ]] && echo yes || echo no)"
cp "$TMP/beta.whl" "$TMP/wheel-src/beta-1.0-py3-none-any.whl"
bundle --fetch-wheels

# ---- rule 1: the version ----
for bad in "" 1.0 v1.0.0 1.0.0- 01.0.0; do
  if [[ -z "$bad" ]]; then bundle --out "$OUT"; else bundle --version "$bad" --out "$OUT"; fi
  check "rule 1: version '$bad' is refused with exit 2" 2 "$CODE"
done
has "rule 1: the message says what a version looks like" "$OUTPUT" '1\.0\.0-rc\.1'
check "rule 1: nothing is written for a refused version" 0 "$(find "$OUT" -type f 2>/dev/null | wc -l)"

# ---- rule 3: --plan ----
: >"$FAKE/calls"
bundle --version 1.0.0-rc.1 --out "$OUT" --plan
check "rule 3: --plan exits 0" 0 "$CODE"
has "rule 3: --plan lists each image with a size" "$OUTPUT" 'example/db:1 .*[0-9]'
has "rule 3: --plan lists each model with its size" "$OUTPUT" 'tiny:1 .*m/one\.gguf'
has "rule 3: --plan gives the expected bundle size" "$OUTPUT" '^Expected bundle size: about [0-9.]+ [kMG]?B'
has "rule 3: --plan gives the free space where the bundle goes" "$OUTPUT" "^Free space at $OUT.*: [0-9.]+ [kMGT]?B"
check "rule 3: --plan writes nothing" 0 "$(find "$OUT" -mindepth 1 2>/dev/null | wc -l)"
lacks "rule 3: --plan saves no image" "$(calls)" '^(save|tag) '

# ---- rule 4: free space ----
FREE_BYTES=1000 bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 4: too little free space stops the build (exit 2)" 2 "$CODE"
has "rule 4: it shows the space needed and the space free" "$OUTPUT" 'needs .*[0-9].* free.*[0-9]'
check "rule 4: nothing is written when space is short" 0 "$(find "$OUT" -mindepth 1 2>/dev/null | wc -l)"

# ---- rules 5 and 6: nothing is downloaded; the machine must match the inventory ----
mv "$CACHE/wheels/alpha-1.0-py3-none-any.whl" "$TMP/alpha.whl" 2>/dev/null || true
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 5: a missing wheel stops the build (exit 2)" 2 "$CODE"
has "rule 5: it gives the command that fetches it" "$OUTPUT" '\./dev\.sh bundle --fetch-wheels'
mv "$TMP/alpha.whl" "$CACHE/wheels/alpha-1.0-py3-none-any.whl" 2>/dev/null || true
cp "$FAKE/images.json" "$TMP/images.saved"
python3 -c 'import json,sys; p=sys.argv[1]; i=json.load(open(p)); json.dump([x for x in i if "example/engine:2" not in x["RepoTags"]], open(p,"w"))' "$FAKE/images.json"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 5: a missing image stops the build (exit 2)" 2 "$CODE"
has "rule 5: it gives the exact docker pull command" "$OUTPUT" "docker pull example/engine:2@$D_ENGINE"
lacks "rule 5: the builder never pulls an image" "$(calls)" '^pull '
python3 -c 'import json,sys; p=sys.argv[1]; i=json.load(open(p)); [x.update(RepoDigests=["example/db@sha256:"+"9"*64]) for x in i if "example/db:1" in x["RepoTags"]]; json.dump(i, open(p,"w"))' "$FAKE/images.json"
cp "$TMP/images.saved" "$FAKE/images.json"
python3 -c 'import json,sys; p=sys.argv[1]; i=json.load(open(p)); [x.update(RepoDigests=["example/db@sha256:"+"9"*64]) for x in i if "example/db:1" in x["RepoTags"]]; json.dump(i, open(p,"w"))' "$FAKE/images.json"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 6: an image whose digest differs from the inventory stops the build (exit 2)" 2 "$CODE"
has "rule 6: it names the image" "$OUTPUT" 'example/db:1'
cp "$TMP/images.saved" "$FAKE/images.json"
MODEL2_SHA="$(printf other | sha256sum | cut -d' ' -f1)" write_inventory
commit "wrong model hash"
write_images "$HEAD_SHA"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 6: a model whose SHA-256 differs from the inventory stops the build (exit 2)" 2 "$CODE"
has "rule 6: it names the model" "$OUTPUT" 'tiny:2'
write_inventory
commit "right model hash"
write_images "$HEAD_SHA"

# ---- rules 7 and 9 (as changed): uncommitted changes and images from another commit ----
printf 'changed\n' >>"$R/README.md"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 9: uncommitted changes to tracked files stop the build (exit 2)" 2 "$CODE"
has "rule 9: it says to commit and run ./dev.sh up first" "$OUTPUT" 'commit.*\./dev\.sh up'
git -C "$R" checkout -q README.md
write_images "0000000000000000000000000000000000000000"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 7: our images built from another commit stop the build (exit 2)" 2 "$CODE"
has "rule 7: it names the image and says to commit and run ./dev.sh up" "$OUTPUT" 'offserve-gateway.*\./dev\.sh up'
write_images "$HEAD_SHA-dirty"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 7: images built from uncommitted changes stop the build (exit 2)" 2 "$CODE"
write_images "$HEAD_SHA"

# ---- the whole build ----
printf 'untracked scratch\n' >"$R/scratch.txt"
: >"$FAKE/calls"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 1: a good version builds (exit 0)" 0 "$CODE"
[[ "$CODE" == 0 ]] || echo "$OUTPUT" | tail -3
B="$OUT/offserve-1.0.0-rc.1.tar"
check "rule 1: the bundle is offserve-1.0.0-rc.1.tar in --out" yes "$([[ -f "$B" ]] && echo yes || echo no)"
U="$TMP/unpacked"
mkdir -p "$U"
tar -xf "$B" -C "$U" 2>/dev/null || true
T="$U/offserve-1.0.0-rc.1"
J="$T/bundle.json"
# j EXPRESSION: a value from bundle.json (`b`), as JSON.
j() { python3 -c 'import json, sys; b = json.load(open(sys.argv[1])); print(json.dumps(eval(sys.argv[2])))' "$J" "$1" 2>&1; }

# rule 13: the manifest
if [[ -f "$T/MANIFEST" ]] && (cd "$T" && sha256sum --quiet -c MANIFEST >/dev/null 2>&1); then
  pass "rule 13: sha256sum -c MANIFEST passes in the unpacked bundle"
else
  fail "rule 13: sha256sum -c MANIFEST passes in the unpacked bundle"
fi
check "rule 13: MANIFEST lists every file of the bundle except itself" \
  "$(cd "$T" 2>/dev/null && find . -type f ! -name MANIFEST | sed 's|^\./||' | sort | paste -sd' ')" \
  "$(awk '{print $2}' "$T/MANIFEST" 2>/dev/null | sed 's|^\*||' | sort | paste -sd' ')"
check "rule 13: bundle.json has version, commit, build time and dirty false" \
  "[\"1.0.0-rc.1\", \"$HEAD_SHA\", true, false]" "$(j '[b["version"], b["git_commit"], bool(b["built_at"]), b["dirty"]]')"
check "rule 13: bundle.json gives each file's size" "true" \
  "$(j 'all(b["files"][p] == __import__("os").path.getsize(sys.argv[1].rsplit("/",1)[0] + "/" + p) for p in b["files"]) and len(b["files"]) > 5')"

# rule 7: images
check "rule 7: one images archive" "images/images.tar.gz" "$(cd "$T" && ls images/*.tar.gz 2>/dev/null | paste -sd' ')"
check "rule 7: the archive holds every image (one save, shared layers once)" \
  "example/db:1 example/engine:2 offserve-controlplane:1.0.0-rc.1 offserve-gateway:1.0.0-rc.1 offserve-migrate:1.0.0-rc.1" \
  "$(tar -xzOf "$T/images/images.tar.gz" refs.txt 2>/dev/null | grep -v '^x*$' | sort | paste -sd' ')"
check "rule 7: third-party images are recorded with tag and digest" \
  "[[\"example/db:1\", \"$D_DB\"], [\"example/engine:2\", \"$D_ENGINE\"]]" \
  "$(j '[[i["ref"], i["digest"]] for i in b["images"] if not i.get("own")]')"
check "rule 7: our images are recorded with their bundle tag, image ID and commit" \
  "[[\"offserve-gateway:1.0.0-rc.1\", \"sha256:$(printf 'd%.0s' {1..64})\", \"$HEAD_SHA\"]]" \
  "$(j '[[i["ref"], i["id"], i["git_commit"]] for i in b["images"] if i["ref"].startswith("offserve-gateway")]')"
check "rule 7: vLLM is listed as left out, with the reason" '[["vllm/vllm-openai:v0.33.0", "needs an NVIDIA GPU; not on this machine"]]' \
  "$(j '[[e["ref"], e["reason"]] for e in b["excluded_images"]]')"
has "rule 7: our images are tagged with the bundle version" "$(calls)" '^tag offserve-gateway:latest offserve-gateway:1\.0\.0-rc\.1$'

# rule 8: models
check "rule 8: the model files are in the bundle, and nothing else from the models folder" \
  "models/m/one.gguf models/m/two.gguf" "$(cd "$T" && find models -name '*.gguf' -o -name '*.json' ! -name models.json | sort | paste -sd' ')"
check "rule 8: models.json gives name, version, file, size, SHA-256 and licence" \
  "[\"tiny\", 1, \"m/one.gguf\", $(stat -c %s "$TMP/models/m/one.gguf"), \"$(sha "$TMP/models/m/one.gguf")\", \"apache-2.0\"]" \
  "$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1]))[0]; print(json.dumps([m[k] for k in ("name","version","file","size","sha256","license")]))' "$T/models/models.json" 2>&1)"

# rule 9: files from git HEAD
check "rule 9: the repo files are exactly the git-tracked files at HEAD" \
  "$(git -C "$R" ls-files | sort | paste -sd' ')" "$(cd "$T/repo" 2>/dev/null && find . -type f | sed 's|^\./||' | sort | paste -sd' ')"
check "rule 9: an untracked file is not in the bundle" no "$([[ -e "$T/repo/scratch.txt" ]] && echo yes || echo no)"
check "rule 9: .env (git-ignored) is not in the bundle; .env.example is" "no yes" \
  "$([[ -e "$T/repo/.env" ]] && echo yes || echo no) $([[ -e "$T/repo/.env.example" ]] && echo yes || echo no)"

# rule 10: the CLI
check "rule 10: the runtime wheels are in the bundle" "alpha-1.0-py3-none-any.whl beta-1.0-py3-none-any.whl" \
  "$(ls "$T/python/wheels" 2>/dev/null | paste -sd' ')"
check "rule 10: bin/platform runs with python3 alone (a zip app with its dependencies)" \
  "fake platform CLI, using alpha beta" "$(cd "$TMP" && env -i PATH=/usr/bin:/bin python3 "$T/bin/platform" 2>&1)"
check "rule 10: bin/platform is executable" yes "$([[ -x "$T/bin/platform" ]] && echo yes || echo no)"

# rule 12: Trivy
check "rule 12: the Trivy image and database are in by default" "trivy/trivy-db.tar.gz trivy/trivy-image.tar.gz" \
  "$(cd "$T" && ls trivy/* 2>/dev/null | paste -sd' ')"
check "rule 12: bundle.json gives the database date" "[true, \"$(date -u -d '-1 day' +%Y-%m-%d)\"]" \
  "$(j '[b["trivy"]["included"], b["trivy"]["db_updated_at"][:10]]')"
check "rule 12: the database archive holds the database" "db/metadata.json db/trivy.db" \
  "$(tar -tzf "$T/trivy/trivy-db.tar.gz" 2>/dev/null | grep -E 'db/.+' | sort | paste -sd' ')"

# rule 15 (as changed): the snakeoil exception
check "rule 15: the Postgres placeholder key is allowed by path and SHA-256, and listed" \
  "[[\"example/db:1\", \"/etc/ssl/private/ssl-cert-snakeoil.key\", \"$SNAKEOIL_SHA\"]]" \
  "$(j '[[e["image"], e["path"], e["sha256"]] for e in b["secret_exceptions"]]')"

# rule 17: the end of the output
has "rule 17: it prints the bundle's path" "$OUTPUT" "^Bundle: $B$"
has "rule 17: it prints the bundle's SHA-256" "$OUTPUT" "^SHA-256: $(sha "$B" 2>/dev/null || echo none)$"
has "rule 17: it prints the bundle's size" "$OUTPUT" '^Size: [0-9.]+ [kMG]?B'
has "rule 17: it prints the Trivy database date" "$OUTPUT" "^Trivy database: $(date -u -d '-1 day' +%Y-%m-%d)"
check "step 3 rule 13: its last line says to sign it with ./dev.sh sign" \
  "Next: sign it with ./dev.sh sign $B" "$(tail -n 1 <<<"$OUTPUT")"
check "rule 16: no partial file or staging folder is left" 0 "$(leftovers)"

# ---- rule 2: never overwrites ----
before="$(sha "$B")"
bundle --version 1.0.0-rc.1 --out "$OUT"
check "rule 2: an existing bundle stops the build (exit 2)" 2 "$CODE"
has "rule 2: it says to remove it or pick another version" "$OUTPUT" 'already exists.*(remove|another)'
check "rule 2: the existing bundle is unchanged" "$before" "$(sha "$B")"

# ---- rule 12: --no-trivy and an old database ----
write_metadata "$(date -u -d '-10 days' +%Y-%m-%dT%H:%M:%SZ)"
bundle --version 1.0.0-rc.2 --out "$OUT"
has "rule 12: a database older than 7 days gives a warning, not a stop" "$OUTPUT" '^warning: .*Trivy.*10 days old'
check "rule 12: the build still succeeds with an old database" 0 "$CODE"
write_metadata "$(date -u -d '-1 day' +%Y-%m-%dT%H:%M:%SZ)"
bundle --version 1.0.0-rc.3 --out "$OUT" --no-trivy
check "rule 12: --no-trivy builds (exit 0)" 0 "$CODE"
check "rule 12: --no-trivy leaves the Trivy image and database out" "" \
  "$(tar -tf "$OUT/offserve-1.0.0-rc.3.tar" 2>/dev/null | grep -E '/trivy/.' | paste -sd' ')"
check "rule 12: --no-trivy: bundle.json says Trivy is not included" "false" \
  "$(tar -xOf "$OUT/offserve-1.0.0-rc.3.tar" offserve-1.0.0-rc.3/bundle.json 2>/dev/null | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["trivy"]["included"]))' 2>&1)"

# ---- rules 7 and 9: --allow-dirty ----
printf 'changed\n' >>"$R/README.md"
write_images "$HEAD_SHA-dirty"
bundle --version 1.0.0-rc.4 --out "$OUT" --allow-dirty
check "rule 9: --allow-dirty builds despite uncommitted changes and images (exit 0)" 0 "$CODE"
has "rule 9: --allow-dirty warns that it is for testing only" "$OUTPUT" '^warning: .*--allow-dirty.*testing'
check "rule 9: --allow-dirty: bundle.json says dirty true" true \
  "$(tar -xOf "$OUT/offserve-1.0.0-rc.4.tar" offserve-1.0.0-rc.4/bundle.json 2>/dev/null | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["dirty"]))' 2>&1)"
check "rule 9: --allow-dirty still packs the committed README, not the change" "# fake offserve" \
  "$(tar -xOf "$OUT/offserve-1.0.0-rc.4.tar" offserve-1.0.0-rc.4/repo/README.md 2>/dev/null)"
git -C "$R" checkout -q README.md
write_images "$HEAD_SHA"

# ---- rule 14: forbidden content ----
forbidden() { # NAME PATH CONTENT: commit PATH, build, expect exit 1 naming it, then remove it
  mkdir -p "$(dirname "$R/$2")"
  printf '%s\n' "$3" >"$R/$2"
  git -C "$R" add -f "$2"
  commit "plant $2"
  write_images "$HEAD_SHA"
  bundle --version 9.9.9 --out "$OUT"
  check "rule 14: $1 stops the build (exit 1)" 1 "$CODE"
  has "rule 14: $1: the message names $2" "$OUTPUT" "$2"
  check "rule 14: $1: nothing is written (no bundle, partial or staging)" "no 0" \
    "$([[ -e "$OUT/offserve-9.9.9.tar" ]] && echo yes || echo no) $(leftovers)"
  git -C "$R" rm -q -f "$2"
  commit "remove $2"
  write_images "$HEAD_SHA"
}
forbidden "a file in secrets/" secrets/postgres_password "hunter2"
forbidden "a file in certs/" certs/ca.crt "certificate"
forbidden "a file in reports/" reports/scan.json "{}"
forbidden "a .env file" deploy/.env "X=1"
forbidden "CLI credentials" home/.config/offserve/credentials.json "{}"
forbidden "a password file" notes/admin.pw "pw"
forbidden "a .key file" tls/server.key "key"
# (The marker is built from two parts, so this test file does not contain it.)
forbidden "a private key inside any file" docs/example.txt "-----BEGIN EC PRIVATE $(echo KEY)-----"
forbidden "a scratch folder" cli/__pycache__/main.cpython-312.pyc "x"
# Phase 6 step 3, rule 3: the signing key's folder and a revoked signing key are refused too.
forbidden "step 3 rule 3: the signing key folder" .offserve-signing/cosign.pub "public"
forbidden "step 3 rule 3: a revoked signing key" signing/cosign.key.revoked-2026-12-23 "old"

# ---- rule 15: the Trivy secret scan ----
printf 'token = "FAKE-SECRET-TOKEN"\n' >"$R/docs.md"
commit "plant a token"
write_images "$HEAD_SHA"
bundle --version 9.9.8 --out "$OUT"
check "rule 15: a secret Trivy finds in the files stops the build (exit 1)" 1 "$CODE"
has "rule 15: it names the file and the rule" "$OUTPUT" 'docs\.md.*fake-token'
lacks "rule 15: it never prints the secret" "$OUTPUT" 'FAKE-SECRET-TOKEN'
check "rule 15: nothing is written" 0 "$(leftovers)"
git -C "$R" rm -q docs.md
commit "remove the token"
write_images "$HEAD_SHA"
printf '{"example/db": [{"path": "/etc/ssl/private/ssl-cert-snakeoil.key", "rule": "private-key"}], "offserve-gateway": [{"path": "/app/settings.py", "rule": "github-pat"}]}' >"$FAKE/image-secrets.json"
bundle --version 9.9.7 --out "$OUT"
check "rule 15: a secret in one of our images stops the build (exit 1)" 1 "$CODE"
has "rule 15: it names the image, file and rule" "$OUTPUT" 'offserve-gateway.*/app/settings\.py.*github-pat'
lacks "rule 15: it never prints the secret from an image" "$OUTPUT" 'THE-SECRET-VALUE'
printf '{"example/db": [{"path": "/etc/ssl/private/ssl-cert-snakeoil.key", "rule": "private-key"}]}' >"$FAKE/image-secrets.json"
printf '{"example/db /etc/ssl/private/ssl-cert-snakeoil.key": "%s"}' "$(printf changed | sha256sum | cut -d' ' -f1)" >"$FAKE/files.json"
bundle --version 9.9.6 --out "$OUT"
check "rule 15: the placeholder key path with a different SHA-256 stops the build (exit 1)" 1 "$CODE"
has "rule 15: it says the file differs from the allowed one" "$OUTPUT" 'snakeoil.*(SHA-256|sha256)'
printf '{"example/db /etc/ssl/private/ssl-cert-snakeoil.key": "%s"}' "$SNAKEOIL_SHA" >"$FAKE/files.json"
printf '{"example/engine": [{"path": "/etc/ssl/private/ssl-cert-snakeoil.key", "rule": "private-key"}]}' >"$FAKE/image-secrets.json"
bundle --version 9.9.5 --out "$OUT"
check "rule 15: the same path in another image is not allowed (exit 1)" 1 "$CODE"
printf '{"example/db": [{"path": "/etc/ssl/private/ssl-cert-snakeoil.key", "rule": "private-key"}]}' >"$FAKE/image-secrets.json"

# ---- rule 16: interrupted ----
touch "$FAKE/slow-save"
rm -f "$FAKE/saving"
(cd "$R" && PATH="$TMP/bin:$PATH" FAKE="$FAKE" OFFSERVE_BUNDLE_CACHE="$CACHE" exec ./dev.sh bundle --version 9.9.4 --out "$OUT" >"$TMP/int.out" 2>&1) &
pid=$!
for _ in $(seq 1 100); do [[ -e "$FAKE/saving" ]] && break; sleep 0.1; done
kill -INT "$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true
rm -f "$FAKE/slow-save"
check "rule 16: Ctrl-C leaves no bundle, partial file or staging folder" "no 0" \
  "$([[ -e "$OUT/offserve-9.9.4.tar" ]] && echo yes || echo no) $(leftovers)"

# ---- rules 18 and 19: CI, help, and ./dev.sh up stamps our images ----
if grep -qF 'tests/e2e/bundle-config.sh' "$SRC/.github/workflows/ci.yaml"; then
  pass "rule 18: CI runs tests/e2e/bundle-config.sh"
else
  fail "rule 18: CI runs tests/e2e/bundle-config.sh"
fi
has "rule 19: ./dev.sh help lists bundle" "$(cd "$SRC" && ./dev.sh help)" '^  bundle --version X\.Y\.Z'
labels="$(cd "$SRC" && env POSTGRES_PASSWORD=x MODELS_DIR=/tmp DOCKER_GID=0 OFFSERVE_GIT_COMMIT=abc123 \
  docker compose -p offserve -f deploy/compose/compose.yaml --env-file /dev/null config --format json 2>/dev/null |
  python3 -c 'import json,sys; c=json.load(sys.stdin)["services"]; print(" ".join(c[s]["build"]["labels"].get("offserve.git-commit","-") for s in ("gateway","controlplane","migrate")))' 2>&1)" || labels="no labels"
check "rules 7 and 19: ./dev.sh up stamps our three images with the commit they were built from" "abc123 abc123 abc123" "$labels"

if ((FAILED)); then
  echo "Some checks failed."
  exit 1
fi
echo "All checks passed."
