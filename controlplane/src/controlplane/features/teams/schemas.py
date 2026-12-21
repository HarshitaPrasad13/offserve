from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

TEAM_NAME_PATTERN = r"^[a-z0-9_-]{1,64}$"

TeamName = Annotated[str, Field(pattern=TEAM_NAME_PATTERN)]
Burst = Annotated[int, Field(ge=1, le=1_000_000)]
RefillPerSecond = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class CreateTeamRequest(BaseModel):
    """Limits left out use the control plane's defaults."""

    model_config = ConfigDict(extra="forbid")

    name: TeamName
    burst: Burst | None = None
    refill_per_second: RefillPerSecond | None = None


class UpdateTeamRequest(BaseModel):
    """Only the limits that are given change."""

    model_config = ConfigDict(extra="forbid")

    burst: Burst | None = None
    refill_per_second: RefillPerSecond | None = None

    @model_validator(mode="after")
    def _has_a_change(self) -> Self:
        if self.burst is None and self.refill_per_second is None:
            raise ValueError("give burst, refill_per_second, or both")
        return self


class TeamItem(BaseModel):
    name: str
    burst: int
    refill_per_second: float
    active_keys: int
    created_at: datetime


class TeamList(BaseModel):
    data: list[TeamItem]
