from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1 import auth as auth_api
from app.api.v1 import external_auth as external_auth_api
from app.config import settings
from app.models import AuthProviderSetting, ExternalAuthState, TelegramLoginCode, User
from app.services import telegram_login_code
from app.services.external_auth.providers import NormalizedIdentity
from app.services.secret_encryption import encrypt_secret


class _FakeAdapter:
    def is_configured(self, config) -> bool:
        return True

    async def build_authorization_url(self, raw_state, challenge, nonce, redirect_uri, config) -> str:
        return "https://provider.example/authorize"


async def _fake_provider_config(db, provider):
    return SimpleNamespace(enabled=True)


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


@pytest.fixture
def fake_external_provider(monkeypatch):
    monkeypatch.setattr(external_auth_api, "_ADAPTERS", {"google": _FakeAdapter()})
    monkeypatch.setattr(external_auth_api, "get_effective_provider_config", _fake_provider_config)


@pytest.mark.parametrize("value", [None, "false", "1", "TRUE", ""])
async def test_telegram_login_requires_literal_true(client, db, value):
    params = {"mode": "login"}
    if value is not None:
        params["terms_accepted"] = value

    response = await client.get("/api/auth/telegram/login", params=params)

    assert response.status_code == 400
    assert response.json() == {"detail": "terms_required"}
    assert await db.scalar(select(ExternalAuthState)) is None


async def test_telegram_login_records_consent_in_state(client, db):
    response = await client.get(
        "/api/auth/telegram/login", params={"mode": "login", "terms_accepted": "true"}
    )

    assert response.status_code == 200
    state = await db.scalar(select(ExternalAuthState))
    assert state is not None
    assert state.terms_accepted is True


async def test_telegram_login_and_callback_return_provider_unavailable_without_credentials(client, db):
    row = await db.get(AuthProviderSetting, "telegram")
    await db.delete(row)
    await db.commit()

    login = await client.get(
        "/api/auth/telegram/login", params={"mode": "login", "terms_accepted": "true"}
    )
    callback = await client.post(
        "/api/auth/telegram/callback", json={"code": "code", "state": "state"}
    )

    assert login.status_code == 503
    assert login.json() == {"detail": "provider_unavailable"}
    assert callback.status_code == 503
    assert callback.json() == {"detail": "provider_unavailable"}
    assert await db.scalar(select(ExternalAuthState)) is None


async def test_telegram_link_ignores_missing_consent(client, db, make_user, cabinet_auth):
    user = await make_user(telegram_id=920001)

    response = await client.get(
        "/api/auth/telegram/login", params={"mode": "link"}, headers=cabinet_auth(user)
    )

    assert response.status_code == 200
    state = await db.scalar(select(ExternalAuthState))
    assert state is not None
    assert state.mode == "link"
    assert state.terms_accepted is False


@pytest.mark.parametrize("value", [None, "false", "1", "TRUE", ""])
async def test_external_login_requires_literal_true(db, fake_external_provider, value):
    with pytest.raises(HTTPException) as rejected:
        await external_auth_api.external_login(
            provider="google",
            mode="login",
            trust_device=False,
            campaign_label=None,
            return_path=None,
            terms_accepted=value,
            db=db,
            current_user=None,
        )

    assert rejected.value.status_code == 400
    assert rejected.value.detail == "terms_required"
    assert await db.scalar(select(ExternalAuthState)) is None


async def test_external_login_records_consent_in_state(db, fake_external_provider):
    response = await external_auth_api.external_login(
        provider="google",
        mode="login",
        trust_device=False,
        campaign_label=None,
        return_path=None,
        terms_accepted="true",
        db=db,
        current_user=None,
    )

    assert response.authorization_url
    state = await db.scalar(select(ExternalAuthState))
    assert state is not None
    assert state.terms_accepted is True


async def test_external_link_ignores_missing_consent(db, fake_external_provider, make_user):
    user = await make_user(telegram_id=920002)

    response = await external_auth_api.external_login(
        provider="google",
        mode="link",
        trust_device=False,
        campaign_label=None,
        return_path=None,
        terms_accepted=None,
        db=db,
        current_user=user,
    )

    assert response.authorization_url
    state = await db.scalar(select(ExternalAuthState))
    assert state is not None
    assert state.mode == "link"
    assert state.terms_accepted is False


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"terms_accepted": None},
        {"terms_accepted": False},
        {"terms_accepted": "true"},
        {"terms_accepted": "1"},
        {"terms_accepted": 1},
    ],
)
async def test_webapp_requires_json_boolean_true(client, db, payload):
    response = await client.post(
        "/api/auth/telegram/webapp", json={"init_data": "signed", **payload}
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "terms_required"}
    assert await db.scalar(select(User)) is None


