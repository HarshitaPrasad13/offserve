#!/usr/bin/env python3
"""Signs offline bundles and looks after the signing key (Phase 6 step 3). Run it through ./dev.sh:

    ./dev.sh signing-key init       make the key pair (cosign asks for the key's password)
    ./dev.sh signing-key rotate     replace a leaked or lost key; the old one is revoked
    ./dev.sh sign BUNDLE [--resign] sign a bundle and write its verifier next to it

The private key is ~/.offserve-signing/cosign.key (folder mode 700, file mode 600), encrypted by
cosign with a password that only cosign ever sees: these scripts never read, pass or store it.
The public key is bundle/signing-key.pub, in the project; replaced keys go to
bundle/revoked-keys/DATE-FINGERPRINT.pub. A key's fingerprint is the SHA-256 of its DER form.

Signing signs the bundle's MANIFEST (which holds the SHA-256 of every other file) and appends the
signature to the tar as offserve-X/MANIFEST.sigstore.json, leaving every other byte as built.
cosign (pinned in bundle/inventory.toml, its SHA-256 checked before each use) runs in a
throwaway container with no network, so nothing reaches Sigstore's public log or anything else.
Then it writes offserve-X.verify.sh, the standalone verifier sites run (bundle/verify-template.sh
with the public key and the revoked keys written in), and prints both SHA-256s and the
fingerprint, which sites must check through a separate channel (docs/signing.md).

Exit codes: 0 done; 1 it failed (cosign failed, the new signature did not verify); 2 it did not
start (bad arguments, a key missing or present, wrong modes, cosign missing or changed). A
failure or Ctrl-C leaves the bundle and the key folder as they were.

Test hook: OFFSERVE_SIGNING_DIR (default ~/.offserve-signing).
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from datetime import date
from pathlib import Path

from build import INVENTORY, ROOT, Stop, cosign_file, human, say, sha256_file

PUBLIC_KEY = ROOT / "bundle" / "signing-key.pub"
REVOKED = ROOT / "bundle" / "revoked-keys"
TEMPLATE = ROOT / "bundle" / "verify-template.sh"
SIGNATURE = "MANIFEST.sigstore.json"
# A signing setup that lists no services: cosign signs with the key alone and sends nothing to a
# public log (Rekor) or a timestamp service. (cosign v3 otherwise fetches one from the internet.)
SIGNING_CONFIG = {
    "mediaType": "application/vnd.dev.sigstore.signingconfig.v0.2+json",
    "caUrls": [],
    "oidcUrls": [],
    "rekorTlogUrls": [],
    "rekorTlogConfig": {"selector": "ANY"},
    "tsaUrls": [],
    "tsaConfig": {"selector": "ANY"},
}
SPARE_BYTES = 100_000_000


def signing_dir() -> Path:
    return Path(
        os.environ.get("OFFSERVE_SIGNING_DIR") or Path.home() / ".offserve-signing"
    ).absolute()


def fingerprint(pem: str) -> str:
    """The SHA-256 of the public key's DER form (the base64 inside the PEM lines)."""
    body = "".join(line for line in pem.splitlines() if line and not line.startswith("-----"))
    return hashlib.sha256(base64.b64decode(body)).hexdigest()


def check_mode(path: Path, wanted: int, kind: str) -> None:
    """Rule 3: the key folder and key file are ours, not links, and nobody else can use them."""
    info = path.lstat()
    is_kind = stat.S_ISDIR(info.st_mode) if kind == "folder" else stat.S_ISREG(info.st_mode)
    if not is_kind:
        raise Stop(2, f"{path} must be a {kind} (not a link)")
    if info.st_uid != os.getuid():
        raise Stop(2, f"{path} must belong to you")
    mode = stat.S_IMODE(info.st_mode)
    if mode != wanted:
        raise Stop(
            2, f"{path} has mode {mode:o}; it must be {wanted:o}. Fix it: chmod {wanted:o} {path}"
        )


def checked_key() -> Path:
    folder = signing_dir()
    key = folder / "cosign.key"
    if not key.exists() or not PUBLIC_KEY.exists():
        raise Stop(2, f"no signing key ({key}, {PUBLIC_KEY}); make one: ./dev.sh signing-key init")
    check_mode(folder, 0o700, "folder")
    check_mode(key, 0o600, "file")
    return key


