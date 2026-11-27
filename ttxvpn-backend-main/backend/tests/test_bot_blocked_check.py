from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.config import settings
from app.models import User
from app.services import telegram_notify
from app.tasks import bot_blocked_checker


@pytest.fixture(autouse=True)
def _dummy_bot_token(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", "123456:test-bot-token")


class _FakeResponse:
    def __init__(self, status_code: int, description: str | None = None):
        self.status_code = status_code
        self._description = description

    def json(self):
        return {"ok": self.status_code == 200, "description": self._description}


def _patch_sendChatAction(monkeypatch, status_code: int, description: str | None = None):
    async def fake_post(self, url, json=None, **kwargs):
        assert "sendChatAction" in url
        return _FakeResponse(status_code, description)

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)


async def test_check_user_reachable_true_on_success(monkeypatch):
    _patch_sendChatAction(monkeypatch, 200)
    assert await telegram_notify.check_user_reachable(123) is True


async def test_check_user_reachable_false_on_real_block(monkeypatch):
    _patch_sendChatAction(monkeypatch, 403, "Forbidden: bot was blocked by the user")
    assert await telegram_notify.check_user_reachable(123) is False


async def test_check_user_reachable_false_on_chat_not_found(monkeypatch):
    _patch_sendChatAction(monkeypatch, 400, "Bad Request: chat not found")
    assert await telegram_notify.check_user_reachable(123) is False


async def test_check_user_reachable_false_on_deactivated_account(monkeypatch):
    _patch_sendChatAction(monkeypatch, 403, "Forbidden: user is deactivated")
    assert await telegram_notify.check_user_reachable(123) is False


async def test_check_user_reachable_true_on_unrelated_400(monkeypatch):
    _patch_sendChatAction(monkeypatch, 400, "Bad Request: chat_id is empty")
    assert await telegram_notify.check_user_reachable(123) is True


async def test_check_user_reachable_true_on_rate_limit(monkeypatch):
    _patch_sendChatAction(monkeypatch, 429, "Too Many Requests: retry later")
    assert await telegram_notify.check_user_reachable(123) is True


async def test_check_user_reachable_true_on_network_error(monkeypatch):
    async def fake_post(self, url, json=None, **kwargs):
        raise OSError("connection reset")

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
    assert await telegram_notify.check_user_reachable(123) is True


async def test_probe_without_telegram_id_is_unclassified_without_calling_telegram(monkeypatch):
    async def fail_if_called(self, url, json=None, **kwargs):
        raise AssertionError("Telegram must not be called without a Telegram ID")

    monkeypatch.setattr("httpx.AsyncClient.post", fail_if_called)
    probe = await telegram_notify.probe_user_reachability(None)

    assert probe.reachable is True
    assert probe.classified is False
    assert probe.detail == "Telegram ID is unavailable"
    assert await telegram_notify.check_user_reachable(None) is True


async def test_run_bot_blocked_check_marks_and_clears(monkeypatch, make_user, db):
    monkeypatch.setattr(settings, "bot_token", "fake-token-for-this-test")

    newly_unreachable = await make_user(telegram_id=900700001)
    already_blocked_but_now_back = await make_user(
        telegram_id=900700002, bot_blocked_at=datetime.now(timezone.utc) - timedelta(days=1)
    )
    stays_reachable = await make_user(telegram_id=900700003)

    async def fake_probe(telegram_id: int) -> telegram_notify.ReachabilityProbe:
        return telegram_notify.ReachabilityProbe(reachable=telegram_id != 900700001, classified=True)

    monkeypatch.setattr(bot_blocked_checker.telegram_notify, "probe_user_reachability", fake_probe)
    monkeypatch.setattr(bot_blocked_checker, "AsyncSessionFactory", _session_factory_for(db))

    await bot_blocked_checker.run_bot_blocked_check()

    await db.refresh(newly_unreachable)
    await db.refresh(already_blocked_but_now_back)
    await db.refresh(stays_reachable)
    assert newly_unreachable.bot_blocked_at is not None
    assert already_blocked_but_now_back.bot_blocked_at is None
    assert stays_reachable.bot_blocked_at is None


