#!/usr/bin/env python3
"""Builds the offline bundle (Phase 6 step 2). Run it through ./dev.sh:

    ./dev.sh bundle --version X.Y.Z [--out DIR] [--plan] [--no-trivy] [--allow-dirty]
    ./dev.sh bundle --fetch-wheels
    ./dev.sh bundle --fetch-cosign

The bundle is one plain tar file, offserve-X.Y.Z.tar (in ~/offserve-bundles unless --out),
holding one folder offserve-X.Y.Z/ with:

    images/images.tar.gz     every image of the stack, one `docker save`, gzip-compressed
    models/                  the model files and models.json (name, version, size, SHA-256)
    repo/                    every git-tracked file at the current commit (`git archive HEAD`)
    python/wheels/           the CLI's dependency wheels, checked against cli/uv.lock
    bin/platform             the CLI as a Python zip app: needs only python3 (3.12)
    trivy/                   the Trivy image and its database (left out with --no-trivy)
    bundle.json              what is in it: version, commit, images, models, sizes, dates
    MANIFEST                 the SHA-256 of every other file (`sha256sum -c MANIFEST`)

Everything that goes in is listed in bundle/inventory.toml; anything on this machine that differs
from it stops the build. The build never downloads anything and never pulls an image; only
--fetch-wheels and --fetch-cosign use the internet. Before packing, it refuses secrets,
certificates, reports, .env files, credentials, scratch files and private keys, and runs Trivy's
secret scan (offline) on the files and on every image. The bundle is written as
NAME.tar.partial and renamed when complete; a failure or Ctrl-C removes the partial file and the
staging folder. The bundle is signed afterwards, by ./dev.sh sign (bundle/sign.py).

Exit codes: 0 done; 1 the build failed (forbidden content, a secret, a command failed);
2 it did not start (bad arguments, something missing or different, uncommitted changes, too
little space). Standard library only (Python 3.11 or newer, for tomllib).

Test hooks: OFFSERVE_BUNDLE_CACHE (default ~/.cache/offserve-bundle) and
OFFSERVE_BUNDLE_FREE_BYTES (pretend this much space is free).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
import zipapp
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "bundle" / "inventory.toml"
# SemVer 2.0.0 (https://semver.org), the regular expression it recommends.
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
# Rough share of an image's size on disk that it keeps once saved and gzip-compressed; only used
# for the expected size (--plan and the free-space check); 0.22 measured on 2026-12-23 (5.9 GB of
# images gave a 1.24 GB archive). The real size is printed at the end.
IMAGE_RATIO = 0.22
SPARE_BYTES = 2_000_000_000
DB_WARN_DAYS = 7
OWN_LABEL = "offserve.git-commit"
FORBIDDEN_FOLDERS = {
    "secrets",
    "certs",
    "reports",
    ".offserve-test",
    ".venv",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    ".trivy-cache",
    ".offserve-signing",
}
# Built from two parts, so this file does not itself contain the marker it looks for.
PRIVATE_KEY = b"PRIVATE" + b" KEY-----"


class Stop(Exception):
    """Ends the build with an exit code and one message."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def human(size: float) -> str:
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr, flush=True)


def say(message: str) -> None:
    print(message, flush=True)


def run(args: list[str], what: str, **kwargs) -> subprocess.CompletedProcess:
    result = subprocess.run(args, capture_output=True, **kwargs)
    if result.returncode != 0:
        detail = (result.stderr or b"").decode(errors="replace").strip().splitlines()
        raise Stop(
            1, f"{what} failed: {detail[-1] if detail else 'exit ' + str(result.returncode)}"
        )
    return result


def git(*args: str) -> str:
    return run(["git", "-C", str(ROOT), *args], "git " + args[0]).stdout.decode().strip()


def inspect(ref: str) -> dict | None:
    result = subprocess.run(["docker", "image", "inspect", ref], capture_output=True)
    if result.returncode != 0:
        return None
    found = json.loads(result.stdout)
    return found[0] if found else None


# ---------------------------------------------------------------- the CLI's wheels


