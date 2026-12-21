"""Reading a .gguf file's header: metadata and tensor shapes, never the weights.

Format (little-endian): magic "GGUF", version, tensor count, metadata count, then the
metadata key/value pairs, then one info record per tensor. Spec:
https://github.com/ggml-org/ggml/blob/master/docs/gguf.md
"""

import math
import struct
from pathlib import Path
from typing import Any, BinaryIO

from controlplane.features.registry.inspection.errors import InspectionError, MissingValue
from controlplane.features.registry.inspection.facts import ModelFacts, ModelFileInfo, ModelFormat

GGUF_SUFFIX = ".gguf"
MAGIC = b"GGUF"
SUPPORTED_VERSIONS = (2, 3)
# llama.cpp keeps its KV cache in 16-bit floats unless told otherwise.
KV_BYTES_PER_VALUE = 2
READ_BUFFER_BYTES = 1024 * 1024
# GGML tensors have at most 4 dimensions; a bigger number means a damaged file.
MAX_TENSOR_DIMENSIONS = 8
# Arrays longer than this (the tokenizer's vocabulary) are skipped instead of kept.
MAX_KEPT_ARRAY = 4096

# Metadata value types, by the number the file uses for them.
_SCALARS = {
    0: "<B",
    1: "<b",
    2: "<H",
    3: "<h",
    4: "<I",
    5: "<i",
    6: "<f",
    7: "<?",
    10: "<Q",
    11: "<q",
    12: "<d",
}
_STRING = 8
_ARRAY = 9

# general.file_type numbers for the common quantizations (llama.cpp's llama_ftype).
FILE_TYPES = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    7: "Q8_0",
    8: "Q5_0",
    9: "Q5_1",
    10: "Q2_K",
    11: "Q3_K_S",
    12: "Q3_K_M",
    13: "Q3_K_L",
    14: "Q4_K_S",
    15: "Q4_K_M",
    16: "Q5_K_S",
    17: "Q5_K_M",
    18: "Q6_K",
    32: "BF16",
}


def looks_like_gguf_file(path: Path) -> bool:
    return path.is_file() and path.suffix == GGUF_SUFFIX


def read_gguf_file(path: Path) -> ModelFacts:
    try:
        with path.open("rb", buffering=READ_BUFFER_BYTES) as file:
            metadata, parameter_count = _read_header(file)
    except (struct.error, UnicodeDecodeError, EOFError):
        raise InspectionError(
            f"cannot read the model: {path.name} is not a valid GGUF file"
        ) from None

    architecture = metadata.get("general.architecture")
    if not isinstance(architecture, str):
        raise MissingValue(path.name, "general.architecture")

    def required(key: str) -> int:
        value = metadata.get(f"{architecture}.{key}")
        # Some models store one value per layer; the largest one decides the memory.
        if isinstance(value, list):
            value = max(value, default=None)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise MissingValue(path.name, f"{architecture}.{key}")
        return value

    head_count = required("attention.head_count")
    kv_heads = metadata.get(f"{architecture}.attention.head_count_kv")
    head_dim = metadata.get(f"{architecture}.attention.key_length")
    file_type = metadata.get("general.file_type")
    size = path.stat().st_size

    return ModelFacts(
        format=ModelFormat.GGUF,
        files=(ModelFileInfo(path=path.name, size_bytes=size),),
        weights_bytes=size,
        quantization=FILE_TYPES.get(file_type, f"type-{file_type}")
        if isinstance(file_type, int)
        else "unknown",
        parameter_count=parameter_count,
        num_layers=required("block_count"),
        num_kv_heads=required("attention.head_count_kv") if kv_heads is not None else head_count,
        head_dim=required("attention.key_length")
        if head_dim is not None
        else required("embedding_length") // head_count,
        kv_bytes_per_value=KV_BYTES_PER_VALUE,
        max_context=required("context_length"),
    )


def _read_header(file: BinaryIO) -> tuple[dict[str, Any], int]:
    if file.read(4) != MAGIC:
        raise EOFError
    (version,) = _unpack(file, "<I")
    if version not in SUPPORTED_VERSIONS:
        raise EOFError
    tensor_count, metadata_count = _unpack(file, "<QQ")

    metadata: dict[str, Any] = {}
    for _ in range(metadata_count):
        key = _read_string(file)
        (value_type,) = _unpack(file, "<I")
        metadata[key] = _read_value(file, value_type)

    parameter_count = 0
    for _ in range(tensor_count):
        _read_string(file)  # tensor name
        (dimension_count,) = _unpack(file, "<I")
        if dimension_count > MAX_TENSOR_DIMENSIONS:
            raise EOFError
        dimensions = _unpack(file, f"<{dimension_count}Q") if dimension_count else ()
        _unpack(file, "<IQ")  # tensor type and data offset
        parameter_count += math.prod(dimensions)
    return metadata, parameter_count


def _unpack(file: BinaryIO, layout: str) -> tuple:
    size = struct.calcsize(layout)
    data = file.read(size)
    if len(data) != size:
        raise EOFError
    return struct.unpack(layout, data)


def _read_string(file: BinaryIO) -> str:
    (length,) = _unpack(file, "<Q")
    data = file.read(length)
    if len(data) != length:
        raise EOFError
    return data.decode("utf-8")


def _read_value(file: BinaryIO, value_type: int) -> Any:
    if value_type in _SCALARS:
        return _unpack(file, _SCALARS[value_type])[0]
    if value_type == _STRING:
        return _read_string(file)
    if value_type == _ARRAY:
        item_type, count = _unpack(file, "<IQ")
        keep = count <= MAX_KEPT_ARRAY
        if item_type in _SCALARS:
            layout = _SCALARS[item_type]
            if not keep:
                file.seek(struct.calcsize(layout) * count, 1)
                return None
            return [_unpack(file, layout)[0] for _ in range(count)]
        values = [_read_value(file, item_type) for _ in range(count)]
        return values if keep else None
    raise EOFError
