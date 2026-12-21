"""Key generation and hashing (no database)."""

from controlplane.features.keys.service import generate_key, hash_key


def test_hash_key_matches_sha256_test_vector() -> None:
    assert hash_key("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_generate_key_format() -> None:
    key = generate_key()
    assert key.startswith("sk-os-")
    assert len(key) == len("sk-os-") + 43  # token_urlsafe(32) is 43 characters
    assert generate_key() != key
