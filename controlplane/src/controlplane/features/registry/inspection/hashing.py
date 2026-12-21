"""SHA-256 hashes of model files, read in small chunks so memory use stays low (rule 9)."""

import hashlib
from collections.abc import Iterable
from pathlib import Path

CHUNK_BYTES = 1024 * 1024


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def combined_sha256(file_hashes: Iterable[tuple[str, str]]) -> str:
    """One hash for a whole model: the SHA-256 of its `sha256sum`-style list of files.

    `file_hashes` holds (relative path, file hash) pairs. Sorting makes the result independent
    of the order the files were read in.
    """
    manifest = "".join(f"{sha}  {path}\n" for path, sha in sorted(file_hashes))
    return hashlib.sha256(manifest.encode()).hexdigest()
