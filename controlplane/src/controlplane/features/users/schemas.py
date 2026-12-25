from datetime import datetime
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    model_validator,
)

from controlplane.core.permissions import Role
from controlplane.features.teams.schemas import TeamName
from controlplane.features.users.models import User
from controlplane.features.users.passwords import check_length


def _not_admin(username: str) -> str:
    if username == "admin":
        raise ValueError("the username 'admin' is reserved: older models are marked as added by it")
    return username


def _long_enough(password: SecretStr) -> SecretStr:
    check_length(password.get_secret_value())
    return password


Username = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,64}$"), AfterValidator(_not_admin)]
NewPassword = Annotated[SecretStr, AfterValidator(_long_enough)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InitRequest(Body):
    username: Username
    password: NewPassword


class LoginRequest(Body):
    """Deliberately loose: a name or password that could never exist is just a wrong login."""

    username: str = Field(max_length=256)
    password: SecretStr = Field(max_length=1024)


class PasswordRequest(Body):
    password: NewPassword


class CreateUserRequest(Body):
    username: Username
    role: Role
    team: TeamName | None = None
    password: NewPassword

    @model_validator(mode="after")
    def _team_for_deployers_only(self) -> Self:
        if self.role is Role.DEPLOYER and self.team is None:
            raise ValueError("a deployer needs a team")
        if self.role is not Role.DEPLOYER and self.team is not None:
            raise ValueError("only a deployer has a team")
        return self


class UserItem(BaseModel):
    username: str
    role: str
    team: str | None
    disabled: bool
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> Self:
        return cls(
            username=user.username,
            role=user.role,
            team=user.team.name if user.team else None,
            disabled=user.disabled_at is not None,
            created_at=user.created_at,
        )


class UserList(BaseModel):
    data: list[UserItem]


class LoginResult(BaseModel):
    """The only place a login token ever appears."""

    token: str
    expires_at: datetime
    username: str
    role: str


class LogoutResult(BaseModel):
    logged_out: bool = True
