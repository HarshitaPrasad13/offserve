import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI

from controlplane.core import site_settings
from controlplane.core.config import SITE_SETTINGS, Settings
from controlplane.core.db import create_engine, create_sessionmaker
from controlplane.core.http_errors import install_error_handlers
from controlplane.core.permissions import ADMIN_PREFIX
from controlplane.core.security import require_internal_token, require_permission
from controlplane.core.tls import verify_with
from controlplane.features.audit.middleware import AuditMiddleware
from controlplane.features.audit.router import router as audit_router
from controlplane.features.deployments.reconciler import Clock, Reconciler, utc_now
from controlplane.features.deployments.router import internal_router
from controlplane.features.deployments.router import router as deployments_router
from controlplane.features.deployments.service import DeployLimits
from controlplane.features.evals import service as evals_service
from controlplane.features.evals.asker import Asker, http_asker
from controlplane.features.evals.router import router as evals_router
from controlplane.features.evals.runner import EvalRunner
from controlplane.features.keys.router import router as keys_router
from controlplane.features.metrics.router import router as metrics_router
from controlplane.features.metrics.service import Metrics
from controlplane.features.registry.router import router as registry_router
from controlplane.features.rollouts.controller import GateRuntime, RolloutController
from controlplane.features.rollouts.gateway_metrics import GatewayMetrics, http_gateway_metrics
from controlplane.features.rollouts.router import router as rollouts_router
from controlplane.features.teams.router import router as teams_router
from controlplane.features.traffic.router import router as traffic_router
from controlplane.features.users.passwords import LoginLimiter, Passwords
from controlplane.features.users.router import open_router as login_router
from controlplane.features.users.router import router as users_router
from controlplane.runtime.driver import RuntimeDriver
from controlplane.runtime.engines import build_adapters
from controlplane.runtime.health import (
    BusyProbe,
    HealthProbe,
    http_busy_probe,
    http_health_probe,
)


def create_app(
    settings: Settings | None = None,
    driver: RuntimeDriver | None = None,
    probe: HealthProbe | None = None,
    busy_probe: BusyProbe | None = None,
    eval_asker: Asker | None = None,
    clock: Clock = utc_now,
    gateway_metrics: GatewayMetrics | None = None,
) -> FastAPI:
    """Build the app. Tests pass a fake `driver`, `probe`, `busy_probe`, `eval_asker`,
    `clock` and `gateway_metrics` instead of Docker, HTTP and the real time."""
    # Settings() raises if CONTROLPLANE_ADMIN_TOKEN, _ROUTES_TOKEN or _METRICS_TOKEN is missing
    # or too short, so the app refuses to start without safe tokens. A wrong value in .env stops
    # it with one line naming the setting (Phase 7).
    settings = settings or site_settings.load(Settings, SITE_SETTINGS)
    engine = create_engine(settings.database_url)
    sessionmaker = create_sessionmaker(engine)
    if driver is None:
        driver = _docker_driver(settings)
    probe_client = httpx.AsyncClient()
    # The gateway serves HTTPS (Phase 5 step 6): trust only the local CA, check its name.
    gateway_client = httpx.AsyncClient(verify=verify_with(settings.ca_file))
    metrics = Metrics()
    # Eval cases can take up to a minute each, so they get their own client.
    eval_client = httpx.AsyncClient()
    evals = EvalRunner(sessionmaker, eval_asker or http_asker(eval_client), clock)
    rollouts = RolloutController(
        sessionmaker,
        clock,
        GateRuntime(settings.evals_dir, evals, settings.allow_fake_engine),
        gateway_metrics
        or http_gateway_metrics(
            gateway_client, settings.gateway_url, settings.metrics_token.get_secret_value()
        ),
    )
    reconciler = Reconciler(
        engine=engine,
        sessionmaker=sessionmaker,
        driver=driver,
        adapters=build_adapters(
            settings.vllm_image,
            settings.llamacpp_image,
            settings.fake_engine_image,
            settings.install_id,
            settings.llamacpp_cache_ram_mb,
        ),
        probe=probe or http_health_probe(probe_client),
        host_models_dir=settings.host_models_dir,
        busy_probe=busy_probe or http_busy_probe(probe_client),
        drain_timeout_seconds=settings.drain_timeout_seconds,
        clock=clock,
        metrics=metrics,
        after_pass=rollouts.tick,
        allow_fake_engine=settings.allow_fake_engine,
        models_dir=settings.models_dir,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with sessionmaker() as session:
            await evals_service.fail_interrupted(session, clock())
        loop_task = None
        if settings.reconcile_interval_seconds > 0:
            loop_task = asyncio.create_task(
                reconciler.run_forever(settings.reconcile_interval_seconds)
            )
        try:
            yield
        finally:
            if loop_task is not None:
                loop_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await loop_task
            await evals.close()
            await eval_client.aclose()
            await probe_client.aclose()
            await gateway_client.aclose()
            await engine.dispose()

    # No /docs, /redoc or /openapi.json: they would describe every endpoint to anyone who
    # can reach the port (Phase 5 step 3 rule 8).
    app = FastAPI(
        title="offserve control plane",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker
    app.state.driver = driver
    app.state.reconciler = reconciler
    app.state.evals = evals
    app.state.clock = clock
    app.state.metrics = metrics
    app.state.passwords = Passwords()
    app.state.login_limiter = LoginLimiter()
    app.state.deploy_limits = DeployLimits.from_gb(
        gpu_memory_gb=settings.gpu_memory_gb,
        cpu_memory_gb=settings.cpu_memory_gb,
        gpu_share_limit=settings.gpu_share_limit,
        default_gpu_share=settings.default_gpu_share,
        default_max_model_len=settings.default_max_model_len,
        gpu_overhead_gb=settings.gpu_overhead_gb,
        cpu_overhead_gb=settings.cpu_overhead_gb,
        llamacpp_cache_ram_mb=settings.llamacpp_cache_ram_mb,
        allow_fake_engine=settings.allow_fake_engine,
    )
    install_error_handlers(app)
    app.add_middleware(AuditMiddleware)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(login_router, prefix=ADMIN_PREFIX)
    logged_in = [Depends(require_permission)]
    for router in (
        users_router,
        teams_router,
        keys_router,
        registry_router,
        deployments_router,
        evals_router,
        traffic_router,
        rollouts_router,
        audit_router,
    ):
        app.include_router(router, prefix=ADMIN_PREFIX, dependencies=logged_in)
    app.include_router(
        internal_router, dependencies=[Depends(require_internal_token("routes_token"))]
    )
    app.include_router(metrics_router)
    return app


def _docker_driver(settings: Settings) -> RuntimeDriver:
    if not settings.host_models_dir:
        raise RuntimeError(
            "CONTROLPLANE_HOST_MODELS_DIR is required: the models folder as the Docker host "
            "sees it (MODELS_DIR in .env)"
        )
    # Imported here so tests that pass their own driver do not need Docker at all.
    from controlplane.runtime.docker_driver import DockerDriver

    return DockerDriver(settings.docker_network, install=settings.install_id)
