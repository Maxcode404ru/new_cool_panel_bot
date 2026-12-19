from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth, PitrConfigAuth
from app import logging_setup
from app.config import settings
from app.models import AdminUpdateRepository
from app.models import BackupSettings, BackupStorage
from app.schemas.system import OkResponse, SystemStatus
from app.services import notify
from app.services.health import health
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret
from app.services.update_tracking import (
    DEFAULT_INTERVAL_HOURS,
    PROJECT_BRANCH,
    PROJECT_REPOSITORY,
    REPORTABLE_SERVICES,
    is_update_available,
    validate_version,
)

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status", response_model=SystemStatus, dependencies=[InternalAuth])
async def get_status():
    return SystemStatus(
        remnawave_online=health.remnawave_online,
        remnawave_version=health.remnawave_version,
    )


@router.post("/heartbeat", response_model=OkResponse, dependencies=[InternalAuth])
async def post_heartbeat(db: AsyncSession = DB):
    await health.record_bot_heartbeat_db(db)
    return OkResponse()


class ServiceVersionReportRequest(BaseModel):
    service: Literal["frontend", "bot"]
    version: str = Field(min_length=1, max_length=64)


class ServiceVersionReportResponse(BaseModel):
    service: Literal["frontend", "bot"]
    current_version: str
    latest_release_tag: str | None
    update_available: bool


@router.post(
    "/version",
    response_model=ServiceVersionReportResponse,
    dependencies=[InternalAuth],
)
async def report_service_version(
    body: ServiceVersionReportRequest, db: AsyncSession = DB
) -> ServiceVersionReportResponse:
    if body.service not in REPORTABLE_SERVICES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="unsupported_service_version_report",
        )
    try:
        version = validate_version(body.version)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    row = await db.get(AdminUpdateRepository, body.service)
    if row is None:
        row = AdminUpdateRepository(
            service=body.service,
            repository=PROJECT_REPOSITORY,
            branch=PROJECT_BRANCH,
            enabled=True,
            check_interval_hours=DEFAULT_INTERVAL_HOURS,
            update_command=None,
            update_available=False,
        )
        db.add(row)

    row.current_version = version
    row.update_available = is_update_available(version, row.latest_release_tag)
    await db.commit()
    await db.refresh(row)
    return ServiceVersionReportResponse(
        service=body.service,
        current_version=row.current_version,
        latest_release_tag=row.latest_release_tag,
        update_available=row.update_available,
    )


class PitrRuntimeConfigResponse(BaseModel):
    configured: bool
    s3_url: str | None = None
    s3_bucket: str | None = None
    s3_access: str | None = None
    s3_secret: str | None = None
    s3_region: str | None = None


@router.get("/pitr-config", response_model=PitrRuntimeConfigResponse, dependencies=[PitrConfigAuth])
async def get_pitr_runtime_config(db: AsyncSession = DB) -> PitrRuntimeConfigResponse:
    policy = await db.get(BackupSettings, 1)
    integration = await db.get(BackupStorage, policy.pitr_storage_id) if policy and policy.pitr_storage_id else None
    access = await get_secret(db, integration.access_secret_name, SecretCategory.STORAGE) if integration and integration.access_secret_name else None
    secret = await get_secret(db, integration.secret_secret_name, SecretCategory.STORAGE) if integration and integration.secret_secret_name else None
    configured = bool(
        integration
        and integration.endpoint
        and integration.bucket
        and access
        and secret
        and integration.region
    )
    if not configured:
        return PitrRuntimeConfigResponse(configured=False)
    return PitrRuntimeConfigResponse(
        configured=True,
        s3_url=integration.endpoint,
        s3_bucket=integration.bucket,
        s3_access=access,
        s3_secret=secret,
        s3_region=integration.region,
    )


# ─── Service error reports ──────────────────────────────────────────────────

ERROR_REPORT_MAX_BODY_BYTES = 2 * 1024 * 1024

LoggerName = Annotated[str, StringConstraints(min_length=1, max_length=200)]
ErrorLine = Annotated[str, StringConstraints(max_length=8000)]


class ErrorReportRequest(BaseModel):
    service: Literal["bot", "frontend"]
    window_started_at: datetime | None = None
    window_ended_at: datetime | None = None
    counts: dict[LoggerName, Annotated[int, Field(ge=0)]] = Field(default_factory=dict, max_length=200)
    lines: list[ErrorLine] = Field(default_factory=list, max_length=5000)
    warning_counts: dict[LoggerName, Annotated[int, Field(ge=0)]] = Field(default_factory=dict, max_length=200)
    warnings: list[ErrorLine] = Field(default_factory=list, max_length=5000)
    dropped_lines: int = Field(default=0, ge=0)


class ErrorReportAccepted(BaseModel):
    accepted: bool = True


async def _read_limited_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="error_report_too_large")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="error_report_too_large")
    return bytes(body)


@router.post(
    "/errors",
    response_model=ErrorReportAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[InternalAuth],
)
async def report_service_errors(request: Request, background_tasks: BackgroundTasks) -> ErrorReportAccepted:
    body = await _read_limited_body(request, ERROR_REPORT_MAX_BODY_BYTES)
    try:
        report = ErrorReportRequest.model_validate_json(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_input=False)) from exc
    if not report.lines and not report.warnings:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="error_report_empty")
    logging_setup.write_service_log(settings, report.service, "ERROR", report.lines)
    logging_setup.write_service_log(settings, report.service, "WARNING", report.warnings)
    combined_counts = dict(report.counts)
    for name, count in report.warning_counts.items():
        combined_counts[name] = combined_counts.get(name, 0) + count
    background_tasks.add_task(
        notify.notify_error_report,
        category=report.service.capitalize(),
        type_counts=combined_counts,
        total=len(report.lines) + len(report.warnings),
        raw_log_text="\n".join([*report.lines, *report.warnings]),
        dropped_lines=report.dropped_lines,
    )
    return ErrorReportAccepted()
