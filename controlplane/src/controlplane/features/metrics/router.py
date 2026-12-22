import logging

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.db import get_session
from controlplane.features.metrics.service import CONTENT_TYPE, Metrics

log = logging.getLogger("controlplane.metrics")

# Read by Prometheus without a token: counts and model names only (docs/known-limits.md).
router = APIRouter(tags=["metrics"])


@router.get("/metrics")
async def metrics(request: Request, session: AsyncSession = Depends(get_session)) -> Response:
    registry: Metrics = request.app.state.metrics
    try:
        body = await registry.render(session)
    except Exception as exc:
        # 503 makes Prometheus show the control plane as down, rather than zero deployments.
        log.warning("metrics: database not readable (%s)", type(exc).__name__)
        return Response("database not reachable\n", status_code=503, media_type="text/plain")
    return Response(body, media_type=CONTENT_TYPE)
