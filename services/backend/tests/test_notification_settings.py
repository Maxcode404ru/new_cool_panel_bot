import pytest
from fastapi import HTTPException

from app.api.v1.admin_settings import (
    AdminNotificationSettingsUpdate,
    update_admin_notification_settings,
)
from app.config import settings
from app.models import AdminNotificationSettings
from app.services.notification_settings import get_effective_notification_settings


async def test_effective_notification_settings_use_env_until_persisted(db, monkeypatch):
    monkeypatch.setattr(settings, "notification_chat", "-100123:7")
    monkeypatch.setattr(settings, "error_chat", "-100456")
    fallback = await get_effective_notification_settings(db)
    assert fallback.notification_chat == "-100123:7"
    assert fallback.error_chat == "-100456"

    db.add(AdminNotificationSettings(
        id=1,
        notification_chat=None,
        error_chat=None,
        timezone="Europe/Moscow",
        events={},
        ticket_main_chat=None,
        ticket_category_chats={},
        ticket_followup_delay_minutes=10,
        ticket_sla_enabled=True,
        ticket_sla_hours=24,
    ))
    await db.commit()
    saved = await get_effective_notification_settings(db)
    assert saved.notification_chat is None
    assert saved.error_chat is None


async def test_admin_notification_settings_validate_chat_and_ticket_bounds(db, make_user):
    user = await make_user(telegram_id=801001)
    session = {"user_id": user.id}
    with pytest.raises(HTTPException) as invalid:
        await update_admin_notification_settings(
            AdminNotificationSettingsUpdate(notification_chat="not-a-chat"),
            db=db,
            session=session,
        )
    assert invalid.value.detail == "invalid_chat_target"

    output = await update_admin_notification_settings(
        AdminNotificationSettingsUpdate(
            notification_chat="-100123:9",
            ticket={"main_chat": "-100456", "followup_delay_minutes": 0, "sla_hours": 720},
        ),
        db=db,
        session=session,
    )
    assert output.notification_chat == "-100123:9"
    assert output.ticket.followup_delay_minutes == 0
    assert output.ticket.sla_hours == 720


async def test_admin_notification_settings_reject_unknown_event_and_timezone(db, make_user):
    user = await make_user(telegram_id=801011)
    session = {"user_id": user.id}
    with pytest.raises(HTTPException) as unknown_event:
        await update_admin_notification_settings(
            AdminNotificationSettingsUpdate(events={"not_an_event": True}),
            db=db,
            session=session,
        )
    assert unknown_event.value.detail == "unknown_notification_event"

    with pytest.raises(HTTPException) as invalid_timezone:
        await update_admin_notification_settings(
            AdminNotificationSettingsUpdate(timezone="Mars/Olympus"),
            db=db,
            session=session,
        )
    assert invalid_timezone.value.detail == "invalid_timezone"