async def test_run_bot_blocked_check_skips_without_bot_token(monkeypatch, make_user, db):
    monkeypatch.setattr(settings, "bot_token", "")
    blocked_at = datetime.now(timezone.utc) - timedelta(days=1)
    openid_only = await make_user(telegram_id=None, bot_blocked_at=blocked_at)
    linked = await make_user(telegram_id=900700010, bot_blocked_at=blocked_at)

    async def fail_if_called(telegram_id: int) -> bool:
        raise AssertionError("probe_user_reachability must not be called without BOT_TOKEN")

    monkeypatch.setattr(bot_blocked_checker.telegram_notify, "probe_user_reachability", fail_if_called)
    monkeypatch.setattr(bot_blocked_checker, "AsyncSessionFactory", _session_factory_for(db))
    await bot_blocked_checker.run_bot_blocked_check()

    await db.refresh(openid_only)
    await db.refresh(linked)
    assert openid_only.bot_blocked_at is None
    assert linked.bot_blocked_at == blocked_at


async def test_run_bot_blocked_check_skips_users_without_telegram_and_counts_unclassified(
    monkeypatch, make_user, db, caplog
):
    monkeypatch.setattr(settings, "bot_token", "fake-token-for-this-test")
    blocked_at = datetime.now(timezone.utc) - timedelta(days=1)
    openid_only = await make_user(telegram_id=None)
    unclassified_user = await make_user(telegram_id=900700011)
    blocked_user = await make_user(telegram_id=900700012, bot_blocked_at=blocked_at)
    probed: list[int] = []

    async def fake_probe(telegram_id: int) -> telegram_notify.ReachabilityProbe:
        probed.append(telegram_id)
        if telegram_id == 900700011:
            return telegram_notify.ReachabilityProbe(
                reachable=True, classified=False, detail="HTTP 400: Bad Request: something new"
            )
        return telegram_notify.ReachabilityProbe(reachable=False, classified=True)

    monkeypatch.setattr(bot_blocked_checker.telegram_notify, "probe_user_reachability", fake_probe)
    monkeypatch.setattr(bot_blocked_checker, "AsyncSessionFactory", _session_factory_for(db))

    with caplog.at_level("INFO", logger="app.tasks.bot_blocked_checker"):
        await bot_blocked_checker.run_bot_blocked_check()

    assert None not in probed
    assert sorted(probed) == [900700011, 900700012]
    await db.refresh(openid_only)
    await db.refresh(unclassified_user)
    await db.refresh(blocked_user)
    assert openid_only.bot_blocked_at is None
    assert unclassified_user.bot_blocked_at is None
    assert blocked_user.bot_blocked_at is not None
    assert "probing 2 users" in caplog.text
    assert "0 status changes, 1 unclassified responses treated as reachable" in caplog.text
    assert "HTTP 400: Bad Request: something new" in caplog.text


async def test_probe_reports_unclassified_400(monkeypatch):
    _patch_sendChatAction(monkeypatch, 400, "Bad Request: chat_id is empty")
    probe = await telegram_notify.probe_user_reachability(123)
    assert (probe.reachable, probe.classified) == (True, False)
    assert probe.detail == "HTTP 400: Bad Request: chat_id is empty"


async def test_probe_result_is_discarded_after_telegram_id_changes(monkeypatch, make_user, db):
    user = await make_user(telegram_id=900700021)
    monkeypatch.setattr(settings, "bot_token", "fake-token-for-this-test")

    async def change_identity_then_report_blocked(telegram_id: int) -> telegram_notify.ReachabilityProbe:
        assert telegram_id == 900700021
        await db.execute(
            update(User).where(User.id == user.id).values(telegram_id=900700022)
        )
        await db.commit()
        return telegram_notify.ReachabilityProbe(reachable=False, classified=True)

    monkeypatch.setattr(
        bot_blocked_checker.telegram_notify,
        "probe_user_reachability",
        change_identity_then_report_blocked,
    )
    monkeypatch.setattr(bot_blocked_checker, "AsyncSessionFactory", _session_factory_for(db))

    await bot_blocked_checker.run_bot_blocked_check()

    await db.refresh(user)
    assert user.telegram_id == 900700022
    assert user.bot_blocked_at is None


def _session_factory_for(db):
    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    def _factory():
        return _Ctx()

    return _factory
