"""Administrative configuration for backup policies and S3 destinations."""

import asyncio
import re
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB, resolve_session_user
from app.config import settings
from app.models import AdminIntegrationSettings, ApplicationSecret, BackupJob, BackupSettings, BackupStorage
from app.services.backup_jobs import enqueue_manual, parse_database_time
from app.services.backup_local import delete_backup, list_backups, open_backup
from app.services.backup_storage import StorageTarget, backup_kind, make_client, managed_prefix, object_filename, object_key, root_prefix
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret, set_secret

router = APIRouter(prefix="/admin/backups", tags=["admin-backups"])
_RECOVERY_DIR = "/app/backups"
_LOG_ARCHIVE_DIR = "/app/logs/archive"


class PolicyOut(BaseModel):
    database_time: str
    local_retention_days: int
    compression_level: int
    telegram_notify: bool
    telegram_send_file: bool
    telegram_target: str | None
    pitr_storage_id: int | None
    password_configured: bool


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    database_time: str | None = None
    local_retention_days: int | None = Field(default=None, ge=0, le=36500)
    compression_level: int | None = Field(default=None, ge=0, le=9)
    telegram_notify: bool | None = None
    telegram_send_file: bool | None = None
    telegram_target: str | None = Field(default=None, max_length=128)
    pitr_storage_id: int | None = Field(default=None, ge=1)
    password: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="before")
    @classmethod
    def reject_null_required_fields(cls, value):
        if isinstance(value, dict) and any(value.get(key, True) is None for key in (
            "database_time", "local_retention_days", "compression_level", "telegram_notify", "telegram_send_file"
        )):
            raise ValueError("required_field_cannot_be_null")
        return value

    @field_validator("database_time")
    @classmethod
    def valid_time(cls, value):
        if value is not None:
            parse_database_time(value)
        return value

    @field_validator("telegram_target")
    @classmethod
    def valid_target(cls, value):
        value = value.strip() if value else ""
        if value and not re.fullmatch(r"-?[1-9][0-9]*(?::[1-9][0-9]*)?", value, re.ASCII):
            raise ValueError("invalid_telegram_target")
        return value or None

    @field_validator("password")
    @classmethod
    def valid_password(cls, value):
        if value is not None and any(char in value for char in "\r\n\0"):
            raise ValueError("invalid_archive_password")
        return value


class StorageIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=128)
    endpoint: str | None = Field(default=None, max_length=512)
    bucket: str = Field(min_length=1, max_length=256)
    prefix: str = Field(default="ttxvpn-backup", max_length=256)
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    enabled: bool = False
    retention_days: int = Field(default=3, ge=0, le=36500)
    access_key: str = Field(min_length=1, max_length=512)
    secret_key: str = Field(min_length=1, max_length=4096)

    @field_validator("name", "bucket", "region")
    @classmethod
    def trimmed_nonempty(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("value_required")
        return value

    @field_validator("endpoint")
    @classmethod
    def valid_endpoint(cls, value):
        if not value:
            return None
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("invalid_s3_url")
        try:
            parsed.port
        except ValueError as exc:
            raise ValueError("invalid_s3_url") from exc
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", ""))

    @field_validator("prefix")
    @classmethod
    def valid_prefix(cls, value):
        value = value.strip().strip("/")
        if any(ord(char) < 32 for char in value):
            raise ValueError("invalid_s3_prefix")
        return value


class StorageOut(BaseModel):
    id: int
    name: str
    endpoint: str | None
    bucket: str | None
    prefix: str
    region: str
    enabled: bool
    retention_days: int
    access_configured: bool
    secret_configured: bool
    created_at: datetime


class StorageUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    endpoint: str | None = Field(default=None, max_length=512)
    bucket: str | None = Field(default=None, min_length=1, max_length=256)
    prefix: str | None = Field(default=None, max_length=256)
    region: str | None = Field(default=None, min_length=1, max_length=64)
    enabled: bool | None = None
    retention_days: int | None = Field(default=None, ge=0, le=36500)
    access_key: str | None = Field(default=None, max_length=512)
    secret_key: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="before")
    @classmethod
    def reject_null_required_fields(cls, value):
        if isinstance(value, dict) and any(value.get(key, True) is None for key in (
            "name", "bucket", "prefix", "region", "enabled", "retention_days"
        )):
            raise ValueError("required_field_cannot_be_null")
        return value

    @field_validator("name", "bucket", "region")
    @classmethod
    def trimmed_nonempty(cls, value):
        return StorageIn.trimmed_nonempty(value) if value is not None else None

    @field_validator("endpoint")
    @classmethod
    def valid_endpoint(cls, value):
        return StorageIn.valid_endpoint(value)

    @field_validator("prefix")
    @classmethod
    def valid_prefix(cls, value):
        return StorageIn.valid_prefix(value) if value is not None else None


