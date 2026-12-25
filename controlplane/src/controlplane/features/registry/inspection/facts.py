"""What the registry needs to know about a model, read from its files."""

from dataclasses import dataclass
from enum import StrEnum


class ModelFormat(StrEnum):
    SAFETENSORS = "safetensors"
    GGUF = "gguf"
    # A fake engine file (`*.fake.json`), for testing rollouts (Phase 4 step 5).
    FAKE = "fake"


@dataclass(frozen=True)
class ModelFileInfo:
    """One file, with its path relative to the model's own location."""

    path: str
    size_bytes: int


@dataclass(frozen=True)
class ModelFacts:
    format: ModelFormat
    files: tuple[ModelFileInfo, ...]
    weights_bytes: int
    quantization: str
    parameter_count: int
    num_layers: int
    num_kv_heads: int
    head_dim: int
    kv_bytes_per_value: int
    max_context: int

    @property
    def size_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)
