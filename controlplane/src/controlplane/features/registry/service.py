"""The model registry: what models exist, where their files are, and their hashes."""

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.engines import FakeEngineOff, is_fake_path
from controlplane.features.registry import inspection
from controlplane.features.registry.errors import (
    LicenseMismatch,
    LicenseRequired,
    VersionAlreadyRegistered,
    VersionNotRegistered,
)
from controlplane.features.registry.inspection import ModelFacts
from controlplane.features.registry.models import Model, ModelFile, ModelVersion


@dataclass(frozen=True)
class NewVersion:
    path: str
    name: str
    version: str
    license: str | None
    description: str | None
    added_by: str
    # Phase 4 step 5 rule 24: fake engine files only with CONTROLPLANE_ALLOW_FAKE_ENGINE.
    allow_fake_engine: bool = False


class FileProblem(StrEnum):
    CHANGED = "changed"
    MISSING = "missing"


@dataclass(frozen=True)
class VerifyProblem:
    file: str
    problem: FileProblem


@dataclass(frozen=True)
class _HashedModel:
    facts: ModelFacts
    file_hashes: dict[str, str]


async def register_version(session: AsyncSession, models_dir: str, new: NewVersion) -> ModelVersion:
    """Read, hash and store a model version found in the models folder (rules 4 to 14).

    The cheap checks (duplicates, licence) run first, so a mistake is reported at once instead
    of after minutes of hashing. No transaction is kept open while the files are hashed.
    """
    if is_fake_path(new.path) and not new.allow_fake_engine:
        raise FakeEngineOff()
    model = await _get_model(session, new.name)
    if model is not None and await _find_version(session, new.name, new.version):
        raise VersionAlreadyRegistered(new.name, new.version)
    license_ = _check_license(model, new)
    await session.rollback()

    location = inspection.resolve_in_models_dir(models_dir, new.path)
    hashed = await asyncio.to_thread(_inspect_and_hash, location, new.path)

    model = await _get_model(session, new.name)
    if model is None:
        model = Model(name=new.name, license=license_, description=new.description)
        session.add(model)
    elif new.description is not None:
        model.description = new.description
    facts = hashed.facts
    version = ModelVersion(
        model=model,
        version=new.version,
        path=new.path,
        format=facts.format.value,
        size_bytes=facts.size_bytes,
        weights_bytes=facts.weights_bytes,
        sha256=inspection.combined_sha256(hashed.file_hashes.items()),
        quantization=facts.quantization,
        parameter_count=facts.parameter_count,
        num_layers=facts.num_layers,
        num_kv_heads=facts.num_kv_heads,
        head_dim=facts.head_dim,
        kv_bytes_per_value=facts.kv_bytes_per_value,
        max_context=facts.max_context,
        added_by=new.added_by,
        files=[
            ModelFile(path=f.path, size_bytes=f.size_bytes, sha256=hashed.file_hashes[f.path])
            for f in facts.files
        ],
    )
    session.add(version)
    try:
        await session.commit()
    except IntegrityError:
        # Someone registered the same name and version while we were hashing.
        await session.rollback()
        raise VersionAlreadyRegistered(new.name, new.version) from None
    return await get_version(session, new.name, new.version)


async def list_versions(session: AsyncSession) -> list[ModelVersion]:
    result = await session.execute(
        select(ModelVersion).join(Model).order_by(Model.name, ModelVersion.created_at)
    )
    return list(result.scalars())


async def get_version(session: AsyncSession, name: str, version: str) -> ModelVersion:
    found = await _find_version(session, name, version)
    if found is None:
        raise VersionNotRegistered(name, version)
    return found


async def verify_version(
    session: AsyncSession, models_dir: str, name: str, version: str
) -> list[VerifyProblem]:
    """Hash the files again and list every one that changed or is missing (rule 17)."""
    found = await get_version(session, name, version)
    path, stored = found.path, {f.path: f.sha256 for f in found.files}
    # Hashing can take minutes: do not keep the transaction open meanwhile.
    await session.rollback()
    return await asyncio.to_thread(_verify_files, models_dir, path, stored)


async def delete_version(session: AsyncSession, name: str, version: str) -> ModelVersion:
    """Forget a version (never its files). The model goes too when its last version does."""
    found = await get_version(session, name, version)
    await session.delete(found)
    await session.flush()
    remaining = await session.scalar(
        select(func.count())
        .select_from(ModelVersion)
        .where(ModelVersion.model_id == found.model_id)
    )
    if remaining == 0:
        await session.execute(delete(Model).where(Model.id == found.model_id))
    await session.commit()
    return found


def missing_files(models_dir: str, found: ModelVersion) -> list[str]:
    """Files of this version that are no longer on disk. Quick: no hashing (rule 25)."""
    try:
        location = inspection.resolve_in_models_dir(models_dir, found.path)
    except inspection.InspectionError:
        return [f.path for f in found.files]
    return [f.path for f in found.files if not inspection.file_location(location, f.path).is_file()]


async def _get_model(session: AsyncSession, name: str) -> Model | None:
    return await session.scalar(select(Model).where(Model.name == name))


async def _find_version(session: AsyncSession, name: str, version: str) -> ModelVersion | None:
    return await session.scalar(
        select(ModelVersion)
        .join(Model)
        .where(Model.name == name, ModelVersion.version == version)
        .execution_options(populate_existing=True)
    )


def _check_license(model: Model | None, new: NewVersion) -> str:
    """The licence is given once, for a new model, and can never silently change (rule 13)."""
    if model is None:
        if not new.license:
            raise LicenseRequired(new.name)
        return new.license
    if new.license and new.license.lower() != model.license.lower():
        raise LicenseMismatch(new.name, model.license, new.license)
    return model.license


def _inspect_and_hash(location: Path, shown_path: str) -> _HashedModel:
    facts = inspection.inspect_model(location, shown_path)
    hashes = {
        f.path: inspection.file_sha256(inspection.file_location(location, f.path))
        for f in facts.files
    }
    return _HashedModel(facts=facts, file_hashes=hashes)


def _verify_files(models_dir: str, path: str, stored: dict[str, str]) -> list[VerifyProblem]:
    try:
        location = inspection.resolve_in_models_dir(models_dir, path)
    except inspection.InspectionError:
        return [VerifyProblem(file, FileProblem.MISSING) for file in sorted(stored)]
    problems = []
    for file, expected in sorted(stored.items()):
        file_path = inspection.file_location(location, file)
        if not file_path.is_file():
            problems.append(VerifyProblem(file, FileProblem.MISSING))
        elif inspection.file_sha256(file_path) != expected:
            problems.append(VerifyProblem(file, FileProblem.CHANGED))
    return problems
