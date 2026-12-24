# Signing the offline bundle (Phase 6 step 3)

A site with no internet gets offserve as one file, `offserve-X.tar` (the *bundle*, made by
`./dev.sh bundle`). Before installing from it, the site must be sure the file is exactly what we
built and nobody changed it on the way. For that we **sign** it: we make a small file
(`MANIFEST.sigstore.json`) that only the holder of our private key can make, and the site checks
it with our public key.

- **Private key:** the secret half. It signs. Only we have it.
- **Public key:** the shareable half. It checks signatures. It is in the project as
  `bundle/signing-key.pub`.
- **Fingerprint:** a short code for a public key: the SHA-256 of the key in DER form (the binary
  form openssl uses). Two people can read it to each other to make sure they mean the same key.

## The signing key

**Current key fingerprint:**
`79cc736b58dfc384ed7db5df78ba3c3c2651b1955a8f3c3ea62cde57ee82c7b9` (made on 2026-12-23).

The verifier for this key (with no revoked keys) has SHA-256
`8fbeb125dfe300e867d374bbaa82559843a5a04452359e777237dc27736f5495` since Phase 6 step 4, which
added `--install` to it (1.0.0-rc.2 on). Bundles signed before that (1.0.0-rc.1) came with the
verifier `60b48f76ed11d5bd130fcf6f34ea09f74d3cd8320c0cc55cc6b2a7f6cfcd62bc`. The verifier's
SHA-256 changes whenever its program changes, so the site must check it for every release.

### Making it (once)

```bash
./dev.sh bundle --fetch-cosign    # once, with internet: cosign v3.1.7, SHA-256 checked
./dev.sh signing-key init         # cosign asks for a new password, twice
```

`cosign` is the signing tool from the Sigstore project. It is pinned in `bundle/inventory.toml`
(version, download address, SHA-256), and its SHA-256 is checked again before every use. It runs
in a throwaway container with no network, so nothing about our bundles reaches Sigstore's public
log (Rekor) or any other service.

### Where the private key lives and how it is protected

- **File:** `~/.offserve-signing/cosign.key`. The folder has mode 700 and the file mode 600 (only
  you can open them). Every command that uses the key checks this and refuses otherwise, telling
  you the `chmod` to run.
- **Outside the project:** `.gitignore` refuses `cosign.key*` and `.offserve-signing/`, and
  `./dev.sh bundle` refuses to pack either.
- **Password:** cosign encrypts the key with a password you choose. Only cosign asks for it and
  reads it. No offserve script reads, passes or stores it (not in `.env`, `secrets/`, logs or the
  shell history). Keep it in your password manager.
- **Backup:** copy `~/.offserve-signing/cosign.key` (it is encrypted) to a USB stick that stays
  offline, and keep it somewhere safe. Keep the password somewhere else: either one alone is
  useless.

### What this does not protect against

The key sits on the development machine. Any program running as your user can read the
encrypted key file: development tools, scripts, and an AI assistant such as Claude Code. Mode 600
only keeps *other* users out. So the password is the only thing protecting the key from anything
that runs as you. A program that could also see the password as you type it (a keylogger, say)
would have both.

That is acceptable for this project's development and test bundles. A production setup would keep
the key off the development machine entirely, in one of two ways:

- **a dedicated offline signing machine**: never connected to a network, used only for signing.
  Bundles reach it on removable media and leave it signed;
- **a hardware key** (a security key or hardware security module): the private key is made inside
  the device and cannot be copied out; the device signs when asked. cosign can use one (its `--sk`
  option, for PIV security keys).

## Before signing: the rehearsal

A bundle that fails its live check after signing has to be thrown away and signed again. So
before any real bundles are built for signing, the whole live check is rehearsed:

1. Build test copies from the same commit the real bundles will come from.
2. Sign them with a throwaway test key (made with openssl in a temporary folder, never committed,
   deleted afterwards), and check them with a verifier that trusts only that key. The real
   verifier must refuse them.
3. Run the whole live check (`tests/e2e/install-live.sh`) on them through the real verifier and
   installer, with Wi-Fi on: install, upgrade, rollback, upgrade again, **the zero-outbound test
   (which also runs `./dev.sh scan` in the install folder)**, uninstall and purge. No step may be
   skipped: only the "Wi-Fi must be off" check is left out, because a rehearsal runs with Wi-Fi on.
   Keep the test copies in their own folder, and put a link to the already signed bundle you
   upgrade from next to them. For example, for 1.0.0 upgraded from 1.0.0-rc.7, with the
   temporary admin `claude-temp10`:

   ```bash
   tests/e2e/install-live.sh offline --from 1.0.0-rc.7 --to 1.0.0 --admin claude-temp10 \
     --bundles ~/offserve-bundles-test --wifi-on
   tests/e2e/install-live.sh finish --admin claude-temp10
   ```

   `--wifi-on` skips only the Wi-Fi check; the first line of the output says
   `REHEARSAL: Wi-Fi is not checked` and the last line ends with `(rehearsal, Wi-Fi on)`. The real
   live check later runs the same command without `--bundles` and `--wifi-on`, with Wi-Fi off.