async def _policy(db: AsyncSession) -> BackupSettings:
    row = await db.get(BackupSettings, 1)
    if row is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="backup_settings_unavailable")
    return row


async def _policy_out(db: AsyncSession, row: BackupSettings) -> PolicyOut:
    secret = await db.get(ApplicationSecret, "database_backup_password")
    return PolicyOut(
        database_time=row.database_time, local_retention_days=row.local_retention_days,
        compression_level=row.compression_level, telegram_notify=row.telegram_notify,
        telegram_send_file=row.telegram_send_file, telegram_target=row.telegram_target,
        pitr_storage_id=row.pitr_storage_id, password_configured=bool(secret and secret.ciphertext),
    )


async def _storage_out(db: AsyncSession, row: BackupStorage) -> StorageOut:
    access = await db.get(ApplicationSecret, row.access_secret_name) if row.access_secret_name else None
    secret = await db.get(ApplicationSecret, row.secret_secret_name) if row.secret_secret_name else None
    return StorageOut(
        id=row.id, name=row.name, endpoint=row.endpoint, bucket=row.bucket, prefix=row.prefix,
        region=row.region, enabled=row.enabled, retention_days=row.retention_days,
        access_configured=bool(access and access.ciphertext), secret_configured=bool(secret and secret.ciphertext),
        created_at=row.created_at,
    )


def _is_legacy_storage(row: BackupStorage) -> bool:
    return row.access_secret_name == "s3_backup_access" and row.secret_secret_name == "s3_backup_secret"


def _storage_conflict(exc: IntegrityError) -> str:
    cause = getattr(exc.orig, "__cause__", None)
    constraint = getattr(exc.orig, "constraint_name", None) or getattr(cause, "constraint_name", None)
    return "backup_storage_location_exists" if constraint == "uq_backup_storage_location" else "backup_storage_name_exists"


@router.get("/settings", response_model=PolicyOut, dependencies=[AdminAuth])
async def get_settings(db: AsyncSession = DB):
    return await _policy_out(db, await _policy(db))


@router.patch("/settings", response_model=PolicyOut)
async def update_settings(body: PolicyUpdate, db: AsyncSession = DB, session: dict = AdminAuth):
    row = await _policy(db)
    fields = body.model_fields_set
    if "pitr_storage_id" in fields and body.pitr_storage_id != row.pitr_storage_id:
        if settings.pitr_enabled:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="pitr_switch_requires_operator")
        if body.pitr_storage_id is not None:
            storage = await db.get(BackupStorage, body.pitr_storage_id)
            if storage is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_storage_not_found")
            access = await db.get(ApplicationSecret, storage.access_secret_name) if storage.access_secret_name else None
            secret = await db.get(ApplicationSecret, storage.secret_secret_name) if storage.secret_secret_name else None
            if not (storage.endpoint and storage.bucket and storage.region and access and access.ciphertext and secret and secret.ciphertext):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="backup_storage_incomplete")
        row.pitr_storage_id = body.pitr_storage_id
    for field in ("database_time", "local_retention_days", "compression_level", "telegram_notify", "telegram_send_file"):
        value = getattr(body, field)
        if field in fields and value is not None:
            setattr(row, field, value)
    if "telegram_target" in fields:
        row.telegram_target = body.telegram_target
    if "password" in fields:
        actor = await resolve_session_user(db, session)
        await set_secret(db, "database_backup_password", SecretCategory.STORAGE, body.password or None,
                         actor_user_id=actor.id if actor else None)
    await db.commit()
    return await _policy_out(db, row)


@router.get("/storages", response_model=list[StorageOut], dependencies=[AdminAuth])
async def list_storages(db: AsyncSession = DB):
    rows = (await db.execute(select(BackupStorage).order_by(BackupStorage.id))).scalars().all()
    return [await _storage_out(db, row) for row in rows]


@router.post("/storages", response_model=StorageOut, status_code=status.HTTP_201_CREATED)
async def create_storage(body: StorageIn, db: AsyncSession = DB, session: dict = AdminAuth):
    row = BackupStorage(name=body.name, endpoint=body.endpoint, bucket=body.bucket,
                        prefix=body.prefix.strip("/"), region=body.region,
                        enabled=body.enabled, retention_days=body.retention_days)
    db.add(row)
    try:
        await db.flush()
        row.access_secret_name = f"backup_s3_{row.id}_access"
        row.secret_secret_name = f"backup_s3_{row.id}_secret"
        actor = await resolve_session_user(db, session)
        await set_secret(db, row.access_secret_name, SecretCategory.STORAGE, body.access_key,
                         actor_user_id=actor.id if actor else None)
        await set_secret(db, row.secret_secret_name, SecretCategory.STORAGE, body.secret_key,
                         actor_user_id=actor.id if actor else None)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_storage_conflict(exc)) from exc
    await db.refresh(row)
    return await _storage_out(db, row)


