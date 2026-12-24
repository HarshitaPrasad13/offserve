#!/usr/bin/env python3
"""The offserve installer (Phase 6 step 4): install, upgrade, roll back and uninstall offserve
from a verified offline bundle. Run it through install.sh; installing and upgrading always start
from the bundle's verifier, which hands over only a bundle that passed every check:

    bash offserve-X.verify.sh --install DIR [options] offserve-X.tar     install, or upgrade DIR
    DIR/deploy/install/install.sh rollback DIR [--admin NAME [--password-stdin]]
    DIR/deploy/install/install.sh uninstall DIR [--purge [--yes PROJECT]]

An install is one folder (DIR) holding the program files of its version, its own .env, secrets/,
certs/ (its own local CA), models/ and backups/, plus .offserve-install.json, which records the
project, ports, version and program files. Its Docker objects are its Compose project's
containers, networks and volumes, and its model containers, labelled offserve.install=PROJECT.
Images are shared: loading one never moves a tag that names another image, and nothing here ever
removes an image or pulls one. Nothing reaches the internet.

Exit codes: 0 done; 1 it failed after changes began (the message says what to run next); 2 it
did not start: bad arguments, or a check before any change failed, and nothing was changed.
Standard library only; any Python 3.8 or newer (the CLI it starts needs Python 3.12).
"""

from __future__ import annotations

import argparse
import getpass
import gzip
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

STATE = ".offserve-install.json"
PROJECT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SERVICES = ("gateway", "controlplane", "prometheus", "grafana")
DEFAULT_PORTS = {"gateway": 8000, "controlplane": 8080, "prometheus": 9090, "grafana": 3000}
DEFAULT_DEPLOY = "qwen3-0.6b-gguf:1"
SPARE_BYTES = 1_000_000_000
# What an upgrade or rollback never replaces: the install's own data and settings.
KEEP = {".env", "secrets", "certs", "models", "backups", "reports", STATE}
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)