def runtime_wheels(lock_path: Path, project: str) -> list[dict]:
    """The wheels the project needs at run time (not its dev dependencies), from uv.lock."""
    lock = tomllib.loads(lock_path.read_text())
    packages = {p["name"]: p for p in lock.get("package", [])}
    if project not in packages:
        raise Stop(2, f"{project} is not in {lock_path}")
    needed, todo = set(), [project]
    while todo:
        for dep in packages[todo.pop()].get("dependencies", []):
            if dep["name"] not in needed:
                needed.add(dep["name"])
                todo.append(dep["name"])
    wheels = []
    for name in sorted(needed):
        package = packages[name]
        pure = [w for w in package.get("wheels", []) if w["url"].endswith("-none-any.whl")]
        if not pure:
            raise Stop(2, f"{name} {package['version']} has no pure-Python wheel in {lock_path}")
        wheel = pure[0]
        wheels.append(
            {
                "name": name,
                "version": package["version"],
                "url": wheel["url"],
                "file": wheel["url"].rsplit("/", 1)[-1],
                "sha256": wheel["hash"].removeprefix("sha256:"),
                "size": wheel.get("size", 0),
            }
        )
    return wheels


def cache_dir() -> Path:
    return Path(
        os.environ.get("OFFSERVE_BUNDLE_CACHE") or Path.home() / ".cache" / "offserve-bundle"
    )


def cosign_file(inventory: dict) -> Path:
    """Where the pinned cosign is kept: the cache folder, as cosign-VERSION."""
    return cache_dir() / f"cosign-{inventory['cosign']['version'].removeprefix('v')}"


def fetch_cosign(inventory: dict) -> int:
    """Step 3 rule 1: download the pinned cosign once; keep it only if its SHA-256 matches."""
    pin = inventory["cosign"]
    target = cosign_file(inventory)
    line = f"cosign {pin['version']} ({human(pin['size'])})"
    if target.exists() and sha256_file(target) == pin["sha256"]:
        say(f"{line}: already here, {target}")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".download")
    try:
        with urllib.request.urlopen(pin["url"], timeout=60) as answer, open(partial, "wb") as out:
            shutil.copyfileobj(answer, out)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        print(f"error: {line}: download failed: {exc}", file=sys.stderr)
        return 1
    if sha256_file(partial) != pin["sha256"]:
        partial.unlink()
        print(
            f"error: {line}: its SHA-256 does not match bundle/inventory.toml; not kept",
            file=sys.stderr,
        )
        return 1
    partial.chmod(0o755)
    partial.rename(target)
    say(f"{line}: downloaded, SHA-256 checked, {target}")
    return 0


def fetch_wheels(inventory: dict) -> int:
    """Rule 11: download each runtime wheel once; keep it only if its SHA-256 matches the lock."""
    wheels = runtime_wheels(ROOT / inventory["wheels"]["lock"], inventory["wheels"]["project"])
    folder = cache_dir() / "wheels"
    folder.mkdir(parents=True, exist_ok=True)
    failed = 0
    for wheel in wheels:
        target = folder / wheel["file"]
        line = f"{wheel['name']} {wheel['version']} {wheel['file']} {human(wheel['size'])}"
        if target.exists() and sha256_file(target) == wheel["sha256"]:
            say(f"{line}: already here")
            continue
        partial = target.with_name(target.name + ".download")
        try:
            with (
                urllib.request.urlopen(wheel["url"], timeout=60) as answer,
                open(partial, "wb") as out,
            ):
                shutil.copyfileobj(answer, out)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            print(f"error: {line}: download failed: {exc}", file=sys.stderr)
            failed += 1
            continue
        if sha256_file(partial) != wheel["sha256"]:
            partial.unlink()
            print(
                f"error: {line}: its SHA-256 does not match "
                f"{inventory['wheels']['lock']}; not kept",
                file=sys.stderr,
            )
            failed += 1
            continue
        partial.rename(target)
        say(f"{line}: downloaded, SHA-256 checked")
    if failed:
        return 1
    say(f"All {len(wheels)} wheels are in {folder}.")
    return 0


# ---------------------------------------------------------------- checks before building


def models_dir() -> Path:
    value = ""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("MODELS_DIR="):
                value = line.split("=", 1)[1].strip().strip("'\"")
    value = value or "$HOME/models"
    return Path(os.path.expanduser(os.path.expandvars(value)))


