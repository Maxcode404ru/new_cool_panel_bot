import asyncio
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.config import settings
from app.models import (
    AdminBotRuntimeSettings,
    AdminMaintenanceSettings,
    AdminNotificationSettings,
    AdminRateLimitRule,
    AdminRateLimitSettings,
    AdminTurnstileSettings,
    AdminUpdateRepository,
    ApplicationSecret,
)
from app.models.support_ticket import TICKET_CATEGORIES
from app.services.bot_runtime_settings import (
    HEARTBEAT_INTERVAL_MAX_SECONDS,
    HEARTBEAT_INTERVAL_MIN_SECONDS,
    STARS_MIN_AMOUNT_MAX,
    STARS_MIN_AMOUNT_MIN,
    get_bot_runtime_settings,
)
from app.services.maintenance import (
    get_maintenance_settings,
)
from app.services import branding, plan_icons
from app.services.notification_settings import (
    NOTIFICATION_EVENT_KEYS,
    NotificationSettingsSnapshot,
    get_effective_notification_settings,
    validate_timezone,
)
from app.services.rate_limit import (
    IDENTITIES,
    RATE_LIMIT_RULE_KEYS,
    get_rate_limit_policy,
    invalidate_policy_cache,
    validate_limit_value,
    validate_rule_values,
)
from app.services.telegram_bots import get_bot_username, technical_bot
from app.services.telegram_notify import parse_chat_target
from app.services.runtime_settings import refresh_runtime_settings
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services.turnstile import (
    TURNSTILE_MAX_COOLDOWN_MINUTES,
    TURNSTILE_MIN_COOLDOWN_MINUTES,
    get_turnstile_settings,
    invalidate_turnstile_cache,
    validate_cooldown_minutes,
    validate_mode,
    validate_scope,
)
from app.services.update_tracking import (
    ALLOWED_SERVICES,
    DEFAULT_BRANCH,
    DEFAULT_INTERVAL_HOURS,
    PROJECT_BRANCH,
    PROJECT_REPOSITORY,
    UPDATE_SETTINGS_CONFLICT,
    get_update_settings,
    validate_branch,
    validate_repository,
)

router = APIRouter(prefix="/admin/settings", tags=["admin-settings"])

BRAND_FONT_MAX_BYTES = 2 * 1024 * 1024
BRAND_FONT_SIGNATURE = b"wOF2"


class AdminBrandingSettingsOut(BaseModel):
    name: str
    logo_source_url: str | None
    logo_revision: int | None
    theme: Literal["auto", "light", "dark"]
    background: Literal["off", "starfield", "constellation"]
    accent_color: str
    accent_mid_color: str
    accent_bright_color: str
    font: Literal["geist-sans", "geist-mono", "geist-serif", "geist-pixel", "custom"]
    custom_font_revision: int | None
    custom_font_name: str | None
    support_url: str | None
    news_channel_url: str | None
    updated_at: datetime | None


class AdminBrandingSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    logo_source_url: str | None = None
    theme: str | None = None
    background: str | None = None
    accent_color: str | None = None
    accent_mid_color: str | None = None
    accent_bright_color: str | None = None
    font: str | None = None
    support_url: str | None = None
    news_channel_url: str | None = None


def _branding_source_error(exc: plan_icons.InvalidPlanIcon) -> str:
    message = str(exc).lower()
    if "url" in message or "public" in message or "non-public" in message:
        return "invalid_logo_url"
    if "image" in message or "supported" in message:
        return "unsupported_logo_image"
    return "logo_source_unavailable"


def _validate_brand_name(value: str | None) -> str:
    try:
        return branding.normalize_brand_name(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_brand_name",
        ) from exc


async def _download_brand_logo(db: AsyncSession, source_url: str) -> plan_icons.PlanIcon:
    try:
        plan_icons.validate_brand_logo_source_url(source_url)
    except plan_icons.InvalidPlanIcon as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="invalid_logo_url",
        ) from exc
    await db.rollback()
    try:
        return await plan_icons.download_brand_logo(source_url)
    except plan_icons.InvalidPlanIcon as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=_branding_source_error(exc),
        ) from exc