async def test_webapp_sets_terms_on_new_user(client, db, monkeypatch):
    monkeypatch.setattr(
        "app.services.telegram_webapp.validate_init_data",
        lambda value: {"id": 920010, "username": "consented"},
    )

    response = await client.post(
        "/api/auth/telegram/webapp",
        json={"init_data": "signed", "terms_accepted": True},
    )

    assert response.status_code == 200
    user = await db.scalar(select(User).where(User.telegram_id == 920010))
    assert user is not None
    assert user.terms_accepted_at is not None


async def test_webapp_preserves_existing_terms_timestamp(client, db, make_user, monkeypatch):
    accepted_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    user = await make_user(telegram_id=920011, terms_accepted_at=accepted_at)
    monkeypatch.setattr(
        "app.services.telegram_webapp.validate_init_data",
        lambda value: {"id": 920011},
    )

    response = await client.post(
        "/api/auth/telegram/webapp",
        json={"init_data": "signed", "terms_accepted": True},
    )

    assert response.status_code == 200
    await db.refresh(user)
    assert user.terms_accepted_at == accepted_at


@pytest.mark.parametrize("value", [None, "false", "1", "TRUE", ""])
async def test_login_code_requires_literal_true(client, db, value):
    params = {}
    if value is not None:
        params["terms_accepted"] = value

    response = await client.post("/api/auth/telegram/login-code", params=params)

    assert response.status_code == 400
    assert response.json() == {"detail": "terms_required"}
    assert await db.scalar(select(TelegramLoginCode)) is None


async def test_login_code_records_consent(client, db):
    response = await client.post(
        "/api/auth/telegram/login-code", params={"terms_accepted": "true"}
    )

    assert response.status_code == 200
    row = await db.scalar(select(TelegramLoginCode))
    assert row is not None
    assert row.terms_accepted is True


async def test_login_code_without_consent_never_creates_or_updates_user(db, make_user):
    existing = await make_user(telegram_id=920020)
    assert existing.terms_accepted_at is None
    code, _poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=False)

    status, user = await telegram_login_code.confirm_login_code(db, code, 920020)
    assert status == "terms_required"
    assert user is None
    await db.refresh(existing)
    assert existing.terms_accepted_at is None

    new_code, _poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=False)
    status, user = await telegram_login_code.confirm_login_code(db, new_code, 920021)
    assert status == "terms_required"
    assert user is None
    assert await db.scalar(select(User).where(User.telegram_id == 920021)) is None


async def test_login_code_sets_terms_for_new_user(db):
    code, _poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=True)

    status, _user = await telegram_login_code.confirm_login_code(db, code, 920030)

    assert status == "confirmed"
    user = await db.scalar(select(User).where(User.telegram_id == 920030))
    assert user is not None
    assert user.terms_accepted_at is not None


async def test_login_code_preserves_existing_terms_timestamp(db, make_user):
    accepted_at = datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc)
    user = await make_user(telegram_id=920031, terms_accepted_at=accepted_at)
    code, _poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=True)

    status, _user = await telegram_login_code.confirm_login_code(db, code, 920031)

    assert status == "confirmed"
    await db.refresh(user)
    assert user.terms_accepted_at == accepted_at


async def test_telegram_login_handler_rejects_missing_consent(db):
    with pytest.raises(HTTPException) as rejected:
        await auth_api._handle_telegram_login(
            db, {"sub": "no-consent-subject", "id": 920040}, trust_device=False
        )

    assert rejected.value.status_code == 400
    assert rejected.value.detail == "terms_required"
    assert await db.scalar(select(User).where(User.telegram_id == 920040)) is None


async def test_telegram_login_sets_terms_and_preserves_existing(db, make_user):
    accepted_at = datetime(2026, 3, 4, 5, 6, 7, tzinfo=timezone.utc)
    existing = await make_user(telegram_id=920041, terms_accepted_at=accepted_at)
    new_session = await auth_api._handle_telegram_login(
        db, {"sub": "consent-new-subject", "id": 920042}, trust_device=False, terms_accepted=True
    )
    await auth_api._handle_telegram_login(
        db, {"sub": "consent-existing-subject", "id": 920041}, trust_device=False, terms_accepted=True
    )

    new_user = await db.get(User, new_session.user_id)
    await db.refresh(existing)
    assert new_user is not None
    assert new_user.terms_accepted_at is not None
    assert existing.terms_accepted_at == accepted_at


async def test_external_login_handler_rejects_missing_consent(db):
    identity = NormalizedIdentity(provider="google", provider_subject="no-consent-google")

    with pytest.raises(HTTPException) as rejected:
        await external_auth_api._handle_login(db, "google", identity)

    assert rejected.value.status_code == 400
    assert rejected.value.detail == "terms_required"
    assert await db.scalar(select(User)) is None


async def test_external_login_handler_sets_terms(db):
    identity = NormalizedIdentity(
        provider="google",
        provider_subject="consented-google",
        email="consented@example.test",
        email_verified=True,
        display_name="Consented",
    )

    session = await external_auth_api._handle_login(
        db, "google", identity, terms_accepted=True
    )

    user = await db.get(User, session.user_id)
    assert user is not None
    assert user.terms_accepted_at is not None
