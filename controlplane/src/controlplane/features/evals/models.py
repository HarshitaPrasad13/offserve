import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from controlplane.core.db import Base
from controlplane.features.registry.models import ModelVersion


class EvalRun(Base):
    """One eval of one model version against one dataset version (eval rule 22)."""

    __tablename__ = "eval_runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="CASCADE")
    )
    dataset: Mapped[str] = mapped_column(Text)
    dataset_version: Mapped[int]
    dataset_sha256: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    score: Mapped[float | None]
    passed: Mapped[int] = mapped_column(default=0)
    done: Mapped[int] = mapped_column(default=0)
    total: Mapped[int]
    settings: Mapped[dict] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)

    version: Mapped[ModelVersion] = relationship(lazy="joined")
    cases: Mapped[list["EvalCaseResult"]] = relationship(
        lazy="selectin", order_by="EvalCaseResult.position", passive_deletes=True
    )


class EvalCaseResult(Base):
    """How one case of a run went (eval rule 23)."""

    __tablename__ = "eval_case_results"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"))
    position: Mapped[int]
    case_id: Mapped[str] = mapped_column(Text)
    check_kind: Mapped[str] = mapped_column(Text)
    passed: Mapped[bool]
    answer: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
