from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.config import settings
from app.models import AuthProviderSetting, ExternalAuthState
from app.services import telegram_oidc
from app.services.external_auth import state as auth_state
from app.services.secret_encryption import encrypt_secret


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


class _FakeTokenResponse:
    def __init__(self, id_token: str = "fake-id-token"):
        self.status_code = 200
        self._id_token = id_token

    def json(self):
        return {"id_token": self._id_token}


def _patch_token_exchange(monkeypatch, claims: dict, id_token: str = "fake-id-token"):
    async def fake_post(self, url, data=None, headers=None):
        return _FakeTokenResponse(id_token)

    async def fake_verify(token: str, client_id: str) -> dict:
        assert token == id_token
        assert client_id == "telegram-client-id"
        return claims

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
    monkeypatch.setattr(telegram_oidc, "_verify_id_token", fake_verify)


def _claims(sub="tg-oidc-sub-1", tg_id=555000111, nonce=None) -> dict:
    c = {"sub": sub, "id": tg_id, "preferred_username": "tguser", "name": "Tg User"}
    if nonce is not None:
        c["nonce"] = nonce
    return c


async def test_telegram_login_state_lives_in_db(db):
    url = await telegram_oidc.build_authorization_url(db, mode="login")
    assert "state=" in url

    query = parse_qs(urlsplit(url).query)
    assert query["client_id"] == ["telegram-client-id"]
    assert query["redirect_uri"] == ["https://vpn.example.com/api/auth/telegram/callback"]

    result = await db.execute(select(ExternalAuthState).where(ExternalAuthState.provider == "telegram"))
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].mode == "login"
    assert rows[0].consumed_at is None
    assert rows[0].terms_accepted is False
    assert rows[0].state_hash != url.split("state=")[1].split("&")[0]


async def test_unconfigured_telegram_is_unavailable_before_creating_state(db):
    row = await db.get(AuthProviderSetting, "telegram")
    await db.delete(row)
    await db.commit()

    with pytest.raises(telegram_oidc.ProviderUnavailableError, match="provider_unavailable"):
        await telegram_oidc.build_authorization_url(db, mode="login")

    assert await db.scalar(select(ExternalAuthState)) is None


async def test_telegram_link_state_lives_in_db(db, make_user):
    initiator = await make_user()
    url = await telegram_oidc.build_authorization_url(db, mode="link", initiator_user_id=initiator.id)
    assert "state=" in url

    result = await db.execute(select(ExternalAuthState).where(ExternalAuthState.provider == "telegram"))
    row = result.scalars().one()
    assert row.mode == "link"
    assert row.initiator_user_id == initiator.id


async def test_replay_callback_is_rejected(db, monkeypatch):
    _patch_token_exchange(monkeypatch, _claims())
    raw_state = await auth_state.create_state(
        db, provider="telegram", mode="login", ttl_seconds=600, pkce_verifier="v", terms_accepted=True,
    )

    first = await telegram_oidc.exchange_code(db, "auth-code", raw_state)
    assert first[0]["sub"] == "tg-oidc-sub-1"
    assert first[5] is True

    with pytest.raises(ValueError, match="unknown or expired"):
        await telegram_oidc.exchange_code(db, "auth-code", raw_state)


async def test_expired_state_is_rejected(db, monkeypatch):
    _patch_token_exchange(monkeypatch, _claims())
    raw_state = await auth_state.create_state(
        db, provider="telegram", mode="login", ttl_seconds=600, pkce_verifier="v",
    )
    row = (await db.execute(
        select(ExternalAuthState).where(ExternalAuthState.provider == "telegram")
    )).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()

    with pytest.raises(ValueError, match="unknown or expired"):
        await telegram_oidc.exchange_code(db, "auth-code", raw_state)


@pytest.mark.parametrize("actual_nonce", [None, "different-nonce"])
async def test_missing_or_wrong_nonce_is_rejected(db, monkeypatch, actual_nonce):
    _patch_token_exchange(monkeypatch, _claims(nonce=actual_nonce))
    raw_state = await auth_state.create_state(
        db, provider="telegram", mode="login", ttl_seconds=600, pkce_verifier="v", nonce="expected-nonce",
    )

    with pytest.raises(ValueError, match="nonce"):
        await telegram_oidc.exchange_code(db, "auth-code", raw_state)


