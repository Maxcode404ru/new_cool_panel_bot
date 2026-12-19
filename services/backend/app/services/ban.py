from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BannedTelegramId


async def get_active_ban(db: AsyncSession, telegram_id: int) -> BannedTelegramId | None:
    result = await db.execute(select(BannedTelegramId).where(BannedTelegramId.telegram_id == telegram_id))
    entry = result.scalar_one_or_none()
    if entry is None:
        return None
    if entry.banned_until is not None and entry.banned_until <= datetime.now(timezone.utc):
        await db.delete(entry)
        await db.commit()
        return None
    return entry


async def upsert_ban(
    db: AsyncSession,
    telegram_id: int,
    *,
    reason: str | None,
    until: datetime | None,
    banned_by_user_id: int | None,
) -> None:
    result = await db.execute(select(BannedTelegramId).where(BannedTelegramId.telegram_id == telegram_id))
    entry = result.scalar_one_or_none()
    if entry is None:
        entry = BannedTelegramId(telegram_id=telegram_id)
        db.add(entry)
    entry.reason = reason
    entry.banned_until = until
    entry.banned_by_user_id = banned_by_user_id


async def remove_ban(db: AsyncSession, telegram_id: int) -> None:
    await db.execute(delete(BannedTelegramId).where(BannedTelegramId.telegram_id == telegram_id))
