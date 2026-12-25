#!/usr/bin/env bash
# Checks bundle signing (Phase 6 step 3, rules 1 to 13) without cosign, a password, Docker or the
# internet. It works in a throwaway copy of the project with small fake bundles. A stand-in
# `docker` (on PATH) plays cosign: it makes keys and signs with openssl, in the same format cosign
# writes, and logs how it was started. The verifier written by ./dev.sh sign is then run like a
# site would run it: copied into an empty folder, with nothing from the project around it.
set -euo pipefail

cd "$(dirname "$0")/../.."
SRC="$PWD"
FAILED=0
TMP="$(mktemp -d)"
trap 'chmod -R u+rwX "$TMP" 2>/dev/null; rm -rf "$TMP"' EXIT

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
mode() { stat -c %a "$1" 2>/dev/null || echo none; }
# fp PEM_FILE: the key's fingerprint, the SHA-256 of its DER form (rule 4), computed here by openssl.
fp() { { openssl pkey -pubin -in "$1" -outform DER 2>/dev/null || echo none; } | sha256sum | cut -d' ' -f1; }
# re TEXT: TEXT with the extended-regex special characters escaped.
re() { sed 's/[][\.*^$+?(){}|]/\\&/g' <<<"$1"; }
listing() { (cd "$1" && find . -mindepth 1 | LC_ALL=C sort | tr '\n' ' '); }

R="$TMP/repo"
SIGN="$TMP/home/.offserve-signing"
CACHE="$TMP/cache"
B="$TMP/bundles"
SITE="$TMP/site"
LOG="$TMP/docker.log"
mkdir -p "$R/bundle" "$TMP/bin" "$TMP/home" "$B" "$SITE" "$TMP/cosign-src" "$TMP/keys"
cp "$SRC/dev.sh" "$R/dev.sh"
for f in build.py sign.py verify-template.sh; do
  cp "$SRC/bundle/$f" "$R/bundle/$f" 2>/dev/null || true
done
printf 'MODELS_DIR=%s\n' "$TMP/models" >"$R/.env"
: >"$LOG"

# ---- a fake cosign download, pinned by its SHA-256 in the fake inventory ----
printf '#!/bin/sh\necho fake cosign\n' >"$TMP/cosign-src/cosign-linux-amd64"
printf 'something else\n' >"$TMP/cosign-src/wrong"
COSIGN_SHA="$(sha "$TMP/cosign-src/cosign-linux-amd64")"
write_inventory() { # URL
  cat >"$R/bundle/inventory.toml" <<EOF
[cosign]
version = "v9.8.7"
url = "$1"
sha256 = "$COSIGN_SHA"
size = $(stat -c %s "$TMP/cosign-src/cosign-linux-amd64")
run_image = "example/runner:1"
EOF
}
write_inventory "file://$TMP/cosign-src/cosign-linux-amd64"
COSIGN="$CACHE/cosign-9.8.7"

# ---- the stand-in docker: plays cosign with openssl, logs each start (one JSON list per line) ----
cat >"$TMP/bin/docker" <<'EOF'
#!/usr/bin/env python3
import base64, hashlib, json, os, subprocess, sys

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if not args or args[0] != "run":
    sys.exit(0)
mounts, workdir, i = {}, "/", 1
valued = {"--network", "-u", "--user", "-e", "--env", "--tmpfs", "--security-opt", "--cap-drop",
          "--entrypoint", "--name"}
while i < len(args):
    a = args[i]
    if a in ("-v", "--volume"):
        host, inside = args[i + 1].split(":")[:2]
        mounts[inside] = host
        i += 2
    elif a in ("-w", "--workdir"):
        workdir = args[i + 1]
        i += 2
    elif a in valued:
        i += 2
    elif a.startswith("-"):
        i += 1
    else:
        break
command = args[i + 1:]


def host(path):
    if not path.startswith("/"):
        path = workdir.rstrip("/") + "/" + path
    best = max((m for m in mounts if path == m or path.startswith(m.rstrip("/") + "/")),
               key=len, default=None)
    if best is None:
        sys.exit(f"stand-in docker: {path} is not mounted")
    return mounts[best] + path[len(best):]