def checked_cosign(inventory: dict) -> Path:
    """Rule 1: the pinned cosign, its SHA-256 checked on every use."""
    path = cosign_file(inventory)
    version = inventory["cosign"]["version"]
    if not path.is_file():
        raise Stop(
            2,
            f"cosign {version} is not on this machine; download it once (internet): "
            "./dev.sh bundle --fetch-cosign",
        )
    if sha256_file(path) != inventory["cosign"]["sha256"]:
        raise Stop(
            2,
            f"{path} does not match the SHA-256 pinned in bundle/inventory.toml; remove it and "
            "download it again: ./dev.sh bundle --fetch-cosign",
        )
    return path


def cosign(inventory: dict, mounts: list[str], workdir: str, args: list[str]) -> int:
    """Rule 6: cosign in a throwaway container with no network. Its prompts reach the terminal."""
    tty = ["-t"] if sys.stdin.isatty() and sys.stdout.isatty() else []
    command = [
        "docker",
        "run",
        "--rm",
        "-i",
        *tty,
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/tmp",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "-u",
        f"{os.getuid()}:{os.getgid()}",
        "-e",
        "HOME=/tmp",
        "-v",
        f"{checked_cosign(inventory)}:/cosign:ro",
    ]
    for mount in mounts:
        command += ["-v", mount]
    command += ["-w", workdir, inventory["cosign"]["run_image"], "/cosign", *args]
    return subprocess.run(command).returncode


