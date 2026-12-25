from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from controlplane.core.names import Version
from controlplane.features.traffic.service import Share


class SetSplitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Version
    # Whole percents only: 10.5 and "10" are refused (split rule 2).
    percent: Annotated[StrictInt, Field(ge=0, le=100)]
    rest: Version


class ShareItem(BaseModel):
    version: str
    percent: int
    state: str

    @classmethod
    def of(cls, share: Share) -> "ShareItem":
        return cls(version=share.version, percent=share.percent, state=share.state)


class SplitResult(BaseModel):
    model: str
    split: list[ShareItem] | None

    @classmethod
    def of(cls, model: str, shares: list[Share] | None) -> "SplitResult":
        return cls(model=model, split=None if shares is None else [ShareItem.of(s) for s in shares])


class ClearResult(BaseModel):
    model: str
    removed: bool
