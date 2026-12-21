"""Write small but real model files: a Hugging Face folder and a .gguf file.

The numbers default to Qwen3-0.6B's real shape (28 layers, 8 KV heads, head size 128,
40960 tokens), so the fit check sees realistic KV cache sizes while the files stay tiny.
"""

import json
import struct
from pathlib import Path

QWEN3_CONFIG = {
    "architectures": ["Qwen3ForCausalLM"],
    "head_dim": 128,
    "hidden_size": 1024,
    "max_position_embeddings": 40960,
    "num_attention_heads": 16,
    "num_hidden_layers": 28,
    "num_key_value_heads": 8,
    "torch_dtype": "bfloat16",
}


def write_safetensors_model(
    folder: Path,
    *,
    config: dict | None = None,
    tensor_shapes: dict[str, list[int]] | None = None,
    weights_size: int | None = None,
    extra_files: dict[str, str] | None = None,
) -> Path:
    """A folder with config.json, one .safetensors file and a tokenizer file.

    `weights_size` pads the weights file to that many bytes without writing them (a sparse
    file), to test the fit check with realistic sizes.
    """
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text(json.dumps(QWEN3_CONFIG if config is None else config))
    shapes = tensor_shapes or {"embed": [100, 8], "head": [8, 4]}
    header, offset = {}, 0
    for name, shape in shapes.items():
        size = 2
        for dim in shape:
            size *= dim
        header[name] = {"dtype": "BF16", "shape": shape, "data_offsets": [offset, offset + size]}
        offset += size
    header_bytes = json.dumps(header).encode()
    weights = folder / "model.safetensors"
    with weights.open("wb") as file:
        file.write(struct.pack("<Q", len(header_bytes)) + header_bytes + b"\0" * offset)
        if weights_size is not None:
            file.truncate(weights_size)
    (folder / "tokenizer.json").write_text('{"version": "1.0"}')
    for name, content in (extra_files or {}).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(content)
    return folder


def _string(value: str) -> bytes:
    data = value.encode()
    return struct.pack("<Q", len(data)) + data


def _metadata_entry(key: str, value) -> bytes:
    if isinstance(value, str):
        return _string(key) + struct.pack("<I", 8) + _string(value)
    if isinstance(value, list):
        # A long list of strings, like a tokenizer vocabulary.
        items = b"".join(_string(v) for v in value)
        return _string(key) + struct.pack("<IIQ", 9, 8, len(value)) + items
    return _string(key) + struct.pack("<II", 4, value)


def write_gguf_model(
    path: Path,
    *,
    architecture: str = "qwen3",
    block_count: int = 28,
    head_count: int = 16,
    head_count_kv: int | None = 8,
    key_length: int | None = 128,
    embedding_length: int = 1024,
    context_length: int = 40960,
    file_type: int = 7,
    tensor_shapes: list[list[int]] | None = None,
    omit: tuple[str, ...] = (),
) -> Path:
    """A valid GGUF v3 file with Qwen3-like metadata, two tiny tensors and a fake vocabulary."""
    metadata: dict = {
        "general.architecture": architecture,
        "general.file_type": file_type,
        f"{architecture}.block_count": block_count,
        f"{architecture}.attention.head_count": head_count,
        f"{architecture}.embedding_length": embedding_length,
        f"{architecture}.context_length": context_length,
        "tokenizer.ggml.tokens": [f"tok{i}" for i in range(5000)],
    }
    if head_count_kv is not None:
        metadata[f"{architecture}.attention.head_count_kv"] = head_count_kv
    if key_length is not None:
        metadata[f"{architecture}.attention.key_length"] = key_length
    for key in omit:
        metadata.pop(key, None)

    shapes = tensor_shapes or [[100, 8], [8, 4]]
    body = b"GGUF" + struct.pack("<IQQ", 3, len(shapes), len(metadata))
    body += b"".join(_metadata_entry(k, v) for k, v in metadata.items())
    for index, shape in enumerate(shapes):
        body += _string(f"tensor{index}") + struct.pack("<I", len(shape))
        body += struct.pack(f"<{len(shape)}Q", *shape) + struct.pack("<IQ", 8, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body + b"\0" * 256)
    return path
