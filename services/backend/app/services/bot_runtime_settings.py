from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminBotRuntimeSettings

DEFAULT_STARS_MIN_AMOUNT = 1
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30
STARS_MIN_AMOUNT_MIN = 1
STARS_MIN_AMOUNT_MAX = 10_000
HEARTBEAT_INTERVAL_MIN_SECONDS = 5
HEARTBEAT_INTERVAL_MAX_SECONDS = 300


@dataclass(frozen=True)
class BotRuntimeSettingsSnapshot:
    stars_min_amount: int
    heartbeat_interval_seconds: int
    updated_at: datetime | None = None


def validate_stars_min_amount(value: int) -> int:
    if not STARS_MIN_AMOUNT_MIN <= value <= STARS_MIN_AMOUNT_MAX:
        raise ValueError("invalid_bot_stars_min_amount")
    return int(value)


def validate_heartbeat_interval_seconds(value: int) -> int:
    if not HEARTBEAT_INTERVAL_MIN_SECONDS <= value <= HEARTBEAT_INTERVAL_MAX_SECONDS:
        raise ValueError("invalid_bot_heartbeat_interval")
    return int(value)


def _legacy_bot_runtime_settings() -> BotRuntimeSettingsSnapshot:
    return BotRuntimeSettingsSnapshot(
        stars_min_amount=DEFAULT_STARS_MIN_AMOUNT,
        heartbeat_interval_seconds=int(
            getattr(settings, "bot_heartbeat_interval_seconds", DEFAULT_HEARTBEAT_INTERVAL_SECONDS)
        ),
    )


def _from_row(row: AdminBotRuntimeSettings) -> BotRuntimeSettingsSnapshot:
    return BotRuntimeSettingsSnapshot(
        stars_min_amount=DEFAULT_STARS_MIN_AMOUNT,
        heartbeat_interval_seconds=row.heartbeat_interval_seconds,
        updated_at=row.updated_at,
    )


async def get_bot_runtime_settings(db: AsyncSession) -> BotRuntimeSettingsSnapshot:
    row = await db.get(AdminBotRuntimeSettings, 1, populate_existing=True)
    return _from_row(row) if row is not None else _legacy_bot_runtime_settings()
