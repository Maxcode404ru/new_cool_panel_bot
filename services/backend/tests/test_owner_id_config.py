import pytest

from app.config import settings
from app.services import telegram_auth


@pytest.fixture(autouse=True)
def _clear_owner_id_cache():
    telegram_auth.parse_owner_id.cache_clear()
    yield
    telegram_auth.parse_owner_id.cache_clear()


def test_configured_owner_is_recognised(monkeypatch):
    monkeypatch.setattr(settings, "owner_id", "  123456789  ")
    assert telegram_auth.is_admin_telegram_id(123456789) is True
    assert telegram_auth.is_admin_telegram_id(987654321) is False


def test_unset_owner_grants_nobody_admin(monkeypatch):
    monkeypatch.setattr(settings, "owner_id", "")
    assert telegram_auth.parse_owner_id("") is None
    assert telegram_auth.is_admin_telegram_id(123456789) is False


@pytest.mark.parametrize("raw", ["111 222", "not-a-number", "@owner"])
def test_malformed_owner_is_refused_without_raising(monkeypatch, raw):
    monkeypatch.setattr(settings, "owner_id", raw)
    assert telegram_auth.parse_owner_id(raw) is None
    assert telegram_auth.is_admin_telegram_id(111) is False


def test_user_without_telegram_id_is_never_admin(monkeypatch):
    monkeypatch.setattr(settings, "owner_id", "123456789")
    assert telegram_auth.is_admin_telegram_id(None) is False
