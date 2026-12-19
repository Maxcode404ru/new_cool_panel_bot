import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.v1.admin_external_auth import AdminProviderUpdate, list_admin_providers, update_admin_provider
from app.models import AuthProviderSetting
from app.services.external_auth.config import get_effective_provider_config
from app.services.secret_encryption import SecretCategory, decrypt_secret
from app.services.user_service import link_external_login


async def _admin_session(admin_user) -> dict:
    return {"user_id": admin_user.id, "telegram_id": admin_user.telegram_id, "permissions": ["*"]}


async def test_disable_blocked_when_users_would_be_stranded(db, make_user):
    admin_user = await make_user(telegram_id=700000001)
    sole_user = await make_user()
    await link_external_login(db, sole_user, "discord", "discord-subject-sole")

    db.add(AuthProviderSetting(provider="discord", enabled=True, client_id="id", client_secret_encrypted=None))
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_provider(
            "discord", AdminProviderUpdate(enabled=False), db=db, session=await _admin_session(admin_user),
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["code"] == "sole_login_lockout_confirmation_required"
    assert exc_info.value.detail["sole_login_users_count"] == 1


async def test_disable_proceeds_with_confirm(db, make_user):
    admin_user = await make_user(telegram_id=700000002)
    sole_user = await make_user()
    await link_external_login(db, sole_user, "discord", "discord-subject-sole-2")

    db.add(AuthProviderSetting(provider="discord", enabled=True, client_id="id", client_secret_encrypted=None))
    await db.commit()

    out = await update_admin_provider(
        "discord", AdminProviderUpdate(enabled=False, confirm=True), db=db, session=await _admin_session(admin_user),
    )
    assert out.enabled is False


async def test_disable_with_no_sole_login_users_needs_no_confirm(db, make_user):
    admin_user = await make_user(telegram_id=700000003)
    dual_user = await make_user()
    await link_external_login(db, dual_user, "discord", "discord-subject-dual")
    await link_external_login(db, dual_user, "google", "google-subject-dual")

    db.add(AuthProviderSetting(provider="discord", enabled=True, client_id="id", client_secret_encrypted=None))
    await db.commit()

    out = await update_admin_provider(
        "discord", AdminProviderUpdate(enabled=False), db=db, session=await _admin_session(admin_user),
    )
    assert out.enabled is False


async def test_enabling_never_requires_confirm(db, make_user):
    admin_user = await make_user(telegram_id=700000004)
    db.add(AuthProviderSetting(provider="discord", enabled=False, client_id="id", client_secret_encrypted=None))
    await db.commit()

    out = await update_admin_provider(
        "discord", AdminProviderUpdate(enabled=True), db=db, session=await _admin_session(admin_user),
    )
    assert out.enabled is True


async def test_database_credentials_can_be_replaced(db, make_user):
    admin_user = await make_user(telegram_id=700000005)

    out = await update_admin_provider(
        "google",
        AdminProviderUpdate(client_id="new-id", client_secret="new-secret", enabled=True),
        db=db,
        session=await _admin_session(admin_user),
    )
    assert out.enabled is True
    assert out.source == "database"


async def test_database_credentials_can_be_saved_and_read(db, make_user, monkeypatch):
    monkeypatch.setattr(
        "app.config.settings.auth_provider_encryption_key",
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    admin_user = await make_user(telegram_id=700000006)

    out = await update_admin_provider(
        "yandex",
        AdminProviderUpdate(
            enabled=True,
            client_id="yandex-client-id",
            client_secret="yandex-client-secret",
        ),
        db=db,
        session=await _admin_session(admin_user),
    )

    assert out.source == "database"
    assert out.enabled is True
    assert out.client_id == "yandex-client-id"
    assert out.client_secret_configured is True

    row = await db.get(AuthProviderSetting, "yandex")
    assert row is not None
    assert row.client_secret_encrypted is not None
    assert row.client_secret_encrypted != "yandex-client-secret"
    assert decrypt_secret(row.client_secret_encrypted) == "yandex-client-secret"
    config = await get_effective_provider_config(db, "yandex")
    assert config.client_secret == "yandex-client-secret"


async def test_admin_list_starts_with_telegram(db, make_user):
    admin_user = await make_user(telegram_id=700000011)

    providers = await list_admin_providers(db=db, session=await _admin_session(admin_user))

    assert [item.provider for item in providers] == [
        "telegram", "google", "yandex", "discord", "github",
    ]
    telegram = providers[0]
    assert telegram.source == "unconfigured"
    assert telegram.enabled is False
    assert telegram.client_id is None
    assert telegram.client_secret_configured is False
    assert telegram.status == "inactive"
    assert telegram.status_error is None


async def test_telegram_credentials_are_created_and_secret_is_write_only(db, make_user, monkeypatch):
    monkeypatch.setattr(
        "app.config.settings.app_encryption_key_auth",
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    admin_user = await make_user(telegram_id=700000012)

    out = await update_admin_provider(
        "telegram",
        AdminProviderUpdate(
            enabled=True,
            client_id="telegram-client-id",
            client_secret="telegram-client-secret",
        ),
        db=db,
        session=await _admin_session(admin_user),
    )

    assert out.provider == "telegram"
    assert out.source == "database"
    assert out.enabled is True
    assert out.client_id == "telegram-client-id"
    assert out.client_secret_configured is True
    assert not hasattr(out, "client_secret")

    row = await db.get(AuthProviderSetting, "telegram")
    assert row is not None
    assert row.client_secret_encrypted is not None
    assert row.client_secret_encrypted != "telegram-client-secret"
    assert decrypt_secret(row.client_secret_encrypted) == "telegram-client-secret"


def test_provider_client_secret_is_bounded_to_the_encrypted_column_budget():
    AdminProviderUpdate(client_secret="x" * 512)

    with pytest.raises(ValidationError):
        AdminProviderUpdate(client_secret="x" * 513)


async def test_telegram_missing_row_is_created_by_first_patch(db, make_user):
    admin_user = await make_user(telegram_id=700000013)

    out = await update_admin_provider(
        "telegram",
        AdminProviderUpdate(enabled=False),
        db=db,
        session=await _admin_session(admin_user),
    )

    assert out.source == "unconfigured"
    assert out.enabled is False
    assert await db.get(AuthProviderSetting, "telegram") is not None


async def test_database_credentials_return_actionable_error_without_key(db, make_user, monkeypatch):
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", "")
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "")
    admin_user = await make_user(telegram_id=700000007)

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_provider(
            "yandex",
            AdminProviderUpdate(client_id="yandex-client-id", client_secret="yandex-client-secret"),
            db=db,
            session=await _admin_session(admin_user),
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "configuration_error: auth_provider_encryption_key_missing"

    await db.rollback()
    assert await db.get(AuthProviderSetting, "yandex") is None


async def test_corrupted_database_credentials_are_reported_without_crashing_admin_list(
    db, make_user, monkeypatch
):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", "")
    admin_user = await make_user(telegram_id=700000008)
    db.add(AuthProviderSetting(
        provider="yandex", enabled=True, client_id="yandex-client-id", client_secret_encrypted="corrupted",
    ))
    await db.commit()

    result = await list_admin_providers(db=db, session=await _admin_session(admin_user))
    provider = next(item for item in result if item.provider == "yandex")

    assert provider.source == "database"
    assert provider.client_id == "yandex-client-id"
    assert provider.client_secret_configured is True
    assert provider.status == "error"
    assert provider.status_error == "encryption_key_invalid"


async def test_corrupted_database_credentials_return_safe_error_without_replacement(
    db, make_user, monkeypatch
):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", "")
    admin_user = await make_user(telegram_id=700000009)
    db.add(AuthProviderSetting(
        provider="yandex", enabled=True, client_id="yandex-client-id", client_secret_encrypted="corrupted",
    ))
    await db.commit()

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_provider(
            "yandex", AdminProviderUpdate(enabled=False), db=db, session=await _admin_session(admin_user),
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "configuration_error: auth_provider_encryption_key_invalid"
    await db.rollback()
    row = await db.get(AuthProviderSetting, "yandex")
    assert row is not None
    assert row.enabled is True
    assert row.client_secret_encrypted == "corrupted"


@pytest.mark.parametrize("provider", ("yandex", "google"))
async def test_corrupted_database_credentials_can_be_replaced(
    db, make_user, monkeypatch, provider
):
    monkeypatch.setattr("app.config.settings.app_encryption_key_auth", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    monkeypatch.setattr("app.config.settings.auth_provider_encryption_key", "")
    admin_user = await make_user(telegram_id=700000010)
    db.add(AuthProviderSetting(
        provider=provider, enabled=True, client_id=f"{provider}-client-id", client_secret_encrypted="corrupted",
    ))
    await db.commit()

    out = await update_admin_provider(
        provider,
        AdminProviderUpdate(client_secret=f"{provider}-replacement", enabled=True),
        db=db,
        session=await _admin_session(admin_user),
    )

    assert out.source == "database"
    assert out.enabled is True
    assert out.client_secret_configured is True
    row = await db.get(AuthProviderSetting, provider)
    assert row is not None
    assert decrypt_secret(row.client_secret_encrypted, SecretCategory.AUTH) == f"{provider}-replacement"