def new_key_pair(inventory: dict, folder: Path) -> Path:
    """Rule 2: cosign makes a password-encrypted ECDSA P-256 key pair in a new private folder."""
    work = Path(tempfile.mkdtemp(prefix=".new-", dir=folder))
    try:
        code = cosign(inventory, [f"{work}:/out"], "/out", ["generate-key-pair"])
        if code != 0 or not (work / "cosign.key").is_file() or not (work / "cosign.pub").is_file():
            raise Stop(1, "cosign could not make the key pair; nothing was changed")
        (work / "cosign.key").chmod(0o600)
        return work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def key_init(inventory: dict) -> int:
    folder = signing_dir()
    key = folder / "cosign.key"
    for path in (key, PUBLIC_KEY):
        if path.exists():
            raise Stop(
                2,
                f"a signing key already exists ({path}); to replace it: "
                "./dev.sh signing-key rotate",
            )
    checked_cosign(inventory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_mode(folder, 0o700, "folder")
    say("cosign asks for a password for the new key, twice. Keep it in your password manager.")
    work = new_key_pair(inventory, folder)
    (work / "cosign.key").rename(key)
    shutil.move(work / "cosign.pub", PUBLIC_KEY)
    work.rmdir()
    say(f"Private key: {key} (encrypted with your password; mode 600)")
    say(f"Public key: {PUBLIC_KEY}")
    say(f"Fingerprint: {fingerprint(PUBLIC_KEY.read_text())}")
    say(
        "Next: back up the private key to an offline USB stick (keep the password apart from it), "
        "record the fingerprint in docs/signing.md and commit bundle/signing-key.pub."
    )
    return 0


def free_name(path: Path) -> Path:
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.{number}")
        number += 1
    return candidate


def key_rotate(inventory: dict) -> int:
    """Rule 11: a new key; the old public key is revoked, the old private key renamed."""
    folder = signing_dir()
    key = folder / "cosign.key"
    if not PUBLIC_KEY.exists():
        raise Stop(
            2, f"no signing key to rotate ({PUBLIC_KEY}); make one: ./dev.sh signing-key init"
        )
    checked_cosign(inventory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_mode(folder, 0o700, "folder")
    if key.exists():
        check_mode(key, 0o600, "file")
    old_fp = fingerprint(PUBLIC_KEY.read_text())
    say("cosign asks for a password for the new key, twice. Use a new one.")
    work = new_key_pair(inventory, folder)
    today = date.today().isoformat()
    REVOKED.mkdir(exist_ok=True)
    revoked_pub = REVOKED / f"{today}-{old_fp}.pub"
    shutil.move(PUBLIC_KEY, revoked_pub)
    if key.exists():
        old_key = free_name(folder / f"cosign.key.revoked-{today}")
        key.rename(old_key)
        say(f"Old private key: renamed {old_key} (delete it when you no longer need it)")
    else:
        say("Old private key: not here (lost?); its public key is revoked all the same")
    (work / "cosign.key").rename(key)
    shutil.move(work / "cosign.pub", PUBLIC_KEY)
    work.rmdir()
    say(f"Revoked key: {old_fp} ({revoked_pub.relative_to(ROOT)})")
    say(f"New signing key: {fingerprint(PUBLIC_KEY.read_text())}")
    say(
        "Next: back up the new private key, record the new fingerprint in docs/signing.md, commit "
        "bundle/signing-key.pub and bundle/revoked-keys/, re-sign the bundles you still give out "
        "(./dev.sh sign BUNDLE --resign), and send sites the new verifier and fingerprint through "
        "the separate channel: old verifiers are no longer to be trusted."
    )
    return 0


def write_verifier(path: Path) -> None:
    """Rule 7: the standalone verifier, with the public key and revoked keys written in."""
    revoked = "".join(
        f"  '{pub.name[:10]}' '{pub.read_text().strip()}'\n"
        for pub in sorted(REVOKED.glob("*.pub"))
    )
    text = TEMPLATE.read_text()
    text = text.replace("@@TRUSTED_KEY@@", PUBLIC_KEY.read_text().strip())
    text = text.replace("@@REVOKED_KEYS@@", revoked)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(text)
    partial.chmod(0o755)
    partial.replace(path)


def signature_ok(manifest: Path, signed: Path, work: Path) -> bool:
    """Rule 5's self-check, as the verifier does it: openssl and the recorded digest."""
    try:
        message = json.loads(signed.read_text())["messageSignature"]
        digest = base64.b64decode(message["messageDigest"]["digest"]).hex()
        (work / "signature").write_bytes(base64.b64decode(message["signature"]))
        algorithm = message["messageDigest"]["algorithm"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    result = subprocess.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            str(PUBLIC_KEY),
            "-signature",
            str(work / "signature"),
            str(manifest),
        ],
        capture_output=True,
    )
    return result.returncode == 0 and algorithm == "SHA2_256" and digest == sha256_file(manifest)


def sign(inventory: dict, bundle: Path, resign: bool, cleanup: list[Path]) -> int:
    if not bundle.is_file() or bundle.suffix != ".tar":
        raise Stop(2, f"{bundle} is not a bundle (an offserve-X.tar file)")
    partial = bundle.with_name(bundle.name + ".partial")
    if partial.exists():
        raise Stop(2, f"{partial} is left from an interrupted run; remove it first")
    with tarfile.open(bundle, "r:") as tar:
        members = tar.getmembers()
        if not members:
            raise Stop(2, f"{bundle} is empty")
        top = members[0].name.split("/")[0]
        manifest = next((m for m in members if m.name == f"{top}/MANIFEST"), None)
        if manifest is None:
            raise Stop(2, f"{bundle} has no {top}/MANIFEST; it is not a bundle")
        manifest_data = tar.extractfile(manifest).read()
    signatures = [m for m in members if m.name == f"{top}/{SIGNATURE}"]
    if signatures and not resign:
        raise Stop(
            2,
            f"{bundle} is already signed; to replace its signature: "
            f"./dev.sh sign {bundle} --resign",
        )
    if signatures and (len(signatures) > 1 or members[-1] is not signatures[0]):
        raise Stop(1, f"{bundle}: its signature is not the last file; build and sign it again")
    last = members[-1]
    cut = last.offset if signatures else last.offset_data + (-(-last.size // 512) * 512)
    key = checked_key()
    checked_cosign(inventory)
    free = shutil.disk_usage(bundle.parent).free
    if free < bundle.stat().st_size + SPARE_BYTES:
        raise Stop(
            2,
            f"not enough free space at {bundle.parent} for the signed copy (needs about "
            f"{human(bundle.stat().st_size + SPARE_BYTES)}; free: {human(free)})",
        )

    work = Path(tempfile.mkdtemp(prefix="offserve-sign."))
    cleanup.append(work)
    (work / "MANIFEST").write_bytes(manifest_data)
    (work / "signing-config.json").write_text(json.dumps(SIGNING_CONFIG))
    say(f"Signing {top}/MANIFEST; cosign asks for the signing key's password.")
    code = cosign(
        inventory,
        [f"{work}:/w", f"{key}:/key/cosign.key:ro"],
        "/w",
        [
            "sign-blob",
            "--yes",
            "--key",
            "/key/cosign.key",
            "--signing-config",
            "/w/signing-config.json",
            "--bundle",
            f"/w/{SIGNATURE}",
            "/w/MANIFEST",
        ],
    )
    if code != 0 or not (work / SIGNATURE).is_file():
        raise Stop(1, "cosign could not sign (a wrong password?); the bundle was not changed")
    if not signature_ok(work / "MANIFEST", work / SIGNATURE, work):
        raise Stop(
            1,
            f"the new signature does not verify with {PUBLIC_KEY.relative_to(ROOT)} (is it the "
            "public key of ~/.offserve-signing/cosign.key?); the bundle was not changed",
        )

    # The signed bundle: the bundle's bytes up to the end of its last file (or up to the old
    # signature), then the signature as one more file, then the end-of-archive blocks.
    data = (work / SIGNATURE).read_bytes()
    info = tarfile.TarInfo(f"{top}/{SIGNATURE}")
    info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
    info.uid, info.gid, info.uname, info.gname = (
        manifest.uid,
        manifest.gid,
        manifest.uname,
        manifest.gname,
    )
    cleanup.append(partial)
    with open(bundle, "rb") as source, open(partial, "wb") as out:
        remaining = cut
        while remaining:
            chunk = source.read(min(remaining, 1 << 20))
            if not chunk:
                raise Stop(1, f"{bundle} ended early; it is damaged")
            out.write(chunk)
            remaining -= len(chunk)
        out.write(info.tobuf(tarfile.GNU_FORMAT, "utf-8", "surrogateescape"))
        out.write(data + b"\0" * (-len(data) % 512))
        out.write(b"\0" * 1024)
        out.write(b"\0" * (-out.tell() % tarfile.RECORDSIZE))
    with tarfile.open(partial, "r:") as tar:
        names = tar.getnames()
    expected = [m.name for m in members if m.name != f"{top}/{SIGNATURE}"] + [info.name]
    if names != expected:
        raise Stop(1, "the signed copy did not read back as expected; the bundle was not changed")
    partial.replace(bundle)
    cleanup.remove(partial)

    verifier = bundle.with_name(bundle.name.removesuffix(".tar") + ".verify.sh")
    write_verifier(verifier)
    say(f"Signed: {bundle}")
    say(f"SHA-256: {sha256_file(bundle)}")
    say(f"Signing key: {fingerprint(PUBLIC_KEY.read_text())}")
    say(f"Verifier: {verifier}")
    say(f"Verifier SHA-256: {sha256_file(verifier)}")
    say(
        "Give the site the bundle and the verifier. The site must check the signing key and the "
        "verifier's SHA-256 with you through a separate channel (docs/signing.md)."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="./dev.sh", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    key = commands.add_parser("signing-key", help="make or replace the signing key")
    key.add_argument("action", choices=["init", "rotate"])
    signer = commands.add_parser("sign", help="sign a bundle and write its verifier")
    signer.add_argument("bundle", help="the bundle, offserve-X.tar")
    signer.add_argument("--resign", action="store_true", help="replace an existing signature")
    args = parser.parse_args()
    cleanup: list[Path] = []

    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        inventory = tomllib.loads(INVENTORY.read_text())
        if args.command == "signing-key":
            return key_init(inventory) if args.action == "init" else key_rotate(inventory)
        bundle = Path(os.path.abspath(os.path.expanduser(args.bundle)))
        return sign(inventory, bundle, args.resign, cleanup)
    except Stop as stop:
        print(f"error: {stop}", file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("interrupted; the bundle and the key were not changed", file=sys.stderr)
        return 130
    finally:
        for path in cleanup:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
