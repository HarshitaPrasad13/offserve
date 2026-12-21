"""Reading a Hugging Face model folder: config.json plus .safetensors files."""

import json
import math
import struct
from pathlib import Path
from typing import Any

from controlplane.features.registry.inspection.errors import InspectionError, MissingValue
from controlplane.features.registry.inspection.facts import ModelFacts, ModelFileInfo, ModelFormat

CONFIG_FILE = "config.json"
WEIGHTS_SUFFIX = ".safetensors"
# A safetensors header is a small JSON table of tensors; anything bigger is not a real file.
MAX_HEADER_BYTES = 100 * 1024 * 1024

DTYPE_BYTES = {"float16": 2, "bfloat16": 2, "float32": 4}


def looks_like_safetensors_folder(folder: Path) -> bool:
    return (folder / CONFIG_FILE).is_file() and any(folder.glob(f"*{WEIGHTS_SUFFIX}"))


def read_safetensors_folder(folder: Path) -> ModelFacts:
    config = _read_config(folder / CONFIG_FILE)
    weight_files = sorted(folder.glob(f"*{WEIGHTS_SUFFIX}"))

    num_attention_heads = _required_int(config, "num_attention_heads")
    dtype = str(_first(config, "torch_dtype", "dtype") or "")
    if dtype not in DTYPE_BYTES:
        raise InspectionError(
            f"cannot read the model: {CONFIG_FILE} has an unsupported dtype '{dtype or 'none'}'"
        )
    head_dim = config.get("head_dim") or (
        _required_int(config, "hidden_size") // num_attention_heads
    )
    quantization = (config.get("quantization_config") or {}).get("quant_method") or dtype

    return ModelFacts(
        format=ModelFormat.SAFETENSORS,
        files=tuple(_list_files(folder)),
        weights_bytes=sum(f.stat().st_size for f in weight_files),
        quantization=str(quantization),
        parameter_count=sum(_parameter_count(f) for f in weight_files),
        num_layers=_required_int(config, "num_hidden_layers"),
        # Models without separate KV heads use one KV head per attention head.
        num_kv_heads=int(config.get("num_key_value_heads") or num_attention_heads),
        head_dim=int(head_dim),
        kv_bytes_per_value=DTYPE_BYTES[dtype],
        max_context=_required_int(config, "max_position_embeddings"),
    )


def _read_config(path: Path) -> dict[str, Any]:
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise InspectionError(f"cannot read the model: {CONFIG_FILE} is not valid JSON") from None
    if not isinstance(config, dict):
        raise InspectionError(f"cannot read the model: {CONFIG_FILE} is not a JSON object")
    # Models that also take images keep the language model's settings under text_config.
    text_config = config.get("text_config")
    return {**config, **text_config} if isinstance(text_config, dict) else config


def _first(config: dict[str, Any], *keys: str) -> Any:
    return next((config[k] for k in keys if config.get(k) is not None), None)


def _required_int(config: dict[str, Any], key: str) -> int:
    value = config.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise MissingValue(CONFIG_FILE, key)
    return value


def _parameter_count(path: Path) -> int:
    """Sum of tensor sizes from the file's header, without reading the weights themselves."""
    with path.open("rb") as file:
        prefix = file.read(8)
        if len(prefix) != 8:
            raise InspectionError(f"cannot read the model: {path.name} is not a safetensors file")
        (header_size,) = struct.unpack("<Q", prefix)
        if header_size > MAX_HEADER_BYTES:
            raise InspectionError(f"cannot read the model: {path.name} is not a safetensors file")
        try:
            header = json.loads(file.read(header_size))
        except ValueError:
            raise InspectionError(
                f"cannot read the model: {path.name} is not a safetensors file"
            ) from None
    return sum(
        math.prod(tensor["shape"])
        for name, tensor in header.items()
        if name != "__metadata__" and isinstance(tensor, dict)
    )


def _list_files(folder: Path) -> list[ModelFileInfo]:
    """Every regular file in the folder, skipping hidden ones (download caches, .git)."""
    files = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if any(part.startswith(".") for part in relative.parts) or not path.is_file():
            continue
        files.append(ModelFileInfo(path=relative.as_posix(), size_bytes=path.stat().st_size))
    return files
