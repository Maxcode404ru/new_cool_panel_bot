from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminMaintenanceSettings, ServiceHeartbeat
from app.services.health import health

DEFAULT_MESSAGE_RU = "Ведутся технические работы. Пожалуйста, попробуйте позже."
DEFAULT_MESSAGE_EN = "Technical maintenance is in progress. Please try again later."
MAINTENANCE_MODES = ("off", "manual", "automatic")


@dataclass(frozen=True)
class MaintenanceSettingsSnapshot:
    mode: str
    enabled: bool
    message_ru: str
    message_en: str
    ends_at: datetime | None
    updated_at: datetime | None


@dataclass(frozen=True)
class PublicMaintenanceSnapshot:
    active: bool
    mode: str
    message: str | None
    ends_at: datetime | None
    updated_at: datetime | None


def default_maintenance_settings() -> MaintenanceSettingsSnapshot:
    return MaintenanceSettingsSnapshot(
        mode="off",
        enabled=False,
        message_ru=DEFAULT_MESSAGE_RU,
        message_en=DEFAULT_MESSAGE_EN,
        ends_at=None,
        updated_at=None,
    )


def _from_row(row: AdminMaintenanceSettings) -> MaintenanceSettingsSnapshot:
    return MaintenanceSettingsSnapshot(
        mode=row.mode,
        enabled=row.enabled,
        message_ru=row.message_ru,
        message_en=row.message_en,
        ends_at=row.ends_at,
        updated_at=row.updated_at,
    )


async def get_maintenance_settings(db: AsyncSession) -> MaintenanceSettingsSnapshot:
    row = await db.scalar(
        select(AdminMaintenanceSettings)
        .where(AdminMaintenanceSettings.id == 1)
        .execution_options(populate_existing=True)
    )
    return _from_row(row) if row is not None else default_maintenance_settings()


async def remnawave_is_available(db: AsyncSession) -> bool:
    if health.remnawave_online:
        return True
    last_seen = await db.scalar(
        select(ServiceHeartbeat.last_seen_at).where(ServiceHeartbeat.service == "remnawave")
    )
    if last_seen is None:
        return False
    grace_seconds = max(settings.remnawave_health_check_interval * 2, 30)
    return (datetime.now(timezone.utc) - last_seen).total_seconds() < grace_seconds


async def is_maintenance_active(
    db: AsyncSession, snapshot: MaintenanceSettingsSnapshot | None = None
) -> bool:
    snapshot = snapshot or await get_maintenance_settings(db)
    if not snapshot.enabled or snapshot.mode == "off":
        return False
    now = datetime.now(timezone.utc)
    if snapshot.mode == "manual":
        return snapshot.ends_at is None or snapshot.ends_at > now
    if snapshot.mode == "automatic":
        return not await remnawave_is_available(db)
    return False


def _localized_message(snapshot: MaintenanceSettingsSnapshot, lang: str) -> str | None:
    primary, fallback = (
        (snapshot.message_en, snapshot.message_ru)
        if lang == "en"
        else (snapshot.message_ru, snapshot.message_en)
    )
    return primary.strip() or fallback.strip() or None


async def get_public_maintenance_status(db: AsyncSession, lang: str = "ru") -> PublicMaintenanceSnapshot:
    snapshot = await get_maintenance_settings(db)
    return PublicMaintenanceSnapshot(
        active=await is_maintenance_active(db, snapshot),
        mode=snapshot.mode,
        message=_localized_message(snapshot, lang),
        ends_at=snapshot.ends_at,
        updated_at=snapshot.updated_at,
    )
