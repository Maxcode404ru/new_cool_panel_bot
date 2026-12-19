from dataclasses import replace

import pytest

from app.services import notify
from app.services.notification_settings import (
    DEFAULT_EVENTS,
    DEFAULT_FOLLOWUP_DELAY_MINUTES,
    DEFAULT_SLA_ENABLED,
    DEFAULT_SLA_HOURS,
    DEFAULT_TIMEZONE,
    NotificationSettingsSnapshot,
)


def _settings(**overrides) -> NotificationSettingsSnapshot:
    values = dict(
        notification_chat="-1001234567890:7",
        error_chat="-1009876543210:9",
        timezone=DEFAULT_TIMEZONE,
        events=dict(DEFAULT_EVENTS),
        ticket_main_chat="-1001111111111",
        ticket_category_chats={},
        ticket_followup_delay_minutes=DEFAULT_FOLLOWUP_DELAY_MINUTES,
        ticket_sla_enabled=DEFAULT_SLA_ENABLED,
        ticket_sla_hours=DEFAULT_SLA_HOURS,
    )
    values.update(overrides)
    return NotificationSettingsSnapshot(**values)


class _Session:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


@pytest.fixture
def notification_settings(monkeypatch):
    state = {"value": _settings()}

    async def _get(_db):
        return state["value"]

    monkeypatch.setattr(notify, "get_effective_notification_settings", _get)
    monkeypatch.setattr(notify, "AsyncSessionFactory", lambda: _Session())
    return state


@pytest.fixture
def sent(monkeypatch):
    calls = []
    delivered = {"value": True}

    async def _notify(key, target, text, document=None):
        calls.append({"key": key, "target": target, "text": text, "document": document})
        return delivered["value"]

    async def _forbidden_send_to_user(*args, **kwargs):
        raise AssertionError("administrative notifications must not use the private user chat")

    monkeypatch.setattr(notify.telegram_notify, "notify", _notify)
    monkeypatch.setattr(notify.telegram_notify, "send_to_user", _forbidden_send_to_user)
    return calls, delivered


async def test_critical_alert_uses_a_dedicated_queue_key(notification_settings, monkeypatch):
    calls = []

    async def fake_notify(key, target, text, document=None, *, dedupe_key=None):
        calls.append((key, target, text, dedupe_key))
        return True

    async def fake_discard(key, dedupe_key):
        calls.append(("discard", key, dedupe_key))

    monkeypatch.setattr(notify.telegram_notify, "notify", fake_notify)
    monkeypatch.setattr(notify.telegram_notify, "discard_pending", fake_discard)

    assert await notify.send_critical_alert("down", dedupe_key="bot_heartbeat") is True
    await notify.discard_critical_alert("bot_heartbeat")

    assert calls == [
        ("critical:bot_heartbeat", notification_settings["value"].error_chat, "down", "bot_heartbeat"),
        ("discard", "critical:bot_heartbeat", "bot_heartbeat"),
    ]


async def test_subscription_abuse_goes_to_the_notification_group(notification_settings, sent, monkeypatch):
    calls, _ = sent
    monkeypatch.setattr(notify.settings, "owner_id", "1279512929")

    assert await notify.notify_subscription_abuse(
        alert_id=42,
        name="Abuse User",
        username="<script>",
        telegram_id=830000001,
        plan_name="PLUS",
        ip_count=6,
        device_limit=5,
    ) is True

    assert len(calls) == 1
    call = calls[0]
    assert call["key"] == "notification"
    assert call["target"] == notification_settings["value"].notification_chat
    assert call["document"] is None
    assert "#42" in call["text"]
    assert "Антишеринг" in call["text"]
    assert "@&lt;script&gt;" in call["text"]
    assert "Заблокировать" not in call["text"]


async def test_subscription_abuse_respects_the_disabled_event(notification_settings, sent):
    calls, _ = sent
    notification_settings["value"] = replace(
        notification_settings["value"],
        events={**notification_settings["value"].events, "subscription_abuse": False},
    )

    assert await notify.notify_subscription_abuse(
        alert_id=7,
        name="Abuse User",
        username=None,
        telegram_id=None,
        plan_name=None,
        ip_count=2,
        device_limit=1,
    ) is True
    assert calls == []


async def test_subscription_abuse_reports_undelivered_messages(notification_settings, sent):
    _, delivered = sent
    delivered["value"] = False

    assert await notify.notify_subscription_abuse(
        alert_id=8,
        name="Abuse User",
        username=None,
        telegram_id=None,
        plan_name=None,
        ip_count=2,
        device_limit=1,
    ) is False
