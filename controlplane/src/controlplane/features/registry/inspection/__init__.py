"""Everything the registry learns from model files on disk. No database code here."""

from pathlib import Path

from controlplane.features.registry.inspection.errors import InspectionError, NotAModel
from controlplane.features.registry.inspection.facts import ModelFacts, ModelFileInfo, ModelFormat
from controlplane.features.registry.inspection.fake import looks_like_fake_file, read_fake_file
from controlplane.features.registry.inspection.gguf import looks_like_gguf_file, read_gguf_file
from controlplane.features.registry.inspection.hashing import combined_sha256, file_sha256
from controlplane.features.registry.inspection.paths import resolve_in_models_dir
from controlplane.features.registry.inspection.safetensors import (
    looks_like_safetensors_folder,
    read_safetensors_folder,
)

__all__ = [
    "InspectionError",
    "ModelFacts",
    "ModelFileInfo",
    "ModelFormat",
    "combined_sha256",
    "file_location",
    "file_sha256",
    "inspect_model",
    "resolve_in_models_dir",
]


def inspect_model(location: Path, shown_path: str) -> ModelFacts:
    """Detect the format of the model at `location` and read its details (rules 6 and 8).

    `shown_path` is the path as the user typed it, used in error messages.
    """
    if location.is_dir() and looks_like_safetensors_folder(location):
        return read_safetensors_folder(location)
    if looks_like_gguf_file(location):
        return read_gguf_file(location)
    if looks_like_fake_file(location):
        return read_fake_file(location, shown_path)
    raise NotAModel(shown_path)


def file_location(model_location: Path, file_path: str) -> Path:
    """Where one of a model's files is: inside its folder, or the .gguf file itself."""
    return model_location / file_path if model_location.is_dir() else model_location
