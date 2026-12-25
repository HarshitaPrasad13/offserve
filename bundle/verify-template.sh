#!/usr/bin/env bash
# Checks an offserve bundle before anything is installed from it (Phase 6 step 3).
#
#   bash offserve-X.verify.sh [--tmp DIR] offserve-X.tar
#   bash offserve-X.verify.sh --install INSTALL_DIR [install options] [--tmp DIR] offserve-X.tar
#
# With --install, and only once every check below has passed, it runs the installer from the
# checked copy (repo/deploy/install/install.sh): a new install in INSTALL_DIR, or an upgrade of
# the install there (Phase 6 step 4; docs/install.md). Before that, nothing from the bundle runs.
#
# Before trusting its answer, compare two things with what the offserve team tells you through a
# separate channel (by phone, on paper; not in the same message or on the same stick as the
# bundle): the fingerprint on this script's first output line, and this script's own SHA-256
# (`sha256sum offserve-X.verify.sh`).
#
# It trusts only the signing key written below, never anything inside the bundle, and runs only
# this machine's own tar, openssl, sha256sum, base64 and python3 (isolated, with -I), never a
# file from the bundle. It checks, stopping at the first problem:
#   1. the archive is safe to unpack: no absolute paths, no "..", no links or device files,
#      everything inside one offserve-VERSION/ folder, no name twice;
#   2. it unpacks it into a private temporary folder (mode 700) next to the bundle, or in DIR;
#   3. MANIFEST is signed by the key below (MANIFEST.sigstore.json, as written by cosign);
#   4. every file has the SHA-256 that MANIFEST lists;
#   5. every file is listed in MANIFEST, and every listed file is there.
#
# Exit codes: 0 verified; 1 not verified (the last line says why); 2 could not check (no bundle
# given or found, a missing tool, not enough space). The temporary folder is always deleted;
# nothing else on this machine changes. Written by ./dev.sh sign from bundle/verify-template.sh.
set -euo pipefail
umask 077
export LC_ALL=C

# The offserve signing key.
TRUSTED_KEY='@@TRUSTED_KEY@@'
# Keys that were replaced (rotated): the date each was revoked and the key. Anything they signed
# is refused.
REVOKED_KEYS=(
@@REVOKED_KEYS@@)

cannot() {
  printf 'Could not check: %s\n' "$*" >&2
  exit 2
}
refuse() {
  printf 'Not verified: %s\n' "$*" >&2
  exit 1
}
# fingerprint: the SHA-256 of the PEM public key on stdin, in its DER form.
fingerprint() {
  local der
  der="$(openssl pkey -pubin -outform DER 2>/dev/null | sha256sum)" || return 1
  printf '%s\n' "${der%% *}"
}
# names LIST_FILE: up to 10 names from the file, comma-separated, and how many more.
names() {
  local count
  count="$(wc -l <"$1")"
  head -n 10 "$1" | paste -sd, - | sed 's/,/, /g' | tr -d '\n'
  if ((count > 10)); then printf ' and %d more' "$((count - 10))"; fi
}

for tool in openssl sha256sum; do
  command -v "$tool" >/dev/null || cannot "this machine has no $tool"
done
TRUSTED_FP="$(printf '%s\n' "$TRUSTED_KEY" | fingerprint)" || cannot "the key in this script is damaged"
echo "Trusted signing key: $TRUSTED_FP"
for tool in tar base64 python3 df mktemp find sort comm; do
  command -v "$tool" >/dev/null || cannot "this machine has no $tool"
done

