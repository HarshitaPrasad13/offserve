# Installing offserve from a bundle

This page is for the person who installs offserve on a site with no internet. A **bundle** is one
`.tar` file that holds everything offserve needs (its Docker images, the scanner and its database,
the models, the program files and the CLI). It comes with a **verifier**, `offserve-X.verify.sh`,
a script that checks the bundle was signed by us and was not changed (see `docs/signing.md`).

Nothing on this page needs internet: nothing is downloaded, pulled from a registry or built.

## What the site needs

- Linux with Docker and Docker Compose v2 (`docker compose version` works).
- `tar`, `openssl`, `sha256sum`, `base64` and `python3` (Ubuntu has them all). The installer runs
  on any Python 3.8 or newer; the `platform` CLI it uses needs **Python 3.12** (`python3.12`, or
  give its path with `--python`).
- Free disk: about 3 GB next to the bundle while the verifier unpacks it, plus about 10 GB for
  the images, the models and the data. The installer checks that the install folder's disk has
  room for the models plus 1 GB before it changes anything; it does not check Docker's own disk.
- The four ports free: 8000 (gateway), 8080 (control plane), 9090 (Prometheus) and 3000 (Grafana),
  or others given with the options below.

## Install

First check, through a separate channel (a phone call, a printed sheet), that the key fingerprint
and the verifier's SHA-256 match what we sent (`docs/signing.md`). Then:

```bash
bash offserve-1.0.0.verify.sh --install ~/offserve offserve-1.0.0.tar
```

The verifier checks every file first. Only if every check passes does it start the installer;
otherwise nothing is installed. The installer then:

1. checks Docker, the ports, the free space, the Python for the CLI and the images, and stops
   (exit code 2) before changing anything if one fails;
2. copies the program files and the models into the folder (here `~/offserve`) and makes the
   install's own secrets (`secrets/`, readable only by you) and its own local certificate
   authority (`certs/ca.crt`);
3. loads the images and the scanner's database (it prints the database's date: the scanner knows
   only the problems found up to that day);
4. starts the stack, asks you for the first admin's username and password,
   registers the bundle's models and deploys `qwen3-0.6b-gguf:1`;
5. prints the addresses, where the CA certificate is and how to use the CLI.

Options (put them before the `.tar` file):

| Option | What it does |
|---|---|
| `--project NAME` | The install's name (default `offserve`). Every container, network and volume starts with it, so two installs on one machine never touch each other. |
| `--gateway-port P`, `--controlplane-port P`, `--prometheus-port P`, `--grafana-port P` | Other host ports. |
| `--listen IP` | The one address the gateway listens on (default: all addresses). |
| `--python PATH` | The Python 3.12 for the CLI. |
| `--admin NAME`, `--password-stdin` | The first admin's name, and read the password from the input instead of asking. |
| `--deploy NAME:VERSION` | Deploy another model from the bundle. |
| `--no-deploy` | Deploy no model. |

If something fails after the installer began changing things, it stops with exit code 1 and
prints the command that removes the half-made install:
`~/offserve/deploy/install/install.sh uninstall ~/offserve --purge`.

**Images with the same name.** If this machine already has an image with the same name and
version tag but different contents (for example a different `offserve-gateway:1.0.0`), the
installer stops before loading anything. It never moves a tag that names another image, and it
never removes or pulls an image.

## Day to day

```bash
cd ~/offserve
./dev.sh down        # stop (keeps all data)
./dev.sh up          # start again; it never builds or downloads
./dev.sh logs        # the services' logs
./dev.sh scan        # scan the images with the bundled scanner
```

## Settings

The install's `.env` (in its folder) lists the settings a site may change, such as the memory
the deploy check counts with, the eval gate's margin or the gateway's request limits. Each line
is commented out and shows its default. The same list is in `deploy/settings.env.example`, and
what each one means and allows is in `docs/phase-2.md`. To change one, for example on a machine
with a 24 GB GPU:

```bash
cd ~/offserve
nano .env            # remove the "# " in front of CONTROLPLANE_GPU_MEMORY_GB and write 24
./dev.sh up          # restarts the control plane with the new value
```

A wrong value stops `./dev.sh up` with a line such as
`error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0`; fix it and run `./dev.sh up`
again. A misspelt name gives a warning and is ignored. An upgrade changes only the
`OFFSERVE_VERSION` line of `.env`, so your settings stay; a rollback puts back the `.env` from
before the upgrade.

## Upgrade

Run the new bundle's verifier with the same folder:

```bash
bash offserve-1.1.0.verify.sh --install ~/offserve offserve-1.1.0.tar
```

It asks for an admin's username and password (`--admin`, `--password-stdin` work here too).
The install must be running and healthy, and the new version must be newer; otherwise nothing is
changed. Then the installer:

1. writes down what is there: users, teams, keys, models, audit entries, and which models are
   ready; it also checks the whole audit chain;
2. makes a backup in `backups/<old version>-<date>/`: the database (`db.dump`), the old program
   files and settings (readable only by you);
3. loads the new images and models, stops the old version (offserve is down from here until the
   new version is up, a few minutes; deployed models start again by themselves), replaces the
   program files and starts the new version. Your
   `.env`, `secrets/`, `certs/`, `models/`, `backups/`, `reports/` and all data volumes are kept;
4. checks again: healthy, the login works, the audit chain is intact, nothing is fewer than
   before, and the same models are ready again.

If a check fails, it stops with exit code 1 and prints the rollback command.

## Roll back

Back to the version before the last upgrade, with its database as it was before the upgrade:

```bash
~/offserve/deploy/install/install.sh rollback ~/offserve
```

Anything written after the upgrade (new users, keys, audit entries) is lost by a rollback.

Give an admin (`--admin NAME`, and `--password-stdin` if you like) and the rollback also checks
the audit chain and waits, up to 10 minutes as an upgrade does, until the models that were ready
before the upgrade are ready again; only then does it say `Rolled back`. If one is not ready in
time, it stops with exit code 1 and names it. Without `--admin` it says that the models were not
checked: look at `platform status` yourself.

## Uninstall

```bash
~/offserve/deploy/install/install.sh uninstall ~/offserve
```

This stops and removes the install's containers, model containers and networks. It keeps the data
volumes, the folder and the images, so installing again into the folder brings the data back.

```bash
~/offserve/deploy/install/install.sh uninstall ~/offserve --purge
```

This also deletes the data volumes and the folder, for good. It asks you to type the install's
project name first (`--yes NAME` answers for you). Images are never removed, because another
install may use them; the uninstaller lists them and the `docker image rm` command for them.
