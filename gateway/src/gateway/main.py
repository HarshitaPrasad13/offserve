import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable

import httpx
from fastapi import FastAPI

from gateway.core import site_settings
from gateway.core.config import SITE_SETTINGS, Settings
from gateway.core.errors import install_error_handlers
from gateway.core.logging import setup_logging
from gateway.core.request_context import RequestContextMiddleware
from gateway.core.upstream import create_upstream_client
from gateway.features.auth.repository import postgres_key_loader
from gateway.features.auth.service import KeyCache, KeyLoader
from gateway.features.chat.router import router as chat_router
from gateway.features.metrics.router import router as metrics_router
from gateway.features.metrics.service import Metrics, MetricsMiddleware
from gateway.features.models.router import router as models_router
from gateway.features.ratelimit.service import RateLimiter
from gateway.features.routing.repository import controlplane_route_loader
from gateway.features.routing.service import Balancer, RouteLoader, RouteTable


def create_app(
    settings: Settings | None = None,
    key_loader: KeyLoader | None = None,
    upstream_transport: httpx.AsyncBaseTransport | None = None,
    route_loader: RouteLoader | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    # A wrong value in .env stops the start with one line naming the setting (Phase 7).
    settings = settings or site_settings.load(Settings, SITE_SETTINGS)
    setup_logging()
    if key_loader is None:
        if not settings.database_url:
            raise RuntimeError("GATEWAY_DATABASE_URL is required")
        key_loader = postgres_key_loader(settings.database_url)
    if route_loader is None:
        route_loader = controlplane_route_loader(
            settings.controlplane_url,
            settings.routes_token.get_secret_value(),
            ca_file=settings.ca_file,
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.upstream = create_upstream_client(settings, upstream_transport)
        # If a first load fails we still start; requests get 503 until a refresh works.
        await app.state.key_cache.refresh()
        await app.state.routes.refresh()
        refreshers = [
            asyncio.create_task(app.state.key_cache.refresh_forever(settings.key_refresh_seconds)),
            asyncio.create_task(app.state.routes.refresh_forever(settings.routes_refresh_seconds)),
        ]
        try:
            yield
        finally:
            for refresher in refreshers:
                refresher.cancel()
            for refresher in refreshers:
                with contextlib.suppress(asyncio.CancelledError):
                    await refresher
            await app.state.upstream.aclose()

    app = FastAPI(title="offserve gateway", lifespan=lifespan, openapi_url=None)
    app.state.settings = settings
    app.state.key_cache = KeyCache(key_loader)
    app.state.rate_limiter = RateLimiter()
    app.state.routes = RouteTable(route_loader, clock)
    app.state.balancer = Balancer()
    app.state.metrics = Metrics()

    install_error_handlers(app)
    # Added first, so it runs inside RequestContextMiddleware and can read its context.
    app.add_middleware(
        MetricsMiddleware,
        metrics=app.state.metrics,
        known_model=lambda name: app.state.routes.lookup(name) is not None,
    )
    app.add_middleware(RequestContextMiddleware)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    app.include_router(metrics_router)
    app.include_router(models_router)
    app.include_router(chat_router)
    return app
