from fastapi import APIRouter, Header, Request, Response

from gateway.core.errors import ApiError
from gateway.core.tokens import bearer_matches
from gateway.features.metrics.service import CONTENT_TYPE

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request, authorization: str | None = Header(default=None)) -> Response:
    """For Prometheus and the control plane: needs METRICS_TOKEN, not an API key (Phase 5
    step 3 rule 7); counts only, no secrets (Phase 3 rule 8)."""
    expected = request.app.state.settings.metrics_token.get_secret_value()
    if not bearer_matches(authorization, expected):
        raise ApiError(
            401, "invalid_token", "missing or wrong token", headers={"WWW-Authenticate": "Bearer"}
        )
    return Response(request.app.state.metrics.render(), media_type=CONTENT_TYPE)
