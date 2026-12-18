import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AccountMergeChallenge,
    ExternalAuthState,
    Notification,
    SubscriptionAbuseAlert,
    TelegramLoginCode,
    TelegramLoginRateLimit,
    TicketNotificationDelivery,
)

logger = logging.getLogger(__name__)

CLEANUP_BATCH_SIZE = 10_000
MAX_BATCHES = 20

EXPIRED_AUTH_GRACE_HOURS = 24
LOGIN_RATE_LIMIT_RETENTION_DAYS = 30
DELIVERY_RETENTION_DAYS = 30
NOTIFICATION_RETENTION_DAYS = 90
ABUSE_ALERT_RETENTION_DAYS = 90

_TERMINAL_DELIVERY_STATUSES = ("sent", "skipped")


async def _delete_in_batches(db: AsyncSession, statement_factory) -> int:
    removed = 0
    for _ in range(MAX_BATCHES):
        result = await db.execute(statement_factory(CLEANUP_BATCH_SIZE))
        await db.commit()
        deleted = result.rowcount or 0
        removed += deleted
        if deleted < CLEANUP_BATCH_SIZE:
            break
    return removed


async def _cleanup_expired_rows(db: AsyncSession, model, cutoff: datetime) -> int:
    def statement_factory(batch: int):
        doomed = (
            select(model.id)
            .where(model.expires_at < cutoff)
            .order_by(model.id)
            .limit(batch)
        )
        return delete(model).where(model.id.in_(doomed))

    return await _delete_in_batches(db, statement_factory)


async def cleanup_ephemeral_data(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)

    expired_cutoff = now - timedelta(hours=EXPIRED_AUTH_GRACE_HOURS)
    login_rate_cutoff = now - timedelta(days=LOGIN_RATE_LIMIT_RETENTION_DAYS)
    delivery_cutoff = now - timedelta(days=DELIVERY_RETENTION_DAYS)
    notification_cutoff = now - timedelta(days=NOTIFICATION_RETENTION_DAYS)
    abuse_cutoff = now - timedelta(days=ABUSE_ALERT_RETENTION_DAYS)

    login_codes = await _cleanup_expired_rows(db, TelegramLoginCode, expired_cutoff)
    auth_states = await _cleanup_expired_rows(db, ExternalAuthState, expired_cutoff)
    merge_challenges = await _cleanup_expired_rows(db, AccountMergeChallenge, expired_cutoff)

    def login_rate_statement(batch: int):
        doomed = (
            select(TelegramLoginRateLimit.client_ip_hash)
            .where(TelegramLoginRateLimit.window_started_at < login_rate_cutoff)
            .limit(batch)
        )
        return delete(TelegramLoginRateLimit).where(
            TelegramLoginRateLimit.client_ip_hash.in_(doomed)
        )

    login_rate_limits = await _delete_in_batches(db, login_rate_statement)

    def delivery_statement(batch: int):
        doomed = (
            select(TicketNotificationDelivery.id)
            .where(
                TicketNotificationDelivery.status.in_(_TERMINAL_DELIVERY_STATUSES),
                TicketNotificationDelivery.updated_at < delivery_cutoff,
            )
            .order_by(TicketNotificationDelivery.id)
            .limit(batch)
        )
        return delete(TicketNotificationDelivery).where(TicketNotificationDelivery.id.in_(doomed))

    deliveries = await _delete_in_batches(db, delivery_statement)

    def notification_statement(batch: int):
        doomed = (
            select(Notification.id)
            .where(Notification.created_at < notification_cutoff)
            .order_by(Notification.id)
            .limit(batch)
        )
        return delete(Notification).where(Notification.id.in_(doomed))

    notifications = await _delete_in_batches(db, notification_statement)

    def abuse_statement(batch: int):
        doomed = (
            select(SubscriptionAbuseAlert.id)
            .where(
                SubscriptionAbuseAlert.status != "open",
                func.coalesce(SubscriptionAbuseAlert.resolved_at, SubscriptionAbuseAlert.updated_at)
                < abuse_cutoff,
            )
            .order_by(SubscriptionAbuseAlert.id)
            .limit(batch)
        )
        return delete(SubscriptionAbuseAlert).where(SubscriptionAbuseAlert.id.in_(doomed))

    abuse_alerts = await _delete_in_batches(db, abuse_statement)

    removed = {
        "telegram_login_codes": login_codes,
        "external_auth_states": auth_states,
        "account_merge_challenges": merge_challenges,
        "telegram_login_rate_limits": login_rate_limits,
        "ticket_notification_deliveries": deliveries,
        "notifications": notifications,
        "subscription_abuse_alerts": abuse_alerts,
    }
    if any(removed.values()):
        logger.info(
            "Ephemeral data cleanup: expired login codes %d, auth states %d, merge challenges %d, "
            "login rate limits %d, ticket deliveries %d, notifications %d, abuse alerts %d",
            login_codes,
            auth_states,
            merge_challenges,
            login_rate_limits,
            deliveries,
            notifications,
            abuse_alerts,
        )
    return removed
