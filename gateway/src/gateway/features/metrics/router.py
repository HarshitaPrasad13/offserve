from fastapi import APIRouter, Request, Response

from gateway.features.metrics.service import CONTENT_TYPE

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """For Prometheus. No API key, like /healthz (rule 7); counts only, no secrets (rule 8)."""
    return Response(request.app.state.metrics.render(), media_type=CONTENT_TYPE)
