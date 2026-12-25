import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.audit import SCOPE_KEY
from controlplane.core.db import get_session
from controlplane.core.security import CurrentUser, require_permission
from controlplane.features.keys import service
from controlplane.features.keys.models import ApiKey
from controlplane.features.keys.schemas import CreatedKey, CreateKeyRequest, KeyItem, KeyList

router = APIRouter(prefix="/keys", tags=["keys"])


def _item(api_key: ApiKey) -> KeyItem:
    return KeyItem(
        id=api_key.id,
        prefix=api_key.prefix,
        team=api_key.team.name,
        allowed_models=api_key.allowed_models,
        created_at=api_key.created_at,
        revoked_at=api_key.revoked_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_key(
    body: CreateKeyRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> CreatedKey:
    if not current.may_use_team(body.team):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"a deployer may create keys only for their own team ({current.team})",
        )
    # Made here so the audit entry names the key (its id and display prefix, never the key).
    key_id, new_key = uuid.uuid4(), service.generate_key()
    pending = request.scope.get(SCOPE_KEY)
    if pending is not None:
        pending.entry.target = str(key_id)
        pending.entry.details["prefix"] = new_key[: service.DISPLAY_PREFIX_LENGTH]
    try:
        api_key, key = await service.create_key(
            session,
            team_name=body.team,
            allowed_models=body.allowed_models,
            key_id=key_id,
            key=new_key,
        )
    except service.TeamNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"team '{exc.team_name}' does not exist; create the team first",
        ) from None
    return CreatedKey(
        id=api_key.id,
        key=key,
        prefix=api_key.prefix,
        team=api_key.team.name,
        allowed_models=api_key.allowed_models,
        created_at=api_key.created_at,
    )


@router.get("")
async def list_keys(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> KeyList:
    keys = await service.list_keys(session)
    return KeyList(data=[_item(k) for k in keys if current.may_use_team(k.team.name)])


@router.post("/{key_id}/revoke")
async def revoke_key(
    key_id: str,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_permission),
) -> KeyItem:
    try:
        parsed_id = uuid.UUID(key_id)
    except ValueError:
        parsed_id = None
    api_key = (
        await service.revoke_key(session, parsed_id, may_use_team=current.may_use_team)
        if parsed_id
        else None
    )
    if api_key is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    return _item(api_key)
