import logging
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
    notification = Notification(
        user_id=user.id, type=notification_type,
        ticket_id=ticket_id, privilege_id=privilege_id, broadcast_id=broadcast_id,
        message=message,
    )
    db.add(notification)
    await db.commit()
    await db.refresh(notification)

    if notification_type not in CABINET_HIDDEN_NOTIFICATION_TYPES:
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

    await db.commit()

    if telegram_text and user.telegram_id is not None:
        try:
            await telegram_notify.send_to_user(
                user.telegram_id, telegram_text, disable_notification=disable_notification,
            )
        except Exception as exc:
            logger.error("Failed to send Telegram notification (user=%s, type=%s): %s", user.id, notification_type, exc)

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
    if user.telegram_id is None:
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
