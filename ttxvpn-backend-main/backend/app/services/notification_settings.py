from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminNotificationSettings


NOTIFICATION_EVENT_KEYS = (
    "startup",
    "subscription_purchase",
    "subscription_renewal",
    "trial_activated",
    "balance_topup",
    "ticket_created",
    "ticket_followup",
    "ticket_sla",
    "payment_failed",
    "payment_dispute",
    "referral_reward",
    "device_addon_purchase",
    "plan_auto_disabled",
    "plan_squads_removed",
    "subscription_abuse",
    "error_report",
    "update_available",
)

DEFAULT_EVENTS = {key: True for key in NOTIFICATION_EVENT_KEYS}
DEFAULT_TIMEZONE = "Europe/Moscow"
DEFAULT_FOLLOWUP_DELAY_MINUTES = 10
DEFAULT_SLA_ENABLED = True
DEFAULT_SLA_HOURS = 24


@dataclass(frozen=True)
class NotificationSettingsSnapshot:
    notification_chat: str | None
    error_chat: str | None
    timezone: str
    events: dict[str, bool]
    ticket_main_chat: str | None
    ticket_category_chats: dict[str, str | None]
    ticket_followup_delay_minutes: int
    ticket_sla_enabled: bool
    ticket_sla_hours: int


def _chat_or_none(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _env_fallback() -> NotificationSettingsSnapshot:
    return NotificationSettingsSnapshot(
        notification_chat=_chat_or_none(settings.notification_chat),
        error_chat=_chat_or_none(settings.error_chat),
        timezone=settings.notify_timezone or DEFAULT_TIMEZONE,
        events=dict(DEFAULT_EVENTS),
        ticket_main_chat=_chat_or_none(settings.tickets_chat),
        ticket_category_chats={},
        ticket_followup_delay_minutes=DEFAULT_FOLLOWUP_DELAY_MINUTES,
        ticket_sla_enabled=DEFAULT_SLA_ENABLED,
        ticket_sla_hours=DEFAULT_SLA_HOURS,
    )


def _row_snapshot(row: AdminNotificationSettings) -> NotificationSettingsSnapshot:
    events = dict(DEFAULT_EVENTS)
    events.update({key: bool(value) for key, value in (row.events or {}).items()})
    return NotificationSettingsSnapshot(
        notification_chat=_chat_or_none(row.notification_chat),
        error_chat=_chat_or_none(row.error_chat),
        timezone=row.timezone or DEFAULT_TIMEZONE,
        events=events,
        ticket_main_chat=_chat_or_none(row.ticket_main_chat),
        ticket_category_chats={
            str(key): _chat_or_none(value)
            for key, value in (row.ticket_category_chats or {}).items()
        },
        ticket_followup_delay_minutes=row.ticket_followup_delay_minutes,
        ticket_sla_enabled=row.ticket_sla_enabled,
        ticket_sla_hours=row.ticket_sla_hours,
    )


async def get_effective_notification_settings(db: AsyncSession) -> NotificationSettingsSnapshot:
    row = await db.scalar(
        select(AdminNotificationSettings)
        .where(AdminNotificationSettings.id == 1)
        .execution_options(populate_existing=True)
    )
    return _row_snapshot(row) if row is not None else _env_fallback()


def validate_timezone(value: str) -> str:
    value = value.strip()
    try:
        ZoneInfo(value)
    except Exception as exc:
        raise ValueError("invalid_timezone") from exc
    return value
