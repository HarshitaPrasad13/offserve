from dataclasses import dataclass


@dataclass(frozen=True)
class KeyRecord:
    """One active API key as the gateway sees it (no secret, only its hash)."""

    key_hash: str
    prefix: str
    team: str
    allowed_models: tuple[str, ...]
    rate_limit_burst: int
    rate_limit_per_second: float

    def allows(self, model: str) -> bool:
        return "*" in self.allowed_models or model in self.allowed_models