async def test_matching_nonce_is_accepted(db, monkeypatch):
    _patch_token_exchange(monkeypatch, _claims(nonce="expected-nonce"))
    raw_state = await auth_state.create_state(
        db, provider="telegram", mode="login", ttl_seconds=600, pkce_verifier="v", nonce="expected-nonce",
    )
    claims, *_ = await telegram_oidc.exchange_code(db, "auth-code", raw_state)
    assert claims["sub"] == "tg-oidc-sub-1"


async def test_token_exchange_uses_database_credentials_and_the_same_redirect(db, monkeypatch):
    captured = {}
    claims = _claims()

    async def fake_post(self, url, data=None, headers=None):
        captured.update(data or {})
        captured["authorization"] = (headers or {}).get("Authorization")
        return _FakeTokenResponse("fake-id-token")

    async def fake_verify(token: str, client_id: str) -> dict:
        assert token == "fake-id-token"
        assert client_id == "telegram-client-id"
        return claims

    monkeypatch.setattr("httpx.AsyncClient.post", fake_post)
    monkeypatch.setattr(telegram_oidc, "_verify_id_token", fake_verify)
    url = await telegram_oidc.build_authorization_url(db, mode="login")
    query = parse_qs(urlsplit(url).query)
    raw_state = query["state"][0]
    claims["nonce"] = query["nonce"][0]

    await telegram_oidc.exchange_code(db, "auth-code", raw_state)

    assert captured["client_id"] == "telegram-client-id"
    assert captured["redirect_uri"] == "https://vpn.example.com/api/auth/telegram/callback"
    assert captured["redirect_uri"] == query["redirect_uri"][0]
    assert captured["authorization"].startswith("Basic ")


async def test_no_pending_states_dict_remains_on_the_module():
    assert not hasattr(telegram_oidc, "_pending_states")


async def test_state_survives_a_simulated_process_restart(db, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from tests.conftest import _BASE_TEST_URL

    engine_a = create_async_engine(_BASE_TEST_URL)
    session_a = async_sessionmaker(engine_a, expire_on_commit=False)()
    url = await telegram_oidc.build_authorization_url(session_a, mode="login")
    query = parse_qs(urlsplit(url).query)
    raw_state = query["state"][0]
    await session_a.close()
    await engine_a.dispose()

    engine_b = create_async_engine(_BASE_TEST_URL)
    session_b = async_sessionmaker(engine_b, expire_on_commit=False)()
    _patch_token_exchange(monkeypatch, _claims(nonce=query["nonce"][0]))
    claims, *_ = await telegram_oidc.exchange_code(session_b, "auth-code", raw_state)
    assert claims["sub"] == "tg-oidc-sub-1"
    await session_b.close()
    await engine_b.dispose()


async def test_link_initiator_user_id_cannot_be_spoofed_by_client(db, make_user, monkeypatch):
    initiator = await make_user()
    attacker = await make_user()

    url = await telegram_oidc.build_authorization_url(db, mode="link", initiator_user_id=initiator.id)
    query = parse_qs(urlsplit(url).query)
    raw_state = query["state"][0]

    _patch_token_exchange(monkeypatch, _claims(nonce=query["nonce"][0]))
    claims, trust_device, mode, initiator_user_id, campaign_id, terms_accepted = await telegram_oidc.exchange_code(
        db, "auth-code", raw_state
    )
    assert mode == "link"
    assert initiator_user_id == initiator.id
    assert initiator_user_id != attacker.id
    assert campaign_id is None
    assert terms_accepted is False


async def test_telegram_oidc_state_carries_resolved_campaign_id(db):
    from app.models import Campaign

    campaign = Campaign(name="Login", label="login", bonuses=[{"type": "none"}])
    db.add(campaign)
    await db.commit()

    url = await telegram_oidc.build_authorization_url(db, mode="login", campaign_id=campaign.id)
    raw_state = url.split("state=")[1].split("&")[0]
    result = await db.execute(select(ExternalAuthState).where(ExternalAuthState.provider == "telegram"))
    state_row = result.scalar_one()
    assert state_row.campaign_id == campaign.id
    assert raw_state
