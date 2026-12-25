"""Will a model fit in memory? Pure arithmetic, no database or Docker (rules 26 to 29).

memory needed = weights + KV cache for max_model_len tokens + fixed overhead
                (+ llama.cpp's prompt cache, for llama.cpp models)

The KV cache keeps a key and a value vector for every layer and KV head, for every token:
    KV bytes per token = 2 x layers x KV heads x head size x bytes per value
"""

from dataclasses import dataclass

GB = 1024**3


@dataclass(frozen=True)
class ModelShape:
    weights_bytes: int
    num_layers: int
    num_kv_heads: int
    head_dim: int
    kv_bytes_per_value: int


@dataclass(frozen=True)
class MemoryNeed:
    weights_bytes: int
    kv_cache_bytes: int
    overhead_bytes: int
    prompt_cache_bytes: int = 0

    @property
    def total_bytes(self) -> int:
        return (
            self.weights_bytes + self.kv_cache_bytes + self.overhead_bytes + self.prompt_cache_bytes
        )


def kv_bytes_per_token(shape: ModelShape) -> int:
    return 2 * shape.num_layers * shape.num_kv_heads * shape.head_dim * shape.kv_bytes_per_value


def memory_need(
    shape: ModelShape, max_model_len: int, overhead_bytes: int, prompt_cache_bytes: int = 0
) -> MemoryNeed:
    return MemoryNeed(
        weights_bytes=shape.weights_bytes,
        kv_cache_bytes=kv_bytes_per_token(shape) * max_model_len,
        overhead_bytes=overhead_bytes,
        prompt_cache_bytes=prompt_cache_bytes,
    )


def gb_to_bytes(gigabytes: float) -> int:
    return int(gigabytes * GB)


def format_gb(size_bytes: float) -> str:
    """`2.4 GB`, and `4 GB` rather than `4.0 GB`."""
    text = f"{size_bytes / GB:.1f}"
    return f"{text.removesuffix('.0')} GB"


def format_share(share: float) -> str:
    return f"{share:g}"
