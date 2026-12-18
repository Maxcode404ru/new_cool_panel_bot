import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import select

from app.api.v1.admin_settings import (
    AdminRateLimitRuleUpdate,
    AdminRateLimitSettingsUpdate,
    AdminRateLimitWindowUpdate,
    update_admin_rate_limit_settings,
)
from app.middleware.rate_limit import _route_group
from app.models import AdminRateLimitRule, AdminRateLimitSettings, Payment, Plan, RateLimitCounter
from app.config import settings
from app.services.rate_limit import (
    GLOBAL_USER_KEY,
    _Bucket,
    _policy_from_rows,
    canonical_user_id,
    cleanup_rate_limit_counters,
    consume_buckets,
    consume_counter,
    default_rate_limit_policy,
    identity_hash,
    invalidate_policy_cache,
    plan_buckets,
    safe_ip,
)


async def test_default_rate_limit_policy_exposes_expected_windows():
    policy = default_rate_limit_policy()
    assert policy.global_limit == 150
    assert policy.rule("telegram_login").window_seconds == 600


@pytest.mark.parametrize(
    ("method", "path", "expected_group"),
    [
        ("GET", "/api/me/referral", "cabinet_read"),
        ("GET", "/api/me/referral/invited", "cabinet_read"),
        ("GET", "/api/me/referral/operations", "cabinet_read"),
        ("GET", "/api/me/referral/", "cabinet_read"),
        ("POST", "/api/me/referral/bind", "referrals"),
        ("PATCH", "/api/me/referral/code", "referrals"),
        ("GET", "/api/referral/801001", "referrals"),
    ],
)
def test_referral_route_groups_separate_reads_from_mutations(method, path, expected_group):
    assert _route_group(path, method) == expected_group


@pytest.mark.parametrize(
    ("path", "expected_group"),
    [
        ("/api/auth/telegram/login-code/status", "public"),
        ("/api/auth/telegram/login-code", "telegram_login"),
        ("/api/auth/telegram/webapp", "telegram_login"),
        ("/api/auth/telegram/login", "telegram_login"),
        ("/api/auth/telegram/callback", "telegram_login"),
        ("/api/auth/google/callback", "auth"),
    ],
)
def test_login_code_polling_is_limited_apart_from_login_attempts(path, expected_group):
    assert _route_group(path, "POST") == expected_group


@pytest.mark.parametrize(
    ("method", "path", "expected_group"),
    [
        ("GET", "/api/plans", "cabinet_read"),
        ("GET", "/api/plans/", "cabinet_read"),
        ("GET", "/api/plans/12/icon", "cabinet_read"),
        ("GET", "/api/plans/12/locations/34/icon", "cabinet_read"),
        ("HEAD", "/api/plans", "public"),
        ("POST", "/api/plans", "public"),
        ("GET", "/api/plans/12", "public"),
        ("GET", "/api/plans/abc/icon", "public"),
        ("GET", "/api/plans/abc/locations/34/icon", "public"),
        ("GET", "/api/plans/12/locations/abc/icon", "public"),
        ("GET", "/api/plans/12/locations/34/icon/extra", "public"),
        ("GET", "/api/plans/12/icon/extra", "public"),
        ("GET", "/api/admin/plans/12", "admin"),
    ],
)
def test_plan_catalog_reads_use_cabinet_read_group(method, path, expected_group):
    assert _route_group(path, method) == expected_group


@pytest.mark.parametrize(
    ("method", "path", "expected_group"),
    [
        ("GET", "/api/me/balance/history", "cabinet_read"),
        ("GET", "/api/me/balance/history/", "cabinet_read"),
        ("GET", "/api/me/balance/payment-methods", "cabinet_read"),
        ("POST", "/api/me/balance/topup/heleket", "payments"),
        ("POST", "/api/me/balance/topup/platega", "payments"),
        ("POST", "/api/me/balance/history", "payments"),
        ("GET", "/api/me/balance/other", "payments"),
        ("POST", "/api/payments/heleket/topup", "payments"),
    ],
)
def test_balance_page_reads_are_split_from_payment_creation(method, path, expected_group):
    assert _route_group(path, method) == expected_group


