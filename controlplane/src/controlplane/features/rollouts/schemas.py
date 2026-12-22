import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from controlplane.core.names import ModelName, Version
from controlplane.features.rollouts.models import Rollout

# Rule 3: 10 seconds to 24 hours per step.
MIN_STEP_SECONDS = 10
MAX_STEP_SECONDS = 24 * 3600


class StartRolloutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ModelName
    version: Version
    canary: Annotated[StrictInt, Field(ge=1, le=99)] = 10
    then: Annotated[StrictInt, Field(ge=1, le=99)] = 50
    step_seconds: Annotated[StrictInt, Field(ge=MIN_STEP_SECONDS, le=MAX_STEP_SECONDS)] = 600
    # Step 5: the golden dataset ("general:1"; default the newest "general"), the canary chats
    # a step needs, and the speed check.
    dataset: str | None = None
    min_requests: Annotated[StrictInt, Field(ge=1, le=1_000_000)] = 20
    speed_check: bool = True

    @model_validator(mode="after")
    def then_above_canary(self) -> Self:
        if self.then <= self.canary:
            raise ValueError("--then must be above --canary and below 100")
        return self


class RolloutItem(BaseModel):
    model: str
    old_version: str
    new_version: str
    state: str
    # The new version's share of the chats now.
    traffic_percent: int
    canary_percent: int
    then_percent: int
    step_seconds: int
    next_step_at: datetime | None
    reason: str | None
    started_at: datetime
    finished_at: datetime | None
    dataset: str | None
    dataset_version: int | None
    eval_run_id: uuid.UUID | None
    old_score: float | None
    eval_score: float | None
    pass_mark: float | None
    min_requests: int
    speed_check: bool
    # Canary chats still missing before this step may move on; None outside the canary.
    canary_chats_needed: int | None

    @classmethod
    def of(cls, rollout: Rollout) -> "RolloutItem":
        return cls(
            model=rollout.name,
            old_version=rollout.old_version,
            new_version=rollout.new_version,
            state=rollout.state,
            traffic_percent=rollout.traffic_percent,
            canary_percent=rollout.canary_percent,
            then_percent=rollout.then_percent,
            step_seconds=rollout.step_seconds,
            next_step_at=rollout.next_step_at,
            reason=rollout.reason,
            started_at=rollout.started_at,
            finished_at=rollout.finished_at,
            dataset=rollout.dataset,
            dataset_version=rollout.dataset_version,
            eval_run_id=rollout.eval_run_id,
            old_score=rollout.old_score,
            eval_score=rollout.eval_score,
            pass_mark=rollout.pass_mark,
            min_requests=rollout.min_requests,
            speed_check=rollout.speed_check,
            canary_chats_needed=rollout.canary_chats_needed,
        )


class RolloutList(BaseModel):
    data: list[RolloutItem]


class RollbackResult(BaseModel):
    outcome: str
    rollout: RolloutItem
