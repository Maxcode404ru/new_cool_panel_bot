from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.config import settings
from app.services import redis_client
from app.services.external_auth import state as auth_state
from app.services.rate_limit import _Bucket, consume_buckets, consume_counter
from app.services import telegram_login_code
from app.models import ExternalAuthState, TelegramLoginCode, TelegramLoginRateLimit, User
from tests.fake_redis import FakeRedis

NOW = datetime(2026, 11, 20, 12, 0, 30, tzinfo=timezone.utc)


@pytest.fixture
def fake_redis(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(settings, "redis_enabled", True)
    monkeypatch.setattr(settings, "redis_url", "redis://ttxvpn-redis:6379/0")
    monkeypatch.setattr(redis_client, "_client", client)
    yield client
    monkeypatch.setattr(redis_client, "_client", None)


def _bucket(limit=1, window=60):
    return _Bucket("public", "ip:1.2.3.4", window, limit)


async def test_consume_buckets_counts_in_redis(fake_redis):
    allowed_first, _ = await consume_buckets(None, (_bucket(limit=2),), NOW)
    allowed_second, _ = await consume_buckets(None, (_bucket(limit=2),), NOW)
    blocked, retry_after = await consume_buckets(None, (_bucket(limit=2),), NOW)

    assert (allowed_first, allowed_second, blocked) == (True, True, False)
    assert 1 <= retry_after <= 60
    key = next(k for k in fake_redis.strings if k.startswith("rl:public:"))
    assert fake_redis.strings[key] == "3"
    assert fake_redis.expires[key] == 120


async def test_consume_counter_uses_redis(fake_redis, db):
    allowed, _ = await consume_counter(db, "public", "ip:1.2.3.4", NOW, 60, 2)
    blocked, _ = await consume_counter(db, "public", "ip:1.2.3.4", NOW, 60, 2)

    assert allowed and blocked


async def test_consume_buckets_falls_back_to_postgres(fake_redis, monkeypatch, db):
    class _BrokenRedis(FakeRedis):
        async def incr(self, key):
            raise ConnectionError("redis down")

    monkeypatch.setattr(redis_client, "_client", _BrokenRedis())

    allowed_first, _ = await consume_buckets(db, (_bucket(limit=1),), NOW)
    second_allowed, _ = await consume_buckets(db, (_bucket(limit=1),), NOW)

    assert allowed_first and not second_allowed


async def test_login_code_rate_limit_counts_in_redis(fake_redis, db, monkeypatch):
    from app.services.rate_limit import invalidate_policy_cache

    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 1)
    invalidate_policy_cache()
    results = [
        await telegram_login_code.check_rate_limit(db, "9.9.9.9")
        for _ in range(6)
    ]
    assert results == [True] * 5 + [False]
    remaining = await db.scalar(
        select(TelegramLoginRateLimit).where(
            TelegramLoginRateLimit.client_ip_hash == telegram_login_code._hash("9.9.9.9")
        )
    )
    assert remaining is None


async def test_login_code_lifecycle_in_redis(fake_redis, db):
    code, poll_token, expires_at = await telegram_login_code.create_login_code(
        db, terms_accepted=True
    )

    status, _ = await telegram_login_code.confirm_login_code(db, code, 111222333)
    assert status == "confirmed"

    replay, _ = await telegram_login_code.confirm_login_code(db, code, 111222333)
    assert replay == "code_already_used"

    poll_status, user_id = await telegram_login_code.poll_login_code(db, poll_token)
    assert poll_status == "confirmed"
    assert user_id is not None

    repoll_status, _ = await telegram_login_code.poll_login_code(db, poll_token)
    assert repoll_status == "expired"

    stored_codes = await db.scalar(select(TelegramLoginCode).limit(1))
    assert stored_codes is None


async def test_login_code_without_consent_cannot_create_user(fake_redis, db):
    code, _poll_token, _ = await telegram_login_code.create_login_code(
        db, terms_accepted=False
    )

    status, user = await telegram_login_code.confirm_login_code(db, code, 111222334)

    assert status == "terms_required"
    assert user is None
    assert await db.scalar(select(User).where(User.telegram_id == 111222334)) is None


async def test_login_code_pending_before_confirmation(fake_redis, db):
    code, poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=True)

    poll_status, user_id = await telegram_login_code.poll_login_code(db, poll_token)
    assert poll_status == "pending"
    assert user_id is None


async def test_login_code_not_found_and_expired(fake_redis, db):
    status, _ = await telegram_login_code.confirm_login_code(db, "NOCODE99", 111222333)
    assert status == "code_not_found"

    code, poll_token, _ = await telegram_login_code.create_login_code(db, terms_accepted=True)
    expired = datetime.now(timezone.utc) - timedelta(seconds=1)
    key = f"{telegram_login_code._LOGIN_CODE_KEY_PREFIX}:{telegram_login_code._hash(code)}"
    fake_redis.hashes[key]["expires_at"] = str(int(expired.timestamp()))
    status, _ = await telegram_login_code.confirm_login_code(db, code, 111222333)
    assert status == "code_expired"


async def test_auth_state_redis_roundtrip(fake_redis, db):
    raw_state = await auth_state.create_state(
        db,
        provider="telegram",
        mode="login",
        ttl_seconds=600,
        pkce_verifier="verifier-1",
        nonce="nonce-1",
        campaign_id=7,
        trust_device=True,
        return_path="/cabinet",
        terms_accepted=True,
    )

    row = await auth_state.consume_state(db, raw_state, "telegram")

    assert row is not None
    assert row.provider == "telegram"
    assert row.mode == "login"
    assert row.pkce_verifier == "verifier-1"
    assert row.nonce == "nonce-1"
    assert row.campaign_id == 7
    assert row.trust_device is True
    assert row.return_path == "/cabinet"
    assert row.terms_accepted is True

    replay = await auth_state.consume_state(db, raw_state, "telegram")
    assert replay is None

    stored = await db.scalar(select(ExternalAuthState).limit(1))
    assert stored is None


async def test_auth_state_rejects_wrong_provider(fake_redis, db):
    raw_state = await auth_state.create_state(db, provider="telegram", mode="login", ttl_seconds=600)

    row = await auth_state.consume_state(db, raw_state, "google")
    assert row is None


async def test_auth_state_falls_back_to_postgres(fake_redis, monkeypatch, db):
    class _BrokenRedis(FakeRedis):
        async def set(self, key, value, ex=None, nx=False):
            raise ConnectionError("redis down")

        async def getdel(self, key):
            raise ConnectionError("redis down")

    monkeypatch.setattr(redis_client, "_client", _BrokenRedis())

    raw_state = await auth_state.create_state(db, provider="telegram", mode="login", ttl_seconds=600)
    row = await auth_state.consume_state(db, raw_state, "telegram")

    assert row is not None
    assert row.provider == "telegram"