async def _normalize_uploaded_brand_logo(file: UploadFile) -> bytes:
    try:
        source = await file.read(plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES + 1)
    finally:
        await file.close()
    if len(source) > plan_icons.BRAND_LOGO_MAX_SOURCE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="logo_file_too_large",
        )
    try:
        image = await asyncio.to_thread(plan_icons.normalize_brand_logo, source)
    except plan_icons.InvalidPlanIcon as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="unsupported_logo_image",
        ) from exc
    return image.data


async def _read_uploaded_brand_font(file: UploadFile) -> bytes:
    try:
        font_data = await file.read(BRAND_FONT_MAX_BYTES + 1)
    finally:
        await file.close()
    if len(font_data) > BRAND_FONT_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="font_file_too_large",
        )
    if not font_data.startswith(BRAND_FONT_SIGNATURE):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="unsupported_font_format",
        )
    return font_data


def _validate_brand_links(body: AdminBrandingSettingsUpdate) -> dict[str, str | None]:
    fields = body.model_fields_set
    validators = {
        "support_url": "invalid_brand_support_url",
        "news_channel_url": "invalid_brand_news_url",
    }
    values: dict[str, str | None] = {}
    for field, error_code in validators.items():
        if field not in fields:
            continue
        value = getattr(body, field)
        if value is None:
            values[field] = None
            continue
        try:
            values[field] = branding.normalize_brand_telegram_url(value, error_code)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
    return values


def _validate_appearance_changes(body: AdminBrandingSettingsUpdate) -> dict[str, str]:
    fields = body.model_fields_set
    validators = {
        "theme": branding.normalize_brand_theme,
        "background": branding.normalize_brand_background,
        "accent_color": branding.normalize_brand_color,
        "accent_mid_color": branding.normalize_brand_color,
        "accent_bright_color": branding.normalize_brand_color,
        "font": branding.normalize_brand_font,
    }
    values: dict[str, str] = {}
    for field, validator in validators.items():
        if field not in fields:
            continue
        try:
            values[field] = validator(getattr(body, field))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
    return values


@router.get(
    "/branding",
    response_model=AdminBrandingSettingsOut,
    dependencies=[AdminAuth],
)
async def get_admin_branding_settings(db: AsyncSession = DB) -> AdminBrandingSettingsOut:
    return AdminBrandingSettingsOut(**await branding.get_admin_branding(db))


@router.patch("/branding", response_model=AdminBrandingSettingsOut)
async def update_admin_branding_settings(
    body: AdminBrandingSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminBrandingSettingsOut:
    fields = body.model_fields_set
    if not fields:
        return await get_admin_branding_settings(db)

    name = _validate_brand_name(body.name) if "name" in fields else None
    appearance = _validate_appearance_changes(body)
    links = _validate_brand_links(body)
    image = None
    if "logo_source_url" in fields and body.logo_source_url is not None:
        image = await _download_brand_logo(db, body.logo_source_url)

    row = await branding.lock_branding_for_update(db)
    if appearance.get("font") == "custom" and not await branding.has_custom_font(db):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="custom_font_missing",
        )
    if "name" in fields:
        row.name = name
    if "logo_source_url" in fields:
        branding.set_brand_logo(
            row,
            source_url=body.logo_source_url,
            image_data=image.data if image is not None else None,
        )
    for field, value in appearance.items():
        setattr(row, field, value)
    for field, value in links.items():
        setattr(row, field, value)
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row, attribute_names=["updated_at"])
    await branding.refresh_qr_brand_assets(db)
    return AdminBrandingSettingsOut(**await branding.get_admin_branding(db))


@router.post("/branding/logo", response_model=AdminBrandingSettingsOut)
async def upload_admin_brand_logo(
    file: UploadFile = File(...),
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminBrandingSettingsOut:
    await db.rollback()
    image_data = await _normalize_uploaded_brand_logo(file)
    row = await branding.lock_branding_for_update(db)
    branding.set_brand_logo(row, source_url=None, image_data=image_data)
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row, attribute_names=["updated_at"])
    await branding.refresh_qr_brand_assets(db)
    return AdminBrandingSettingsOut(**await branding.get_admin_branding(db))