def repo_of(ref: str) -> str:
    name, _, tag = ref.rpartition(":")
    return name if name and "/" not in tag else ref


class Plan:
    """Everything the bundle will hold, checked against this machine (rules 5 to 12)."""

    def __init__(self, inventory: dict, version: str, with_trivy: bool, allow_dirty: bool):
        self.version = version
        self.with_trivy = with_trivy
        self.head = git("rev-parse", "HEAD")
        changed = [
            line
            for line in git("status", "--porcelain", "--untracked-files=no").splitlines()
            if line
        ]
        if changed and not allow_dirty:
            raise Stop(
                2,
                f"{len(changed)} tracked file(s) have uncommitted changes; commit them and "
                "run ./dev.sh up first (or --allow-dirty, for testing only)",
            )
        self.changed = len(changed)
        self.dirty = allow_dirty

        self.images = []  # third-party: ref, digest, id, size
        for item in inventory.get("image", []):
            self.images.append(self._third_party(item["ref"], item["digest"]))
        self.own = []  # ours: name, id, commit, size
        for item in inventory.get("own_image", []):
            found = inspect(f"{item['name']}:latest")
            if found is None:
                raise Stop(
                    2, f"{item['name']}:latest is not on this machine; run ./dev.sh up first"
                )
            commit = (found.get("Config") or {}).get("Labels", {}).get(OWN_LABEL) or ""
            if commit != self.head and not allow_dirty:
                where = f"commit {commit[:12]}" if commit else "an unknown commit"
                raise Stop(
                    2,
                    f"{item['name']}:latest was built from {where}, not the current commit "
                    f"{self.head[:12]}; commit your changes and run ./dev.sh up first",
                )
            self.own.append(
                {
                    "name": item["name"],
                    "id": found["Id"],
                    "commit": commit,
                    "size": found.get("Size", 0),
                }
            )
        self.excluded = [
            {"ref": e["ref"], "reason": e["reason"]} for e in inventory.get("excluded_image", [])
        ]

        trivy = inventory["trivy"]
        self.trivy_by_digest = f"{repo_of(trivy['image'])}@{trivy['digest']}"
        self.trivy_ref, self.trivy_digest = trivy["image"], trivy["digest"]
        found = inspect(self.trivy_by_digest)
        if found is None:  # needed for the secret scan even with --no-trivy
            raise Stop(
                2,
                "the Trivy image is not on this machine; run ./dev.sh scan --update-db once "
                "with internet",
            )
        self.trivy_id, self.trivy_size = found["Id"], found.get("Size", 0)
        self.trivy_volume = trivy["volume"]
        self.trivy_db_estimate = trivy.get("db_estimate_bytes", 0)
        self.db_updated = None
        if with_trivy:
            self.db_updated = self._db_date()

        self.models_dir = models_dir()
        self.models = []
        for item in inventory.get("model", []):
            path = self.models_dir / item["file"]
            label = f"model {item['name']}:{item['version']}"
            if not path.is_file():
                raise Stop(
                    2, f"{label}: {path} is not there (MODELS_DIR in .env is {self.models_dir})"
                )
            got = sha256_file(path)
            if path.stat().st_size != item["size"] or got != item["sha256"]:
                raise Stop(
                    2,
                    f"{label}: {path} has SHA-256 {got} and {path.stat().st_size} bytes; "
                    f"bundle/inventory.toml says {item['sha256']} and {item['size']} bytes",
                )
            self.models.append(
                {k: item[k] for k in ("name", "version", "file", "size", "sha256", "license")}
            )

        self.wheels = runtime_wheels(
            ROOT / inventory["wheels"]["lock"], inventory["wheels"]["project"]
        )
        for wheel in self.wheels:
            path = cache_dir() / "wheels" / wheel["file"]
            if not path.is_file() or sha256_file(path) != wheel["sha256"]:
                raise Stop(
                    2,
                    f"wheel {wheel['file']} is not in {path.parent} (or differs from "
                    f"{inventory['wheels']['lock']}); fetch the CLI's wheels once with "
                    "internet: ./dev.sh bundle --fetch-wheels",
                )
            wheel["path"] = path
        self.exceptions = inventory.get("secret_exception", [])
        self.repo_size = sum(
            int(line.split()[3])
            for line in git("ls-tree", "-r", "-l", "HEAD").splitlines()
            if line.split()[3].isdigit()
        )
        self.repo_files = len(git("ls-files").splitlines())

    def _third_party(self, ref: str, digest: str) -> dict:
        by_digest = f"{repo_of(ref)}@{digest}"
        found = inspect(by_digest)
        if found is None:
            tagged = inspect(ref)
            if tagged is not None:
                have = ", ".join(tagged.get("RepoDigests") or []) or "none"
                raise Stop(
                    2,
                    f"image {ref} on this machine has digest {have}; bundle/inventory.toml "
                    f"says {digest}",
                )
            raise Stop(
                2, f"image {ref} is not on this machine; get it with: docker pull {ref}@{digest}"
            )
        tagged = inspect(ref)
        if tagged is not None and tagged["Id"] != found["Id"]:
            raise Stop(
                2,
                f"image {ref} on this machine is not {digest}; bundle/inventory.toml says {digest}",
            )
        return {
            "ref": ref,
            "by_digest": by_digest,
            "digest": digest,
            "id": found["Id"],
            "size": found.get("Size", 0),
            "tagged": tagged is not None,
        }

    def _db_date(self) -> str:
        result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--pull",
                "never",
                "--network",
                "none",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "-v",
                f"{self.trivy_volume}:/cache:ro",
                "--entrypoint",
                "cat",
                self.trivy_by_digest,
                "/cache/db/metadata.json",
            ],
            capture_output=True,
        )
        try:
            updated = json.loads(result.stdout)["UpdatedAt"]
        except (ValueError, KeyError, TypeError):
            raise Stop(
                2,
                f"no Trivy database in the volume {self.trivy_volume}; run ./dev.sh scan "
                "--update-db once with internet, or leave it out with --no-trivy",
            ) from None
        when = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        age = (datetime.now(UTC) - when).days
        if age > DB_WARN_DAYS:
            warn(
                f"the Trivy database is {age} days old (updated {updated[:10]}); run ./dev.sh scan "
                "--update-db with internet to refresh it"
            )
        return updated

    def expected_size(self) -> int:
        images = sum(i["size"] for i in self.images) + sum(o["size"] for o in self.own)
        size = images * IMAGE_RATIO + sum(m["size"] for m in self.models)
        size += 2 * sum(w["size"] for w in self.wheels) + self.repo_size + 100_000
        if self.with_trivy:
            size += self.trivy_size * IMAGE_RATIO + self.trivy_db_estimate
        return int(size)

    def show(self, out: Path, free: int) -> None:
        say(
            f"Bundle offserve-{self.version} from commit {self.head[:12]}"
            + (" (--allow-dirty: for testing only)" if self.dirty else "")
        )
        say("Images (one archive, gzip):")
        for i in self.images:
            say(f"  {i['ref']}  {i['digest']}  {human(i['size'])} on disk")
        for o in self.own:
            say(
                f"  {o['name']}:latest -> {o['name']}:{self.version}  {o['id'][:19]}  "
                f"{human(o['size'])} on disk, built from commit {o['commit'][:12] or 'unknown'}"
            )
        for e in self.excluded:
            say(f"  left out: {e['ref']} ({e['reason']})")
        say(f"Models (from {self.models_dir}):")
        for m in self.models:
            say(f"  {m['name']}:{m['version']}  {m['file']}  {human(m['size'])}")
        say(f"Repo files (git HEAD): {self.repo_files} files, {human(self.repo_size)}")
        say(
            f"CLI: {len(self.wheels)} wheels, "
            f"{human(sum(w['size'] for w in self.wheels))}; bin/platform"
        )
        if self.with_trivy:
            say(
                f"Trivy: {self.trivy_ref}  {human(self.trivy_size)} on disk; database updated "
                f"{self.db_updated[:10]}"
            )
        else:
            say("Trivy: left out (--no-trivy)")
        say(f"Expected bundle size: about {human(self.expected_size())}")
        say(f"Free space at {out}: {human(free)}")
        if windows_c_free() is not None and not os.environ.get("OFFSERVE_BUNDLE_FREE_BYTES"):
            say("  (the smaller of the folder's disk and C:, where WSL's virtual disk grows)")


