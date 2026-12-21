"""Turning a user's path into a real location inside the models folder (rule 3)."""

from pathlib import Path, PurePosixPath

from controlplane.features.registry.inspection.errors import NothingAtPath, PathOutsideModelsDir


def resolve_in_models_dir(models_dir: str, relative_path: str) -> Path:
    """Return the real location of `relative_path` inside `models_dir`.

    Refuses absolute paths, `..` that climbs out, and symlinks that point outside. Following
    symlinks first (resolve) means a link inside the folder cannot be used to escape it.
    """
    if not relative_path or PurePosixPath(relative_path).is_absolute():
        raise PathOutsideModelsDir()
    root = Path(models_dir).resolve()
    target = (root / relative_path).resolve()
    # The models folder itself is not "inside" it either: `.` names no single model.
    if root not in target.parents:
        raise PathOutsideModelsDir()
    if not target.exists():
        raise NothingAtPath(relative_path)
    return target