@router.post("/branding/font", response_model=AdminBrandingSettingsOut)
async def upload_admin_brand_font(
    file: UploadFile = File(...),
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminBrandingSettingsOut:
    await db.rollback()
    filename = file.filename
    font_data = await _read_uploaded_brand_font(file)
    row = await branding.lock_branding_for_update(db)
    branding.set_custom_font(row, font_data, filename)
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row, attribute_names=["updated_at"])
    return AdminBrandingSettingsOut(**await branding.get_admin_branding(db))


class AdminNotificationTicketSettingsOut(BaseModel):
    main_chat: str | None
    category_chats: dict[str, str | None]
    followup_delay_minutes: int
    sla_enabled: bool
    sla_hours: int


class AdminNotificationSenderBotOut(BaseModel):
    mode: Literal["technical"]
    username: str | None


class AdminNotificationSettingsOut(BaseModel):
    notification_chat: str | None
    error_chat: str | None
    timezone: str
    events: dict[str, bool]
    ticket: AdminNotificationTicketSettingsOut
    updated_at: datetime | None
    sender_bot: AdminNotificationSenderBotOut


class AdminNotificationTicketSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    main_chat: str | None = Field(default=None, max_length=128)
    category_chats: dict[str, str | None] | None = None
    followup_delay_minutes: int | None = Field(default=None, ge=0, le=1440)
    sla_enabled: bool | None = None
    sla_hours: int | None = Field(default=None, ge=1, le=720)


class AdminNotificationSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    notification_chat: str | None = Field(default=None, max_length=128)
    error_chat: str | None = Field(default=None, max_length=128)
    timezone: str | None = Field(default=None, max_length=64)
    events: dict[str, bool] | None = None
    ticket: AdminNotificationTicketSettingsUpdate | None = None