@router.patch("/storages/{storage_id}", response_model=StorageOut)
async def update_storage(storage_id: int, body: StorageUpdate, db: AsyncSession = DB, session: dict = AdminAuth):
    row = await db.get(BackupStorage, storage_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_storage_not_found")
    policy = await _policy(db)
    protected_fields = {"endpoint", "bucket", "region", "access_key", "secret_key"}
    if settings.pitr_enabled and policy.pitr_storage_id == row.id and protected_fields & body.model_fields_set:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="pitr_switch_requires_operator")
    for field in ("name", "bucket", "region", "enabled", "retention_days"):
        value = getattr(body, field)
        if field in body.model_fields_set and value is not None:
            setattr(row, field, value)
    if "endpoint" in body.model_fields_set:
        row.endpoint = body.endpoint
    if "prefix" in body.model_fields_set and body.prefix is not None:
        row.prefix = body.prefix.strip("/")
    actor = await resolve_session_user(db, session)
    if "access_key" in body.model_fields_set:
        row.access_secret_name = row.access_secret_name or f"backup_s3_{row.id}_access"
        await set_secret(db, row.access_secret_name, SecretCategory.STORAGE, body.access_key or None,
                         actor_user_id=actor.id if actor else None)
    if "secret_key" in body.model_fields_set:
        row.secret_secret_name = row.secret_secret_name or f"backup_s3_{row.id}_secret"
        await set_secret(db, row.secret_secret_name, SecretCategory.STORAGE, body.secret_key or None,
                         actor_user_id=actor.id if actor else None)
    if _is_legacy_storage(row):
        legacy = await db.get(AdminIntegrationSettings, 1)
        if legacy is not None:
            legacy.s3_url, legacy.s3_bucket = row.endpoint, row.bucket
            legacy.s3_bucket_dir, legacy.s3_region = row.prefix, row.region
            if not (settings.pitr_enabled and policy.pitr_storage_id == row.id):
                legacy.s3_enabled = row.enabled
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_storage_conflict(exc)) from exc
    return await _storage_out(db, row)


@router.delete("/storages/{storage_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_storage(storage_id: int, db: AsyncSession = DB, session: dict = AdminAuth):
    row = await db.get(BackupStorage, storage_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_storage_not_found")
    policy = await _policy(db)
    if policy.pitr_storage_id == storage_id:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="pitr_storage_in_use")
    if _is_legacy_storage(row):
        legacy = await db.get(AdminIntegrationSettings, 1)
        if legacy is not None:
            legacy.s3_enabled = False
            legacy.s3_url = None
            legacy.s3_bucket = None
        for name in ("s3_backup_access", "s3_backup_secret"):
            secret = await db.get(ApplicationSecret, name)
            if secret is not None:
                await db.delete(secret)
    for name in (f"backup_s3_{storage_id}_access", f"backup_s3_{storage_id}_secret"):
        secret = await db.get(ApplicationSecret, name)
        if secret is not None:
            await db.delete(secret)
    await db.delete(row)
    await db.commit()


class ConnectionOut(BaseModel):
    readable: bool


@router.post("/storages/{storage_id}/test", response_model=ConnectionOut, dependencies=[AdminAuth])
async def test_storage(storage_id: int, db: AsyncSession = DB):
    row = await db.get(BackupStorage, storage_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_storage_not_found")
    access = await get_secret(db, row.access_secret_name, SecretCategory.STORAGE) if row.access_secret_name else None
    secret = await get_secret(db, row.secret_secret_name, SecretCategory.STORAGE) if row.secret_secret_name else None
    if not row.bucket or not access or not secret:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="backup_storage_incomplete")
    policy = await _policy(db)
    target = StorageTarget(row.endpoint, row.bucket, row.prefix, row.region, access, secret, policy.namespace)
    await db.commit()
    try:
        client = make_client(target)
        await asyncio.to_thread(client.list_objects_v2, Bucket=target.bucket, Prefix=managed_prefix(target), MaxKeys=1)
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="backup_storage_connection_failed") from exc
    return {"readable": True}


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: str
    status: str
    attempt_count: int
    filename: str | None
    error_code: str | None
    delivery_results: dict | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


@router.post("/jobs", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED, dependencies=[AdminAuth])
async def create_job(db: AsyncSession = DB):
    if not await get_secret(db, "database_backup_password", SecretCategory.STORAGE):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="backup_password_required")
    job = await enqueue_manual(db)
    await db.commit()
    await db.refresh(job)
    return job


