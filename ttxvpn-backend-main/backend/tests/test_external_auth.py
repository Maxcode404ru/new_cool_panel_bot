from sqlalchemy import select

from app.api.v1.admin_external_auth import list_admin_providers
from app.api.v1.external_auth import _handle_login, list_providers
from app.config import settings
from app.models import AuthProviderSetting, ExternalLogin
from app.services.external_auth.providers import NormalizedIdentity
from app.services.user_service import link_external_login


async def test_external_auth_catalog_lists_github(db):
    providers = await list_providers(db)
    assert {item.provider for item in providers} == {"telegram", "google", "yandex", "discord", "github"}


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
    assert len(providers) == 4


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