def windows_c_free() -> int | None:
    """Inside WSL, the free space on C:, where WSL's virtual disk (and Docker Desktop's) grows.
    The folder's own free space is the virtual disk's size limit, often far more than C: has."""
    if os.environ.get("WSL_DISTRO_NAME") and Path("/mnt/c").is_dir():
        try:
            return shutil.disk_usage("/mnt/c").free
        except OSError:
            return None
    return None


def free_space(out: Path) -> int:
    hook = os.environ.get("OFFSERVE_BUNDLE_FREE_BYTES", "")
    if hook:
        return int(hook)
    folder = out
    while not folder.exists():
        folder = folder.parent
    free = shutil.disk_usage(folder).free
    c_free = windows_c_free()
    return min(free, c_free) if c_free is not None else free


# ---------------------------------------------------------------- building


def forbidden_reason(rel: Path, path: Path) -> str | None:
    """Rule 14: why this staged file must not be in the bundle, or None."""
    for part in rel.parts[:-1]:
        if part in FORBIDDEN_FOLDERS:
            return f"inside a {part}/ folder"
    name = rel.name
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "a .env file"
    if name == "credentials.json":
        return "CLI credentials"
    for suffix, why in (
        (".pw", "a password file"),
        (".key", "a key file"),
        (".partial", "a partial file"),
    ):
        if name.endswith(suffix):
            return why
    if ".key.revoked-" in name:
        return "a revoked key file"
    with open(path, "rb") as file:
        tail = b""
        while chunk := file.read(1 << 20):
            if PRIVATE_KEY in tail + chunk:
                return "it contains a private key"
            tail = chunk[-len(PRIVATE_KEY) :]
    return None


