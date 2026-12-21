from fastapi import APIRouter, Depends, Request

from gateway.features.auth.dependencies import require_key
from gateway.features.auth.models import KeyRecord
from gateway.features.routing.dependencies import loaded_routes

router = APIRouter()


@router.get("/v1/models")
async def list_models(request: Request, key: KeyRecord = Depends(require_key)) -> dict:
    """Models with at least one ready copy that this key may use (rule 55)."""
    models = [m for m in loaded_routes(request).ready_models() if key.allows(m)]
    data = [{"id": m, "object": "model", "created": 0, "owned_by": "offserve"} for m in models]
    return {"object": "list", "data": data}
