from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException

from app.api.v1.auth import _handle_telegram_link, telegram_login
from app.api.v1.external_auth import _handle_link
from app.config import settings
from app.models import AuthProviderSetting
from app.services import account_merge
from app.services.external_auth.providers import NormalizedIdentity
from app.services.secret_encryption import encrypt_secret
from app.services.user_service import link_external_login


@pytest_asyncio.fixture(autouse=True)
async def _telegram_database_credentials(db, monkeypatch):
    monkeypatch.setattr(
        settings,
        "app_encryption_key_auth",
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    monkeypatch.setattr(settings, "oauth_redirect_base_url", "https://vpn.example.com")
    db.add(AuthProviderSetting(
        provider="telegram",
        enabled=True,
        client_id="telegram-client-id",
        client_secret_encrypted=encrypt_secret("telegram-client-secret"),
    ))
    await db.commit()


def _claims(sub="tg-oidc-sub-1", tg_id=555000111) -> dict:
    return {"sub": sub, "id": tg_id, "preferred_username": "tguser", "name": "Tg User"}


async def test_new_telegram_identity_attaches_directly_no_merge(db, make_user):
    initiator = await make_user()
    assert initiator.telegram_id is None

    result = await _handle_telegram_link(db, _claims(), initiator.id)
    assert result.result == "linked"

    await db.refresh(initiator)
    assert initiator.telegram_id == 555000111


async def test_already_connected_is_idempotent(db, make_user):
    initiator = await make_user(telegram_id=555000222)
    result = await _handle_telegram_link(db, _claims(tg_id=555000222), initiator.id)
    assert result.result == "already_connected"


async def test_active_ban_prevents_telegram_link_callback(db, make_user):
    initiator = await make_user(is_banned=True)
    with pytest.raises(HTTPException) as rejected:
        await _handle_telegram_link(db, _claims(), initiator.id)
    assert rejected.value.status_code == 403
    assert rejected.value.detail == "user_banned"
    assert initiator.telegram_id is None


async def test_provider_already_connected_when_initiator_has_different_telegram(db, make_user):
    initiator = await make_user(telegram_id=111111111)
    with pytest.raises(HTTPException) as exc_info:
        await _handle_telegram_link(db, _claims(tg_id=222222222), initiator.id)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "provider_already_connected"


async def test_existing_telegram_profile_requires_support(db, make_user):
    initiator = await make_user()
    await make_user(telegram_id=555000333)

    with pytest.raises(HTTPException) as exc_info:
        await _handle_telegram_link(db, _claims(tg_id=555000333), initiator.id)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "telegram_profile_exists_support_required"


async def test_telegram_owned_by_user_with_subscription_history_blocks(db, make_user):
    initiator = await make_user()
    other_owner = await make_user(telegram_id=555000444, current_plan_name="Pro")

    with pytest.raises(HTTPException) as exc_info:
        await _handle_telegram_link(db, _claims(tg_id=555000444), initiator.id)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "subscription_conflict_support_required"


async def test_existing_telegram_profile_from_yandex_link_requires_support(db, make_user):
    yandex_user = await make_user()
    await link_external_login(db, yandex_user, "yandex", "yandex-subject-0")
    await make_user(telegram_id=555000445)

    with pytest.raises(HTTPException) as exc_info:
        await _handle_telegram_link(db, _claims(tg_id=555000445), yandex_user.id)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "telegram_profile_exists_support_required"


@pytest.mark.parametrize("provider", ("google", "yandex", "discord", "github"))
async def test_existing_openid_profile_from_telegram_link_requires_support(db, make_user, provider):
    telegram_user = await make_user(telegram_id=555000446)
    provider_user = await make_user()
    subject = f"{provider}-subject-1"
    await link_external_login(db, provider_user, provider, subject)

    identity = NormalizedIdentity(provider=provider, provider_subject=subject)
    state = SimpleNamespace(initiator_user_id=telegram_user.id)

    with pytest.raises(HTTPException) as exc_info:
        await _handle_link(db, provider, identity, state)

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == f"{provider}_profile_exists_support_required"


@pytest.mark.parametrize("provider", ("google", "yandex", "discord", "github"))
async def test_deleted_openid_profile_can_be_linked_to_telegram_profile(db, make_user, provider):
    telegram_user = await make_user(telegram_id=555000447)
    provider_user = await make_user()
    subject = f"{provider}-subject-2"
    await link_external_login(db, provider_user, provider, subject)
    await db.delete(provider_user)
    await db.commit()

    identity = NormalizedIdentity(provider=provider, provider_subject=subject)
    state = SimpleNamespace(initiator_user_id=telegram_user.id)
    result = await _handle_link(db, provider, identity, state)

    assert result.result == "linked"


async def test_login_mode_never_requires_authentication(db):
    result = await telegram_login(
        db=db, trust_device=False, mode="login", campaign_label=None, current_user=None,
        terms_accepted="true",
    )
    assert result.authorization_url


async def test_link_mode_requires_authentication():
    with pytest.raises(HTTPException) as exc_info:
        await telegram_login(
            db=None, trust_device=False, mode="link", current_user=None, terms_accepted=None
        )
    assert exc_info.value.status_code == 401