def _validate_chat(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if parse_chat_target(value) is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_chat_target")
    return value


async def _sender_bot_out() -> AdminNotificationSenderBotOut:
    bot = technical_bot()
    return AdminNotificationSenderBotOut(mode="technical", username=await get_bot_username(bot))


def _settings_out(
    snapshot: NotificationSettingsSnapshot,
    updated_at: datetime | None,
    sender_bot: AdminNotificationSenderBotOut,
) -> AdminNotificationSettingsOut:
    return AdminNotificationSettingsOut(
        notification_chat=snapshot.notification_chat,
        error_chat=snapshot.error_chat,
        timezone=snapshot.timezone,
        events=snapshot.events,
        ticket=AdminNotificationTicketSettingsOut(
            main_chat=snapshot.ticket_main_chat,
            category_chats=snapshot.ticket_category_chats,
            followup_delay_minutes=snapshot.ticket_followup_delay_minutes,
            sla_enabled=snapshot.ticket_sla_enabled,
            sla_hours=snapshot.ticket_sla_hours,
        ),
        updated_at=updated_at,
        sender_bot=sender_bot,
    )


@router.get("/notifications", response_model=AdminNotificationSettingsOut, dependencies=[AdminAuth])
async def get_admin_notification_settings(db: AsyncSession = DB) -> AdminNotificationSettingsOut:
    row = await db.get(AdminNotificationSettings, 1)
    snapshot = await get_effective_notification_settings(db)
    return _settings_out(snapshot, row.updated_at if row is not None else None, await _sender_bot_out())


@router.patch("/notifications", response_model=AdminNotificationSettingsOut)
async def update_admin_notification_settings(
    body: AdminNotificationSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminNotificationSettingsOut:
    current = await get_effective_notification_settings(db)
    values = {
        "notification_chat": current.notification_chat,
        "error_chat": current.error_chat,
        "timezone": current.timezone,
        "events": dict(current.events),
        "ticket_main_chat": current.ticket_main_chat,
        "ticket_category_chats": dict(current.ticket_category_chats),
        "ticket_followup_delay_minutes": current.ticket_followup_delay_minutes,
        "ticket_sla_enabled": current.ticket_sla_enabled,
        "ticket_sla_hours": current.ticket_sla_hours,
    }

    if "notification_chat" in body.model_fields_set:
        values["notification_chat"] = _validate_chat(body.notification_chat)
    if "error_chat" in body.model_fields_set:
        values["error_chat"] = _validate_chat(body.error_chat)
    if body.timezone is not None:
        try:
            values["timezone"] = validate_timezone(body.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_timezone") from exc

    if body.events is not None:
        unknown = set(body.events) - set(NOTIFICATION_EVENT_KEYS)
        if unknown:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="unknown_notification_event")
        values["events"] = {**values["events"], **body.events}

    if body.ticket is not None:
        ticket = body.ticket
        if "main_chat" in ticket.model_fields_set:
            values["ticket_main_chat"] = _validate_chat(ticket.main_chat)
        if ticket.category_chats is not None:
            unknown_categories = set(ticket.category_chats) - set(TICKET_CATEGORIES)
            if unknown_categories:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="unknown_ticket_category",
                )
            values["ticket_category_chats"] = {
                **values["ticket_category_chats"],
                **{key: _validate_chat(value) for key, value in ticket.category_chats.items()},
            }
        for source, target in (
            ("followup_delay_minutes", ticket.followup_delay_minutes),
            ("sla_enabled", ticket.sla_enabled),
            ("sla_hours", ticket.sla_hours),
        ):
            if target is not None:
                values[f"ticket_{source}"] = target

    row = await db.get(AdminNotificationSettings, 1)
    if row is None:
        row = AdminNotificationSettings(id=1, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    return _settings_out(
        await get_effective_notification_settings(db), row.updated_at, await _sender_bot_out()
    )


# ─── Update tracking ────────────────────────────────────────────────────────

class AdminCurrentVersionsOut(BaseModel):
    frontend: str | None
    backend: str | None
    bot: str | None


class AdminUpdateRepositoryOut(BaseModel):
    service: str
    repository: str
    branch: str
    enabled: bool
    check_interval_hours: int
    last_checked_at: datetime | None
    last_release_tag: str | None
    last_release_url: str | None
    latest_release_tag: str | None
    latest_release_url: str | None
    update_available: bool
    update_command: str | None
    last_error: str | None = None
    version_status: str = "unknown"


class AdminUpdateSettingsOut(BaseModel):
    current_versions: AdminCurrentVersionsOut
    repositories: list[AdminUpdateRepositoryOut]
    updated_at: datetime | None
    github_api_token_configured: bool


class AdminUpdateRepositoryUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    service: str
    repository: str
    branch: str = Field(default=DEFAULT_BRANCH, max_length=128)
    enabled: bool = True
    check_interval_hours: int = Field(default=DEFAULT_INTERVAL_HOURS, ge=1, le=168)


class AdminUpdateSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    repositories: list[AdminUpdateRepositoryUpdate] | None = None
    github_api_token: str | None = Field(default=None, max_length=4096)


def _github_token_configured(token: ApplicationSecret | None) -> bool:
    """Whether an effective GitHub token exists (DB secret or env fallback)."""
    return bool(token and token.ciphertext) or bool(settings.github_api_token.strip())


def _update_settings_out(
    versions: dict[str, str | None], snapshots, updated_at: datetime | None,
    github_api_token_configured: bool,
) -> AdminUpdateSettingsOut:
    return AdminUpdateSettingsOut(
        current_versions=AdminCurrentVersionsOut(
            frontend=versions.get("frontend"),
            backend=versions.get("backend"),
            bot=versions.get("bot"),
        ),
        repositories=[
            AdminUpdateRepositoryOut(
                service=snapshot.service,
                repository=snapshot.repository,
                branch=snapshot.branch,
                enabled=snapshot.enabled,
                check_interval_hours=snapshot.check_interval_hours,
                last_checked_at=snapshot.last_checked_at,
                last_release_tag=snapshot.last_release_tag,
                last_release_url=snapshot.last_release_url,
                latest_release_tag=snapshot.latest_release_tag,
                latest_release_url=snapshot.latest_release_url,
                update_available=snapshot.update_available,
                update_command=snapshot.update_command,
                last_error=snapshot.last_error,
                version_status=snapshot.version_status,
            )
            for snapshot in snapshots
        ],
        updated_at=updated_at,
        github_api_token_configured=github_api_token_configured,
    )


@router.get("/updates", response_model=AdminUpdateSettingsOut, dependencies=[AdminAuth])
async def get_admin_update_settings(db: AsyncSession = DB) -> AdminUpdateSettingsOut:
    versions, snapshots, updated_at = await get_update_settings(db)
    token = await db.get(ApplicationSecret, "github_api_token")
    return _update_settings_out(versions, snapshots, updated_at, _github_token_configured(token))


@router.patch("/updates", response_model=AdminUpdateSettingsOut)
async def update_admin_update_settings(
    body: AdminUpdateSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminUpdateSettingsOut:
    actor = await resolve_session_user(db, session)
    if "github_api_token" in body.model_fields_set:
        await set_secret(
            db,
            "github_api_token",
            SecretCategory.INTEGRATIONS,
            body.github_api_token or None,
            actor_user_id=actor.id if actor else None,
        )

    if body.repositories is not None:
        seen: set[str] = set()
        for item in body.repositories:
            if item.service not in ALLOWED_SERVICES:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="unsupported_update_service")
            if item.service in seen:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="duplicate_update_service")
            seen.add(item.service)
            try:
                validate_repository(item.repository)
                validate_branch(item.branch)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        if seen != set(ALLOWED_SERVICES):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="incomplete_update_services")

        # The project source is fixed. Legacy clients may still send the old
        # per-service repositories and branches; they are validated for shape
        # but never persisted as active sources.
        pairs = {(item.enabled, item.check_interval_hours) for item in body.repositories}
        conflict = len(pairs) != 1
        result = await db.execute(
            select(AdminUpdateRepository)
            .where(AdminUpdateRepository.service.in_(ALLOWED_SERVICES))
            .order_by(AdminUpdateRepository.service)
            .with_for_update()
        )
        rows = {row.service: row for row in result.scalars().all()}
        for service in ALLOWED_SERVICES:
            if service not in rows:
                row = AdminUpdateRepository(
                    service=service,
                    repository=PROJECT_REPOSITORY,
                    branch=PROJECT_BRANCH,
                    enabled=True,
                    check_interval_hours=DEFAULT_INTERVAL_HOURS,
                    update_command=None,
                    update_available=False,
                )
                db.add(row)
                rows[service] = row

        legacy_before = any(
            row.repository != PROJECT_REPOSITORY
            or row.branch != PROJECT_BRANCH
            or row.update_command is not None
            for row in rows.values()
        )
        if conflict:
            # Conservative policy for conflicting legacy intentions: block
            # automatic checks until an administrator saves one value.
            enabled = False
            interval = max(
                [item.check_interval_hours for item in body.repositories]
                + [row.check_interval_hours for row in rows.values()]
            )
        else:
            enabled, interval = pairs.pop()
        for row in rows.values():
            row.repository = PROJECT_REPOSITORY
            row.branch = PROJECT_BRANCH
            row.update_command = None
            row.enabled = enabled
            row.check_interval_hours = interval
            if legacy_before:
                row.latest_release_tag = None
                row.latest_release_url = None
                row.last_release_tag = None
                row.last_release_url = None
                row.last_checked_at = None
                row.update_available = False
            if conflict:
                row.last_error = UPDATE_SETTINGS_CONFLICT
            elif row.last_error == UPDATE_SETTINGS_CONFLICT:
                row.last_error = None

        await db.commit()

    elif "github_api_token" in body.model_fields_set:
        await db.commit()

    await refresh_runtime_settings(db, import_legacy=False)

    versions, snapshots, updated_at = await get_update_settings(db)
    token = await db.get(ApplicationSecret, "github_api_token")
    return _update_settings_out(versions, snapshots, updated_at, _github_token_configured(token))