4. Only if every check passes: delete the test key and the test copies, build the real bundles
   from the same commit, and sign them.

The zero-outbound test and the scan became required on 2026-12-24, after the live check of rc.6
and rc.7 found a scan bug that the rehearsal, which had skipped them, had missed.

## Signing a bundle

```bash
./dev.sh bundle --version 1.0.0          # build it (about 6 minutes)
./dev.sh sign ~/offserve-bundles/offserve-1.0.0.tar   # cosign asks for the key's password
```

`sign` signs the bundle's `MANIFEST`, the list of the SHA-256 of every other file in the bundle.
It adds the signature to the bundle as `offserve-X/MANIFEST.sigstore.json` and leaves every other
byte of the file as it was built. It checks the new signature itself, then prints:

```
SHA-256: <the signed bundle's SHA-256>
Signing key: <fingerprint>
Verifier: ~/offserve-bundles/offserve-1.0.0.verify.sh
Verifier SHA-256: <the verifier's SHA-256>
```

The **verifier** (`offserve-X.verify.sh`) is a small script for the site. It has our public key
and the list of revoked keys written into it. Its content is the same for every bundle signed
with the same key, so its SHA-256 changes only when the key changes. An already signed bundle is
refused; `./dev.sh sign BUNDLE --resign` replaces its signature.

## At the site: checking a bundle

Give the site two files, the bundle and its verifier. Then, **through a separate channel** (by
phone, on paper, in person; not in the same message or on the same stick as the files), give them
two codes:

1. the **key fingerprint** (above), and
2. the **verifier's SHA-256** (printed by `./dev.sh sign`).

The site admin must check both before trusting the result:

```bash
sha256sum offserve-1.0.0.verify.sh   # must equal the verifier's SHA-256 you were told
bash offserve-1.0.0.verify.sh offserve-1.0.0.tar
```

```
Trusted signing key: <fingerprint>    <- must equal the fingerprint you were told
Verified: offserve-1.0.0, signed by <fingerprint>, 345 files
```

Why both: someone who could swap the bundle could also swap the verifier for one that trusts
their own key. The two codes, checked through a channel they do not control, catch that.

The verifier trusts nothing inside the bundle. It runs only the site's own `tar`, `openssl`,
`sha256sum`, `base64` and `python3` (isolated, with `-I`), never a file from the bundle. It checks,
stopping at the first problem:

1. the archive is safe to unpack (no absolute paths, no `..`, no links or device files, all inside
   one `offserve-X/` folder, no name twice);
2. it unpacks it into a private temporary folder next to the bundle (or `--tmp DIR`), which needs
   free space about the size of the bundle;
3. the signature is ours;
4. every file has the SHA-256 that `MANIFEST` lists;
5. no file is missing from `MANIFEST`, and none listed is missing.

If anything is wrong it prints one line, exits 1 and changes nothing (the temporary folder is
deleted, nothing is installed):

| Last line | Meaning |
| --- | --- |
| `Not verified: not signed` | the bundle has no signature |
| `Not verified: signature does not match the offserve signing key (fingerprint …)` | signed by someone else, or `MANIFEST` was changed |
| `Not verified: signed with a revoked key (fingerprint …, revoked on DATE)` | signed with a key we have replaced |
| `Not verified: changed files: …` | these files differ from what was built |
| `Not verified: files not in MANIFEST: …` / `files missing: …` | files were added or removed |
| `Not verified: unsafe path: … (why)` | the archive tries to write outside its folder, or holds links or devices |

Exit 2 (`Could not check: …`) means it could not run: no bundle given, a tool missing, or not
enough free space (choose another folder with `--tmp DIR`).

## If the key leaks (or is lost): rotation

```bash
./dev.sh signing-key rotate    # cosign asks for a NEW password, twice
```

This:

1. makes a new key pair;
2. moves the old public key to `bundle/revoked-keys/<date>-<old fingerprint>.pub`. Every
   verifier written from now on refuses bundles signed with it ("signed with a revoked key");
3. renames the old private key `~/.offserve-signing/cosign.key.revoked-<date>`. Delete it
   yourself when you no longer need it (if it leaked, it is worthless now anyway);
4. prints the new fingerprint.

Then:

1. back up the new private key and store its password, as above;
2. write the new fingerprint at the top of this file, and commit `bundle/signing-key.pub` and
   `bundle/revoked-keys/`;
3. re-sign every bundle you still give out: `./dev.sh sign BUNDLE --resign` (it writes the new
   verifier too);
4. send every site the new verifier, and through the separate channel the new fingerprint and
   the new verifier's SHA-256. Tell them that old verifiers and the old fingerprint must no
   longer be trusted.

If the private key or its password is **lost** (not leaked), do the same: `rotate` works without
the old private key and revokes its public key.

A verifier the site already has keeps trusting the old key: revocation reaches a site only when
it gets the new verifier (step 4). There is no online revocation list, because the sites have no
internet.