def b64(data):
    return base64.b64encode(data).decode()


if command[:1] != ["/cosign"]:
    sys.exit("stand-in docker: only runs /cosign")
if os.environ.get("FAKE_COSIGN_FAIL"):
    print("Error: decrypt: encrypted: decryption failed", file=sys.stderr)
    sys.exit(1)
if command[1] == "generate-key-pair":
    folder = host(workdir)
    subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt",
                    "ec_paramgen_curve:P-256", "-out", f"{folder}/cosign.key"],
                   check=True, capture_output=True)
    os.chmod(f"{folder}/cosign.key", 0o600)
    subprocess.run(["openssl", "pkey", "-in", f"{folder}/cosign.key", "-pubout", "-out",
                    f"{folder}/cosign.pub"], check=True, capture_output=True)
    print("Private key written to cosign.key\nPublic key written to cosign.pub")
elif command[1] == "sign-blob":
    opts = command[2:]
    key = host(opts[opts.index("--key") + 1])
    out = host(opts[opts.index("--bundle") + 1])
    blob = host(opts[-1])
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key, blob],
                               check=True, capture_output=True).stdout
    der = subprocess.run(["openssl", "pkey", "-in", key, "-pubout", "-outform", "DER"],
                         check=True, capture_output=True).stdout
    with open(blob, "rb") as file:
        digest = hashlib.sha256(file.read()).digest()
    with open(out, "w") as file:
        json.dump({
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "verificationMaterial": {"publicKey": {"hint": b64(hashlib.sha256(der).digest())}},
            "messageSignature": {
                "messageDigest": {"algorithm": "SHA2_256", "digest": b64(digest)},
                "signature": b64(signature),
            },
        }, file)
    print(f"Wrote bundle to file {opts[opts.index('--bundle') + 1]}")
else:
    sys.exit(f"stand-in docker: unknown cosign command {command[1]}")
EOF
chmod +x "$TMP/bin/docker"

# ---- a tool that changes bundles the way an attacker or a damaged copy would ----
cat >"$TMP/tartool.py" <<'EOF'
import base64, hashlib, io, json, subprocess, sys, tarfile

op, src = sys.argv[1], sys.argv[2]
with tarfile.open(src) as tar:
    members = [(m, tar.extractfile(m).read() if m.isfile() else None) for m in tar.getmembers()]
