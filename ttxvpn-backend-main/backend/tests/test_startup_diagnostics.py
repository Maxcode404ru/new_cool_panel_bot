import logging

import pytest

from app.config import settings
from app.main import _log_notification_startup_status, _log_pitr_configuration
from app.models import AdminNotificationSettings
from app.services.notification_settings import get_effective_notification_settings


async def test_startup_notification_log_uses_effective_database_settings(db, monkeypatch, caplog):
    monkeypatch.setattr(settings, "notification_chat", "-100900001")
    monkeypatch.setattr(settings, "error_chat", "-100900002")
    monkeypatch.setattr("app.main.telegram_bots.technical_bot", lambda: object())
    db.add(AdminNotificationSettings(
        id=1,
        notification_chat="-100123456:7",
        error_chat="-100654321",
        timezone="Europe/Moscow",
        events={"error_report": False},
        ticket_main_chat=None,
        ticket_category_chats={},
        ticket_followup_delay_minutes=10,
        ticket_sla_enabled=True,
        ticket_sla_hours=24,
    ))
    await db.commit()

    snapshot = await get_effective_notification_settings(db)
    with caplog.at_level(logging.INFO, logger="app.main"):
        _log_notification_startup_status(snapshot)

    message = next(record.message for record in caplog.records if "Telegram service notifications" in record.message)
    assert "technical_bot_configured=True" in message
    assert "chat_id=-100123456, topic=7" in message
    assert "chat_id=-100654321" in message
    assert "error_report_enabled=False" in message
    assert "-100900001" not in message
    assert "-100900002" not in message


async def test_startup_notification_log_uses_environment_fallback_and_default_event(db, monkeypatch, caplog):
    monkeypatch.setattr(settings, "notification_chat", "-100900001")
    monkeypatch.setattr(settings, "error_chat", "-100900002")
    monkeypatch.setattr("app.main.telegram_bots.technical_bot", lambda: None)

    snapshot = await get_effective_notification_settings(db)
    with caplog.at_level(logging.INFO, logger="app.main"):
        _log_notification_startup_status(snapshot)

    message = next(record.message for record in caplog.records if "Telegram service notifications" in record.message)
    assert "technical_bot_configured=False" in message
    assert "chat_id=-100900001" in message
    assert "chat_id=-100900002" in message
    assert "error_report_enabled=True" in message


@pytest.mark.parametrize(
    ("enabled", "key", "expected_warning"),
    [
        (False, "", False),
        (False, "change_me", False),
        (True, "", True),
        (True, "change_me", True),
        (True, "a" * 32, False),
    ],
)
def test_pitr_configuration_warning_requires_enabled_pitr(monkeypatch, caplog, enabled, key, expected_warning):
    monkeypatch.setattr(settings, "pitr_enabled", enabled)
    monkeypatch.setattr(settings, "pitr_config_api_key", key)

    with caplog.at_level(logging.WARNING, logger="app.main"):
        _log_pitr_configuration()

    warnings = [record for record in caplog.records if "PITR_CONFIG_API_KEY" in record.message]
    assert bool(warnings) is expected_warning
