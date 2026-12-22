from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from controlplane.core.names import ModelName, Version
from controlplane.features.evals.models import EvalRun

# `general` (its newest version) or `general:1`.
DatasetSpec = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*(:[1-9][0-9]*)?$")]


class StartEvalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ModelName
    version: Version
    dataset: DatasetSpec | None = None


class CaseResultItem(BaseModel):
    id: str
    check: str
    passed: bool
    answer: str | None
    error: str | None


class EvalRunItem(BaseModel):
    id: str
    name: str
    version: str
    dataset: str
    dataset_version: int
    dataset_sha256: str
    state: str
    score: float | None
    passed: int
    done: int
    total: int
    started_at: datetime
    finished_at: datetime | None
    duration_seconds: float | None
    reason: str | None
    settings: dict[str, Any]

    @classmethod
    def of(cls, run: EvalRun) -> "EvalRunItem":
        took = None
        if run.finished_at is not None:
            took = (run.finished_at - run.started_at).total_seconds()
        return cls(
            id=str(run.id),
            name=run.version.name,
            version=run.version.version,
            dataset=run.dataset,
            dataset_version=run.dataset_version,
            dataset_sha256=run.dataset_sha256,
            state=run.state,
            score=run.score,
            passed=run.passed,
            done=run.done,
            total=run.total,
            started_at=run.started_at,
            finished_at=run.finished_at,
            duration_seconds=took,
            reason=run.reason,
            settings=run.settings,
        )


class EvalRunDetail(EvalRunItem):
    cases: list[CaseResultItem]

    @classmethod
    def of(cls, run: EvalRun) -> "EvalRunDetail":
        return cls(
            **EvalRunItem.of(run).model_dump(),
            cases=[
                CaseResultItem(
                    id=c.case_id,
                    check=c.check_kind,
                    passed=c.passed,
                    answer=c.answer,
                    error=c.error,
                )
                for c in run.cases
            ],
        )


class EvalScore(BaseModel):
    """The latest finished run's score, shown with the model version (eval rule 25)."""

    score: float
    dataset: str
    dataset_version: int
    finished_at: datetime

    @classmethod
    def of(cls, run: EvalRun | None) -> "EvalScore | None":
        if run is None or run.score is None or run.finished_at is None:
            return None
        return cls(
            score=run.score,
            dataset=run.dataset,
            dataset_version=run.dataset_version,
            finished_at=run.finished_at,
        )