if op == "end":  # where the last member's data ends: everything before it is the original
    last = members[-1][0]
    print(last.offset_data + (-(-last.size // 512) * 512 if last.isfile() else 0))
    sys.exit()
if op == "count":  # how many members are named NAME
    print(sum(1 for m, _ in members if m.name == sys.argv[3]))
    sys.exit()
out, rest = sys.argv[3], sys.argv[4:]
top = members[0][0].name.split("/")[0]


def regular(name, data):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), 0o644
    return info, data


if op == "change":  # one byte of member NAME changed
    members = [(m, bytes([d[0] ^ 1]) + d[1:] if m.name == rest[0] else d) for m, d in members]
elif op == "drop":
    members = [(m, d) for m, d in members if m.name != rest[0]]
elif op == "add":
    members.append(regular(rest[0], rest[1].encode()))
elif op == "dup":
    members += [(m, d) for m, d in members if m.name == rest[0]]
elif op in ("symlink", "hardlink", "device"):
    info = tarfile.TarInfo(rest[0])
    info.type = {"symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE,
                 "device": tarfile.CHRTYPE}[op]
    info.linkname = rest[1] if len(rest) > 1 else ""
    members.append((info, None))
elif op == "resign":  # replace the signature with one made by the private key KEY
    manifest = next(d for m, d in members if m.name == f"{top}/MANIFEST")
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", rest[0]], input=manifest,
                               check=True, capture_output=True).stdout
    doc = {"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
           "messageSignature": {
               "messageDigest": {"algorithm": "SHA2_256",
                                 "digest": base64.b64encode(hashlib.sha256(manifest).digest()).decode()},
               "signature": base64.b64encode(signature).decode()}}
    members = [(m, d) for m, d in members if m.name != f"{top}/MANIFEST.sigstore.json"]
    members.append(regular(f"{top}/MANIFEST.sigstore.json", json.dumps(doc).encode()))
else:
    sys.exit(f"unknown op {op}")
with tarfile.open(out, "w", format=tarfile.GNU_FORMAT) as tar:
    for info, data in members:
        tar.addfile(info, io.BytesIO(data) if data is not None else None)
EOF
tt() { python3 "$TMP/tartool.py" "$@"; }

# make_bundle VERSION [EXTRA_FILE...]: a small unsigned bundle $B/offserve-VERSION.tar in the
# build's format: one folder with files, bundle.json, and MANIFEST (`sha256sum`) of all of them.
make_bundle() {
  local version="$1" top="$TMP/stage/offserve-$1"
  shift
  rm -rf "$TMP/stage"
  mkdir -p "$top/models/m" "$top/repo/bundle" "$top/bin"
  printf 'model one\n' >"$top/models/m/one.gguf"
  printf '# fake offserve\n' >"$top/repo/README.md"
  printf '#!/bin/sh\n' >"$top/bin/platform"
  printf '{"version": "%s"}\n' "$version" >"$top/bundle.json"
  for extra in "$@"; do
    mkdir -p "$(dirname "$top/$extra")"
    cp "$TMP/planted/$(basename "$extra")" "$top/$extra"
  done
  (cd "$top" && find . -type f | sed 's|^\./||' | LC_ALL=C sort | xargs -d '\n' sha256sum) >"$TMP/MANIFEST"
  mv "$TMP/MANIFEST" "$top/MANIFEST"
  tar -cf "$B/offserve-$version.tar" -C "$TMP/stage" "offserve-$version"
  rm -rf "$TMP/stage"
}

# dev ARGS...: runs ./dev.sh in the fake project; OUTPUT (both streams) and CODE.
dev() {
  CODE=0
  OUTPUT="$(cd "$R" && PATH="$TMP/bin:$PATH" FAKE_LOG="$LOG" HOME="$TMP/home" \
    OFFSERVE_BUNDLE_CACHE="$CACHE" OFFSERVE_SIGNING_DIR="$SIGN" ./dev.sh "$@" 2>&1 </dev/null)" ||
    CODE=$?
}
# verify [ARGS...] BUNDLE: runs the newest verifier the way a site would: copied into the empty
# site folder, with a plain PATH and nothing from the project. OUTPUT, CODE, and CHANGED (yes if
# the bundle's folder or the site folder changed: a temporary folder left behind, say).
VERIFIER=""
verify() {
  local dir before
  CODE=0
  dir="$(dirname -- "${!#}")"
  cp "$VERIFIER" "$SITE/verify.sh" 2>/dev/null || : >"$SITE/verify.sh"
  before="$(listing "$dir" 2>/dev/null) | $(listing "$SITE")"
  OUTPUT="$(cd "$SITE" && env -i PATH=/usr/bin:/bin HOME="$SITE" bash ./verify.sh "$@" 2>&1)" ||
    CODE=$?
  CHANGED=no
  [[ "$(listing "$dir" 2>/dev/null) | $(listing "$SITE")" == "$before" ]] || CHANGED=yes
  rm -f "$SITE/verify.sh"
}
docker_calls() { wc -l <"$LOG"; }

# ---- rule 1: cosign is downloaded once and checked against the pinned SHA-256 ----
dev bundle --fetch-cosign
check "rule 1: --fetch-cosign downloads cosign (exit 0)" 0 "$CODE"
check "rule 1: the download is kept as cosign-VERSION in the cache, unchanged" "$COSIGN_SHA" "$(sha "$COSIGN")"
check "rule 1: the kept file can be run" yes "$([[ -x "$COSIGN" ]] && echo yes || echo no)"
has "rule 1: it says the SHA-256 was checked" "$OUTPUT" "downloaded, SHA-256 checked"
dev bundle --fetch-cosign
check "rule 1: a second --fetch-cosign downloads nothing (exit 0)" 0 "$CODE"
has "rule 1: it says cosign is already here" "$OUTPUT" "already here"
mv "$COSIGN" "$TMP/cosign.kept" 2>/dev/null || cp "$TMP/cosign-src/cosign-linux-amd64" "$TMP/cosign.kept"
chmod +x "$TMP/cosign.kept"
write_inventory "file://$TMP/cosign-src/wrong"
dev bundle --fetch-cosign
check "rule 1: a download with another SHA-256 fails (exit 1)" 1 "$CODE"
has "rule 1: it says the SHA-256 does not match" "$OUTPUT" "SHA-256 does not match"
check "rule 1: a download with another SHA-256 is not kept" "" "$(ls "$CACHE" 2>/dev/null | grep cosign || true)"
write_inventory "file://$TMP/cosign-src/cosign-linux-amd64"

before="$(docker_calls)"
dev signing-key init
check "rule 1: without cosign, signing-key init stops (exit 2)" 2 "$CODE"
has "rule 1: it says how to get cosign" "$OUTPUT" "\./dev\.sh bundle --fetch-cosign"
mkdir -p "$CACHE"
printf 'changed\n' >"$COSIGN"
chmod +x "$COSIGN"
dev signing-key init
check "rule 1: a changed cosign file stops signing-key init (exit 2)" 2 "$CODE"
has "rule 1: it says the file does not match the pinned SHA-256" "$OUTPUT" "does not match"
check "rule 1: cosign was not started either time" "$before" "$(docker_calls)"
cp "$TMP/cosign.kept" "$COSIGN"

# ---- rule 2: making the key ----
FAKE_COSIGN_FAIL=1 dev signing-key init
check "rule 2: if cosign fails, signing-key init fails (exit 1)" 1 "$CODE"
check "rule 2: ... and leaves no key behind" "no no" \
  "$([[ -e "$SIGN/cosign.key" ]] && echo yes || echo no) $([[ -e "$R/bundle/signing-key.pub" ]] && echo yes || echo no)"
dev signing-key init
check "rule 2: signing-key init makes the key (exit 0)" 0 "$CODE"
INIT1="$OUTPUT"
check "rule 2: the private key is ~/.offserve-signing/cosign.key" yes "$([[ -f "$SIGN/cosign.key" ]] && echo yes || echo no)"
KEY1_SHA="$(sha "$SIGN/cosign.key")"
PUB1="$TMP/keys/pub1.pem"
cp "$R/bundle/signing-key.pub" "$PUB1" 2>/dev/null || : >"$PUB1"
FP1="$(fp "$PUB1")"
dev signing-key init
check "rule 2: a second signing-key init is refused (exit 2)" 2 "$CODE"
has "rule 2: it says a key already exists and points to rotate" "$OUTPUT" "already exists.*rotate"
check "rule 2: the existing key is left unchanged" "$KEY1_SHA" "$(sha "$SIGN/cosign.key")"

# ---- rule 3: where the key lives and how it is protected ----
check "rule 3: the key folder has mode 700" 700 "$(mode "$SIGN")"
check "rule 3: the private key has mode 600" 600 "$(mode "$SIGN/cosign.key")"
lacks "rule 3: init never prints the private key" "$INIT1" "PRIVATE"
for path in cosign.key .offserve-signing/cosign.key keys/cosign.key.revoked-2026-12-23; do
  check "rule 3: git ignores $path" yes \
    "$(git -C "$SRC" check-ignore -q --no-index "$path" && echo yes || echo no)"
done

# ---- rule 4: the public key and its fingerprint ----
check "rule 4: the public key is in the project as bundle/signing-key.pub" yes \
  "$(grep -q 'BEGIN PUBLIC KEY' "$PUB1" && echo yes || echo no)"
check "rule 4: init prints the fingerprint of the key it wrote to bundle/signing-key.pub" \
  "Fingerprint: $FP1" "$(grep '^Fingerprint: ' <<<"$INIT1" || echo none)"

# ---- rule 3 again: the modes are checked on every use ----
make_bundle 9.9.9
chmod 755 "$SIGN" 2>/dev/null || true
dev sign "$B/offserve-9.9.9.tar"
check "rule 3: a key folder others can open stops signing (exit 2)" 2 "$CODE"
has "rule 3: it says how to fix it" "$OUTPUT" "chmod 700"
chmod 700 "$SIGN" 2>/dev/null || true
chmod 644 "$SIGN/cosign.key" 2>/dev/null || true
dev sign "$B/offserve-9.9.9.tar"
check "rule 3: a key file others can read stops signing (exit 2)" 2 "$CODE"
has "rule 3: it says how to fix it" "$OUTPUT" "chmod 600"
chmod 600 "$SIGN/cosign.key" 2>/dev/null || true

# ---- rule 5: signing ----
UNSIGNED="$TMP/unsigned-9.9.9.tar"
cp "$B/offserve-9.9.9.tar" "$UNSIGNED"
FAKE_COSIGN_FAIL=1 dev sign "$B/offserve-9.9.9.tar"
check "rule 5: if cosign fails (a wrong password), sign fails (exit 1)" 1 "$CODE"
check "rule 5: ... and the bundle is unchanged" "$(sha "$UNSIGNED")" "$(sha "$B/offserve-9.9.9.tar")"
check "rule 5: ... and no verifier or partial file is written" "offserve-9.9.9.tar " "$(listing "$B" | sed 's|\./||g')"
before="$(docker_calls)"
dev sign "$B/offserve-9.9.9.tar"
check "rule 5: sign signs the bundle (exit 0)" 0 "$CODE"
SIGN1="$OUTPUT"
S1="$B/offserve-9.9.9.tar"
check "rule 5: the signature is added as the last file, offserve-X/MANIFEST.sigstore.json" \
  "offserve-9.9.9/MANIFEST.sigstore.json" "$(tar -tf "$S1" | tail -n 1)"
END="$(tt end "$UNSIGNED")"
check "rule 5: everything before the signature is byte for byte the bundle as built" yes \
  "$(cmp -s -n "$END" "$UNSIGNED" "$S1" && echo yes || echo no)"
check "rule 5: no other file was added or removed" "$(tar -tf "$UNSIGNED")" "$(tar -tf "$S1" | sed '$d')"
check "rule 5: it prints the new SHA-256" "SHA-256: $(sha "$S1")" "$(grep '^SHA-256: ' <<<"$OUTPUT" || echo none)"
check "rule 5: it prints the key's fingerprint" "Signing key: $FP1" "$(grep '^Signing key: ' <<<"$OUTPUT" || echo none)"
mkdir -p "$TMP/x"
tar -xf "$S1" -C "$TMP/x" 2>/dev/null || true
python3 -c 'import base64,json,sys; d=json.load(open(sys.argv[1])); open(sys.argv[2],"wb").write(base64.b64decode(d["messageSignature"]["signature"]))' \
  "$TMP/x/offserve-9.9.9/MANIFEST.sigstore.json" "$TMP/x/sig" 2>/dev/null || true
check "rule 5: openssl accepts the signature with the public key (checked by this test)" yes \
  "$(openssl dgst -sha256 -verify "$PUB1" -signature "$TMP/x/sig" "$TMP/x/offserve-9.9.9/MANIFEST" >/dev/null 2>&1 && echo yes || echo no)"
rm -rf "$TMP/x"
check "rule 5: no partial or temporary file is left next to the bundle" \
  "offserve-9.9.9.tar offserve-9.9.9.verify.sh " "$(listing "$B" | sed 's|\./||g')"
SIGNED_SHA="$(sha "$S1")"
dev sign "$S1"
check "rule 5: an already signed bundle is refused without --resign (exit 2)" 2 "$CODE"
has "rule 5: it points to --resign" "$OUTPUT" "--resign"
check "rule 5: ... and the bundle is unchanged" "$SIGNED_SHA" "$(sha "$S1")"
cp "$PUB1" "$TMP/keys/pub1.kept"
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$TMP/keys/other.key" 2>/dev/null
openssl pkey -in "$TMP/keys/other.key" -pubout -out "$R/bundle/signing-key.pub" 2>/dev/null
dev sign "$S1" --resign
check "rule 5: if the new signature does not verify with bundle/signing-key.pub, sign fails (exit 1)" 1 "$CODE"
check "rule 5: ... and the bundle is unchanged" "$SIGNED_SHA" "$(sha "$S1")"
cp "$TMP/keys/pub1.kept" "$R/bundle/signing-key.pub"

# ---- rule 6: cosign runs with no network and the key read-only ----
SIGN_CALL="$(sed -n "$((before + 1))p" "$LOG")"
INIT_CALLS="$(grep generate-key-pair "$LOG" || true)"
has "rule 6: cosign sign-blob ran in a container with no network" "$SIGN_CALL" '"--network", "none"'
has "rule 6: init's cosign ran with no network too" "$(head -n 1 <<<"$INIT_CALLS")" '"--network", "none"'
has "rule 6: the private key was mounted read-only" "$SIGN_CALL" "\"$(re "$SIGN/cosign.key"):[^\"]*:ro\""
lacks "rule 6: no password is passed to the container" "$SIGN_CALL" "COSIGN_PASSWORD"
has "rule 6: cosign was given a signing setup with no services (no public log)" "$SIGN_CALL" '"--signing-config"'

# ---- rule 7: the verifier ----
VERIFIER="$B/offserve-9.9.9.verify.sh"
check "rule 7: sign writes offserve-X.verify.sh next to the bundle" yes "$([[ -f "$VERIFIER" ]] && echo yes || echo no)"
check "rule 7: sign prints the verifier's SHA-256" "Verifier SHA-256: $(sha "$VERIFIER")" \
  "$(grep '^Verifier SHA-256: ' <<<"$SIGN1" || echo none)"
has "rule 7: the verifier has the public key written into it" "$(cat "$VERIFIER" 2>/dev/null)" \
  "^$(re "$(sed -n 2p "$PUB1")")$"
calls="$(docker_calls)"
verify "$S1"
check "rule 7: the verifier works on its own, away from the project (exit 0)" 0 "$CODE"
check "rule 7: its first line is the fingerprint it trusts" "Trusted signing key: $FP1" "$(head -n 1 <<<"$OUTPUT")"
N="$(tar -xOf "$S1" offserve-9.9.9/MANIFEST | wc -l)"
check "rule 10: success says what was verified, by which key, and how many files" \
  "Verified: offserve-9.9.9, signed by $FP1, $N files" "$(tail -n 1 <<<"$OUTPUT")"
check "rule 10: success leaves no temporary folder and changes nothing" no "$CHANGED"
check "rule 10: success loads nothing (docker is never started)" "$calls" "$(docker_calls)"

# ---- rule 8: the verifier trusts nothing inside the bundle ----
mkdir -p "$TMP/planted"
for name in json.py base64.py tarfile.py hashlib.py; do
  printf 'open("%s/planted-ran", "w").write("%s")\n' "$TMP" "$name" >"$TMP/planted/$name"
done
for name in openssl sha256sum tar base64 python3; do
  printf '#!/bin/sh\necho ran >%s/planted-ran\n' "$TMP" >"$TMP/planted/$name"
  chmod +x "$TMP/planted/$name"
done
make_bundle 9.9.8 json.py base64.py tarfile.py hashlib.py bin/openssl bin/sha256sum bin/tar \
  bin/base64 bin/python3
dev sign "$B/offserve-9.9.8.tar"
verify "$B/offserve-9.9.8.tar"
check "rule 8: a bundle carrying its own tools and Python modules still verifies (exit 0)" 0 "$CODE"
check "rule 8: none of the bundle's files was run" no "$([[ -e "$TMP/planted-ran" ]] && echo yes || echo no)"
# An attacker's bundle signed with their own key, carrying their key as bundle/signing-key.pub:
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$TMP/keys/attacker.key" 2>/dev/null
openssl pkey -in "$TMP/keys/attacker.key" -pubout -out "$TMP/planted/signing-key.pub" 2>/dev/null
make_bundle 9.9.7 repo/bundle/signing-key.pub
tt resign "$B/offserve-9.9.7.tar" "$TMP/attacker.tar" "$TMP/keys/attacker.key"
verify "$TMP/attacker.tar"
check "rule 8: a bundle signed with another key (carrying that key) is refused (exit 1)" 1 "$CODE"
check "rule 10: ... saying the signature does not match the offserve key" \
  "Not verified: signature does not match the offserve signing key (fingerprint $FP1)" "$(tail -n 1 <<<"$OUTPUT")"
check "rule 8: the first line is still the fingerprint the verifier trusts" "Trusted signing key: $FP1" "$(head -n 1 <<<"$OUTPUT")"

# ---- rules 9 and 10: refusals ----
# refused NAME TAR REASON_LINE: the verifier exits 1 with that last line and changes nothing.
refused() {
  verify "$2"
  check "rule 10: $1 is refused (exit 1)" 1 "$CODE"
  check "rule 10: $1: one line names the reason" "Not verified: $3" "$(tail -n 1 <<<"$OUTPUT")"
  check "rule 10: $1: no temporary folder is left and nothing changed" no "$CHANGED"
  check "rule 10: $1: nothing was written outside it" no \
    "$([[ -e "$TMP/evil" || -e "/tmp/offserve-evil" ]] && echo yes || echo no)"
}
T="offserve-9.9.9"
refused "an unsigned bundle" "$UNSIGNED" "not signed"
tt change "$S1" "$TMP/t.tar" "$T/models/m/one.gguf"
refused "one changed byte" "$TMP/t.tar" "changed files: $T/models/m/one.gguf"
tt add "$S1" "$TMP/t.tar" "$T/extra.txt" "hello"
refused "a file not in MANIFEST" "$TMP/t.tar" "files not in MANIFEST: $T/extra.txt"
tt drop "$S1" "$TMP/t.tar" "$T/repo/README.md"
refused "a missing file" "$TMP/t.tar" "files missing: $T/repo/README.md"
tt change "$S1" "$TMP/t.tar" "$T/MANIFEST"
refused "a changed MANIFEST" "$TMP/t.tar" "signature does not match the offserve signing key (fingerprint $FP1)"
tt add "$S1" "$TMP/t.tar" "/tmp/offserve-evil" "x"
refused "an absolute path" "$TMP/t.tar" "unsafe path: /tmp/offserve-evil (an absolute path)"
tt add "$S1" "$TMP/t.tar" "$T/../../evil" "x"
refused "a path with .." "$TMP/t.tar" "unsafe path: $T/../../evil (it goes up with ..)"
tt symlink "$S1" "$TMP/t.tar" "$T/link" "/etc/passwd"
refused "a symbolic link" "$TMP/t.tar" "unsafe path: $T/link (a link)"
tt hardlink "$S1" "$TMP/t.tar" "$T/hard" "$T/bundle.json"
refused "a hard link" "$TMP/t.tar" "unsafe path: $T/hard (a link)"
tt device "$S1" "$TMP/t.tar" "$T/dev0"
refused "a device file" "$TMP/t.tar" "unsafe path: $T/dev0 (a device or special file)"
tt add "$S1" "$TMP/t.tar" "elsewhere/evil" "x"
refused "a file outside the offserve folder" "$TMP/t.tar" "unsafe path: elsewhere/evil (outside $T/)"
tt dup "$S1" "$TMP/t.tar" "$T/bundle.json"
refused "the same name twice" "$TMP/t.tar" "unsafe path: $T/bundle.json (the same name twice)"
# rule 9's order: unsafe paths before the signature, the signature before the files.
tt symlink "$UNSIGNED" "$TMP/t.tar" "$T/link" "/etc/passwd"
refused "an unsigned bundle with a link (paths come first)" "$TMP/t.tar" "unsafe path: $T/link (a link)"
tt change "$S1" "$TMP/t1.tar" "$T/models/m/one.gguf"
tt resign "$TMP/t1.tar" "$TMP/t.tar" "$TMP/keys/attacker.key"
refused "another key and a changed file (the signature comes first)" "$TMP/t.tar" \
  "signature does not match the offserve signing key (fingerprint $FP1)"
mkdir -p "$TMP/elsewhere-tmp"
verify --tmp "$TMP/elsewhere-tmp" "$S1"
check "rule 9: --tmp DIR unpacks elsewhere and still verifies (exit 0)" 0 "$CODE"
check "rule 9: ... and leaves DIR empty" "" "$(listing "$TMP/elsewhere-tmp")"
verify "$TMP/no-such.tar"
check "rule 10: a bundle that does not exist cannot be checked (exit 2)" 2 "$CODE"
verify
check "rule 10: no bundle given cannot be checked (exit 2)" 2 "$CODE"

# ---- rule 11: rotating the key ----
FAKE_COSIGN_FAIL=1 dev signing-key rotate
check "rule 11: if cosign fails, rotate fails (exit 1)" 1 "$CODE"
check "rule 11: ... and nothing changed" "$KEY1_SHA $FP1 none" \
  "$(sha "$SIGN/cosign.key") $(fp "$R/bundle/signing-key.pub") $(ls "$R/bundle/revoked-keys" 2>/dev/null | head -n 1 || true)none"
TODAY="$(date +%Y-%m-%d)"
dev signing-key rotate
check "rule 11: rotate makes a new key (exit 0)" 0 "$CODE"
FP2="$(fp "$R/bundle/signing-key.pub")"
check "rule 11: bundle/signing-key.pub is a new key" yes "$([[ "$FP2" != "$FP1" && "$FP2" != none ]] && echo yes || echo no)"
check "rule 11: it prints the new fingerprint" "New signing key: $FP2" "$(grep '^New signing key: ' <<<"$OUTPUT" || echo none)"
check "rule 11: the old public key moves to bundle/revoked-keys/DATE-FINGERPRINT.pub" "$FP1" \
  "$(fp "$R/bundle/revoked-keys/$TODAY-$FP1.pub")"
check "rule 11: the old private key is renamed cosign.key.revoked-DATE" "$KEY1_SHA" "$(sha "$SIGN/cosign.key.revoked-$TODAY")"
check "rule 11: the new private key has mode 600" 600 "$(mode "$SIGN/cosign.key")"
make_bundle 9.9.6
dev sign "$B/offserve-9.9.6.tar"
check "rule 11: a bundle signs with the new key (exit 0)" 0 "$CODE"
VERIFIER="$B/offserve-9.9.6.verify.sh"
verify "$B/offserve-9.9.6.tar"
check "rule 11: the new verifier trusts the new key" "Verified: offserve-9.9.6, signed by $FP2, 4 files" "$(tail -n 1 <<<"$OUTPUT")"
cp "$S1" "$TMP/old-signed.tar"
refused "a bundle signed with the revoked key" "$TMP/old-signed.tar" \
  "signed with a revoked key (fingerprint $FP1, revoked on $TODAY)"
dev sign "$S1" --resign
check "rule 11: sign --resign replaces the old signature (exit 0)" 0 "$CODE"
check "rule 11: ... leaving one signature in the bundle" 1 "$(tt count "$S1" "$T/MANIFEST.sigstore.json")"
VERIFIER="$B/offserve-9.9.9.verify.sh"
verify "$S1"
check "rule 11: the re-signed bundle verifies with the new key" "Verified: offserve-9.9.9, signed by $FP2, 4 files" "$(tail -n 1 <<<"$OUTPUT")"
# A lost key: the private key is gone; rotate still revokes its public key.
rm -f "$SIGN/cosign.key"
dev signing-key rotate
check "rule 11: rotate works when the private key was lost (exit 0)" 0 "$CODE"
check "rule 11: ... and revokes the lost key's public key" "$FP2" \
  "$(fp "$(ls "$R/bundle/revoked-keys/"*"-$FP2.pub" 2>/dev/null | head -n 1)")"

# ---- rule 12 ----
check "rule 12: CI runs this test" yes \
  "$(grep -q 'tests/e2e/signing-config.sh' "$SRC/.github/workflows/ci.yaml" && echo yes || echo no)"

if [[ "$FAILED" -ne 0 ]]; then
  echo "signing-config: FAILED"
  exit 1
fi
echo "signing-config: all checks passed"
