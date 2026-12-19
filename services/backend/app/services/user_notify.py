import html
import logging
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Notification, Privilege, User
from app.services import sse, telegram_notify

logger = logging.getLogger(__name__)

CABINET_HIDDEN_NOTIFICATION_TYPES = ("community_discount",)


def cabinet_visible_notification():
    return Notification.type.notin_(CABINET_HIDDEN_NOTIFICATION_TYPES)


async def count_unread_notifications(db: AsyncSession, user_id: int) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.read.is_(False),
            cabinet_visible_notification(),
        )
    )
    return result.scalar_one()


async def add_notification(
    db: AsyncSession,
    user: User,
    notification_type: str,
    *,
    ticket_id: int | None = None,
    privilege_id: int | None = None,
    broadcast_id: int | None = None,
    message: str | None = None,
) -> Notification:
    notification = Notification(
        user_id=user.id, type=notification_type,
        ticket_id=ticket_id, privilege_id=privilege_id, broadcast_id=broadcast_id,
        message=message,
    )
    db.add(notification)
    await db.flush()
    await db.refresh(notification)
    return notification


async def deliver_notification(
    db: AsyncSession,
    user: User,
    notification: Notification,
    *,
    telegram_text: str | None = None,
    disable_notification: bool = False,
) -> None:
    if notification.type not in CABINET_HIDDEN_NOTIFICATION_TYPES:
        sse.publish_to_user(user.id, "notification", {
            "id": notification.id,
            "type": notification.type,
            "ticket_id": notification.ticket_id,
            "privilege_id": notification.privilege_id,
            "broadcast_id": notification.broadcast_id,
            "message": notification.message,
            "read": notification.read,
            "created_at": notification.created_at.isoformat(),
            "unread_count": await count_unread_notifications(db, user.id),
        })

    if telegram_text and user.telegram_id is not None and not user.is_banned:
        try:
            await telegram_notify.send_to_user(
                user.telegram_id, telegram_text, disable_notification=disable_notification,
            )
        except Exception as exc:
            logger.error(
                "Failed to send Telegram notification (user=%s, type=%s): %s",
                user.id, notification.type, exc,
            )


async def push_notification(
    db: AsyncSession,
    user: User,
    notification_type: str,
    *,
    ticket_id: int | None = None,
    privilege_id: int | None = None,
    broadcast_id: int | None = None,
    message: str | None = None,
    telegram_text: str | None = None,
    disable_notification: bool = False,
) -> Notification:
    notification = await add_notification(
        db,
        user,
        notification_type,
        ticket_id=ticket_id,
        privilege_id=privilege_id,
        broadcast_id=broadcast_id,
        message=message,
    )
    await db.commit()
    await deliver_notification(
        db,
        user,
        notification,
        telegram_text=telegram_text,
        disable_notification=disable_notification,
    )
    return notification


async def notify_privilege_changed(db: AsyncSession, user: User, old: Privilege, new: Privilege) -> None:
    await push_notification(
        db, user, "privilege_changed", privilege_id=new.id,
        telegram_text=(
            f"🏅 <b>Ваш статус изменён</b>\n\n"
            f"Вам присвоена привилегия «{new.name}» (было: «{old.name}»)."
        ),
        disable_notification=user.notifications_muted,
    )


# ─── Balance hold ────────────────────────────────────────────────────────────

async def _send_to_user_chat(user: User, text: str) -> None:
    if user.telegram_id is None or user.is_banned:
        return
    await telegram_notify.send_to_user(
        user.telegram_id, text, disable_notification=user.notifications_muted,
    )


async def notify_payment_refunded(user: User, amount: Decimal, subscription_frozen: bool) -> None:
    text = (
        "↩️ <b>Платёж возвращён</b>\n\n"
        f"Платёж на {amount:.2f} ₽ возвращён по обращению в платёжную систему, сумма списана с баланса. "
        f"Ваш баланс: <b>{user.balance:.2f} ₽</b>."
    )
    if subscription_frozen:
        text += "\n\nПодписка приостановлена, оставшиеся дни сохранены. Пополните баланс, чтобы вернуть долг и возобновить подписку."
    await _send_to_user_chat(user, text)


async def notify_subscription_frozen(user: User) -> None:
    await _send_to_user_chat(
        user,
        "⏸ <b>Подписка приостановлена</b>\n\n"
        f"Ваш баланс: <b>{user.balance:.2f} ₽</b>. Оставшиеся дни сохранены. "
        "Пополните баланс до нуля или выше, и подписка возобновится автоматически.",
    )


async def notify_subscription_unfrozen(user: User) -> None:
    await _send_to_user_chat(
        user,
        "▶️ <b>Подписка возобновлена</b>\n\n"
        f"Баланс восстановлен, оставшиеся дни снова действуют. Ваш баланс: <b>{user.balance:.2f} ₽</b>.",
    )


# ─── Subscription expiry reminders ───────────────────────────────────────────

_EXPIRY_TITLES = {
    1: "⚠️ <b>Тариф заканчивается завтра</b>",
    3: "⏳ <b>Тариф заканчивается через 3 дня</b>",
    5: "⏳ <b>Тариф заканчивается через 5 дней</b>",
}

_SUBSCRIPTION_RENEWAL_KEYBOARD = {
    "inline_keyboard": [[
        {"text": "Продлить тариф", "callback_data": "menu:subscribe"},
    ]],
}


def _fmt_subscription_date(value: datetime) -> str:
    try:
        tz = ZoneInfo(settings.notify_timezone)
    except Exception:
        tz = timezone.utc
    return value.astimezone(tz).strftime("%d.%m.%Y")


def subscription_expiry_text(
    plan_name: str | None,
    expires_at: datetime,
    threshold_days: int,
) -> str:
    title = _EXPIRY_TITLES[threshold_days]
    plan_line = (
        f"Тариф «{html.escape(plan_name)}»"
        if plan_name and plan_name.strip()
        else "Ваш тариф"
    )
    return (
        f"{title}\n\n"
        f"{plan_line} действует до <b>{_fmt_subscription_date(expires_at)}</b>.\n\n"
        "Продлите подписку заранее, чтобы сохранить доступ к VPN."
    )


async def notify_subscription_expiring(
    user: User,
    plan_name: str | None,
    expires_at: datetime,
    threshold_days: int,
) -> bool:
    if user.telegram_id is None or user.is_banned:
        return False
    return await telegram_notify.send_to_user(
        user.telegram_id,
        subscription_expiry_text(plan_name, expires_at, threshold_days),
        reply_markup=_SUBSCRIPTION_RENEWAL_KEYBOARD,
        disable_notification=user.notifications_muted,
    )
