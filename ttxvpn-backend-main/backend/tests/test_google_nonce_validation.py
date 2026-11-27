import pytest

from app.services.external_auth.providers import ProviderConfig
from app.services.external_auth.providers.google import GoogleProvider


class _FakeConfig:
    source = "env"
    client_id = "fake-client-id"
    client_secret = "fake-client-secret"


async def test_matching_nonce_is_accepted(monkeypatch):
    async def fake_verify(id_token, client_id):
        return {"sub": "12345", "nonce": "abc", "email": "u@example.com", "email_verified": True}

    monkeypatch.setattr("app.services.external_auth.providers.google._verify_id_token", fake_verify)

    identity = await GoogleProvider().fetch_identity(
        {"id_token": "irrelevant"}, _FakeConfig(), expected_nonce="abc",
    )
    assert identity.provider_subject == "12345"


async def test_mismatched_nonce_is_rejected(monkeypatch):
    async def fake_verify(id_token, client_id):
        return {"sub": "12345", "nonce": "attacker-supplied", "email": "u@example.com", "email_verified": True}

    monkeypatch.setattr("app.services.external_auth.providers.google._verify_id_token", fake_verify)

    with pytest.raises(ValueError, match="nonce"):
        await GoogleProvider().fetch_identity(
            {"id_token": "irrelevant"}, _FakeConfig(), expected_nonce="abc",
        )


async def test_missing_nonce_claim_is_rejected_when_expected(monkeypatch):
    async def fake_verify(id_token, client_id):
        return {"sub": "12345", "email": "u@example.com", "email_verified": True}

    monkeypatch.setattr("app.services.external_auth.providers.google._verify_id_token", fake_verify)

    with pytest.raises(ValueError, match="nonce"):
        await GoogleProvider().fetch_identity(
            {"id_token": "irrelevant"}, _FakeConfig(), expected_nonce="abc",
        )


async def test_no_expected_nonce_skips_check(monkeypatch):
    async def fake_verify(id_token, client_id):
        return {"sub": "12345", "email": "u@example.com", "email_verified": True}

    monkeypatch.setattr("app.services.external_auth.providers.google._verify_id_token", fake_verify)

    identity = await GoogleProvider().fetch_identity({"id_token": "irrelevant"}, _FakeConfig())
    assert identity.provider_subject == "12345"
