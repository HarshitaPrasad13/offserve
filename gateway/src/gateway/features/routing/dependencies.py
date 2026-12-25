"""Request checks that depend on the route table, in the order users meet them."""

from fastapi import Request

from gateway.core.errors import ApiError
from gateway.features.auth.models import KeyRecord
from gateway.features.routing.models import ModelRoute
from gateway.features.routing.service import RouteTable


def loaded_routes(request: Request) -> RouteTable:
    """503 until the first model list arrives from the control plane (rule 57)."""
    routes: RouteTable = request.app.state.routes
    if not routes.loaded:
        raise ApiError(
            503,
            "routes_unavailable",
            "the gateway has not loaded the list of models yet, try again shortly",
        )
    return routes


def ready_route(request: Request, model: str, key: KeyRecord) -> ModelRoute:
    """The route for `model`, or the error a user should see: 404, 403 or 503 (rules 52-56;
    Phase 4 drain rules 15 and 16)."""
    route = loaded_routes(request).lookup(model)
    if route is None:
        raise ApiError(404, "model_not_found", f"model '{model}' does not exist")
    if not key.allows(model):
        raise ApiError(403, "model_not_allowed", f"this API key may not use model '{model}'")
    if not route.ready and route.state == "failed":
        # Every copy has failed: it will not come back by itself, so no Retry-After
        # (Phase 4 drain rule 15).
        raise ApiError(
            503,
            "model_failed",
            f"model '{model}' has failed and will not come back by itself; "
            "an admin must deploy it again",
        )
    if not route.ready:
        retry_after = request.app.state.settings.not_ready_retry_after_seconds
        raise ApiError(
            503,
            "model_not_ready",
            f"model '{model}' is not ready yet (state: {route.state})",
            headers={"Retry-After": str(retry_after)},
        )
    return route