# ─── Maintenance mode ───────────────────────────────────────────────────────

class AdminMaintenanceSettingsOut(BaseModel):
    mode: Literal["off", "manual", "automatic"]
    enabled: bool
    message_ru: str
    message_en: str
    ends_at: datetime | None
    updated_at: datetime | None


class AdminMaintenanceSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["off", "manual", "automatic"] | None = None
    enabled: bool | None = None
    message_ru: str | None = Field(default=None, max_length=4000)
    message_en: str | None = Field(default=None, max_length=4000)
    ends_at: datetime | None = None


def _normalise_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="ends_at_timezone_required",
        )
    return value.astimezone(timezone.utc)


def _maintenance_out(snapshot) -> AdminMaintenanceSettingsOut:
    return AdminMaintenanceSettingsOut(
        mode=snapshot.mode,
        enabled=snapshot.enabled,
        message_ru=snapshot.message_ru,
        message_en=snapshot.message_en,
        ends_at=snapshot.ends_at,
        updated_at=snapshot.updated_at,
    )


@router.get("/maintenance", response_model=AdminMaintenanceSettingsOut, dependencies=[AdminAuth])
async def get_admin_maintenance_settings(db: AsyncSession = DB) -> AdminMaintenanceSettingsOut:
    return _maintenance_out(await get_maintenance_settings(db))


