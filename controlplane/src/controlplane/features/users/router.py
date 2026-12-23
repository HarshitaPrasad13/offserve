from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.core.security import (
    CurrentUser,
    require_permission,
    require_setup_token,
    start_login_entry,
)
from controlplane.features.users import service
from controlplane.features.users.passwords import Passwords
from controlplane.features.users.schemas import (
    CreateUserRequest,
    InitRequest,
    LoginRequest,
    LoginResult,
    LogoutResult,
    PasswordRequest,
    UserItem,
    UserList,
)

# Used before anyone is logged in, so not covered by the permission table.
open_router = APIRouter(tags=["login"])
router = APIRouter(tags=["users"])


def _passwords(request: Request) -> Passwords:
    return request.app.state.passwords


@open_router.post(
    "/init", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_setup_token)]
)
async def init(
    body: InitRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> UserItem:
    password_hash = await _passwords(request).hash(body.password.get_secret_value())
    return UserItem.of(await service.create_first_admin(session, body.username, password_hash))


@open_router.post("/login", dependencies=[Depends(start_login_entry)])
async def login(
    body: LoginRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> LoginResult:
    user, token, expires_at = await service.login(
        session,
        request.app.state.login_limiter,
        _passwords(request),
        body.username,
        body.password.get_secret_value(),
        request.app.state.clock(),
    )
    return LoginResult(token=token, expires_at=expires_at, username=user.username, role=user.role)


@router.post("/logout")
async def logout(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> LogoutResult:
    await service.logout(session, current.session_id)
    return LogoutResult()


@router.post("/passwd")
async def change_own_password(
    body: PasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> UserItem:
    return await _set_password(body, request, session, current, current.username)


@router.get("/users")
async def list_users(session: AsyncSession = Depends(get_session)) -> UserList:
    return UserList(data=[UserItem.of(u) for u in await service.list_users(session)])


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: CreateUserRequest, request: Request, session: AsyncSession = Depends(get_session)
) -> UserItem:
    password_hash = await _passwords(request).hash(body.password.get_secret_value())
    return UserItem.of(
        await service.create_user(session, body.username, body.role, body.team, password_hash)
    )


@router.post("/users/{name}/disable")
async def disable_user(
    name: str, request: Request, session: AsyncSession = Depends(get_session)
) -> UserItem:
    return UserItem.of(await service.disable(session, name, request.app.state.clock()))


@router.post("/users/{name}/enable")
async def enable_user(name: str, session: AsyncSession = Depends(get_session)) -> UserItem:
    return UserItem.of(await service.enable(session, name))


@router.post("/users/{name}/reset-password")
async def reset_password(
    name: str,
    body: PasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> UserItem:
    return await _set_password(body, request, session, current, name)


async def _set_password(
    body: PasswordRequest,
    request: Request,
    session: AsyncSession,
    current: CurrentUser,
    username: str,
) -> UserItem:
    password_hash = await _passwords(request).hash(body.password.get_secret_value())
    # Whoever changes a password stays logged in themselves.
    return UserItem.of(
        await service.set_password(
            session, username, password_hash, keep_session=current.session_id
        )
    )
