import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import DeviceAlias, RemnawaveUserDevice, User
from app.services import remnawave
from app.services.worker_lock import run_singleton

logger = logging.getLogger(__name__)

DEVICE_INACTIVITY_PERIOD = timedelta(days=30)
USER_PAGE_SIZE = 100


def _active_user_conditions(now: datetime) -> tuple:
    return (
        User.subscription_status == "active",
        User.current_plan_name.is_not(None),
        User.current_plan_name != "",
        User.subscription_expires_at > now,
        User.remnawave_numeric_id.is_not(None),
        User.is_banned.is_(False),
        User.merged_into_user_id.is_(None),
    )


def _inactive_hwid(device: dict, cutoff: datetime) -> str | None:
    hwid = device.get("hwid")
    raw = device.get("updatedAt")
    if not isinstance(hwid, str) or not hwid or not isinstance(raw, str):
        return None
    try:
        updated_at = remnawave.parse_datetime(raw)
    except (ValueError, OverflowError):
        return None
    if updated_at is None or updated_at.utcoffset() is None or updated_at >= cutoff:
        return None
    return hwid


async def _still_active(
    db: AsyncSession, user_id: int, remnawave_id: int, now: datetime,
) -> bool:
    eligible = await db.scalar(select(User.id).where(
        User.id == user_id,
        User.remnawave_numeric_id == remnawave_id,
        *_active_user_conditions(now),
    ))
    await db.commit()
    return eligible is not None


async def _forget_device(db: AsyncSession, user_id: int, remnawave_id: int, hwid: str) -> None:
    await db.execute(delete(DeviceAlias).where(DeviceAlias.user_id == user_id, DeviceAlias.hwid == hwid))
    await db.execute(delete(RemnawaveUserDevice).where(
        RemnawaveUserDevice.remnawave_user_id == remnawave_id,
        RemnawaveUserDevice.hwid == hwid,
    ))
    await db.commit()


async def remove_inactive_devices(db: AsyncSession, now: datetime | None = None) -> int:
    scan_now = now or datetime.now(timezone.utc)
    cutoff = scan_now - DEVICE_INACTIVITY_PERIOD
    max_id = await db.scalar(select(func.max(User.id)).where(*_active_user_conditions(scan_now)))
    await db.commit()
    cursor = 0
    removed = 0
    while max_id is not None and cursor < max_id:
        page_now = now or datetime.now(timezone.utc)
        users = (await db.execute(select(User.id, User.remnawave_numeric_id).where(
            User.id > cursor, User.id <= max_id, *_active_user_conditions(page_now),
        ).order_by(User.id).limit(USER_PAGE_SIZE))).all()
        await db.commit()
        if not users:
            break
        for user_id, remnawave_id in users:
            cursor = user_id
            if not await _still_active(db, user_id, remnawave_id, now or datetime.now(timezone.utc)):
                continue
            try:
                devices = await remnawave.get_user_hwid_devices(remnawave_id, fresh=True)
                candidates = {
                    hwid for device in devices
                    if isinstance(device, dict) and (hwid := _inactive_hwid(device, cutoff)) is not None
                }
                for hwid in sorted(candidates):
                    if not await _still_active(db, user_id, remnawave_id, now or datetime.now(timezone.utc)):
                        break
                    current_devices = await remnawave.get_user_hwid_devices(remnawave_id, fresh=True)
                    current = next((item for item in current_devices if isinstance(item, dict) and item.get("hwid") == hwid), None)
                    if current is None or _inactive_hwid(current, cutoff) is None:
                        continue
                    if not await _still_active(db, user_id, remnawave_id, now or datetime.now(timezone.utc)):
                        break
                    try:
                        await remnawave.delete_user_hwid_device(remnawave_id, hwid)
                    except remnawave.RemnawaveDeviceNotFound:
                        pass
                    except remnawave.RemnawaveUnavailable:
                        raise
                    except remnawave.RemnawaveError as exc:
                        logger.warning(
                            "Inactive device removal failed: user_id=%s hwid=%s error=%s",
                            user_id, hwid, type(exc).__name__,
                        )
                        continue
                    await _forget_device(db, user_id, remnawave_id, hwid)
                    removed += 1
                    logger.info("Inactive device removed: user_id=%s remnawave_id=%s hwid=%s", user_id, remnawave_id, hwid)
            except remnawave.RemnawaveUnavailable as exc:
                logger.warning("Inactive device cleanup deferred: user_id=%s kind=%s", user_id, exc.kind)
                return removed
            except remnawave.RemnawaveError as exc:
                logger.warning("Inactive device cleanup failed: user_id=%s error=%s", user_id, type(exc).__name__)
    logger.info("Inactive device cleanup complete: removed=%d", removed)
    return removed


async def _run_cleanup() -> None:
    async with AsyncSessionFactory() as db:
        await remove_inactive_devices(db)


async def run_inactive_device_cleanup() -> None:
    await run_singleton("scheduler:remnawave_sync", _run_cleanup)
