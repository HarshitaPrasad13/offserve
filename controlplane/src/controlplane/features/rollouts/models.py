import uuid
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from controlplane.core.db import Base
from controlplane.features.registry.models import Model


class RolloutState(StrEnum):
    # The new version is starting.
    PENDING = "pending"
    # The new version is ready and being scored on a golden dataset (step 5).
    EVALUATING = "evaluating"
    # Its score was below the pass mark, or its eval failed: it never got traffic (step 5).
    FAILED_EVAL = "failed_eval"
    # The new version gets the canary share, then the --then share.
    CANARY = "canary"
    # The new version gets 100%; the old one is draining.
    FINISHING = "finishing"
    COMPLETE = "complete"
    # The old version gets 100% (after being deployed again, after completion); the new one
    # is draining.
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"


ACTIVE = frozenset(
    {
        RolloutState.PENDING,
        RolloutState.EVALUATING,
        RolloutState.CANARY,
        RolloutState.FINISHING,
        RolloutState.ROLLING_BACK,
    }
)


class Rollout(Base):
    __tablename__ = "rollouts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"))
    old_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL")
    )
    new_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="SET NULL")
    )
    old_version: Mapped[str] = mapped_column(Text)
    new_version: Mapped[str] = mapped_column(Text)
    canary_percent: Mapped[int]
    then_percent: Mapped[int]
    step_seconds: Mapped[int]
    state: Mapped[str] = mapped_column(Text)
    traffic_percent: Mapped[int]
    step_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    after_completion: Mapped[bool] = mapped_column(default=False)
    reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The eval gate (step 5 rules 1 to 8).
    dataset: Mapped[str | None] = mapped_column(Text)
    dataset_version: Mapped[int | None]
    eval_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("eval_runs.id", ondelete="SET NULL")
    )
    old_score: Mapped[float | None]
    eval_score: Mapped[float | None]
    pass_mark: Mapped[float | None]
    # The canary checks (step 5 rules 11 to 17).
    min_requests: Mapped[int] = mapped_column(default=20)
    speed_check: Mapped[bool] = mapped_column(default=True)
    step_counts: Mapped[dict | None] = mapped_column(JSONB)
    canary_chats: Mapped[int] = mapped_column(default=0)

    model: Mapped[Model] = relationship(lazy="joined")

    @property
    def name(self) -> str:
        return self.model.name

    @property
    def next_step_at(self) -> datetime | None:
        """When the canary takes its next step; None outside the canary."""
        if self.state != RolloutState.CANARY.value or self.step_started_at is None:
            return None
        return self.step_started_at + timedelta(seconds=self.step_seconds)

    @property
    def canary_chats_needed(self) -> int | None:
        """Canary chats still missing in this step before it may move on (rule 17)."""
        if self.state != RolloutState.CANARY.value:
            return None
        return max(self.min_requests - self.canary_chats, 0)
