from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class ReadyCopy:
    """One model server that is ready for requests."""

    version: str
    url: str


@dataclass(frozen=True)
class ModelRoute:
    """A deployed model name: its state, and the copies that can take requests now."""

    model: str
    state: str
    ready: tuple[ReadyCopy, ...]
    # Percent of the chats per version (Phase 4 traffic split), or None: no split.
    split: Mapping[str, int] | None = None
    # The version that is a rollout's canary (Phase 4 step 5), or None: no rollout numbers.
    canary: str | None = None