def check_forbidden(top: Path) -> None:
    for path in sorted(top.rglob("*")):
        if path.is_file() or path.is_symlink():
            reason = forbidden_reason(path.relative_to(top), path) if path.is_file() else None
            if reason:
                raise Stop(
                    1,
                    f"forbidden in the bundle: {path.relative_to(top.parent)} ({reason}); "
                    "nothing was written",
                )


def trivy_args(plan: Plan, mount: Path) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "--pull",
        "never",
        "--network",
        "none",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--read-only",
        "--tmpfs",
        "/tmp",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "-e",
        "HOME=/tmp",
        "-v",
        f"{mount}:/scan:ro",
        plan.trivy_by_digest,
        "--cache-dir",
        "/tmp/trivy",
    ]


TRIVY_COMMON = [
    "--scanners",
    "secret",
    "--skip-db-update",
    "--skip-java-db-update",
    "--offline-scan",
    "--cache-backend",
    "memory",
    "--format",
    "json",
    "--quiet",
]


def findings(report: bytes) -> list[tuple[str, str, str]]:
    """(file, rule, title) of each secret in a Trivy JSON report; the secret itself is dropped."""
    found = []
    for result in json.loads(report or b"{}").get("Results") or []:
        for secret in result.get("Secrets") or []:
            found.append(
                (result.get("Target", "?"), secret.get("RuleID", "?"), secret.get("Title", ""))
            )
    return found


def scan_files(plan: Plan, staging: Path, name: str) -> None:
    """Rule 15: Trivy's secret scan over the staged files."""
    report = run(
        [*trivy_args(plan, staging), "fs", f"/scan/{name}", *TRIVY_COMMON],
        "the Trivy secret scan of the files",
    ).stdout
    for target, rule, title in findings(report):
        raise Stop(
            1,
            f"Trivy found a secret in the bundle's files: {target}: rule {rule} ({title}); "
            "the secret is not shown; nothing was written",
        )


