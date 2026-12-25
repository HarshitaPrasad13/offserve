from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from controlplane.core.names import ModelName, Version
from controlplane.features.deployments.models import Deployment
from controlplane.features.deployments.service import ModelRoute


class DeployRequestBody(BaseModel):
    """Options left out keep their current value, or use the defaults for a new deploy."""

    model_config = ConfigDict(extra="forbid")

    name: ModelName
    version: Version
    max_model_len: Annotated[int, Field(ge=1)] | None = None
    gpu_share: Annotated[float, Field(gt=0, le=1)] | None = None


class DeploymentItem(BaseModel):
    name: str
    version: str
    engine: str
    state: str
    desired_state: str
    max_model_len: int
    gpu_share: float | None
    restarts: int
    state_changed_at: datetime
    next_attempt_at: datetime | None
    reason: str | None
    # Its percent of the model name's chats when a traffic split names it (split rule 14).
    traffic_percent: int | None = None

    @classmethod
    def of(cls, deployment: Deployment, traffic_percent: int | None = None) -> "DeploymentItem":
        return cls(
            name=deployment.version.name,
            version=deployment.version.version,
            engine=deployment.engine,
            state=deployment.state,
            desired_state=deployment.desired_state,
            max_model_len=deployment.max_model_len,
            gpu_share=deployment.gpu_share,
            restarts=deployment.restart_count,
            state_changed_at=deployment.state_changed_at,
            next_attempt_at=deployment.next_attempt_at,
            reason=deployment.reason,
            traffic_percent=traffic_percent,
        )


class DeploymentDetail(DeploymentItem):
    saved_logs: str | None

    @classmethod
    def of(cls, deployment: Deployment) -> "DeploymentDetail":
        return cls(**DeploymentItem.of(deployment).model_dump(), saved_logs=deployment.saved_logs)


class DeployResult(BaseModel):
    created: bool
    deployment: DeploymentItem


class UndeployResult(BaseModel):
    already_stopped: bool
    deployment: DeploymentItem
    # The longest a draining deployment waits for its running requests (drain rule 13).
    drain_timeout_seconds: float


class DeploymentList(BaseModel):
    data: list[DeploymentItem]


class LogsResult(BaseModel):
    lines: str
    saved: bool
    state: str


class ReadyCopyItem(BaseModel):
    version: str
    url: str


class RouteItem(BaseModel):
    model: str
    state: str
    ready: list[ReadyCopyItem]
    # Version -> percent of the chats, or None: the least busy ready copy of any version.
    split: dict[str, int] | None
    # The rollout's canary version, or None (Phase 4 step 5 rule 10).
    canary: str | None

    @classmethod
    def of(cls, route: ModelRoute) -> "RouteItem":
        return cls(
            model=route.model,
            state=route.state,
            ready=[ReadyCopyItem(version=c.version, url=c.base_url) for c in route.ready],
            split=route.split,
            canary=route.canary,
        )


class RouteList(BaseModel):
    data: list[RouteItem]