@pytest.mark.parametrize(
    ("method", "path", "expected_group"),
    [
        ("GET", "/api/me/promo/telegram-community", "cabinet_read"),
        ("GET", "/api/me/promo/telegram-community/", "cabinet_read"),
        ("POST", "/api/me/promo/telegram-community", "promotions"),
        ("POST", "/api/me/promo/activate", "promotions"),
        ("GET", "/api/me/promo/other", "promotions"),
    ],
)
def test_community_offer_reads_are_split_from_promo_writes(method, path, expected_group):
    assert _route_group(path, method) == expected_group


@pytest.mark.parametrize(
    ("method", "path", "expected_group"),
    [
        ("GET", "/api/me/payments/1b4e28ba-2fa1-11d2-883f-0016d3cca427", "cabinet_read"),
        ("GET", "/api/me/payments/1B4E28BA-2FA1-11D2-883F-0016D3CCA427/", "cabinet_read"),
        ("POST", "/api/me/payments/1b4e28ba-2fa1-11d2-883f-0016d3cca427/check", "cabinet_read"),
        ("GET", "/api/me/payments/12", "payments"),
        ("POST", "/api/me/payments/12/check", "payments"),
        ("GET", "/api/me/payments/1b4e28ba2fa111d2883f0016d3cca427", "payments"),
        ("GET", "/api/me/payments/1b4e28ba-2fa1-11d2-883f-0016d3cca427\n", "payments"),
        ("GET", "/api/admin/payments/1b4e28ba-2fa1-11d2-883f-0016d3cca427", "admin"),
    ],
)
def test_payment_status_page_uuid_paths_use_cabinet_read(method, path, expected_group):
    assert _route_group(path, method) == expected_group


async def _pin_rate_limit_rules(db, monkeypatch, *, public_requests: int) -> None:
    now = datetime.now(timezone.utc)

    async def _consume_at_fixed_instant(session, buckets, _):
        return await consume_buckets(session, buckets, now)

    monkeypatch.setattr("app.services.rate_limit.consume_buckets", _consume_at_fixed_instant)
    db.add(AdminRateLimitRule(
        key="telegram_login", enabled=True, identity="ip",
        window_seconds=600, requests=1, burst=0, client_types="frontend",
    ))
    db.add(AdminRateLimitRule(
        key="public", enabled=True, identity="ip",
        window_seconds=60, requests=public_requests, burst=0, client_types="both",
    ))
    await db.commit()
    invalidate_policy_cache()


async def test_concurrent_code_logins_poll_without_spending_the_login_allowance(db, client, monkeypatch):
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=100)

    created = await client.post(
        "/api/auth/telegram/login-code", params={"terms_accepted": "true"}
    )
    assert created.status_code == 200
    poll_token = created.json()["poll_token"]

    polls = [
        await client.post("/api/auth/telegram/login-code/status", json={"poll_token": poll_token})
        for _ in range(20)
    ]
    assert all(response.status_code == 200 for response in polls)

    second = await client.post(
        "/api/auth/telegram/login-code", params={"terms_accepted": "true"}
    )
    assert second.status_code == 429


async def test_excessive_code_status_polling_is_still_rejected(db, client, monkeypatch):
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=3)

    statuses = [
        await client.post("/api/auth/telegram/login-code/status", json={"poll_token": "unknown-token"})
        for _ in range(4)
    ]

    assert all(response.status_code != 429 for response in statuses[:3])
    assert statuses[3].status_code == 429
    assert statuses[3].json() == {"detail": "rate_limit_exceeded"}
    assert int(statuses[3].headers["retry-after"]) >= 1


async def test_referral_summary_reads_use_cabinet_read_counter(db, client, make_user, cabinet_auth):
    user = await make_user(telegram_id=801015)
    response = await client.get("/api/me/referral", headers=cabinet_auth(user))

    assert response.status_code == 200
    counters = (await db.execute(select(RateLimitCounter.rule_key))).scalars().all()
    assert "cabinet_read" in counters
    assert "referrals" not in counters


