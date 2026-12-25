# Decision record: signing the offline bundle

**Status:** accepted, 2026-12-23 (Phase 6, step 3). How to use it: [signing.md](../signing.md).
**Revisit:** before the first real customer site, to move the key off the development machine.

## Context

A site with no internet receives offserve as one file, the **bundle** (about 2.8 GB: images,
models, program files, the CLI). It must be able to tell, offline, that the file is exactly what
was built and that nobody changed it on the way. Nothing inside the bundle may be trusted for
that check, because whoever could change the bundle could also change anything in it.

## Options considered

| Option | For | Against |
|---|---|---|
| SHA-256 checksums only | Simple | Anyone who changes the bundle can change the checksum too |
| Sigstore "keyless" signing | No key to look after | Needs internet and a login when signing, and records every signature in a public log; a site with no internet cannot check it the usual way |
| GPG | Well known | The site needs GPG and a keyring set up; key handling is easy to get wrong |
| Signing each image in a registry | Standard for images | A site with no registry, and only part of the bundle covered |
| **A cosign key pair, signing one MANIFEST, checked by a standalone script** (chosen) | Works fully offline on both sides; one signature covers every file; the site needs only tools Ubuntu has | We look after a private key; revocation reaches a site only when it gets a new script |

## Decision

1. **One key pair**, made with cosign (the Sigstore signing tool, pinned by version and
   SHA-256): an ECDSA P-256 key, the private half encrypted with a password that only a person
   types. It lives outside the repository in `~/.offserve-signing/` (modes 700 and 600); the
   public half is committed as `bundle/signing-key.pub`.
2. **What is signed is the MANIFEST**: the list of the SHA-256 of every other file in the
   bundle. One signature covers everything.
3. **Signing runs offline**, in a throwaway container with no network, so nothing about our
   bundles reaches Sigstore's public log or any other service.
4. **The site checks with a standalone verifier script** (`offserve-X.verify.sh`) that has the
   public key and the list of revoked keys written into it. It uses only the site's own `tar`,
   `openssl`, `sha256sum`, `base64` and `python3`, and runs nothing from the bundle. It refuses
   unsafe archives, a wrong or revoked signature, changed files, and missing or extra files,
   naming the reason.
5. **The trust anchor comes through a separate channel**: the site checks the key's fingerprint
   and the verifier's SHA-256, given by phone or on paper. Someone who could swap the bundle
   could swap the verifier too; these two codes catch that.
6. **A leaked or lost key is rotated**: a new key pair, the old public key moved to
   `bundle/revoked-keys/`, every bundle still in use signed again, and a new verifier sent to
   each site.

## Consequences

- A site can check a bundle with no internet and no extra software.
- The private key sits on the development machine. Any program running as the developer (an AI
  coding assistant included) can read the encrypted file; only the password protects it. A
  production setup would sign on an offline machine or with a hardware key.
- Signing needs a person to type the password, so it cannot run unattended in CI. That is on
  purpose.
- There is no online revocation list: a site keeps trusting an old key until it gets the new
  verifier.
- Before any real bundle is signed, the whole install, upgrade, rollback, zero-outbound and
  uninstall check is rehearsed with a throwaway key ([signing.md](../signing.md)).
