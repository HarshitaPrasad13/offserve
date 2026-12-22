"""Turning the features' own errors into HTTP answers, in one place.

Services raise plain exceptions with a message for the user and know nothing about HTTP.
This table decides each one's status code; the body is `{"detail": message}`, the same shape
FastAPI uses for its own errors, so the CLI shows every error the same way.
"""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from controlplane.core.engines import FakeEngineOff
from controlplane.features.deployments import errors as deployment_errors
from controlplane.features.evals import errors as eval_errors
from controlplane.features.registry import errors as registry_errors
from controlplane.features.registry.inspection import InspectionError
from controlplane.features.rollouts import errors as rollout_errors
from controlplane.features.traffic import errors as traffic_errors

STATUS_FOR_ERROR: dict[type[Exception], int] = {
    # Rule 18: unknown names.
    registry_errors.VersionNotRegistered: status.HTTP_404_NOT_FOUND,
    deployment_errors.NotDeployed: status.HTTP_404_NOT_FOUND,
    # Rule 12 and 13: conflicts with what is already stored.
    registry_errors.VersionAlreadyRegistered: status.HTTP_409_CONFLICT,
    registry_errors.LicenseMismatch: status.HTTP_409_CONFLICT,
    registry_errors.VersionInUse: status.HTTP_409_CONFLICT,
    deployment_errors.SettingConflict: status.HTTP_409_CONFLICT,
    deployment_errors.StillStopping: status.HTTP_409_CONFLICT,
    deployment_errors.StillDraining: status.HTTP_409_CONFLICT,
    # Input that cannot be used.
    registry_errors.LicenseRequired: status.HTTP_400_BAD_REQUEST,
    InspectionError: status.HTTP_400_BAD_REQUEST,
    # Rules 24 to 29: a valid request that cannot be done.
    deployment_errors.ContextTooLong: status.HTTP_422_UNPROCESSABLE_CONTENT,
    deployment_errors.FilesMissing: status.HTTP_422_UNPROCESSABLE_CONTENT,
    deployment_errors.GpuShareNotForCpu: status.HTTP_422_UNPROCESSABLE_CONTENT,
    deployment_errors.GpuShareTooBig: status.HTTP_422_UNPROCESSABLE_CONTENT,
    deployment_errors.DoesNotFit: status.HTTP_422_UNPROCESSABLE_CONTENT,
    # Phase 4 evals (eval rules 8, 9, 17 to 19, 24).
    eval_errors.DatasetNotFound: status.HTTP_404_NOT_FOUND,
    eval_errors.RunNotFound: status.HTTP_404_NOT_FOUND,
    eval_errors.NoRuns: status.HTTP_404_NOT_FOUND,
    eval_errors.DatasetChanged: status.HTTP_409_CONFLICT,
    eval_errors.NotReady: status.HTTP_409_CONFLICT,
    eval_errors.AlreadyRunning: status.HTTP_409_CONFLICT,
    eval_errors.DatasetInvalid: status.HTTP_422_UNPROCESSABLE_CONTENT,
    # Phase 4 traffic split (split rules 3 and 5).
    traffic_errors.SameVersion: status.HTTP_422_UNPROCESSABLE_CONTENT,
    traffic_errors.NotReady: status.HTTP_409_CONFLICT,
    # Phase 4 step 5 rule 24: the fake engine switch is off.
    FakeEngineOff: status.HTTP_422_UNPROCESSABLE_CONTENT,
    # Phase 4 rollouts (rollout rules 2, 4, 5, 11 and 13, edge case 1).
    rollout_errors.AlreadyInProgress: status.HTTP_409_CONFLICT,
    rollout_errors.NoReadyVersion: status.HTTP_409_CONFLICT,
    rollout_errors.MoreThanOneReady: status.HTTP_409_CONFLICT,
    rollout_errors.AlreadyServing: status.HTTP_422_UNPROCESSABLE_CONTENT,
    rollout_errors.NothingToRollBack: status.HTTP_409_CONFLICT,
    rollout_errors.NoBaseline: status.HTTP_409_CONFLICT,
    rollout_errors.Finishing: status.HTTP_409_CONFLICT,
    rollout_errors.InProgress: status.HTTP_409_CONFLICT,
}


def install_error_handlers(app: FastAPI) -> None:
    async def handle(request: Request, exc: Exception) -> JSONResponse:
        code = next(s for cls, s in STATUS_FOR_ERROR.items() if isinstance(exc, cls))
        return JSONResponse({"detail": str(exc)}, status_code=code)

    for error_class in STATUS_FOR_ERROR:
        app.add_exception_handler(error_class, handle)