async def test_plan_icon_reads_from_one_address_are_limited_per_user(db, client, make_user, cabinet_auth, monkeypatch):
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=5)
    plan = Plan(
        name="icon-limit", name_ru="Иконка", name_en="Icon", plan_type="periodic",
        price=0, duration_days=1, icon_source_url="https://images.example/a.png",
        icon_data=b"\x89PNG\r\n\x1a\n", icon_content_type="image/png", icon_revision=1,
    )
    db.add(plan)
    await db.commit()
    users = [await make_user(telegram_id=801021), await make_user(telegram_id=801022)]

    responses = [
        await client.get(f"/api/plans/{plan.id}/icon", headers=cabinet_auth(user))
        for _ in range(15)
        for user in users
    ]
    catalog = [await client.get("/api/plans", headers=cabinet_auth(user)) for user in users]

    assert [response.status_code for response in responses + catalog] == [200] * 32
    counters = set((await db.execute(select(RateLimitCounter.rule_key))).scalars().all())
    assert "cabinet_read" in counters
    assert "public" not in counters


async def test_repeated_balance_page_loads_do_not_spend_payment_allowance(db, client, make_user, cabinet_auth, monkeypatch):
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=5)
    user = await make_user(telegram_id=801031)
    headers = cabinet_auth(user)

    responses = []
    for _ in range(20):
        responses.append(await client.get("/api/me/balance/history?page=1&page_size=10", headers=headers))
        responses.append(await client.get("/api/me/balance/payment-methods", headers=headers))

    assert [response.status_code for response in responses] == [200] * 40
    counters = set((await db.execute(select(RateLimitCounter.rule_key))).scalars().all())
    assert "cabinet_read" in counters
    assert "payments" not in counters


async def test_repeated_community_offer_reads_do_not_spend_promo_allowance(db, client, make_user, cabinet_auth, monkeypatch):
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=5)
    user = await make_user(telegram_id=801041)
    headers = cabinet_auth(user)

    responses = [await client.get("/api/me/promo/telegram-community", headers=headers) for _ in range(10)]

    assert [response.status_code for response in responses] == [200] * 10
    counters = set((await db.execute(select(RateLimitCounter.rule_key))).scalars().all())
    assert "cabinet_read" in counters
    assert "promotions" not in counters
    rule = default_rate_limit_policy().rule("promotions")
    assert (rule.window_seconds, rule.requests, rule.burst, rule.identity) == (60, 5, 2, "user")


async def test_repeated_payment_status_reads_do_not_spend_payment_allowance(
    db, client, make_user, cabinet_auth, monkeypatch
):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    await _pin_rate_limit_rules(db, monkeypatch, public_requests=5)
    user = await make_user(telegram_id=801051)
    payment = Payment(
        user_id=user.id, amount=100, currency="RUB", provider="platega", payment_type="balance",
        status="completed", payment_method="sbp",
    )
    db.add(payment)
    await db.commit()
    headers = cabinet_auth(user)

    responses = []
    for _ in range(5):
        responses.append(await client.get(f"/api/me/payments/{payment.uuid}", headers=headers))
        responses.append(await client.post(f"/api/me/payments/{payment.uuid}/check", headers=headers))

    assert [response.status_code for response in responses] == [200] * 10
    counters = set((await db.execute(select(RateLimitCounter.rule_key))).scalars().all())
    assert "cabinet_read" in counters
    assert "payments" not in counters


async def test_rate_limit_counter_rejects_after_fixed_window_limit(db):
    now = datetime.now(timezone.utc)
    allowed, _ = await consume_counter(db, "test", "same-user", now, 60, 1)
    denied, retry_after = await consume_counter(db, "test", "same-user", now, 60, 1)
    assert allowed is True
    assert denied is False
    assert retry_after >= 1


async def test_admin_rate_limit_settings_validate_and_persist_policy(db, make_user):
    user = await make_user(telegram_id=801004)
    session = {"user_id": user.id}

    with pytest.raises(HTTPException) as invalid:
        await update_admin_rate_limit_settings(
            AdminRateLimitSettingsUpdate(rules=[
                AdminRateLimitRuleUpdate(key="public", identity="unknown")
            ]),
            db=db,
            session=session,
        )
    assert invalid.value.detail == "invalid_rate_limit_identity"

    output = await update_admin_rate_limit_settings(
        AdminRateLimitSettingsUpdate(
            enabled=False,
            global_=AdminRateLimitWindowUpdate(window_seconds=30, requests=10, burst=0),
            rules=[AdminRateLimitRuleUpdate(key="public", client_types="both", requests=2, burst=1)],
        ),
        db=db,
        session=session,
    )
    assert output.enabled is False
    assert output.global_.window_seconds == 30
    assert output.model_dump(by_alias=True)["global"]["window_seconds"] == 30
    assert next(rule for rule in output.rules if rule.key == "public").requests == 2
    invalidate_policy_cache()


