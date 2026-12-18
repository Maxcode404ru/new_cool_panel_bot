import logging

import httpx
import pytest

from app.api.v1.admin_settings import get_admin_notification_settings
from app.config import settings
from app.services import telegram_bots, telegram_notify, telegram_user_messages
from scripts import telegram_logout_cloud

MAIN_TOKEN = "111111:main-token"
TECH_TOKEN = "222222:tech-token"
LOCAL_API = "http://telegram-bot-api:8081"


@pytest.fixture(autouse=True)
def _bot_settings(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", MAIN_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_token", "")
    monkeypatch.setattr(settings, "tech_bot_api_url", "")
    monkeypatch.setattr(settings, "telegram_api_id", "")
    monkeypatch.setattr(settings, "telegram_api_hash", "")

    async def _skip_runtime_settings_refresh(_db):
        return None

    monkeypatch.setattr(telegram_logout_cloud, "refresh_runtime_settings", _skip_runtime_settings_refresh)
    telegram_notify._states.clear()
    telegram_bots.clear_username_cache()
    yield
    telegram_notify._states.clear()
    telegram_bots.clear_username_cache()


class _Response:
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


def _record_posts(monkeypatch, payload=None, status_code=200):
    calls = []

    async def fake_post(self, url, *args, **kwargs):
        calls.append((str(url), kwargs))
        return _Response(payload if payload is not None else {"ok": True, "result": {}}, status_code)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    return calls


# ─── Channel resolution ─────────────────────────────────────────────────────


def test_service_channel_requires_a_dedicated_technical_bot():
    assert telegram_bots.technical_bot() is None


