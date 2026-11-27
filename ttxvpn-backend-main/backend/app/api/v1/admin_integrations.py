from datetime import datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB, resolve_session_user
from app.config import settings
from app.models import AdminIntegrationSettings, ApplicationSecret
from app.services import telegram_bots
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret

router = APIRouter(prefix="/admin/settings", tags=["admin-integrations"])


class AdminTelegramSettingsOut(BaseModel):
    main_bot_configured: bool
    main_bot_username: str | None
    technical_bot_configured: bool
    technical_bot_username: str | None
    custom_bot_api_enabled: bool
    custom_bot_api_url: str | None
    custom_bot_api_credentials_configured: bool
    status: str


class AdminTelegramSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    technical_bot_token: str | None = Field(default=None, max_length=256)


async def _telegram_output(db: AsyncSession) -> AdminTelegramSettingsOut:
    technical_secret = await db.get(ApplicationSecret, "technical_bot_token")
    technical = telegram_bots.technical_bot()
    custom_enabled = bool(settings.telegram_api_id.strip() and settings.telegram_api_hash.strip())
    if technical is None:
        status_value = "unconfigured"
    elif custom_enabled:
        status_value = "custom_api"
    else:
        status_value = "cloud_api"
    return AdminTelegramSettingsOut(
        main_bot_configured=bool(settings.bot_token.strip()),
        main_bot_username=await telegram_bots.get_bot_username(telegram_bots.user_bot()),
        technical_bot_configured=bool(technical_secret and technical_secret.ciphertext),
        technical_bot_username=await telegram_bots.get_bot_username(technical),
        custom_bot_api_enabled=custom_enabled,
        custom_bot_api_url=(technical.api_url if technical and technical.local_api else None),
        custom_bot_api_credentials_configured=bool(settings.telegram_api_id.strip() and settings.telegram_api_hash.strip()),
        status=status_value,
    )


@router.get("/telegram", response_model=AdminTelegramSettingsOut, dependencies=[AdminAuth])
async def get_admin_telegram_settings(db: AsyncSession = DB):
    return await _telegram_output(db)


@router.patch("/telegram", response_model=AdminTelegramSettingsOut)
async def update_admin_telegram_settings(
    body: AdminTelegramSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    if "technical_bot_token" in body.model_fields_set:
        actor = await resolve_session_user(db, session)
        await set_secret(
            db,
            "technical_bot_token",
            SecretCategory.TELEGRAM,
            body.technical_bot_token or None,
            actor_user_id=actor.id if actor else None,
        )
        await db.commit()
        await refresh_runtime_settings(db, import_legacy=False)
    return await _telegram_output(db)


class AdminS3SettingsOut(BaseModel):
    enabled: bool
    url: str | None
    bucket: str | None
    bucket_dir: str
    region: str
    access_configured: bool
    secret_configured: bool
    backup_password_configured: bool
    status: str
    updated_at: datetime | None


class AdminS3SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool | None = None
    url: str | None = Field(default=None, max_length=512)
    bucket: str | None = Field(default=None, max_length=256)
    bucket_dir: str | None = Field(default=None, max_length=256)
    region: str | None = Field(default=None, max_length=64)
    access_key: str | None = Field(default=None, max_length=512)
    secret_key: str | None = Field(default=None, max_length=4096)
    backup_password: str | None = Field(default=None, max_length=4096)


def _validate_s3_url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_s3_url")
    return value.strip()


async def _s3_output(db: AsyncSession) -> AdminS3SettingsOut:
    row = await db.get(AdminIntegrationSettings, 1)
    access = await db.get(ApplicationSecret, "s3_backup_access")
    secret = await db.get(ApplicationSecret, "s3_backup_secret")
    backup_password = await db.get(ApplicationSecret, "database_backup_password")
    enabled = bool(row and row.s3_enabled)
    configured = bool(row and row.s3_bucket and access and access.ciphertext and secret and secret.ciphertext)
    return AdminS3SettingsOut(
        enabled=enabled,
        url=row.s3_url if row else None,
        bucket=row.s3_bucket if row else None,
        bucket_dir=row.s3_bucket_dir if row else "ttxvpn-backup",
        region=row.s3_region if row else "us-east-1",
        access_configured=bool(access and access.ciphertext),
        secret_configured=bool(secret and secret.ciphertext),
        backup_password_configured=bool(backup_password and backup_password.ciphertext),
        status="ready" if enabled and configured else "incomplete" if enabled else "disabled",
        updated_at=row.updated_at if row else None,
    )


@router.get("/s3", response_model=AdminS3SettingsOut, dependencies=[AdminAuth])
async def get_admin_s3_settings(db: AsyncSession = DB):
    return await _s3_output(db)


@router.patch("/s3", response_model=AdminS3SettingsOut)
async def update_admin_s3_settings(
    body: AdminS3SettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
):
    row = await db.get(AdminIntegrationSettings, 1)
    if row is None:
        row = AdminIntegrationSettings(id=1)
        db.add(row)
        await db.flush()

    if "enabled" in body.model_fields_set and body.enabled is not None:
        row.s3_enabled = body.enabled
    if "url" in body.model_fields_set:
        row.s3_url = _validate_s3_url(body.url)
    if "bucket" in body.model_fields_set:
        row.s3_bucket = body.bucket.strip() if body.bucket else None
    if "bucket_dir" in body.model_fields_set and body.bucket_dir is not None:
        row.s3_bucket_dir = body.bucket_dir.strip() or "ttxvpn-backup"
    if "region" in body.model_fields_set and body.region is not None:
        row.s3_region = body.region.strip() or "us-east-1"

    actor = await resolve_session_user(db, session)
    if "access_key" in body.model_fields_set:
        await set_secret(
            db, "s3_backup_access", SecretCategory.STORAGE, body.access_key or None,
            actor_user_id=actor.id if actor else None,
        )
    if "secret_key" in body.model_fields_set:
        await set_secret(
            db, "s3_backup_secret", SecretCategory.STORAGE, body.secret_key or None,
            actor_user_id=actor.id if actor else None,
        )
    if "backup_password" in body.model_fields_set:
        await set_secret(
            db, "database_backup_password", SecretCategory.STORAGE, body.backup_password or None,
            actor_user_id=actor.id if actor else None,
        )
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    return await _s3_output(db)