def scan_image(plan: Plan, ref: str, by_digest: str, work: Path, used: list) -> None:
    """Rule 15: Trivy's secret scan of one image; only the inventory's exceptions may pass."""
    tar = work / "image.tar"
    run(["docker", "save", "-o", str(tar), ref], f"docker save {ref}")
    report = run(
        [*trivy_args(plan, work), "image", "--input", "/scan/image.tar", *TRIVY_COMMON],
        f"the Trivy secret scan of {ref}",
    ).stdout
    tar.unlink(missing_ok=True)
    for target, rule, title in findings(report):
        path = target if target.startswith("/") else "/" + target
        allowed = [e for e in plan.exceptions if e["image"] == ref and e["path"] == path]
        if not allowed:
            raise Stop(
                1,
                f"Trivy found a secret in image {ref}: {path}: rule {rule} ({title}); the "
                "secret is not shown; nothing was written",
            )
        got = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--pull",
                "never",
                "--network",
                "none",
                "--user",
                "0",
                "--entrypoint",
                "sha256sum",
                by_digest,
                path,
            ],
            capture_output=True,
        )
        digest = (
            got.stdout.decode().split()[0]
            if got.returncode == 0 and got.stdout.split()
            else "unreadable"
        )
        if digest != allowed[0]["sha256"]:
            raise Stop(
                1,
                f"{path} in image {ref} has SHA-256 {digest}, not the one bundle/inventory.toml "
                "allows; nothing was written",
            )
        exception = {k: allowed[0][k] for k in ("image", "path", "sha256", "reason")}
        if exception not in used:
            used.append(exception)


def save_gzip(refs: list[str], target: Path, what: str) -> None:
    """`docker save REFS | gzip` into TARGET, or a docker command's output through gzip."""
    pipe_into_gzip(["docker", "save", *refs], target, what)


def pipe_into_gzip(command: list[str], target: Path, what: str) -> None:
    with open(target, "wb") as out:
        source = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        packer = subprocess.Popen(["gzip", "-6", "-n", "-c"], stdin=source.stdout, stdout=out)
        source.stdout.close()
        try:
            packer.wait()
            error = source.stderr.read()
            source.wait()
        except BaseException:
            source.kill()
            packer.kill()
            raise
    if source.returncode != 0 or packer.returncode != 0:
        detail = error.decode(errors="replace").strip().splitlines()
        raise Stop(
            1, f"{what} failed: {detail[-1] if detail else 'exit ' + str(source.returncode)}"
        )


