import logging

from sqlalchemy import select

from app.api.v1.admin_external_auth import list_admin_providers
from app.api.v1.external_auth import _handle_login, list_providers
from app.config import settings
from app.models import AuthProviderSetting, ExternalLogin
from app.services.external_auth.providers import NormalizedIdentity
from app.services.secret_encryption import encrypt_secret
from app.services.user_service import link_external_login

_AUTH_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


async def test_external_auth_catalog_lists_github(db):
    providers = await list_providers(db)
    assert [item.provider for item in providers] == [
        "telegram", "google", "yandex", "discord", "github",
    ]
    assert providers[0].available is False


async def test_telegram_availability_requires_an_enabled_database_row_with_both_credentials(
    db, monkeypatch
):
    monkeypatch.setattr(settings, "app_encryption_key_auth", _AUTH_KEY)

    disabled = await list_providers(db)
    assert disabled[0].enabled is False
    assert disabled[0].available is False

    db.add(AuthProviderSetting(
        provider="telegram", enabled=True, client_id="telegram-id",
        client_secret_encrypted=encrypt_secret("telegram-secret"),
    ))
    await db.commit()

    enabled = await list_providers(db)
    assert enabled[0].enabled is True
    assert enabled[0].available is True


async def test_admin_external_auth_listing_survives_corrupted_provider_secret(db, make_user, monkeypatch):
    monkeypatch.setattr(settings, "auth_provider_encryption_key", "")
    monkeypatch.setattr(settings, "app_encryption_key_auth", "")
    admin = await make_user(telegram_id=801010)
    db.add(AuthProviderSetting(
        provider="github", enabled=True, client_id="github-id", client_secret_encrypted="corrupted"
    ))
    await db.commit()

    providers = await list_admin_providers(db=db, session={"user_id": admin.id})
    github = next(item for item in providers if item.provider == "github")
    assert github.status == "error"
    assert github.status_error == "encryption_key_missing"
    assert len(providers) == 5


async def test_existing_yandex_login_refreshes_identity_fields(db, make_user):
    user = await make_user()
    await link_external_login(
        db,
        user,
        "yandex",
        "yandex-refresh-subject",
        email="old@example.test",
        email_verified=True,
        display_name="Old Name",
        avatar_url="https://example.test/old.png",
    )

    await _handle_login(
        db,
        "yandex",
        NormalizedIdentity(
            provider="yandex",
            provider_subject="yandex-refresh-subject",
            email="new@example.test",
            email_verified=True,
            display_name="New Name",
            avatar_url="https://example.test/new.png",
        ),
        terms_accepted=True,
    )

    result = await db.execute(
        select(ExternalLogin).where(
            ExternalLogin.user_id == user.id,
            ExternalLogin.provider == "yandex",
        )
    )
    identity = result.scalar_one()
    assert identity.email == "new@example.test"
    assert identity.email_verified is True
    assert identity.display_name == "New Name"
    assert identity.avatar_url == "https://example.test/new.png"


async def test_disabled_external_provider_is_not_an_error_report_but_enabled_unconfigured_provider_is(
    db, client, caplog
):
    caplog.set_level(logging.WARNING)

    disabled = await client.get(
        "/api/auth/discord/login", params={"mode": "login", "terms_accepted": "true"}
    )
    assert disabled.status_code == 503
    assert disabled.json() == {"detail": "provider_unavailable"}
    assert disabled.headers["X-Error-Number"] == "E2006"
    assert not [
        record
        for record in caplog.records
        if record.name == "app.main" and record.levelno >= logging.ERROR
    ]
    warnings = [
        record
        for record in caplog.records
        if record.name == "app.main"
        and record.levelno == logging.WARNING
        and "HTTP error response" in record.getMessage()
    ]
    assert len(warnings) == 1

    db.add(AuthProviderSetting(provider="github", enabled=True, client_id="github-client-id"))
    await db.commit()
    caplog.clear()

    enabled = await client.get(
        "/api/auth/github/login", params={"mode": "login", "terms_accepted": "true"}
    )
    assert enabled.status_code == 503
    assert enabled.json() == {"detail": "provider_unavailable"}
    assert not [
        record
        for record in caplog.records
        if record.name == "app.main"
        and record.levelno == logging.WARNING
        and "HTTP error response" in record.getMessage()
    ]
    errors = [
        record
        for record in caplog.records
        if record.name == "app.main"
        and record.levelno == logging.ERROR
        and "HTTP error response" in record.getMessage()
    ]
    assert len(errors) == 1


async def test_disabled_provider_callback_is_quiet_but_enabled_unconfigured_callback_is_error(
    db, client, caplog
):
    caplog.set_level(logging.WARNING)

    disabled = await client.post(
        "/api/auth/discord/callback", json={"code": "code", "state": "state"}
    )
    assert disabled.status_code == 503
    assert disabled.json() == {"detail": "provider_unavailable"}
    assert disabled.headers["X-Error-Number"] == "E2006"
    assert not [
        record
        for record in caplog.records
        if record.name == "app.main" and record.levelno >= logging.ERROR
    ]

    db.add(AuthProviderSetting(provider="github", enabled=True, client_id="github-client-id"))
    await db.commit()
    caplog.clear()

    enabled = await client.post(
        "/api/auth/github/callback", json={"code": "code", "state": "state"}
    )
    assert enabled.status_code == 503
    assert enabled.json() == {"detail": "provider_unavailable"}
    errors = [
        record
        for record in caplog.records
        if record.name == "app.main"
        and record.levelno == logging.ERROR
        and "HTTP error response" in record.getMessage()
    ]
    assert len(errors) == 1