async def test_http_rate_limit_returns_stable_429_and_retry_after(db, client, monkeypatch):
    now = datetime.now(timezone.utc)
    consumed = []

    async def _consume_at_fixed_instant(session, buckets, _):
        consumed.append(buckets)
        return await consume_buckets(session, buckets, now)

    monkeypatch.setattr("app.services.rate_limit.consume_buckets", _consume_at_fixed_instant)
    db.add(AdminRateLimitSettings(
        id=1,
        enabled=True,
        global_window_seconds=60,
        global_requests=100,
        global_burst=0,
    ))
    db.add(AdminRateLimitRule(
        key="public",
        enabled=True,
        identity="ip",
        window_seconds=60,
        requests=1,
        burst=0,
        client_types="both",
    ))
    await db.commit()
    invalidate_policy_cache()
    first = await client.get("/api/version")
    second = await client.get("/api/version")
    assert len(consumed) == 2, "both requests must consume at the pinned instant"
    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json() == {"detail": "rate_limit_exceeded"}
    assert int(second.headers["retry-after"]) >= 1


async def test_rate_limit_identity_is_privacy_safe_and_follows_merged_user(db, make_user):
    canonical = await make_user(telegram_id=801013)
    shell = await make_user(telegram_id=801014, merged_into_user_id=canonical.id)
    assert await canonical_user_id(db, shell.id) == canonical.id
    assert safe_ip(None) == "unknown"
    digest = identity_hash("ip", "192.0.2.10")
    assert len(digest) == 64
    assert "192.0.2.10" not in digest


async def test_rate_limit_cleanup_removes_only_expired_windows(db):
    now = datetime.now(timezone.utc)
    db.add_all([
        RateLimitCounter(
            rule_key="old",
            identity_hash="a" * 64,
            window_start=now - timedelta(days=3),
            count=1,
        ),
        RateLimitCounter(
            rule_key="new",
            identity_hash="b" * 64,
            window_start=now - timedelta(hours=1),
            count=1,
        ),
    ])
    await db.commit()
    assert await cleanup_rate_limit_counters(db, older_than=now - timedelta(days=2)) == 1
    remaining = await db.scalar(
        select(RateLimitCounter).where(RateLimitCounter.rule_key == "new")
    )
    assert remaining is not None


# ─── Scaling behaviour ───────────────────────────────────────────────────────


def test_user_keyed_defaults_do_not_change_with_the_shared_address_factor(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 1)
    small = default_rate_limit_policy()
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 1024)
    large = default_rate_limit_policy()

    for key in ("cabinet_read", "cabinet_write", "payments", "support", "admin", "sse", "promotions"):
        assert small.rule(key).limit == large.rule(key).limit, key
    assert small.global_limit == large.global_limit


def test_address_keyed_defaults_scale_with_the_shared_address_factor(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 1)
    small = default_rate_limit_policy()
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 100)
    large = default_rate_limit_policy()

    for key in ("public", "auth", "telegram_login"):
        assert large.rule(key).limit == small.rule(key).limit * 100, key


def test_an_administrator_value_is_used_exactly_as_entered(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 64)
    policy = _policy_from_rows(
        None,
        [AdminRateLimitRule(
            key="public", enabled=True, identity="ip",
            window_seconds=60, requests=7, burst=0, client_types="both",
        )],
    )
    assert policy.rule("public").limit == 7


def test_promotions_stays_account_keyed():
    assert default_rate_limit_policy().rule("promotions").identity == "user"


# ─── Bucket planning ─────────────────────────────────────────────────────────


def test_the_global_bucket_is_keyed_by_account_only():
    policy = default_rate_limit_policy()
    with_user = plan_buckets(policy, "cabinet_read", "frontend", "198.51.100.1", 42)
    anonymous = plan_buckets(policy, "public", "frontend", "198.51.100.1", None)

    assert any(b.counter_key == GLOBAL_USER_KEY and b.identity == "user:42" for b in with_user)
    assert not any(b.counter_key == GLOBAL_USER_KEY for b in anonymous)