@router.get("/jobs", response_model=list[JobOut], dependencies=[AdminAuth])
async def list_jobs(db: AsyncSession = DB):
    result = await db.execute(select(BackupJob).order_by(BackupJob.created_at.desc(), BackupJob.id.desc()).limit(100))
    return result.scalars().all()


@router.get("/jobs/{job_id}", response_model=JobOut, dependencies=[AdminAuth])
async def get_job(job_id: str, db: AsyncSession = DB):
    row = await db.get(BackupJob, job_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_job_not_found")
    return row


async def _target(db: AsyncSession, storage_id: int) -> StorageTarget:
    row = await db.get(BackupStorage, storage_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_storage_not_found")
    access = await get_secret(db, row.access_secret_name, SecretCategory.STORAGE) if row.access_secret_name else None
    secret = await get_secret(db, row.secret_secret_name, SecretCategory.STORAGE) if row.secret_secret_name else None
    if not row.bucket or not access or not secret:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="backup_storage_incomplete")
    policy = await _policy(db)
    target = StorageTarget(row.endpoint, row.bucket, row.prefix, row.region, access, secret, policy.namespace)
    await db.commit()
    return target


class FileOut(BaseModel):
    filename: str
    kind: str
    size: int
    created_at: datetime


class FilePage(BaseModel):
    items: list[FileOut]
    next_cursor: str | None


@router.get("/files", response_model=FilePage, dependencies=[AdminAuth])
async def get_files(storage_id: int | None = Query(default=None, ge=1),
                    cursor: str | None = Query(default=None, max_length=2048), db: AsyncSession = DB):
    from pathlib import Path
    if storage_id is None:
        if cursor:
            try:
                backup_kind(cursor)
            except ValueError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_cursor") from exc
        items = await asyncio.to_thread(list_backups, Path(_RECOVERY_DIR), Path(_LOG_ARCHIVE_DIR))
        items.sort(key=lambda item: item["filename"], reverse=True)
        if cursor:
            items = [item for item in items if item["filename"] < cursor]
        return FilePage(items=[FileOut(**item) for item in items[:200]],
                        next_cursor=items[199]["filename"] if len(items) > 200 else None)
    target = await _target(db, storage_id)
    kwargs = {"Bucket": target.bucket, "Prefix": root_prefix(target), "MaxKeys": 200}
    if cursor:
        kwargs["ContinuationToken"] = cursor
    try:
        response = await asyncio.to_thread(make_client(target).list_objects_v2, **kwargs)
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="backup_storage_request_failed") from exc
    items = []
    for item in response.get("Contents", []):
        name = object_filename(target, item["Key"])
        if name is None:
            continue
        items.append(FileOut(filename=name, kind=backup_kind(name), size=item["Size"], created_at=item["LastModified"]))
    return FilePage(items=items, next_cursor=response.get("NextContinuationToken"))


def _chunks(handle):
    try:
        while chunk := handle.read(1024 * 1024):
            yield chunk
    finally:
        handle.close()


@router.get("/files/{filename}", dependencies=[AdminAuth])
async def download_file(filename: str, storage_id: int | None = Query(default=None, ge=1), db: AsyncSession = DB):
    from pathlib import Path
    try:
        backup_kind(filename)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_file_not_found") from exc
    if storage_id is None:
        try:
            handle = await asyncio.to_thread(open_backup, filename, Path(_RECOVERY_DIR), Path(_LOG_ARCHIVE_DIR))
        except (OSError, ValueError) as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_file_not_found") from exc
    else:
        target = await _target(db, storage_id)
        try:
            response = await asyncio.to_thread(make_client(target).get_object, Bucket=target.bucket,
                                               Key=object_key(target, filename))
            handle = response["Body"]
        except Exception as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="backup_storage_request_failed") from exc
    return StreamingResponse(_chunks(handle), media_type="application/octet-stream",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                      "Cache-Control": "no-store"})


@router.delete("/files/{filename}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[AdminAuth])
async def remove_file(filename: str, storage_id: int | None = Query(default=None, ge=1), db: AsyncSession = DB):
    from pathlib import Path
    try:
        backup_kind(filename)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_file_not_found") from exc
    if storage_id is None:
        try:
            await asyncio.to_thread(delete_backup, filename, Path(_RECOVERY_DIR), Path(_LOG_ARCHIVE_DIR))
        except (OSError, ValueError) as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="backup_file_not_found") from exc
    else:
        target = await _target(db, storage_id)
        try:
            await asyncio.to_thread(make_client(target).delete_object, Bucket=target.bucket,
                                    Key=object_key(target, filename))
        except Exception as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="backup_storage_request_failed") from exc