def build_cli(top: Path, plan: Plan, inventory: dict) -> None:
    """Rule 10: the wheels, and bin/platform (a zip app holding the CLI and its wheels)."""
    wheels = top / "python" / "wheels"
    wheels.mkdir(parents=True)
    for wheel in plan.wheels:
        shutil.copyfile(wheel["path"], wheels / wheel["file"])
        if sha256_file(wheels / wheel["file"]) != wheel["sha256"]:
            raise Stop(1, f"wheel {wheel['file']} changed while being copied")
    project = tomllib.loads((top / "repo" / "cli" / "pyproject.toml").read_text())
    entry = project["project"]["scripts"]["platform"]
    module, _, function = entry.partition(":")
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / "app"
        app.mkdir()
        for wheel in plan.wheels:
            with zipfile.ZipFile(wheels / wheel["file"]) as archive:
                archive.extractall(app)
        for data in app.glob("*.data"):  # a wheel's purelib/platlib files belong at the top
            for kind in ("purelib", "platlib"):
                if (data / kind).is_dir():
                    shutil.copytree(data / kind, app, dirs_exist_ok=True)
            shutil.rmtree(data)
        package = module.split(".")[0]
        shutil.copytree(
            top / "repo" / "cli" / "src" / package,
            app / package,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        (app / "__main__.py").write_text(
            f"import sys\n\nfrom {module} import {function}\n\nsys.exit({function}())\n"
        )
        (top / "bin").mkdir()
        zipapp.create_archive(app, top / "bin" / "platform", interpreter="/usr/bin/env python3")
    (top / "bin" / "platform").chmod(0o755)


def build(plan: Plan, inventory: dict, out: Path, name: str, cleanup: list) -> Path:
    target, partial = out / f"{name}.tar", out / f"{name}.tar.partial"
    staging = out / f".{name}.staging"
    out.mkdir(parents=True, exist_ok=True)
    staging.mkdir()
    cleanup.append(staging)
    top = staging / name
    top.mkdir()

    say("Copying the git-tracked files of the current commit...")
    (top / "repo").mkdir()
    archive = subprocess.Popen(
        ["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"], stdout=subprocess.PIPE
    )
    with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
        tar.extractall(top / "repo", filter="data")
    if archive.wait() != 0:
        raise Stop(1, "git archive failed")
    if plan.changed:
        warn(
            f"{plan.changed} tracked file(s) with uncommitted changes are packed as committed, "
            "without the changes"
        )

    say("Copying the models...")
    folder = top / "models"
    for model in plan.models:
        dest = folder / model["file"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plan.models_dir / model["file"], dest)
        if sha256_file(dest) != model["sha256"]:
            raise Stop(1, f"model {model['name']}:{model['version']} changed while being copied")
    (folder / "models.json").write_text(json.dumps(plan.models, indent=2) + "\n")

    say("Building the CLI (wheels and bin/platform)...")
    build_cli(top, plan, inventory)

    say("Checking for forbidden files and running Trivy's secret scan on the files...")
    check_forbidden(top)
    scan_files(plan, staging, name)

    work = Path(tempfile.mkdtemp(prefix=f".{name}.scan.", dir=out))
    cleanup.append(work)
    work.chmod(0o700)
    used: list = []
    for image in plan.images:
        if not image["tagged"]:
            run(["docker", "tag", image["by_digest"], image["ref"]], f"docker tag {image['ref']}")
    own_refs = []
    for own in plan.own:
        ref = f"{own['name']}:{plan.version}"
        run(["docker", "tag", f"{own['name']}:latest", ref], f"docker tag {ref}")
        own_refs.append(ref)
    to_scan = [(i["ref"], i["by_digest"]) for i in plan.images] + [(r, r) for r in own_refs]
    if plan.with_trivy:
        if inspect(plan.trivy_ref) is None:
            run(
                ["docker", "tag", plan.trivy_by_digest, plan.trivy_ref],
                f"docker tag {plan.trivy_ref}",
            )
        to_scan.append((plan.trivy_ref, plan.trivy_by_digest))
    for ref, by_digest in to_scan:
        say(f"Secret scan of {ref}...")
        scan_image(plan, ref, by_digest, work, used)

    say("Saving the images (one archive)...")
    (top / "images").mkdir()
    save_gzip(
        [i["ref"] for i in plan.images] + own_refs, top / "images" / "images.tar.gz", "docker save"
    )
    if plan.with_trivy:
        say("Saving Trivy and its database...")
        (top / "trivy").mkdir()
        save_gzip(
            [plan.trivy_ref], top / "trivy" / "trivy-image.tar.gz", f"docker save {plan.trivy_ref}"
        )
        pipe_into_gzip(
            [
                "docker",
                "run",
                "--rm",
                "--pull",
                "never",
                "--network",
                "none",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "-v",
                f"{plan.trivy_volume}:/cache:ro",
                "--entrypoint",
                "tar",
                plan.trivy_by_digest,
                "-C",
                "/cache",
                "-cf",
                "-",
                "db",
            ],
            top / "trivy" / "trivy-db.tar.gz",
            "copying the Trivy database",
        )
    check_forbidden(top)

    say("Writing bundle.json and MANIFEST...")
    files = {
        str(p.relative_to(top)): p.stat().st_size for p in sorted(top.rglob("*")) if p.is_file()
    }
    info = {
        "version": plan.version,
        "git_commit": plan.head,
        "dirty": plan.dirty,
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "images": [
            {
                "ref": i["ref"],
                "digest": i["digest"],
                "id": i["id"],
                "own": False,
                "archive": "images/images.tar.gz",
            }
            for i in plan.images
        ]
        + [
            {
                "ref": f"{o['name']}:{plan.version}",
                "id": o["id"],
                "own": True,
                "git_commit": o["commit"],
                "archive": "images/images.tar.gz",
            }
            for o in plan.own
        ],
        "excluded_images": plan.excluded,
        "models": plan.models,
        "wheels": [
            {k: w[k] for k in ("name", "version", "file", "sha256", "size")} for w in plan.wheels
        ],
        "trivy": {
            "included": plan.with_trivy,
            "image": plan.trivy_ref if plan.with_trivy else None,
            "digest": plan.trivy_digest if plan.with_trivy else None,
            "db_updated_at": plan.db_updated,
        },
        "secret_exceptions": used,
        "files": files,
    }
    (top / "bundle.json").write_text(json.dumps(info, indent=2) + "\n")
    lines = [f"{sha256_file(top / rel)}  {rel}\n" for rel in sorted([*files, "bundle.json"])]
    (top / "MANIFEST").write_text("".join(lines))

    say("Packing...")
    cleanup.append(partial)
    run(["tar", "-cf", str(partial), "-C", str(staging), name], "tar")
    partial.rename(target)
    cleanup.remove(partial)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(prog="./dev.sh bundle", description=__doc__.split("\n")[0])
    parser.add_argument("--version", help="the bundle's version, like 1.0.0 or 1.0.0-rc.1 (SemVer)")
    parser.add_argument("--out", help="the folder for the bundle (default: ~/offserve-bundles)")
    parser.add_argument(
        "--plan", action="store_true", help="show what would go in and its size; write nothing"
    )
    parser.add_argument(
        "--no-trivy", action="store_true", help="leave the Trivy image and database out"
    )
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="build despite uncommitted changes or images from another commit (testing only)",
    )
    parser.add_argument(
        "--fetch-wheels",
        action="store_true",
        help="download the CLI's wheels once (internet), checked against cli/uv.lock",
    )
    parser.add_argument(
        "--fetch-cosign",
        action="store_true",
        help="download cosign, the signing tool, once (internet), checked against its SHA-256",
    )
    args = parser.parse_args()
    cleanup: list[Path] = []

    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    # Ctrl-C always ends the build with a cleanup, even when it was started in the background
    # (a shell starts background commands with Ctrl-C ignored, and Python would keep that).
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        inventory = tomllib.loads(INVENTORY.read_text())
        if args.fetch_wheels:
            return fetch_wheels(inventory)
        if args.fetch_cosign:
            return fetch_cosign(inventory)
        if not args.version:
            raise Stop(2, "give --version X.Y.Z, for example 1.0.0 or 1.0.0-rc.1")
        if not SEMVER.match(args.version):
            raise Stop(
                2,
                f"--version {args.version!r} is not a version like 1.0.0 or 1.0.0-rc.1 "
                "(SemVer 2.0.0)",
            )
        out = Path(os.path.abspath(os.path.expanduser(args.out or "~/offserve-bundles")))
        name = f"offserve-{args.version}"
        target = out / f"{name}.tar"
        if target.exists():
            raise Stop(
                2, f"{target} already exists; remove it yourself or choose another --version"
            )
        for left in (out / f"{name}.tar.partial", out / f".{name}.staging"):
            if left.exists():
                raise Stop(2, f"{left} is left from an interrupted build; remove it first")
        if args.allow_dirty:
            warn('--allow-dirty: for testing only; bundle.json records "dirty": true')
        plan = Plan(inventory, args.version, not args.no_trivy, args.allow_dirty)
        free = free_space(out)
        plan.show(out, free)
        if args.plan:
            return 0
        need = 2 * plan.expected_size() + SPARE_BYTES
        if free < need:
            raise Stop(
                2,
                f"not enough free space at {out}: the build needs about {human(need)} (twice "
                f"the bundle plus {human(SPARE_BYTES)}); free: {human(free)}",
            )
        bundle = build(plan, inventory, out, name, cleanup)
        say(f"Bundle: {bundle}")
        say(f"Size: {human(bundle.stat().st_size)} ({bundle.stat().st_size} bytes)")
        say(f"SHA-256: {sha256_file(bundle)}")
        say(
            "Trivy database: "
            + (plan.db_updated[:10] if plan.db_updated else "left out (--no-trivy)")
        )
        say(f"Next: sign it with ./dev.sh sign {bundle}")
        return 0
    except Stop as stop:
        print(f"error: {stop}", file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("interrupted; nothing was written", file=sys.stderr)
        return 130
    finally:
        for path in reversed(cleanup):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