def test_two_accounts_never_share_a_bucket():
    policy = default_rate_limit_policy()
    first = plan_buckets(policy, "cabinet_read", "frontend", "198.51.100.1", 1)
    second = plan_buckets(policy, "cabinet_read", "frontend", "198.51.100.1", 2)

    assert {b.identity for b in first}.isdisjoint({b.identity for b in second})


def test_a_rule_that_excludes_this_client_falls_back_to_public():
    policy = default_rate_limit_policy()
    buckets = plan_buckets(policy, "telegram_login", "bot", "198.51.100.1", None)

    assert buckets, "an excluded rule must not leave the request unlimited"
    assert all(b.counter_key == "public" for b in buckets)


def test_an_anonymous_request_to_a_user_keyed_rule_is_held_to_its_address():
    policy = default_rate_limit_policy()
    buckets = plan_buckets(policy, "support", "frontend", "198.51.100.1", None)

    assert [b.identity for b in buckets] == ["user:198.51.100.1"]


def test_a_bot_request_for_a_known_user_is_held_to_that_user():
    policy = default_rate_limit_policy()
    buckets = plan_buckets(policy, "payments", "bot", "172.20.0.5", 42)

    assert {b.identity for b in buckets} == {"user:42"}


def test_known_users_behind_the_bot_never_share_an_address_bucket():
    policy = default_rate_limit_policy()
    first = plan_buckets(policy, "public", "bot", "172.20.0.5", 1)
    second = plan_buckets(policy, "public", "bot", "172.20.0.5", 2)

    assert {b.identity for b in first}.isdisjoint({b.identity for b in second})


def test_an_unresolved_bot_request_scales_an_account_rule_to_the_bot_address(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_shared_ip_users", 64)
    policy = default_rate_limit_policy()
    [bucket] = plan_buckets(policy, "payments", "bot", "172.20.0.5", None)

    assert bucket.identity == "ip:172.20.0.5"
    assert bucket.limit == policy.rule("payments").limit * 64


async def test_bot_payment_requests_are_counted_per_telegram_user(db, client, make_user, internal_auth, monkeypatch):
    now = datetime.now(timezone.utc)
    consumed = []

    async def _consume_at_fixed_instant(session, buckets, _):
        consumed.append(buckets)
        return await consume_buckets(session, buckets, now)

    async def _maintenance_off(_db):
        return False

    monkeypatch.setattr("app.services.rate_limit.consume_buckets", _consume_at_fixed_instant)
    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _maintenance_off)
    first = await make_user(telegram_id=801201)
    second = await make_user(telegram_id=801202)
    invalidate_policy_cache()
    limit = default_rate_limit_policy().rule("payments").limit

    async def _quote(user):
        return await client.post(
            "/api/payments/subscription/quote",
            headers=internal_auth,
            json={"telegram_id": user.telegram_id, "plan_id": 999999},
        )

    responses = [await _quote(first if index % 2 == 0 else second) for index in range(2 * limit)]
    assert len(consumed) == 2 * limit, "every request must consume at the pinned instant"
    assert all(response.status_code != 429 for response in responses)
    assert all(response.status_code != 422 for response in responses), "the endpoint must still receive the body"

    assert (await _quote(first)).status_code == 429


# ─── One statement per request ───────────────────────────────────────────────


async def test_all_buckets_are_consumed_in_a_single_statement(db):
    policy = default_rate_limit_policy()
    buckets = plan_buckets(policy, "promotions", "frontend", "198.51.100.1", 4242)
    assert len(buckets) >= 2

    statements = []
    original = db.execute

    async def _counting(statement, *args, **kwargs):
        statements.append(statement)
        return await original(statement, *args, **kwargs)

    db.execute = _counting
    try:
        allowed, _ = await consume_buckets(db, buckets, datetime.now(timezone.utc))
    finally:
        db.execute = original

    assert allowed is True
    assert len(statements) == 1, "rate limiting must not cost one round trip per bucket"


