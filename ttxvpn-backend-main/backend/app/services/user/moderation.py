import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from urllib.parse import urlencode

from app.models import User
from app.services import ban, remnawave
from app.services.renewal_period import current_plan
from app.services.user.identity import compute_remnawave_fields

logger = logging.getLogger(__name__)


async def _push_panel_status(user: User, status: str, squads: list[str] | None) -> None:
    if not user.remnawave_numeric_id:
        return
    try:
        await remnawave.update_user(
            remnawave_id=user.remnawave_numeric_id, status=status, active_internal_squads=squads
        )
    except remnawave.RemnawaveError as exc:
        logger.error(
            "Failed to set Remnawave status %s for user %s: %s — local ban state stands, "
            "the hourly sync will retry",
            status, user.id, exc,
        )


class CannotBanOwner(Exception):
    pass


async def ban_user(
    db: AsyncSession,
    user: User,
    *,
    reason: str | None = None,
    until: datetime | None = None,
    banned_by_user_id: int | None = None,
) -> User:
    from app.services import telegram_auth

    if user.telegram_id is not None and telegram_auth.is_admin_telegram_id(user.telegram_id):
        raise CannotBanOwner()

    if user.telegram_id is not None:
        await ban.upsert_ban(
            db, user.telegram_id, reason=reason, until=until, banned_by_user_id=banned_by_user_id
        )
    user.is_banned = True
    user.ban_reason = reason
    user.ban_until = until
    await db.commit()
    await db.refresh(user)
    await _push_panel_status(user, "DISABLED", [])
    return user


async def unban_user(db: AsyncSession, user: User) -> User:
    if user.telegram_id is not None:
        await ban.remove_ban(db, user.telegram_id)
    user.is_banned = False
    user.ban_reason = None
    user.ban_until = None
    await db.commit()
    await db.refresh(user)
    plan = await current_plan(db, user)
    squads = compute_remnawave_fields(plan, user)["active_internal_squads"] if plan is not None else None
    panel_status = "DISABLED" if user.subscription_frozen_at is not None else "ACTIVE"
    await db.commit()
    await _push_panel_status(user, panel_status, squads)
    return user


async def refresh_ban_state(db: AsyncSession, user: User) -> bool:
    if user.is_banned and user.ban_until is not None and user.ban_until <= datetime.now(timezone.utc):
        await unban_user(db, user)
    return user.is_banned


def ban_detail(user: User) -> str:
    if not user.ban_reason and not user.ban_until:
        return "banned"
    params = urlencode({
        "reason": user.ban_reason or "",
        "until": user.ban_until.isoformat() if user.ban_until else "",
    })
    return f"banned:{params}"