def test_no_bot_is_available_without_any_token(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", "")
    assert telegram_bots.technical_bot() is None
    assert telegram_bots.user_bot() is None


def test_service_channel_uses_the_technical_bot_on_the_cloud_api(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    bot = telegram_bots.technical_bot()
    assert (bot.token, bot.role, bot.local_api) == (TECH_TOKEN, "technical", False)
    assert bot.upload_part_bytes == 49 * 1024 * 1024


def test_a_local_bot_api_raises_the_upload_part_size(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "telegram_api_id", "123")
    monkeypatch.setattr(settings, "telegram_api_hash", "hash")
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API + "/")
    bot = telegram_bots.technical_bot()
    assert bot.local_api is True
    assert bot.method_url("getMe") == f"{LOCAL_API}/bot{TECH_TOKEN}/getMe"
    assert bot.upload_part_bytes == 1950 * 1024 * 1024


def test_a_technical_token_equal_to_the_main_token_is_not_a_technical_bot(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", MAIN_TOKEN)
    assert telegram_bots.technical_bot() is None
    assert [level for level, _ in telegram_bots.validate_bot_configuration()] == [logging.ERROR]


def test_the_main_bot_is_never_served_by_a_local_bot_api(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", MAIN_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    with pytest.raises(telegram_bots.TelegramBotConfigurationError):
        telegram_bots.validate_bot_configuration()


@pytest.mark.parametrize("url", ["telegram-bot-api:8081", "ftp://telegram-bot-api:8081", "http://"])
def test_an_invalid_bot_api_url_is_fatal(monkeypatch, url):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_api_url", url)
    with pytest.raises(telegram_bots.TelegramBotConfigurationError):
        telegram_bots.validate_bot_configuration()


def test_a_bot_api_url_without_a_technical_token_is_reported_and_ignored(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    assert [level for level, _ in telegram_bots.validate_bot_configuration()] == [logging.ERROR]
    assert telegram_bots.technical_bot() is None


def test_a_complete_configuration_reports_no_problems(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    assert telegram_bots.validate_bot_configuration() == []


# ─── Message routing ────────────────────────────────────────────────────────


async def test_notifications_are_sent_by_the_technical_bot(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    calls = _record_posts(monkeypatch)
    assert await telegram_notify.notify("error", "-1001234567890", "text") is True
    assert calls[0][0] == f"{telegram_bots.CLOUD_API_URL}/bot{TECH_TOKEN}/sendMessage"


async def test_notification_target_changes_after_a_settings_update(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    calls = _record_posts(monkeypatch)
    assert await telegram_notify.notify("notification", "-1001:7", "first") is True
    assert await telegram_notify.notify("notification", "-1002:9", "second") is True
    assert [call[1]["json"]["chat_id"] for call in calls] == [-1001, -1002]
    assert [call[1]["json"]["message_thread_id"] for call in calls] == [7, 9]


async def test_queued_notifications_keep_their_original_target(monkeypatch):
    monkeypatch.setattr(telegram_notify, "technical_bot", lambda: object())
    attempts = []
    results = [False, True, True]

    async def fake_send_once(_bot, item):
        attempts.append((item.target, item.text))
        return results.pop(0)

    monkeypatch.setattr(telegram_notify, "_send_once", fake_send_once)

    assert await telegram_notify.notify("notification", "-1001", "first") is False
    assert await telegram_notify.notify("notification", "-1002", "second") is True
    assert attempts == [
        ((-1001, None), "first"),
        ((-1001, None), "first"),
        ((-1002, None), "second"),
    ]


async def test_deduplicated_notification_replaces_its_pending_copy(monkeypatch):
    monkeypatch.setattr(telegram_notify, "technical_bot", lambda: object())
    attempts = []
    results = [False, True]

    async def fake_send_once(_bot, item):
        attempts.append((item.target, item.text))
        return results.pop(0)

    monkeypatch.setattr(telegram_notify, "_send_once", fake_send_once)

    assert await telegram_notify.notify(
        "error", "-1001", "offline", dedupe_key="bot-heartbeat"
    ) is False
    assert await telegram_notify.notify(
        "error", "-1001", "offline retry", dedupe_key="bot-heartbeat"
    ) is True
    assert attempts == [
        ((-1001, None), "offline"),
        ((-1001, None), "offline retry"),
    ]


async def test_discarded_notification_is_not_flushed(monkeypatch):
    monkeypatch.setattr(telegram_notify, "technical_bot", lambda: object())
    attempts = []
    results = [False, True]

    async def fake_send_once(_bot, item):
        attempts.append((item.target, item.text))
        return results.pop(0)

    monkeypatch.setattr(telegram_notify, "_send_once", fake_send_once)

    assert await telegram_notify.notify(
        "error", "-1001", "offline", dedupe_key="bot-heartbeat"
    ) is False
    await telegram_notify.discard_pending("error", "bot-heartbeat")
    assert await telegram_notify.notify("error", "-1001", "other") is True
    assert attempts == [
        ((-1001, None), "offline"),
        ((-1001, None), "other"),
    ]


async def test_service_chat_messages_are_sent_by_the_technical_bot(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    calls = _record_posts(monkeypatch)
    assert await telegram_notify.send_to_chat("-1001234567890:5", "text") is True
    assert calls[0][0].endswith(f"/bot{TECH_TOKEN}/sendMessage")
    assert calls[0][1]["json"]["message_thread_id"] == 5


async def test_service_documents_are_sent_through_the_local_bot_api(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "telegram_api_id", "123")
    monkeypatch.setattr(settings, "telegram_api_hash", "hash")
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    calls = _record_posts(monkeypatch)
    assert await telegram_notify.notify("backup", "-1001234567890", "caption", document=("a.txt", b"x"))
    assert calls[0][0] == f"{LOCAL_API}/bot{TECH_TOKEN}/sendDocument"


async def test_service_messages_are_not_sent_without_a_technical_bot(monkeypatch):
    calls = _record_posts(monkeypatch)
    assert await telegram_notify.send_to_chat("-1001234567890", "text") is False
    assert calls == []


async def test_user_facing_messages_never_use_the_technical_bot(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    calls = _record_posts(monkeypatch)
    await telegram_notify.send_to_user(42, "hello")
    await telegram_user_messages.send_text(42, "hello")
    await telegram_user_messages.send_media(42, "image", b"x", "a.png", "caption")
    await telegram_user_messages.edit_text(42, 7, "hello")
    await telegram_user_messages.delete_message(42, 7)
    await telegram_notify.check_user_reachable(42)
    urls = [url for url, _ in calls]
    assert len(urls) == 6
    assert all(url.startswith(f"{telegram_bots.CLOUD_API_URL}/bot{MAIN_TOKEN}/") for url in urls)


# ─── Bot identity and chat access ───────────────────────────────────────────


async def test_bot_username_is_cached(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    calls = _record_posts(monkeypatch, payload={"ok": True, "result": {"username": "ttx_tech_bot"}})
    bot = telegram_bots.technical_bot()
    assert await telegram_bots.get_bot_username(bot) == "ttx_tech_bot"
    assert await telegram_bots.get_bot_username(bot) == "ttx_tech_bot"
    assert len(calls) == 1


async def test_bot_username_is_none_when_telegram_rejects_the_token(monkeypatch):
    _record_posts(monkeypatch, payload={"ok": False}, status_code=401)
    assert await telegram_bots.get_bot_username(telegram_bots.technical_bot()) is None


async def test_bot_username_is_none_without_a_bot():
    assert await telegram_bots.get_bot_username(None) is None


async def test_inaccessible_service_chats_are_reported(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    async def fake_post(self, url, *args, json=None, **kwargs):
        if json["chat_id"] == -1002:
            return _Response({"ok": False, "description": "Bad Request: chat not found"}, 400)
        return _Response({"ok": True, "result": {}})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    inaccessible = await telegram_notify.find_inaccessible_chats(
        telegram_bots.technical_bot(),
        {"error chat": "-1001", "ticket main chat": "-1002", "broken": "not-a-chat"},
    )
    assert inaccessible == ["ticket main chat", "broken"]


async def test_notification_settings_name_the_technical_sender_bot(db, monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    _record_posts(monkeypatch, payload={"ok": True, "result": {"username": "ttx_tech_bot"}})
    output = await get_admin_notification_settings(db=db)
    assert (output.sender_bot.mode, output.sender_bot.username) == ("technical", "ttx_tech_bot")


async def test_notification_settings_report_missing_technical_bot(db, monkeypatch):
    _record_posts(monkeypatch, payload={"ok": True, "result": {"username": "ttx_main_bot"}})
    output = await get_admin_notification_settings(db=db)
    assert (output.sender_bot.mode, output.sender_bot.username) == ("technical", None)


# ─── Cloud logOut script ────────────────────────────────────────────────────


async def test_logout_refuses_without_a_dedicated_technical_token(monkeypatch):
    calls = _record_posts(monkeypatch)
    assert await telegram_logout_cloud.logout_technical_bot() == 1
    monkeypatch.setattr(settings, "tech_bot_token", MAIN_TOKEN)
    assert await telegram_logout_cloud.logout_technical_bot() == 1
    assert calls == []


async def test_logout_targets_only_the_technical_bot(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    calls = _record_posts(monkeypatch, payload={"ok": True, "result": True})
    assert await telegram_logout_cloud.logout_technical_bot() == 0
    assert [url for url, _ in calls] == [f"{telegram_bots.CLOUD_API_URL}/bot{TECH_TOKEN}/logOut"]


async def test_logout_output_never_contains_a_token(monkeypatch, capsys):
    monkeypatch.setattr(settings, "tech_bot_token", TECH_TOKEN)
    _record_posts(monkeypatch, payload={"ok": False, "description": "Unauthorized"}, status_code=401)
    assert await telegram_logout_cloud.logout_technical_bot() == 1
    output = capsys.readouterr().out
    assert TECH_TOKEN not in output and MAIN_TOKEN not in output


async def test_the_suite_blocks_real_calls_to_a_local_bot_api(monkeypatch):
    monkeypatch.setattr(settings, "tech_bot_api_url", LOCAL_API)
    async with httpx.AsyncClient() as client:
        with pytest.raises(RuntimeError):
            await client.post(f"{LOCAL_API}/bot{TECH_TOKEN}/getMe")
