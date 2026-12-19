import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from urllib.parse import urlencode

from app.models import User
from app.services import ban, remnawave
from app.services.renewal_period import current_plan
from app.services.user.identity import compute_remnawave_fields

logger = logging.getLogger(__name__)


async def _push_panel_status(
    db, user: User, status: str, squads: list[str] | None,
) -> None:
    if not user.remnawave_numeric_id:
        return
    from app.services.subscription_state import stage_panel_update
    intent_id = await stage_panel_update(
        db, user,
        {"remnawave_id": user.remnawave_numeric_id, "status": status,
         "active_internal_squads": squads},
    )
    await db.commit()
    if intent_id is None:
        return
    from app.services import panel_delivery
    factory = panel_delivery._session_factory_for(db)
    try:
        outcome = await panel_delivery.dispatch_panel_delivery(
            intent_id, session_factory=factory, wait=False,
        )
        if outcome.status not in ("completed", "busy"):
            logger.error(
                "Failed to set Remnawave status %s for user %s: %s — local ban state stands, "
                "the hourly sync will retry",
                status, user.id, outcome.status,
            )
    except remnawave.RemnawaveError as exc:
        logger.error(
            "Failed to set Remnawave status %s for user %s: %s — local ban state stands, "
            "the hourly sync will retry",
            status, user.id, exc,
        )


class CannotBanOwner(Exception):
    pass


class CannotModifyEmployee(Exception):
    pass


async def _ensure_moderation_allowed(
    db: AsyncSession,
    user: User,
    *,
    actor_is_owner: bool,
    system: bool,
) -> None:
    from app.models import AdminEmployee
    from app.services import telegram_auth

    if user.telegram_id is not None and telegram_auth.is_admin_telegram_id(user.telegram_id):
        raise CannotBanOwner()
    if not actor_is_owner and not system and user.id is not None:
        if await db.get(AdminEmployee, user.id) is not None:
            raise CannotModifyEmployee()


async def ban_user(
    db: AsyncSession,
    user: User,
    *,
    reason: str | None = None,
    until: datetime | None = None,
    banned_by_user_id: int | None = None,
    actor_is_owner: bool = False,
    system: bool = False,
) -> User:
    await _ensure_moderation_allowed(
        db, user, actor_is_owner=actor_is_owner, system=system,
    )
    if user.telegram_id is not None:
        await ban.upsert_ban(
            db, user.telegram_id, reason=reason, until=until, banned_by_user_id=banned_by_user_id
        )
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    user.is_banned = True
    user.ban_reason = reason
    user.ban_until = until
    await db.commit()
    await db.refresh(user)
    await _push_panel_status(db, user, "DISABLED", [])
    return user


async def unban_user(
    db: AsyncSession,
    user: User,
    *,
    actor_is_owner: bool = False,
    system: bool = False,
) -> User:
    await _ensure_moderation_allowed(
        db, user, actor_is_owner=actor_is_owner, system=system,
    )
    if user.telegram_id is not None:
        await ban.remove_ban(db, user.telegram_id)
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    user.is_banned = False
    user.ban_reason = None
    user.ban_until = None
    await db.commit()
    await db.refresh(user)
    plan = await current_plan(db, user)
    squads = compute_remnawave_fields(plan, user)["active_internal_squads"] if plan is not None else None
    planless_profile = user.current_plan_name is None and user.subscription_expires_at is None
    panel_status = (
        "DISABLED"
        if user.subscription_frozen_at is not None or planless_profile
        else "ACTIVE"
    )
    await _push_panel_status(db, user, panel_status, squads)
    return user


def is_ban_active(user: User) -> bool:
    return user.is_banned and (user.ban_until is None or user.ban_until > datetime.now(timezone.utc))


async def refresh_ban_state(db: AsyncSession, user: User) -> bool:
    if user.is_banned and not is_ban_active(user):
        await unban_user(db, user, system=True)
    return user.is_banned


def ban_detail(user: User) -> str:
    if not user.ban_reason and not user.ban_until:
        return "banned"
    params = urlencode({
        "reason": user.ban_reason or "",
        "until": user.ban_until.isoformat() if user.ban_until else "",
    })
    return f"banned:{params}"