class Stop(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def say(message: str) -> None:
    print(message, flush=True)


def now() -> str:
    # timezone.utc, not datetime.UTC: the site's python3 may be older than 3.11.
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: UP017


def version_key(version: str) -> tuple:
    """SemVer 2.0.0 precedence: a pre-release comes before its release.

    Numeric parts compare as numbers.
    """
    match = SEMVER.match(version)
    if not match:
        raise Stop(2, f"{version!r} is not a version like 1.0.0 or 1.0.0-rc.1")
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    if pre is None:
        return (*core, 1, ())
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return (*core, 0, parts)


def run(args: list, what: str, **kwargs) -> subprocess.CompletedProcess:
    """Run a command; a failure stops with its last error line."""
    kwargs.setdefault("capture_output", True)
    kwargs.setdefault("text", True)
    result = subprocess.run([str(a) for a in args], **kwargs)
    if result.returncode != 0:
        lines = (
            (result.stderr or result.stdout or "").strip().splitlines()
            if kwargs.get("text")
            else []
        )
        raise Stop(1, f"{what} failed: {lines[-1] if lines else 'exit ' + str(result.returncode)}")
    return result


def ask(args: list) -> tuple[int, str]:
    """A question to docker: (exit code, output); never fails."""
    try:
        result = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    except OSError:
        return 127, ""
    return result.returncode, result.stdout.strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------- the bundle and the install


class Bundle:
    """The verified, unpacked bundle the verifier hands over."""

    def __init__(self, folder: Path):
        self.folder = folder
        try:
            self.info = json.loads((folder / "bundle.json").read_text())
            self.models = json.loads((folder / "models" / "models.json").read_text())
        except (OSError, ValueError) as exc:
            raise Stop(2, f"{folder} is not an unpacked offserve bundle ({exc})") from None
        self.version = self.info["version"]
        version_key(self.version)
        self.images = [(i["ref"], i["id"]) for i in self.info["images"]]
        trivy = self.info.get("trivy") or {}
        self.trivy = trivy.get("image") if trivy.get("included") else None
        if self.trivy:
            self.images.append((self.trivy, trivy["digest"]))
        self.db_date = (trivy.get("db_updated_at") or "")[:10]

    def refs(self) -> set:
        return {f"{m['name']}:{m['version']}" for m in self.models}

    def program_files(self) -> list:
        """The program files, relative to the install folder: the repo, and bin/platform."""
        repo = self.folder / "repo"
        files = sorted(str(p.relative_to(repo)) for p in repo.rglob("*") if p.is_file())
        return files + ["bin/platform"]

    def source(self, rel: str) -> Path:
        return (
            self.folder / "bin" / "platform"
            if rel == "bin/platform"
            else self.folder / "repo" / rel
        )


class Install:
    def __init__(self, folder: Path):
        self.folder = folder
        self.state_file = folder / STATE

    def exists(self) -> bool:
        return self.state_file.is_file()

    def load(self) -> dict:
        if not self.exists():
            raise Stop(
                2,
                f"{self.folder} is not an offserve install (no {STATE}); only folders made by "
                "the installer can be upgraded, rolled back or uninstalled",
            )
        return json.loads(self.state_file.read_text())

    def save(self, state: dict) -> None:
        partial = self.state_file.with_name(STATE + ".partial")
        partial.write_text(json.dumps(state, indent=2) + "\n")
        partial.replace(self.state_file)

    def compose(self, state: dict, *args: str) -> list:
        return [
            "docker",
            "compose",
            "-p",
            state["project"],
            "-f",
            self.folder / "deploy" / "compose" / "compose.yaml",
            "--env-file",
            self.folder / ".env",
            *args,
        ]

    def dev(self, *args: str, what: str) -> None:
        """./dev.sh in the install folder, its output shown as it comes, without the
        developer setup text after `up` (the installer prints its own)."""
        result = subprocess.run(
            [str(self.folder / "dev.sh"), *args],
            cwd=self.folder,
            env={**os.environ, "OFFSERVE_QUIET_UP": "1"},
        )
        if result.returncode != 0:
            raise Stop(1, f"{what} failed (./dev.sh {' '.join(args)} exited {result.returncode})")


def compose_env() -> dict:
    # Compose needs DOCKER_GID to read the file; it matters only to `up` (dev.sh finds it).
    return {**os.environ, "DOCKER_GID": os.environ.get("DOCKER_GID", "0")}


# ---------------------------------------------------------------- checks (nothing changes)


def check_docker() -> None:
    code, _ = ask(["docker", "version", "--format", "{{.Server.Version}}"])
    if code != 0:
        raise Stop(
            2, "Docker is not running here, or this user may not use it (docker version failed)"
        )
    # "Compose v2" is the docker compose plugin, version 2 or newer (v5 exists); v1 was
    # the separate docker-compose program.
    code, out = ask(["docker", "compose", "version"])
    major = re.search(r"version v?(\d+)\.", out)
    if code != 0 or not major or int(major.group(1)) < 2:
        raise Stop(2, "Docker Compose v2 or newer is needed (docker compose version failed)")


def check_project_free(project: str) -> None:
    used = []
    for label in (f"com.docker.compose.project={project}", f"offserve.install={project}"):
        if ask(["docker", "ps", "-a", "-q", "--filter", f"label={label}"])[1]:
            used.append("containers")
    for kind in ("volume", "network"):
        _, out = ask(["docker", kind, "ls", "--format", "{{.Name}}"])
        if any(name.startswith(f"{project}_") for name in out.splitlines()):
            used.append(f"{kind}s")
    if used:
        raise Stop(
            2,
            f"project {project} is in use on this machine ({', '.join(sorted(set(used)))}); "
            "choose another --project",
        )


def check_ports(ports: dict, listen: str | None) -> None:
    _, out = ask(["docker", "ps", "--format", "{{.Ports}}"])
    published = {int(p) for p in re.findall(r":(\d+)->", out)}
    for service in SERVICES:
        port = ports[service]
        if port in published:
            raise Stop(2, f"port {port} ({service}) is already published by a Docker container")
        address = (listen or "0.0.0.0") if service == "gateway" else "127.0.0.1"
        with socket.socket() as probe:
            # As servers (and Docker) do: a port whose old connections are still closing is
            # free; a port another program listens on still fails.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((address, port))
            except OSError:
                raise Stop(2, f"port {port} ({service}) is in use on this machine") from None


def find_python(given: str | None) -> str:
    """A Python 3.12 for the CLI (bin/platform)."""
    candidates = [given] if given else ["python3.12", "python3"]
    for candidate in candidates:
        path = shutil.which(candidate) if candidate and "/" not in candidate else candidate
        if not path:
            continue
        code, out = ask([path, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])
        if code == 0 and out.strip() == "3.12":
            return str(Path(path).absolute())
    raise Stop(
        2,
        "the CLI needs Python 3.12: none found ("
        + (given or "python3.12 or python3")
        + "); install python3.12, or give one with --python PATH",
    )


def check_images(bundle: Bundle) -> None:
    """Rule 10: a tag here that names another image stops everything before loading."""
    clashes = []
    for ref, image_id in bundle.images:
        code, here = ask(["docker", "image", "inspect", "--format", "{{.Id}}", ref])
        if code == 0 and here and here != image_id:
            clashes.append(f"{ref} (here: {here[:19]}, bundle: {image_id[:19]})")
    if clashes:
        raise Stop(
            2,
            "these image tags already name other images on this machine: "
            + "; ".join(clashes)
            + "; nothing was loaded. Rename or remove those tags yourself, then try again",
        )


def check_space(folder: Path, need: int) -> None:
    probe = folder
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < need + SPARE_BYTES:
        raise Stop(
            2,
            f"not enough free space at {probe}: needs about {(need + SPARE_BYTES) / 1e9:.1f} GB, "
            f"free: {free / 1e9:.1f} GB",
        )


def https_ok(url: str, ca: Path) -> bool:
    try:
        context = ssl.create_default_context(cafile=str(ca))
        with urllib.request.urlopen(url, timeout=5, context=context) as answer:
            return 200 <= answer.status < 300
    except (OSError, ValueError, ssl.SSLError):
        return False


def health(folder: Path, ports: dict) -> list:
    """The services that do not answer as healthy."""
    ca = folder / "certs" / "ca.crt"
    urls = {
        "gateway": f"https://localhost:{ports['gateway']}/healthz",
        "controlplane": f"https://127.0.0.1:{ports['controlplane']}/healthz",
        "prometheus": f"https://127.0.0.1:{ports['prometheus']}/-/ready",
        "grafana": f"https://127.0.0.1:{ports['grafana']}/api/health",
    }
    return [name for name, url in urls.items() if not https_ok(url, ca)]


def read_password(args, *, new: bool) -> str:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
        if not password:
            raise Stop(2, "--password-stdin: no password on stdin")
        return password
    if not sys.stdin.isatty():
        raise Stop(2, "no terminal to ask for the password; use --admin NAME --password-stdin")
    password = getpass.getpass(f"Password for {args.admin}: ")
    if new and getpass.getpass("Again: ") != password:
        raise Stop(2, "the two passwords are different")
    return password


def admin_name(args, purpose: str) -> None:
    if args.admin:
        return
    if args.password_stdin or not sys.stdin.isatty():
        raise Stop(2, f"give --admin NAME ({purpose})")
    args.admin = input(f"Username of {purpose}: ").strip()
    if not args.admin:
        raise Stop(2, "no username given")


# ---------------------------------------------------------------- the CLI, as the admin


class Cli:
    """The install's own CLI (bin/platform), logged in with a temporary config folder that is
    deleted afterwards, so no login of yours is touched or left behind."""

    def __init__(self, folder: Path, python: str, port: int):
        self.config = Path(tempfile.mkdtemp(prefix="offserve-install-cli."))
        self.env = {
            **os.environ,
            "PLATFORM_URL": f"https://127.0.0.1:{port}",
            "PLATFORM_CA_FILE": str(folder / "certs" / "ca.crt"),
            "XDG_CONFIG_HOME": str(self.config),
        }
        self.command = [python, str(folder / "bin" / "platform")]
        self.logged_in = False

    def __call__(self, *args: str, what: str, password: str | None = None) -> str:
        result = run(
            [*self.command, *args],
            what,
            env=self.env,
            input=(password + "\n") if password is not None else None,
        )
        return result.stdout

    def rows(self, *args: str) -> int:
        lines = [
            line for line in self(*args, what=f"platform {' '.join(args)}").splitlines() if line
        ]
        return max(len(lines) - 1, 0)

    def login(self, name: str, password: str) -> None:
        self("login", name, "--password-stdin", what=f"logging in as {name}", password=password)
        self.logged_in = True

    def audit(self) -> int:
        """Rule 18/22: the audit chain is intact; returns how many entries it has."""
        out = self("audit", "verify", what="platform audit verify")
        match = re.search(r"ok: (\d+) entries", out)
        if not match:
            raise Stop(1, f"platform audit verify: {out.strip()}")
        return int(match.group(1))

    def counts(self) -> dict:
        return {
            "users": self.rows("users", "list"),
            "teams": self.rows("teams", "list"),
            "keys": self.rows("keys", "list"),
            "models": self.rows("model", "list"),
            "audit entries": self.audit(),
        }

    def ready(self) -> set:
        out = self("status", what="platform status")
        return {
            f"{cols[0]}:{cols[1]}"
            for cols in (line.split() for line in out.splitlines()[1:])
            if len(cols) >= 4 and cols[3] == "ready"
        }

    def close(self) -> None:
        if self.logged_in:
            subprocess.run([*self.command, "logout"], env=self.env, capture_output=True)
        shutil.rmtree(self.config, ignore_errors=True)


# ---------------------------------------------------------------- the changes


def copy_program(bundle: Bundle, folder: Path) -> list:
    files = bundle.program_files()
    for rel in files:
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        source = bundle.source(rel)
        shutil.copyfile(source, target)
        # Programs 755, everything else 644, whatever modes the unpacked copy had.
        target.chmod(0o755 if source.stat().st_mode & 0o100 else 0o644)
    (folder / "bin" / "platform").chmod(0o755)
    return files


def remove_program(folder: Path, files: list) -> None:
    folders = set()
    for rel in files:
        if rel.split("/")[0] in KEEP:
            continue
        path = folder / rel
        if path.is_file() or path.is_symlink():
            path.unlink()
        folders.update(path.parents)
    for path in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        if path != folder and folder in path.parents and path.is_dir() and not any(path.iterdir()):
            path.rmdir()


def copy_models(bundle: Bundle, folder: Path) -> None:
    for model in bundle.models:
        source = bundle.folder / "models" / model["file"]
        target = folder / "models" / model["file"]
        if target.exists():
            if sha256_file(target) != model["sha256"]:
                raise Stop(1, f"{target} differs from the bundle's {model['file']}; not replaced")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        shutil.copyfile(source, partial)
        if sha256_file(partial) != model["sha256"]:
            partial.unlink()
            raise Stop(1, f"{model['file']}: its SHA-256 does not match models.json")
        partial.chmod(0o644)
        partial.rename(target)


def load_images(bundle: Bundle) -> None:
    """Rule 10: load, then check that every tag names exactly the bundle's image."""
    run(["docker", "load", "-i", bundle.folder / "images" / "images.tar.gz"], "docker load")
    if bundle.trivy:
        run(
            ["docker", "load", "-i", bundle.folder / "trivy" / "trivy-image.tar.gz"],
            "docker load (Trivy)",
        )
    for ref, image_id in bundle.images:
        _, here = ask(["docker", "image", "inspect", "--format", "{{.Id}}", ref])
        if here != image_id:
            raise Stop(
                1, f"after loading, {ref} is {here or 'missing'}, not the bundle's {image_id}"
            )


def load_trivy_db(bundle: Bundle, project: str) -> None:
    """Rule 12: the scanner's database into the volume PROJECT_trivy-cache."""
    if not bundle.trivy:
        say("Trivy database: not included in this bundle (built with --no-trivy)")
        return
    volume = f"{project}_trivy-cache"
    run(
        ["docker", "volume", "create", "--label", f"offserve.install={project}", volume],
        "docker volume create",
    )
    base = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--pull",
        "never",
        "--network",
        "none",
        "-v",
        f"{volume}:/cache",
    ]
    unpack = subprocess.Popen(
        [*base, "--entrypoint", "tar", bundle.trivy, "-xf", "-", "-C", "/cache"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    with gzip.open(bundle.folder / "trivy" / "trivy-db.tar.gz", "rb") as db:
        shutil.copyfileobj(db, unpack.stdin)
    unpack.stdin.close()
    if unpack.wait() != 0:
        raise Stop(1, "unpacking the Trivy database failed")
    run(
        [*base, "--entrypoint", "chmod", bundle.trivy, "-R", "a+rX", "/cache"],
        "making the Trivy database readable",
    )
    say(f"Trivy database: {bundle.db_date}")


def write_env(folder: Path, state: dict) -> None:
    ports, listen = state["ports"], state.get("listen")
    lines = [
        "# Written by the offserve installer (Phase 6 step 4). Settings only: the secrets are",
        "# files in secrets/. Upgrades change only OFFSERVE_VERSION.",
        f"COMPOSE_PROJECT_NAME={state['project']}",
        f"OFFSERVE_VERSION={state['version']}",
        f"MODELS_DIR={folder / 'models'}",
        f"GATEWAY_PORT={ports['gateway']}",
        *([f"GATEWAY_LISTEN={listen}"] if listen else []),
        f"CONTROLPLANE_PORT={ports['controlplane']}",
        f"PROMETHEUS_PORT={ports['prometheus']}",
        f"GRAFANA_PORT={ports['grafana']}",
        f'OFFSERVE_CLI="{state["python"]} {folder / "bin" / "platform"}"',
    ]
    # The settings a site may change, all commented out (Phase 7, ".env settings" rule 8).
    template = folder / "deploy" / "settings.env.example"
    if template.is_file():
        lines += ["", *template.read_text().splitlines()]
    env = folder / ".env"
    env.write_text("\n".join(lines) + "\n")
    env.chmod(0o600)


def set_env_version(folder: Path, version: str) -> None:
    env = folder / ".env"
    lines = env.read_text().splitlines()
    lines = [
        f"OFFSERVE_VERSION={version}" if line.startswith("OFFSERVE_VERSION=") else line
        for line in lines
    ]
    env.write_text("\n".join(lines) + "\n")


def ready_minutes() -> float:
    """How long an upgrade or a rollback waits for models: 10 minutes. OFFSERVE_READY_MINUTES
    changes it; it is meant for tests."""
    try:
        return float(os.environ.get("OFFSERVE_READY_MINUTES", "10"))
    except ValueError:
        return 10.0


def wait_ready(cli: Cli, refs: set) -> set:
    """The refs still not ready after waiting (rules 22 and 23)."""
    deadline = time.monotonic() + ready_minutes() * 60
    while True:
        missing = refs - cli.ready()
        if not missing or time.monotonic() > deadline:
            return missing
        time.sleep(5)


# ---------------------------------------------------------------- install and upgrade


def parse_ports(args, defaults: dict) -> dict:
    ports = {s: getattr(args, f"{s}_port") or defaults[s] for s in SERVICES}
    for service, port in ports.items():
        if not 1 <= port <= 65535:
            raise Stop(2, f"--{service}-port {port}: not a port number")
    if len(set(ports.values())) != len(ports):
        raise Stop(2, f"two services cannot share one port ({ports})")
    return ports


def install_or_upgrade(args) -> int:
    folder = Path(os.path.abspath(os.path.expanduser(args.dir)))
    if args.password_stdin and not args.admin:
        raise Stop(2, "--password-stdin needs --admin NAME")
    if args.deploy and args.no_deploy:
        raise Stop(2, "give --deploy or --no-deploy, not both")
    bundle = Bundle(Path(args.bundle))
    if Install(folder).exists():
        return upgrade(args, bundle, Install(folder))
    if folder.exists() and any(folder.iterdir()):
        raise Stop(
            2,
            f"{folder} is not empty and is not an offserve install; choose an empty or new folder",
        )
    return install(args, bundle, folder)


def install(args, bundle: Bundle, folder: Path) -> int:
    project = args.project or "offserve"
    if not PROJECT_NAME.match(project):
        raise Stop(
            2, f"--project {project!r}: a project name is lower-case letters, digits, - and _"
        )
    ports = parse_ports(args, DEFAULT_PORTS)
    if args.listen:
        try:
            ipaddress.ip_address(args.listen)
        except ValueError:
            raise Stop(2, f"--listen {args.listen!r}: not an IP address") from None
    deploy = None if args.no_deploy else (args.deploy or DEFAULT_DEPLOY)
    if deploy and deploy not in bundle.refs():
        raise Stop(
            2, f"--deploy {deploy}: not in the bundle (it has {', '.join(sorted(bundle.refs()))})"
        )
    check_docker()
    check_project_free(project)
    check_ports(ports, args.listen)
    python = find_python(args.python)
    check_images(bundle)
    check_space(folder, sum(m["size"] for m in bundle.models))
    admin_name(args, "the first admin")
    password = read_password(args, new=True)

    state = {
        "project": project,
        "version": bundle.version,
        "ports": ports,
        "listen": args.listen,
        "python": python,
        "status": "installing",
        "images": [ref for ref, _ in bundle.images],
        "program_files": [],
        "history": [],
    }
    inst = Install(folder)
    step = "making the install folder"
    cli = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        inst.save(state)
        step = "copying the program files"
        say(f"Installing offserve {bundle.version} in {folder} (project {project})...")
        state["program_files"] = copy_program(bundle, folder)
        inst.save(state)
        step = "copying the models"
        say("Copying the models (SHA-256 checked)...")
        copy_models(bundle, folder)
        step = "making secrets/, the local CA and certs/"
        run([folder / "dev.sh", "init"], "./dev.sh init", cwd=folder)
        write_env(folder, state)
        step = "loading the images"
        say("Loading the images (nothing is downloaded)...")
        load_images(bundle)
        step = "loading the Trivy database"
        load_trivy_db(bundle, project)
        step = "starting the stack"
        inst.dev("up", "--no-build", what="starting the stack")
        step = "creating the first admin"
        cli = Cli(folder, python, ports["controlplane"])
        cli(
            "admin",
            "init",
            args.admin,
            "--password-stdin",
            "--admin-token-file",
            str(folder / "secrets" / "admin_token"),
            what="creating the first admin",
            password=password,
        )
        cli.login(args.admin, password)
        step = "registering the models"
        for model in bundle.models:
            cli(
                "model",
                "add",
                model["file"],
                "--name",
                model["name"],
                "--version",
                str(model["version"]),
                "--license",
                model.get("license", "unknown"),
                what=f"registering {model['name']}:{model['version']}",
            )
        if deploy:
            step = f"deploying {deploy}"
            say(f"Deploying {deploy} (waiting until it is ready)...")
            cli("deploy", deploy, "--wait", "--timeout", "15m", what=f"deploying {deploy}")
        state["status"] = "installed"
        state["installed_at"] = now()
        state["history"].append({"action": "install", "version": bundle.version, "at": now()})
        inst.save(state)
    except Stop as stop:
        raise Stop(
            1,
            f"the install failed while {step}: {stop}. To remove what was made: "
            f"{folder}/deploy/install/install.sh uninstall {folder} --purge",
        ) from None
    finally:
        if cli:
            cli.close()
    print_setup(folder, state, args.admin, deploy)
    return 0


def print_setup(folder: Path, state: dict, admin: str, deploy: str | None) -> None:
    ports, python = state["ports"], state["python"]
    gateway = f"https://localhost:{ports['gateway']}/v1"
    if state.get("listen"):
        gateway += f" (listening on {state['listen']} only)"
    cp = f"https://127.0.0.1:{ports['controlplane']}"
    say(
        f"""
Installed offserve {state["version"]} in {folder} (project {state["project"]}).
  Gateway (OpenAI API): {gateway}
  Control plane:        {cp}
  Prometheus:           https://127.0.0.1:{ports["prometheus"]} (this machine only)
  Grafana:              https://127.0.0.1:{ports["grafana"]} (this machine only; user admin,
                        password: cat {folder}/secrets/grafana_admin_password)
  Local CA to trust:    {folder}/certs/ca.crt
  Deployed model:       {deploy or "none (--no-deploy)"}

Use the CLI as {admin}:
  export PLATFORM_URL={cp} PLATFORM_CA_FILE={folder}/certs/ca.crt
  alias platform='{python} {folder}/bin/platform'
  platform login {admin}

Create a team and an API key for it:
  platform teams create demo
  platform keys create --team demo

Day to day: cd {folder} && ./dev.sh down | up | logs | certs | scan (it never builds or downloads)
Upgrade:    bash offserve-NEW.verify.sh --install {folder} offserve-NEW.tar
Uninstall:  {folder}/deploy/install/install.sh uninstall {folder} [--purge]"""
    )


def upgrade(args, bundle: Bundle, inst: Install) -> int:
    state = inst.load()
    folder = inst.folder
    if state.get("status") == "installing":
        raise Stop(
            2,
            f"the install in {folder} never finished; remove it: "
            f"install.sh uninstall {folder} --purge",
        )
    if args.project and args.project != state["project"]:
        raise Stop(
            2,
            f"{folder} is install {state['project']}; "
            f"an upgrade keeps its project (not {args.project})",
        )
    asked = {s: getattr(args, f"{s}_port") for s in SERVICES}
    if any(p and p != state["ports"][s] for s, p in asked.items()) or (
        args.listen and args.listen != state.get("listen")
    ):
        raise Stop(2, f"an upgrade keeps the install's ports and address ({state['ports']})")
    if args.deploy or args.no_deploy:
        raise Stop(2, "--deploy and --no-deploy are for a new install; deploy with the CLI")
    old, new = state["version"], bundle.version
    if version_key(new) == version_key(old):
        raise Stop(2, f"offserve {old} is already installed in {folder}")
    if version_key(new) < version_key(old):
        raise Stop(
            2,
            f"{new} is older than the installed {old}; an upgrade only goes forward (see rollback)",
        )
    check_docker()
    python = find_python(args.python or state["python"])
    check_images(bundle)
    down = health(folder, state["ports"])
    if down:
        raise Stop(
            2,
            f"the install in {folder} is not running and healthy "
            f"({', '.join(down)} not answering); "
            f"start it first: cd {folder} && ./dev.sh up",
        )
    check_space(folder, sum(m["size"] for m in bundle.models))
    admin_name(args, "an admin")
    password = read_password(args, new=False)

    cli = Cli(folder, python, state["ports"]["controlplane"])
    try:
        cli.login(args.admin, password)
        before = cli.counts()
        running = cli.ready()
    except Stop as stop:
        raise Stop(2, f"before the upgrade: {stop}; nothing was changed") from None
    finally:
        cli.close()
    ready = ", ".join(sorted(running)) or "none"
    say(f"Before: {', '.join(f'{v} {k}' for k, v in before.items())}; ready: {ready}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")  # noqa: UP017 (Python < 3.11)
    backup = folder / "backups" / f"{old}-{stamp}"
    step = "backing up"
    try:
        say(f"Backing up the database and the program files to {backup}...")
        make_backup(inst, state, backup)
        state.update(
            previous_version=old,
            last_backup=str(backup),
            upgrading_to=new,
            ready_before=sorted(running),
        )
        inst.save(state)
        step = "loading the images"
        load_images(bundle)
        load_trivy_db(bundle, state["project"])
        step = "copying the models"
        copy_models(bundle, folder)
        # Stop first: running containers (Prometheus, Grafana) hold the old program files'
        # folders, which are about to be deleted; deployed models start again by themselves.
        step = "stopping the old version"
        inst.dev("down", what="stopping the old version")
        step = "replacing the program files"
        remove_program(folder, state["program_files"])
        state["program_files"] = copy_program(bundle, folder)
        set_env_version(folder, new)
        state.update(version=new, python=python, images=[ref for ref, _ in bundle.images])
        state.pop("upgrading_to", None)
        inst.save(state)
        step = "starting the new version"
        inst.dev("up", "--no-build", what="starting the new version")
        step = "checking the upgrade"
        after_checks(inst, state, python, args.admin, password, before, running)
    except Stop as stop:
        raise Stop(
            1,
            f"the upgrade to {new} failed while {step}: {stop}. Backup: {backup}. To go back to "
            f"{old}: {folder}/deploy/install/install.sh rollback {folder}",
        ) from None
    state["history"].append(
        {"action": "upgrade", "from": old, "to": new, "at": now(), "backup": str(backup)}
    )
    inst.save(state)
    say(f"Upgraded offserve {old} -> {new} in {folder} (project {state['project']}); data kept.")
    return 0


def make_backup(inst: Install, state: dict, backup: Path) -> None:
    """Rule 19: the database (pg_dump) and the old program files, readable only by you."""
    (inst.folder / "backups").mkdir(mode=0o700, exist_ok=True)
    backup.mkdir(mode=0o700)
    dump = backup / "db.dump"
    with open(dump, "wb") as out:
        os.chmod(dump, 0o600)
        result = subprocess.run(
            [
                str(a)
                for a in inst.compose(
                    state, "exec", "-T", "postgres", "pg_dump", "-U", "offserve", "-Fc", "offserve"
                )
            ],
            stdout=out,
            stderr=subprocess.PIPE,
            env=compose_env(),
        )
    if result.returncode != 0 or dump.stat().st_size == 0:
        raise Stop(1, f"pg_dump failed: {result.stderr.decode(errors='replace').strip()[-200:]}")
    program = backup / "program.tar"
    with tarfile.open(program, "w") as tar:
        for rel in state["program_files"]:
            if (inst.folder / rel).exists():
                tar.add(inst.folder / rel, arcname=rel, recursive=False)
    program.chmod(0o600)
    for name in (".env", STATE):
        shutil.copy2(inst.folder / name, backup / name)
        (backup / name).chmod(0o600)


def after_checks(
    inst: Install, state: dict, python: str, admin: str, password: str, before: dict, running: set
) -> None:
    """Rule 22: healthy, login, the whole audit chain, nothing fewer, the same models ready."""
    down = health(inst.folder, state["ports"])
    if down:
        raise Stop(1, f"not healthy: {', '.join(down)}")
    cli = Cli(inst.folder, python, state["ports"]["controlplane"])
    try:
        cli.login(admin, password)
        after = cli.counts()
        fewer = [f"{k} {before[k]} -> {after[k]}" for k in before if after[k] < before[k]]
        if fewer:
            raise Stop(1, f"fewer than before: {', '.join(fewer)}")
        missing = wait_ready(cli, running)
        if missing:
            raise Stop(1, f"not ready again: {', '.join(sorted(missing))}")
    finally:
        cli.close()
    counts = ", ".join(f"{v} {k}" for k, v in after.items())
    ready = ", ".join(sorted(running)) or "none"
    say(f"After: {counts}; audit chain intact; ready again: {ready}")


# ---------------------------------------------------------------- rollback and uninstall


def rollback(args) -> int:
    """Rule 23: back to the version before the last upgrade, with its database."""
    inst = Install(Path(os.path.abspath(os.path.expanduser(args.dir))))
    state = inst.load()
    backup = Path(state.get("last_backup") or "/nonexistent")
    if not state.get("previous_version") or not (backup / "db.dump").is_file():
        raise Stop(2, f"no earlier upgrade to undo in {inst.folder} (no backup recorded)")
    if args.password_stdin and not args.admin:
        raise Stop(2, "--password-stdin needs --admin NAME")
    check_docker()
    password = read_password(args, new=False) if args.admin else None
    old, current = state["previous_version"], state["version"]
    folder = inst.folder
    try:
        say(f"Rolling back {folder} from {current} to {old}, with the database from {backup}...")
        inst.dev("down", what="stopping the stack")
        remove_program(folder, state["program_files"])
        with tarfile.open(backup / "program.tar") as tar:
            for member in tar.getmembers():
                if (
                    member.name.startswith("/")
                    or ".." in member.name.split("/")
                    or not (member.isfile() or member.isdir())
                ):
                    raise Stop(1, f"{backup}/program.tar holds an unsafe path: {member.name}")
            tar.extractall(folder)
        shutil.copy2(backup / ".env", folder / ".env")
        restored = json.loads((backup / STATE).read_text())
        run(
            inst.compose(restored, "up", "-d", "--no-build", "--pull", "never", "postgres"),
            "starting the database",
            env=compose_env(),
        )
        for _ in range(60):
            if (
                ask(
                    inst.compose(restored, "exec", "-T", "postgres", "pg_isready", "-U", "offserve")
                )[0]
                == 0
            ):
                break
            time.sleep(2)
        with open(backup / "db.dump", "rb") as dump:
            result = subprocess.run(
                [
                    str(a)
                    for a in inst.compose(
                        restored,
                        "exec",
                        "-T",
                        "postgres",
                        "pg_restore",
                        "-U",
                        "offserve",
                        "-d",
                        "offserve",
                        "--clean",
                        "--if-exists",
                        "--single-transaction",
                    )
                ],
                stdin=dump,
                capture_output=True,
                env=compose_env(),
            )
        if result.returncode != 0:
            raise Stop(
                1, f"pg_restore failed: {result.stderr.decode(errors='replace').strip()[-300:]}"
            )
        restored["history"] = state["history"] + [
            {"action": "rollback", "from": current, "to": old, "at": now(), "backup": str(backup)}
        ]
        restored.pop("last_backup", None)
        restored.pop("previous_version", None)
        inst.save(restored)
        inst.dev("up", "--no-build", what=f"starting {old}")
        down = health(folder, restored["ports"])
        if down:
            raise Stop(1, f"not healthy after the rollback: {', '.join(down)}")
        if password is not None:
            cli = Cli(folder, restored["python"], restored["ports"]["controlplane"])
            wanted = set(state.get("ready_before", []))
            try:
                cli.login(args.admin, password)
                entries = cli.audit()
                say(f"Audit chain intact: {entries} entries.")
                if wanted:
                    say(f"Waiting until {', '.join(sorted(wanted))} is ready again...")
                missing = wait_ready(cli, wanted)
            finally:
                cli.close()
            if missing:
                raise Stop(
                    1,
                    f"not ready {ready_minutes():g} minutes after the rollback: "
                    f"{', '.join(sorted(missing))} (see platform status)",
                )
            say(f"Ready again: {', '.join(sorted(wanted)) or 'none (none was ready before)'}")
        else:
            say(
                "Models were not checked (no --admin): run platform status to see that the "
                "models deployed before the upgrade are ready again."
            )
    except Stop as stop:
        raise Stop(1, f"the rollback failed: {stop}. The backup is untouched in {backup}") from None
    say(f"Rolled back {folder} to offserve {old}; the database is as it was before the upgrade.")
    return 0


def uninstall(args) -> int:
    inst = Install(Path(os.path.abspath(os.path.expanduser(args.dir))))
    state = inst.load()
    project, folder = state["project"], inst.folder
    if args.purge:
        if args.yes is not None:
            answer = args.yes
        elif sys.stdin.isatty():
            answer = input(
                f"This deletes install {project}'s data and {folder} for good. "
                f"Type its project name ({project}): "
            ).strip()
        else:
            raise Stop(2, f"--purge deletes data: confirm with --yes {project}")
        if answer != project:
            raise Stop(2, f"the project name does not match ({project}); nothing was removed")
    check_docker()
    if (folder / "dev.sh").is_file() and (folder / ".env").is_file():
        inst.dev("down", what="stopping the stack")
    else:
        run(inst.compose(state, "down"), "docker compose down", env=compose_env())
    images = " ".join(state.get("images", []))
    if not args.purge:
        _, volumes = ask(["docker", "volume", "ls", "--format", "{{.Name}}"])
        kept = [v for v in volumes.splitlines() if v.startswith(f"{project}_")]
        say(
            f"Uninstalled install {project}: its containers, model containers and networks "
            "are gone.\n"
            f"Kept: its data volumes ({', '.join(kept) or 'none'}), the folder {folder}, "
            "and all images.\n"
            "To delete the data and the folder too: "
            f"{folder}/deploy/install/install.sh uninstall {folder} --purge"
        )
    else:
        labels = (f"com.docker.compose.project={project}", f"offserve.install={project}")

        def volumes() -> set:
            found = set()
            for label in labels:
                _, out = ask(["docker", "volume", "ls", "-q", "--filter", f"label={label}"])
                found.update(v for v in out.splitlines() if v.startswith(f"{project}_"))
            return found

        before = volumes()
        run(inst.compose(state, "down", "-v"), "docker compose down -v", env=compose_env())
        for volume in sorted(volumes()):
            ask(["docker", "volume", "rm", volume])
        left = volumes()
        removed = sorted(before - left)
        if left:
            raise Stop(1, f"these volumes could not be removed: {', '.join(sorted(left))}")
        for path in folder.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)
        shutil.rmtree(folder)
        gone = f" ({', '.join(removed)})" if removed else ""
        say(f"Purged install {project}: containers, networks, volumes{gone} and {folder} are gone.")
    say(
        "Images are never removed (another install may use them). Those this install used:\n"
        f"  {images}\nTo remove them yourself: docker image rm {images}"
    )
    return 0


# ---------------------------------------------------------------- main


def main() -> int:
    # The verifier runs us with umask 077 (its own folder is private). The install's program and
    # model files must be readable by the services' own users (Prometheus runs as nobody), so new
    # files and folders get the usual modes; secrets/, .env and backups set theirs explicitly.
    os.umask(0o022)
    parser = argparse.ArgumentParser(prog="install.sh", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    inst = commands.add_parser(
        "install", help="install, or upgrade an install (run by the verifier)"
    )
    inst.add_argument("--bundle", required=True, help="the verified, unpacked bundle folder")
    inst.add_argument("--dir", required=True, help="the install folder")
    inst.add_argument("--project", help="the Compose project name (default: offserve)")
    for service in SERVICES:
        inst.add_argument(
            f"--{service}-port", type=int, help=f"host port (default {DEFAULT_PORTS[service]})"
        )
    inst.add_argument("--listen", help="the address the gateway listens on (default: all)")
    inst.add_argument("--python", help="a Python 3.12 for the CLI (default: python3.12 or python3)")
    inst.add_argument("--deploy", help=f"the model to deploy (default {DEFAULT_DEPLOY})")
    inst.add_argument("--no-deploy", action="store_true", help="deploy no model")
    back = commands.add_parser("rollback", help="undo the last upgrade")
    back.add_argument("dir", help="the install folder")
    for sub in (inst, back):
        sub.add_argument("--admin", help="an admin's username")
        sub.add_argument(
            "--password-stdin", action="store_true", help="read the password from stdin"
        )
    gone = commands.add_parser("uninstall", help="remove an install")
    gone.add_argument("dir", help="the install folder")
    gone.add_argument(
        "--purge", action="store_true", help="also delete its data volumes and folder"
    )
    gone.add_argument("--yes", metavar="PROJECT", help="confirm --purge without asking")
    try:
        args = parser.parse_args()
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.command == "install":
            return install_or_upgrade(args)
        if args.command == "rollback":
            return rollback(args)
        return uninstall(args)
    except Stop as stop:
        print(f"error: {stop}", file=sys.stderr)
        return stop.code
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