async def test_retry_after_reports_the_longest_exceeded_window(db):
    now = datetime.now(timezone.utc).replace(minute=30, second=0, microsecond=0)
    buckets = (
        _Bucket("short_window", "user:900", 60, 0),
        _Bucket("long_window", "user:900", 3600, 0),
    )
    allowed, retry_after = await consume_buckets(db, buckets, now)

    assert allowed is False
    assert retry_after >= 1800, "a client obeying Retry-After must not be rejected again"


async def test_duplicate_buckets_do_not_break_the_insert(db):
    now = datetime.now(timezone.utc)
    bucket = _Bucket("dupe", "user:901", 60, 10)
    allowed, _ = await consume_buckets(db, (bucket, bucket), now)
    assert allowed is True


async def test_expired_counters_are_removed_in_bounded_batches(db):
    now = datetime.now(timezone.utc)
    await consume_buckets(db, (_Bucket("old", "user:902", 60, 10),), now - timedelta(days=5))
    await consume_buckets(db, (_Bucket("fresh", "user:903", 60, 10),), now)

    removed = await cleanup_rate_limit_counters(db)

    remaining = (await db.execute(select(RateLimitCounter.rule_key))).scalars().all()
    assert removed == 1
    assert "old" not in remaining
    assert "fresh" in remaining


# ─── Internal heartbeat and cancellation-safe session cleanup ───────────────


async def test_internal_heartbeat_skips_the_rate_limit_db_session(
    client, db, internal_auth, monkeypatch
):
    from app.middleware import rate_limit as rate_limit_module
    from app.services.health import health

    calls = []

    class _UnexpectedSession:
        async def __aenter__(self):
            calls.append(1)
            raise AssertionError("heartbeat opened the rate-limit DB session")

        async def __aexit__(self, *args):
            return False

    async def _record(_db):
        return None

    monkeypatch.setattr(rate_limit_module, "_request_db", lambda _request: _UnexpectedSession())
    monkeypatch.setattr(health, "record_bot_heartbeat_db", _record)

    response = await client.post("/api/system/heartbeat", headers=internal_auth)

    assert response.status_code == 200
    assert calls == []
    counters = (await db.execute(select(RateLimitCounter.rule_key))).scalars().all()
    assert counters == []


async def test_rate_limit_timeout_closes_its_session_outside_cancellation(monkeypatch):
    from app.middleware import rate_limit as rate_limit_module

    closed = {}

    class _Session:
        async def __aenter__(self):
            closed["entered"] = True
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            closed["exc_type"] = exc_type
            return False

    def _request_db(_request):
        return _Session()

    async def _slow_policy(_db, force_refresh=False):
        await asyncio.sleep(0.05)
        return default_rate_limit_policy()

    monkeypatch.setattr(rate_limit_module, "_request_db", _request_db)
    monkeypatch.setattr(rate_limit_module, "get_rate_limit_policy", _slow_policy)
    monkeypatch.setattr(rate_limit_module, "_RATE_LIMIT_TIMEOUT_SECONDS", 0.01)

    app = FastAPI()
    app.add_middleware(rate_limit_module.RateLimitMiddleware)

    @app.get("/api/version")
    async def _version():
        return {"ok": True}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        response = await http_client.get("/api/version")

    assert response.status_code == 200
    assert closed.get("entered") is True
    assert closed.get("exc_type") is None


async def test_rate_limit_db_timeout_does_not_poison_the_request_session(
    db, client, monkeypatch, caplog,
):
    import logging

    from sqlalchemy import text

    from app.middleware import rate_limit as rate_limit_middleware

    async def slow_policy(database):
        await database.execute(text("select pg_sleep(2)"))
        return None

    monkeypatch.setattr(rate_limit_middleware, "get_rate_limit_policy", slow_policy)
    monkeypatch.setattr(rate_limit_middleware, "_RATE_LIMIT_TIMEOUT_SECONDS", 0.05)

    with caplog.at_level(logging.DEBUG, logger="app.middleware.rate_limit"):
        response = await client.get("/api/payment-methods")
    # The guarded fail-open path actually ran; the assertion is not vacuous.
    assert "Rate-limit check timed out" in caplog.text

    # A cancelled/timed-out middleware query must be rolled back: in the test
    # stack the middleware and the endpoint share one request session, and a
    # poisoned session used to surface as PendingRollbackError (HTTP 500).
    assert response.status_code == 200
