import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from controlplane.features.teams.schemas import TeamName

ModelName = Annotated[str, Field(min_length=1, max_length=256)]


class CreateKeyRequest(BaseModel):
    """The team must already exist; its rate limit is managed through the teams API."""

    model_config = ConfigDict(extra="forbid")

    team: TeamName
    allowed_models: list[ModelName] = Field(default_factory=lambda: ["*"], min_length=1)


class KeyItem(BaseModel):
    id: uuid.UUID
    prefix: str
    team: str
    allowed_models: list[str]
    created_at: datetime
    revoked_at: datetime | None


class KeyList(BaseModel):
    data: list[KeyItem]


class CreatedKey(BaseModel):
    """Returned once, on creation. The only place the full key ever appears."""

    id: uuid.UUID
    key: str
    prefix: str
    team: str
    allowed_models: list[str]
    created_at: datetime
