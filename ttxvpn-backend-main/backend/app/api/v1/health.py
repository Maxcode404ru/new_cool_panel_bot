from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.services.readiness import readiness
from app.services.health import health

router = APIRouter(prefix="/health", tags=["health"])

LIVENESS_PATH = "/api/health/live"
READINESS_PATH = "/api/health/ready"


class LivenessResponse(BaseModel):
    status: str


class ReadinessResponse(BaseModel):
    status: str
    reason: str


class DependencyResponse(BaseModel):
    status: Literal["healthy", "degraded", "unknown"]
    remnawave: Literal["up", "down", "unknown"]
    checked_at: datetime | None = None
    last_failure_kind: str | None = None
    consecutive_failures: int = 0


@router.get("/live", response_model=LivenessResponse)
async def liveness() -> LivenessResponse:
    return LivenessResponse(status="alive")


@router.get("/ready", response_model=ReadinessResponse)
async def readiness_probe(response: Response) -> ReadinessResponse:
    ready, reason = await readiness.readiness()
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="ready" if ready else "unready", reason=reason)


@router.get("/dependencies", response_model=DependencyResponse)
async def dependency_probe() -> DependencyResponse:
    if not health.remnawave_probe_completed:
        dependency_status: Literal["healthy", "degraded", "unknown"] = "unknown"
        remnawave_status: Literal["up", "down", "unknown"] = "unknown"
    elif health.remnawave_online:
        dependency_status = "healthy"
        remnawave_status = "up"
    else:
        dependency_status = "degraded"
        remnawave_status = "down"
    return DependencyResponse(
        status=dependency_status,
        remnawave=remnawave_status,
        checked_at=health.remnawave_last_checked_at,
        last_failure_kind=health.remnawave_last_failure_kind,
        consecutive_failures=health.remnawave_consecutive_failures,
    )
