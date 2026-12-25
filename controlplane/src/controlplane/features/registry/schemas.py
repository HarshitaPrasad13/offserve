from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from controlplane.core.engines import engine_for_format
from controlplane.core.names import ModelName, Version
from controlplane.features.evals.schemas import EvalScore
from controlplane.features.registry.models import ModelVersion
from controlplane.features.registry.service import VerifyProblem

License = Annotated[str, Field(min_length=1, max_length=128)]


class RegisterModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, Field(min_length=1, max_length=4096)]
    name: ModelName
    version: Version
    license: License | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None


class ModelVersionItem(BaseModel):
    name: str
    version: str
    format: str
    engine: str
    size_bytes: int
    license: str
    created_at: datetime

    @classmethod
    def of(cls, found: ModelVersion) -> "ModelVersionItem":
        return cls(
            name=found.name,
            version=found.version,
            format=found.format,
            engine=engine_for_format(found.format).value,
            size_bytes=found.size_bytes,
            license=found.model.license,
            created_at=found.created_at,
        )


class ModelVersionList(BaseModel):
    data: list[ModelVersionItem]


class ModelFileItem(BaseModel):
    path: str
    size_bytes: int
    sha256: str


class DeploymentSummary(BaseModel):
    state: str


class ModelVersionDetail(ModelVersionItem):
    description: str | None
    path: str
    sha256: str
    quantization: str
    parameter_count: int
    weights_bytes: int
    num_layers: int
    num_kv_heads: int
    head_dim: int
    max_context: int
    added_by: str
    files: list[ModelFileItem]
    deployment: DeploymentSummary | None
    eval_score: EvalScore | None

    @classmethod
    def of_version(
        cls, found: ModelVersion, deployment_state: str | None, eval_score: EvalScore | None = None
    ) -> "ModelVersionDetail":
        return cls(
            **ModelVersionItem.of(found).model_dump(),
            description=found.model.description,
            path=found.path,
            sha256=found.sha256,
            quantization=found.quantization,
            parameter_count=found.parameter_count,
            weights_bytes=found.weights_bytes,
            num_layers=found.num_layers,
            num_kv_heads=found.num_kv_heads,
            head_dim=found.head_dim,
            max_context=found.max_context,
            added_by=found.added_by,
            files=[
                ModelFileItem(path=f.path, size_bytes=f.size_bytes, sha256=f.sha256)
                for f in found.files
            ],
            deployment=DeploymentSummary(state=deployment_state) if deployment_state else None,
            eval_score=eval_score,
        )


class VerifyProblemItem(BaseModel):
    file: str
    problem: str


class VerifyResult(BaseModel):
    ok: bool
    problems: list[VerifyProblemItem]

    @classmethod
    def of(cls, problems: list[VerifyProblem]) -> "VerifyResult":
        return cls(
            ok=not problems,
            problems=[VerifyProblemItem(file=p.file, problem=p.problem.value) for p in problems],
        )
