from types import SimpleNamespace

import pytest

from app.models import AuthProviderSetting
from app.services.external_auth.config import get_effective_provider_config, sole_login_users_count
from app.services.external_auth.providers.discord import DiscordProvider
from app.services.external_auth.providers.google import GoogleProvider
from app.services.external_auth.providers.yandex import YandexProvider
from app.services.secret_encryption import EncryptionKeyMissing, decrypt_secret, encrypt_secret
from app.services.user_service import link_external_login

_AUTH_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


async def test_no_credentials_anywhere_is_unconfigured(db):
    config = await get_effective_provider_config(db, "google")
    assert config.source == "unconfigured"
    assert config.client_id is None
    assert config.enabled is False


async def test_db_credentials_make_it_available(db, monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)
    secret = encrypt_secret("db-secret")
    db.add(AuthProviderSetting(provider="google", enabled=True, client_id="db-client-id", client_secret_encrypted=secret))
    await db.commit()

    config = await get_effective_provider_config(db, "google")
    assert config.source == "database"
    assert config.client_id == "db-client-id"
    assert config.client_secret == "db-secret"
    assert config.enabled is True
    assert GoogleProvider().is_configured(config) is True


async def test_disabled_database_row_keeps_credentials_but_is_disabled(db, monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)

    db.add(AuthProviderSetting(
        provider="google", enabled=False, client_id="db-client-id",
        client_secret_encrypted=encrypt_secret("db-secret"),
    ))
    await db.commit()

    config = await get_effective_provider_config(db, "google")
    assert config.source == "database"
    assert config.client_id == "db-client-id"
    assert config.client_secret == "db-secret"
    assert config.enabled is False


async def test_credentials_without_a_database_row_stay_unconfigured(db):
    config = await get_effective_provider_config(db, "discord")
    assert config.source == "unconfigured"
    assert config.client_id is None
    assert config.client_secret is None
    assert config.enabled is False


async def test_database_credentials_remain_atomic_with_partial_row(db, monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)

    db.add(AuthProviderSetting(
        provider="google", enabled=True, client_id="db-client-id",
        client_secret_encrypted=encrypt_secret("db-secret"),
    ))
    await db.commit()

    config = await get_effective_provider_config(db, "google")
    assert config.source == "database"
    assert config.client_id == "db-client-id"
    assert config.client_secret == "db-secret"
    assert GoogleProvider().is_configured(config) is True


async def test_telegram_credentials_use_the_same_database_path(db, monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)
    db.add(AuthProviderSetting(
        provider="telegram", enabled=True, client_id="telegram-id",
        client_secret_encrypted=encrypt_secret("telegram-secret"),
    ))
    await db.commit()

    config = await get_effective_provider_config(db, "telegram")
    assert config.source == "database"
    assert config.client_id == "telegram-id"
    assert config.client_secret == "telegram-secret"
    assert config.enabled is True


async def test_incomplete_db_credentials_stay_unconfigured(db):
    db.add(AuthProviderSetting(provider="yandex", enabled=True, client_id="only-id", client_secret_encrypted=None))
    await db.commit()

    config = await get_effective_provider_config(db, "yandex")
    assert config.source == "unconfigured"
    assert config.client_id is None
    assert config.client_secret is None
    assert config.enabled is True
    assert YandexProvider().is_configured(config) is False


async def test_secret_round_trips_through_encrypt_decrypt(monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)
    ciphertext = encrypt_secret("super-secret-value")
    assert ciphertext != "super-secret-value"
    assert decrypt_secret(ciphertext) == "super-secret-value"


async def test_secret_round_trips_across_simulated_key_reload(monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)
    ciphertext = encrypt_secret("value-before-reload")
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", _AUTH_KEY)
    assert decrypt_secret(ciphertext) == "value-before-reload"


async def test_legacy_auth_key_still_decrypts_existing_secrets(monkeypatch):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "")
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", _AUTH_KEY)

    assert decrypt_secret(encrypt_secret("legacy-value")) == "legacy-value"


async def test_encrypt_raises_typed_error_when_key_unset(monkeypatch):
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", "")
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "")
    with pytest.raises(EncryptionKeyMissing) as exc_info:
        encrypt_secret("anything")
    assert exc_info.value.code == "auth_provider_encryption_key_missing"


async def test_yandex_token_exchange_uses_the_callback_uri(monkeypatch):
    captured = {}

    class _Response:
        status_code = 200

        def json(self):
            return {"access_token": "token"}

    async def fake_post(self, url, data=None, headers=None):
        captured.update(data or {})
        return _Response()

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)

    await YandexProvider().exchange_code(
        "code",
        None,
        "https://vpn.example.com/api/auth/yandex/callback",
        SimpleNamespace(client_id="yandex-id", client_secret="yandex-secret"),
    )

    assert captured["redirect_uri"] == "https://vpn.example.com/api/auth/yandex/callback"


async def test_each_adapter_is_configured_is_independent():
    class FakeConfig:
        client_id = None
        client_secret = None

    assert GoogleProvider().is_configured(FakeConfig()) is False
    assert DiscordProvider().is_configured(FakeConfig()) is False
    assert YandexProvider().is_configured(FakeConfig()) is False


async def test_sole_login_users_count_counts_only_users_with_no_other_method(db, make_user):
    sole_user = await make_user()
    await link_external_login(db, sole_user, "discord", "discord-subject-1")

    dual_user = await make_user()
    await link_external_login(db, dual_user, "discord", "discord-subject-2")
    await link_external_login(db, dual_user, "google", "google-subject-2")

    telegram_backed_user = await make_user(telegram_id=555000111)
    await link_external_login(db, telegram_backed_user, "discord", "discord-subject-3")

    count = await sole_login_users_count(db, "discord")
    assert count == 1