@router.patch("/maintenance", response_model=AdminMaintenanceSettingsOut)
async def update_admin_maintenance_settings(
    body: AdminMaintenanceSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminMaintenanceSettingsOut:
    current = await get_maintenance_settings(db)
    values = {
        "mode": current.mode,
        "enabled": current.enabled,
        "message_ru": current.message_ru,
        "message_en": current.message_en,
        "ends_at": current.ends_at,
    }
    changes = body.model_dump(exclude_unset=True)
    values.update(changes)
    if "ends_at" in body.model_fields_set and body.ends_at is not None:
        values["ends_at"] = _normalise_utc(body.ends_at)
    if values["mode"] == "off":
        values["enabled"] = False
        values["ends_at"] = None
    elif values["mode"] == "automatic":
        values["ends_at"] = None

    row = await db.get(AdminMaintenanceSettings, 1)
    if row is None:
        row = AdminMaintenanceSettings(id=1, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    return _maintenance_out(await get_maintenance_settings(db))


# ─── Cloudflare Turnstile ───────────────────────────────────────────────────

class AdminTurnstileSettingsOut(BaseModel):
    mode: Literal["disabled", "on_rate_limit", "always"]
    scope: Literal["user_interface", "global"]
    cooldown_minutes: int
    telegram_mini_app_enabled: bool
    site_key: str | None
    secret_key_configured: bool
    status: Literal["disabled", "incomplete", "ready"]
    updated_at: datetime | None


class AdminTurnstileSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    mode: Literal["disabled", "on_rate_limit", "always"] | None = None
    scope: Literal["user_interface", "global"] | None = None
    cooldown_minutes: int | None = Field(
        default=None,
        ge=TURNSTILE_MIN_COOLDOWN_MINUTES,
        le=TURNSTILE_MAX_COOLDOWN_MINUTES,
    )
    telegram_mini_app_enabled: bool | None = None
    site_key: str | None = Field(default=None, max_length=512)
    secret_key: str | None = Field(default=None, max_length=4096)


def _turnstile_settings_out(snapshot) -> AdminTurnstileSettingsOut:
    return AdminTurnstileSettingsOut(
        mode=snapshot.mode,
        scope=snapshot.scope,
        cooldown_minutes=snapshot.cooldown_minutes,
        telegram_mini_app_enabled=snapshot.telegram_mini_app_enabled,
        site_key=snapshot.site_key,
        secret_key_configured=snapshot.secret_configured,
        status=snapshot.status,
        updated_at=snapshot.updated_at,
    )


@router.get("/turnstile", response_model=AdminTurnstileSettingsOut, dependencies=[AdminAuth])
async def get_admin_turnstile_settings(db: AsyncSession = DB) -> AdminTurnstileSettingsOut:
    return _turnstile_settings_out(await get_turnstile_settings(db))


@router.patch("/turnstile", response_model=AdminTurnstileSettingsOut)
async def update_admin_turnstile_settings(
    body: AdminTurnstileSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminTurnstileSettingsOut:
    current = await get_turnstile_settings(db)
    try:
        mode = validate_mode(body.mode if body.mode is not None else current.mode)
        scope = validate_scope(body.scope if body.scope is not None else current.scope)
        cooldown_minutes = validate_cooldown_minutes(
            body.cooldown_minutes if body.cooldown_minutes is not None else current.cooldown_minutes
        )
        telegram_mini_app_enabled = (
            body.telegram_mini_app_enabled
            if body.telegram_mini_app_enabled is not None
            else current.telegram_mini_app_enabled
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    site_key = current.site_key
    if "site_key" in body.model_fields_set:
        site_key = body.site_key.strip() if body.site_key and body.site_key.strip() else None

    row = await db.get(AdminTurnstileSettings, 1)
    if row is None:
        row = AdminTurnstileSettings(
            id=1,
            mode=mode,
            scope=scope,
            cooldown_minutes=cooldown_minutes,
            telegram_mini_app_enabled=telegram_mini_app_enabled,
            site_key=site_key,
        )
        db.add(row)
    else:
        row.mode = mode
        row.scope = scope
        row.cooldown_minutes = cooldown_minutes
        row.telegram_mini_app_enabled = telegram_mini_app_enabled
        row.site_key = site_key

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    if "secret_key" in body.model_fields_set:
        await set_secret(
            db,
            "turnstile_secret_key",
            SecretCategory.INTEGRATIONS,
            body.secret_key.strip() if body.secret_key and body.secret_key.strip() else None,
            actor_user_id=actor.id if actor else None,
        )
    await db.commit()
    await db.refresh(row)
    invalidate_turnstile_cache()
    return _turnstile_settings_out(await get_turnstile_settings(db, force_refresh=True))


# ─── Shared rate-limit policy ───────────────────────────────────────────────

class AdminRateLimitWindowOut(BaseModel):
    window_seconds: int
    requests: int
    burst: int


class AdminRateLimitRuleOut(AdminRateLimitWindowOut):
    key: str
    enabled: bool
    identity: str
    client_types: str


class AdminRateLimitSettingsOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    enabled: bool
    global_: AdminRateLimitWindowOut = Field(alias="global")
    rules: list[AdminRateLimitRuleOut]
    updated_at: datetime | None


class AdminRateLimitWindowUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    window_seconds: int | None = Field(default=None, ge=1, le=86400)
    requests: int | None = Field(default=None, ge=1, le=100000)
    burst: int | None = Field(default=None, ge=0, le=10000)


class AdminRateLimitRuleUpdate(AdminRateLimitWindowUpdate):
    key: str
    enabled: bool | None = None
    identity: str | None = None
    client_types: str | None = None


class AdminRateLimitSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    enabled: bool | None = None
    global_: AdminRateLimitWindowUpdate | None = Field(default=None, alias="global")
    rules: list[AdminRateLimitRuleUpdate] | None = None


def _rate_settings_out(policy) -> AdminRateLimitSettingsOut:
    return AdminRateLimitSettingsOut(
        enabled=policy.enabled,
        global_=AdminRateLimitWindowOut(
            window_seconds=policy.global_window_seconds,
            requests=policy.global_requests,
            burst=policy.global_burst,
        ),
        rules=[
            AdminRateLimitRuleOut(
                key=rule.key,
                enabled=rule.enabled,
                identity=rule.identity,
                window_seconds=rule.window_seconds,
                requests=rule.requests,
                burst=rule.burst,
                client_types=rule.client_types,
            )
            for rule in policy.rules
        ],
        updated_at=policy.updated_at,
    )


@router.get("/rate-limits", response_model=AdminRateLimitSettingsOut, dependencies=[AdminAuth])
async def get_admin_rate_limit_settings(db: AsyncSession = DB) -> AdminRateLimitSettingsOut:
    return _rate_settings_out(await get_rate_limit_policy(db, force_refresh=True))


@router.patch("/rate-limits", response_model=AdminRateLimitSettingsOut)
async def update_admin_rate_limit_settings(
    body: AdminRateLimitSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminRateLimitSettingsOut:
    current = await get_rate_limit_policy(db, force_refresh=True)
    global_values = {
        "window_seconds": current.global_window_seconds,
        "requests": current.global_requests,
        "burst": current.global_burst,
    }
    if body.global_ is not None:
        for field, value in body.global_.model_dump(exclude_unset=True).items():
            if value is not None:
                global_values[field] = value
    try:
        for field, value in global_values.items():
            validate_limit_value(field, value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    current_rules = {rule.key: rule for rule in current.rules}
    updates = {}
    if body.rules is not None:
        seen: set[str] = set()
        for item in body.rules:
            if item.key not in RATE_LIMIT_RULE_KEYS:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="unknown_rate_limit_rule")
            if item.key in seen:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="duplicate_rate_limit_rule")
            seen.add(item.key)
            current_rule = current_rules[item.key]
            values = {
                "enabled": current_rule.enabled if item.enabled is None else item.enabled,
                "identity": current_rule.identity if item.identity is None else item.identity,
                "window_seconds": current_rule.window_seconds if item.window_seconds is None else item.window_seconds,
                "requests": current_rule.requests if item.requests is None else item.requests,
                "burst": current_rule.burst if item.burst is None else item.burst,
                "client_types": current_rule.client_types if item.client_types is None else item.client_types,
            }
            try:
                for field in ("window_seconds", "requests", "burst"):
                    validate_limit_value(field, values[field])
                validate_rule_values(values["identity"], values["client_types"])
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
            updates[item.key] = values

    row = await db.get(AdminRateLimitSettings, 1)
    if row is None:
        row = AdminRateLimitSettings(
            id=1,
            enabled=current.enabled if body.enabled is None else body.enabled,
            global_window_seconds=global_values["window_seconds"],
            global_requests=global_values["requests"],
            global_burst=global_values["burst"],
        )
        db.add(row)
    else:
        row.enabled = current.enabled if body.enabled is None else body.enabled
        row.global_window_seconds = global_values["window_seconds"]
        row.global_requests = global_values["requests"]
        row.global_burst = global_values["burst"]

    for key, values in updates.items():
        rule_row = await db.get(AdminRateLimitRule, key)
        if rule_row is None:
            rule_row = AdminRateLimitRule(key=key, **values)
            db.add(rule_row)
        else:
            for field, value in values.items():
                setattr(rule_row, field, value)
    if row is not None and body.enabled is not None:
        row.enabled = body.enabled
    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    invalidate_policy_cache()
    return _rate_settings_out(await get_rate_limit_policy(db, force_refresh=True))


# ─── Bot runtime settings ────────────────────────────────────────────────────

class AdminBotSettingsOut(BaseModel):
    stars_min_amount: int
    heartbeat_interval_seconds: int
    updated_at: datetime | None


class AdminBotSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stars_min_amount: int | None = Field(
        default=None,
        ge=STARS_MIN_AMOUNT_MIN,
        le=STARS_MIN_AMOUNT_MAX,
    )
    heartbeat_interval_seconds: int | None = Field(
        default=None,
        ge=HEARTBEAT_INTERVAL_MIN_SECONDS,
        le=HEARTBEAT_INTERVAL_MAX_SECONDS,
    )


def _bot_settings_out(snapshot) -> AdminBotSettingsOut:
    return AdminBotSettingsOut(
        stars_min_amount=snapshot.stars_min_amount,
        heartbeat_interval_seconds=snapshot.heartbeat_interval_seconds,
        updated_at=snapshot.updated_at,
    )


@router.get("/bot", response_model=AdminBotSettingsOut, dependencies=[AdminAuth])
async def get_admin_bot_settings(db: AsyncSession = DB) -> AdminBotSettingsOut:
    return _bot_settings_out(await get_bot_runtime_settings(db))


@router.patch("/bot", response_model=AdminBotSettingsOut)
async def update_admin_bot_settings(
    body: AdminBotSettingsUpdate,
    db: AsyncSession = DB,
    session: dict = AdminAuth,
) -> AdminBotSettingsOut:
    current = await get_bot_runtime_settings(db)
    values = {
        "stars_min_amount": current.stars_min_amount,
        "heartbeat_interval_seconds": current.heartbeat_interval_seconds,
    }

    for field in values:
        if field not in body.model_fields_set:
            continue
        value = getattr(body, field)
        if value is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field}_cannot_be_null",
            )
        values[field] = value

    row = await db.get(AdminBotRuntimeSettings, 1)
    if row is None:
        row = AdminBotRuntimeSettings(id=1, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)

    actor = await resolve_session_user(db, session)
    row.updated_by_user_id = actor.id if actor else None
    await db.commit()
    await db.refresh(row)
    await refresh_runtime_settings(db, import_legacy=False)
    return _bot_settings_out(await get_bot_runtime_settings(db))
