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
        )


class RolloutList(BaseModel):
    data: list[RolloutItem]


class RollbackResult(BaseModel):
    outcome: str
    rollout: RolloutItem