TMP_ROOT=""
BUNDLE=""
INSTALL_DIR=""
INSTALL_ARGS=()
while (($#)); do
  case "$1" in
    --tmp)
      (($# >= 2)) || cannot "--tmp needs a folder"
      TMP_ROOT="$2"
      shift 2
      ;;
    --install)
      (($# >= 2)) || cannot "--install needs the install folder"
      INSTALL_DIR="$2"
      shift 2
      ;;
    # The installer's own options, handed over as they are (install.py checks them).
    --project | --gateway-port | --controlplane-port | --prometheus-port | --grafana-port | \
      --listen | --python | --admin | --deploy)
      (($# >= 2)) || cannot "$1 needs a value"
      INSTALL_ARGS+=("$1" "$2")
      shift 2
      ;;
    --password-stdin | --no-deploy)
      INSTALL_ARGS+=("$1")
      shift
      ;;
    -h | --help)
      echo "usage: bash $0 [--install INSTALL_DIR [install options]] [--tmp DIR] offserve-X.tar"
      exit 0
      ;;
    -*)
      cannot "unknown option $1"
      ;;
    *)
      [[ -z "$BUNDLE" ]] || cannot "give one bundle"
      BUNDLE="$1"
      shift
      ;;
  esac
done
[[ -n "$BUNDLE" ]] || cannot "give the bundle to check: bash $0 [--tmp DIR] offserve-X.tar"
if ((${#INSTALL_ARGS[@]})) && [[ -z "$INSTALL_DIR" ]]; then
  cannot "${INSTALL_ARGS[0]} is an install option: give --install INSTALL_DIR too"
fi
[[ -f "$BUNDLE" ]] || cannot "$BUNDLE is not a file"
BUNDLE="$(cd "$(dirname -- "$BUNDLE")" && pwd)/$(basename -- "$BUNDLE")"
TMP_ROOT="${TMP_ROOT:-$(dirname -- "$BUNDLE")}"
[[ -d "$TMP_ROOT" ]] || cannot "$TMP_ROOT is not a folder"

# 1. Is the archive safe to unpack? Read with Python's tarfile: names and types only, no data.
TOP="$(cd / && python3 -I - "$BUNDLE" <<'PY'
import re
import sys
import tarfile


def unsafe(name, why):
    print(f"unsafe path: {name if name.isprintable() else repr(name)} ({why})")
    sys.exit(3)


try:
    archive = tarfile.open(sys.argv[1], "r:")
except (tarfile.TarError, OSError):
    print("not a bundle: not a plain tar file")
    sys.exit(3)
top, seen = None, set()
try:
    for member in archive:
        name = member.name
        if not name.isprintable():
            unsafe(name, "a control character in the name")
        if name.startswith("/"):
            unsafe(name, "an absolute path")
        parts = name.rstrip("/").split("/")
        if ".." in parts:
            unsafe(name, "it goes up with ..")
        if any(part in ("", ".") for part in parts):
            unsafe(name, "not a plain path")
        if member.issym() or member.islnk():
            unsafe(name, "a link")
        if not (member.isreg() or member.isdir()):
            unsafe(name, "a device or special file")
        if top is None:
            top = parts[0]
            if not re.fullmatch(r"offserve-[0-9A-Za-z][0-9A-Za-z.+-]*", top):
                unsafe(name, "outside an offserve-VERSION/ folder")
        elif parts[0] != top:
            unsafe(name, f"outside {top}/")
        key = "/".join(parts)
        if key in seen:
            unsafe(name, "the same name twice")
        seen.add(key)
except tarfile.TarError as exc:
    print(f"the bundle is damaged: {exc}")
    sys.exit(3)
if top is None:
    print("not a bundle: the archive is empty")
    sys.exit(3)
print(top)
PY
)" || {
  status=$?
  ((status == 3)) && refuse "$TOP"
  cannot "python3 could not read $BUNDLE"
}

# 2. Unpack into a private temporary folder, if there is room for it.
size="$(stat -c %s "$BUNDLE")"
free="$(df -PB1 "$TMP_ROOT" | awk 'NR == 2 { print $4 }')"
if ((free < size + 64 * 1024 * 1024)); then
  cannot "not enough free space in $TMP_ROOT to unpack the bundle (needs $((size / 1000000 + 64)) MB, free: $((free / 1000000)) MB); choose another folder with --tmp DIR"
fi
WORK="$(mktemp -d "$TMP_ROOT/.offserve-verify.XXXXXX" 2>/dev/null)" ||
  cannot "cannot make a temporary folder in $TMP_ROOT; choose another with --tmp DIR"
trap 'chmod -R u+rwX "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT
trap 'exit 130' INT TERM
mkdir "$WORK/unpacked"
if ! tar -xf "$BUNDLE" -C "$WORK/unpacked" --no-same-owner --no-same-permissions 2>"$WORK/tar.err"; then
  refuse "could not unpack the bundle: $(tail -n 1 "$WORK/tar.err")"
fi
chmod -R u+rwX "$WORK/unpacked"
T="$WORK/unpacked/$TOP"

# 3. The signature: MANIFEST signed by the trusted key, and the digest it records is MANIFEST's.
[[ -f "$T/MANIFEST.sigstore.json" ]] || refuse "not signed"
[[ -f "$T/MANIFEST" ]] || refuse "files missing: $TOP/MANIFEST"
MISMATCH="signature does not match the offserve signing key (fingerprint $TRUSTED_FP)"
fields="$(cd / && python3 -I - "$T/MANIFEST.sigstore.json" <<'PY'
import json
import sys

try:
    with open(sys.argv[1]) as file:
        signed = json.load(file)["messageSignature"]
    print(signed["messageDigest"]["algorithm"])
    print(signed["messageDigest"]["digest"])
    print(signed["signature"])
except (OSError, ValueError, KeyError, TypeError):
    sys.exit(3)
PY
)" || refuse "$MISMATCH"
{
  read -r algorithm
  read -r digest
  read -r signature
} <<<"$fields"
printf '%s' "$signature" | base64 -d >"$WORK/signature" 2>/dev/null || refuse "$MISMATCH"
printf '%s\n' "$TRUSTED_KEY" >"$WORK/trusted.pem"
if ! openssl dgst -sha256 -verify "$WORK/trusted.pem" -signature "$WORK/signature" \
  "$T/MANIFEST" >/dev/null 2>&1; then
  for ((i = 0; i < ${#REVOKED_KEYS[@]}; i += 2)); do
    printf '%s\n' "${REVOKED_KEYS[i + 1]}" >"$WORK/revoked.pem"
    if openssl dgst -sha256 -verify "$WORK/revoked.pem" -signature "$WORK/signature" \
      "$T/MANIFEST" >/dev/null 2>&1; then
      refuse "signed with a revoked key (fingerprint $(fingerprint <"$WORK/revoked.pem"), revoked on ${REVOKED_KEYS[i]})"
    fi
  done
  refuse "$MISMATCH"
fi
manifest_sha="$(sha256sum "$T/MANIFEST")"
recorded="$(printf '%s' "$digest" | base64 -d 2>/dev/null | od -An -tx1 | tr -d ' \n')" || true
[[ "$algorithm" == SHA2_256 && "$recorded" == "${manifest_sha%% *}" ]] || refuse "$MISMATCH"

# 4. Every file's SHA-256.
sums_ok=yes
if ! (cd "$T" && sha256sum -c --strict --quiet MANIFEST) >"$WORK/check.txt" 2>/dev/null; then
  sums_ok=no
  sed -n 's/^\(.*\): FAILED$/\1/p' "$WORK/check.txt" | sed "s|^|$TOP/|" >"$WORK/changed.txt"
  [[ ! -s "$WORK/changed.txt" ]] || refuse "changed files: $(names "$WORK/changed.txt")"
fi

# 5. No file left out of MANIFEST, none missing.
cut -c 67- "$T/MANIFEST" | sort >"$WORK/listed.txt"
(cd "$T" && find . -type f ! -path ./MANIFEST ! -path ./MANIFEST.sigstore.json | cut -c 3- | sort) \
  >"$WORK/present.txt"
comm -13 "$WORK/listed.txt" "$WORK/present.txt" | sed "s|^|$TOP/|" >"$WORK/extra.txt"
comm -23 "$WORK/listed.txt" "$WORK/present.txt" | sed "s|^|$TOP/|" >"$WORK/missing.txt"
[[ ! -s "$WORK/extra.txt" ]] || refuse "files not in MANIFEST: $(names "$WORK/extra.txt")"
[[ ! -s "$WORK/missing.txt" ]] || refuse "files missing: $(names "$WORK/missing.txt")"
[[ -s "$WORK/listed.txt" ]] || refuse "MANIFEST lists no files"
[[ "$sums_ok" == yes ]] || refuse "the files do not match MANIFEST"

echo "Verified: $TOP, signed by $TRUSTED_FP, $(wc -l <"$WORK/listed.txt") files"

# Only now, with every check passed: the installer from the checked copy. Its exit code is
# this script's; the temporary folder is deleted when it is done.
if [[ -n "$INSTALL_DIR" ]]; then
  [[ -f "$T/repo/deploy/install/install.sh" ]] || refuse "this bundle has no installer (built before Phase 6 step 4)"
  status=0
  bash "$T/repo/deploy/install/install.sh" install --bundle "$T" --dir "$INSTALL_DIR" \
    ${INSTALL_ARGS[@]+"${INSTALL_ARGS[@]}"} || status=$?
  exit "$status"
fi
