import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy import select, text

from app.config import settings
from app.models import Payment, User
from app.services import payment_checker, payment_disputes
from app.services import platega as platega_svc
from app.services import user_service
from app.services.health import health
from tests.test_payment_invoice_contract import _platega_method, _platega_ok


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, db):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)
    monkeypatch.setattr(health, "remnawave_online", True)
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)
    monkeypatch.setattr(
        payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False)
    )


def _provider(monkeypatch, status):
    calls = []

    async def _status(transaction_id):
        calls.append(transaction_id)
        await asyncio.sleep(0)
        return {"status": status}

    monkeypatch.setattr(platega_svc, "get_transaction_status", _status)
    return calls


def _fail_balance_completion(monkeypatch, times=1):
    original = user_service.complete_balance_payment
    calls = []

    async def _complete(db, payment, **kwargs):
        calls.append(payment.id)
        if len(calls) <= times:
            raise RuntimeError("finalization unavailable")
        return await original(db, payment, **kwargs)

    monkeypatch.setattr(user_service, "complete_balance_payment", _complete)
    return calls


@pytest.mark.parametrize("locker", [payment_checker._lock_payment_for_status, payment_disputes._lock_payment_with_owner])
async def test_payment_lock_rechecks_owner_after_concurrent_merge(db, make_user, locker):
    old_user = await make_user()
    new_user = await make_user()
    payment = Payment(user_id=old_user.id, amount=Decimal("100"), provider="platega", payment_type="balance",
                      currency="RUB", external_id="merge-race", status="pending")
    db.add(payment)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as holding, factory() as worker:
        await holding.scalar(select(User.id).where(User.id == old_user.id).with_for_update())
        pid = await worker.scalar(text("SELECT pg_backend_pid()"))
        task = asyncio.create_task(locker(worker, payment.id))
        try:
            async def wait_until_blocked():
                async with factory() as observer:
                    while not await observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}):
                        await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_until_blocked(), timeout=5)
            current = await asyncio.wait_for(holding.scalar(select(Payment).where(
                Payment.id == payment.id).with_for_update()), timeout=5)
            current.user_id = new_user.id
            await holding.commit()
            _, valid = await asyncio.wait_for(task, timeout=5)
            assert not valid
        finally:
            await holding.rollback()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def _payment(db, user, **overrides):
    values = dict(
        user_id=user.id, amount=Decimal("100"), provider="platega", payment_type="balance",
        currency="RUB", status="pending", payment_method="sbp", external_id="plg-tx-1",
    )
    values.update(overrides)
    payment = Payment(**values)
    db.add(payment)
    await db.commit()
    return payment


async def _reload(db, *objects):
    for obj in objects:
        await db.refresh(obj)


async def test_paid_subscription_with_unavailable_squad_requires_reconciliation(db, make_user, monkeypatch):
    from app.services.remnawave import RemnawaveSquadNotFound

    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user, payment_type="subscription", provider_confirmed_status="CONFIRMED")

    async def unavailable(*_args, **_kwargs):
        raise RemnawaveSquadNotFound("squad missing")

    monkeypatch.setattr(user_service, "complete_subscription_payment", unavailable)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_paid_subscription_with_missing_plan_is_not_marked_unpaid(db, make_user):
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user, payment_type="subscription", plan_id=None,
                             provider_confirmed_status="CONFIRMED")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    assert payment.status == "reconciliation" and payment.provider_confirmed_status == "CONFIRMED"


async def test_provisioning_payment_does_not_run_legacy_finalization(db, make_user, monkeypatch):
    user = await make_user()
    requested_at = datetime.now(timezone.utc)
    payment = await _payment(db, user, payment_type="subscription", status="provisioning",
                             provider_confirmed_status="CONFIRMED", status_check_requested_at=requested_at)

    async def unexpected(*args, **kwargs):
        pytest.fail("a provisioning payment must not be finalized by the legacy checker")

    monkeypatch.setattr(user_service, "complete_subscription_payment", unexpected)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    assert payment.status == "provisioning" and payment.status_check_requested_at == requested_at


def test_payment_check_marker_advances_when_clock_repeats_or_moves_backwards():
    now = datetime.now(timezone.utc)
    payment = Payment(status_check_requested_at=now, last_checked_at=now)
    payment_checker.mark_payment_check_requested(payment, now)
    assert payment.status_check_requested_at == now + timedelta(microseconds=1)
    payment_checker.mark_payment_check_requested(payment, now - timedelta(seconds=1))
    assert payment.status_check_requested_at == now + timedelta(microseconds=2)


async def test_confirmed_payment_is_processing_until_finalization_succeeds_without_refetch(
    db, client, make_user, cabinet_auth, monkeypatch
):
    user = await make_user()
    payment = await _payment(db, user)
    fetches = _provider(monkeypatch, platega_svc.SUCCESS_STATUS)
    completions = _fail_balance_completion(monkeypatch)

    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await _reload(db, payment, user)
    assert payment.status == "pending" and payment.provider_confirmed_status == "CONFIRMED"
    assert payment.provider_confirmed_at is not None and user.balance == 0

    history = await client.get("/api/me/balance/history", headers=cabinet_auth(user))
    assert history.status_code == 200
    assert [item["status"] for item in history.json()["items"]] == ["processing"]

    check = await client.post(
        f"/api/me/subscription/payment/platega/{payment.id}/check", headers=cabinet_auth(user)
    )
    assert check.status_code == 200 and check.json()["status"] == "processing"

    assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "completed"
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await _reload(db, payment, user)
    assert payment.status == "completed" and user.balance == Decimal("100")
    assert fetches == ["plg-tx-1"] and completions == [payment.id, payment.id]

    history = await client.get("/api/me/balance/history", headers=cabinet_auth(user))
    assert [item["status"] for item in history.json()["items"]] == ["completed"]


async def test_cabinet_check_reports_processing_when_finalization_fails(
    db, client, make_user, cabinet_auth, monkeypatch
):
    user = await make_user()
    payment = await _payment(db, user)
    _provider(monkeypatch, platega_svc.SUCCESS_STATUS)
    _fail_balance_completion(monkeypatch)

    check = await client.post(
        f"/api/me/subscription/payment/platega/{payment.id}/check", headers=cabinet_auth(user)
    )
    assert check.status_code == 200
    assert check.json() == {
        "status": "processing",
        "retry_after": None,
        "payment_type": "balance",
        "reason": None,
    }
    await _reload(db, payment, user)
    assert payment.status == "pending" and user.balance == 0


async def test_confirmed_failure_moves_to_failed_and_is_not_refetched(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(db, user)
    fetches = _provider(monkeypatch, "CANCELED")
    original = user_service.mark_payment_failed
    attempts = []

    async def _mark_failed(db, payment, **kwargs):
        attempts.append(payment.id)
        if len(attempts) == 1:
            raise RuntimeError("database hiccup")
        return await original(db, payment, **kwargs)

    monkeypatch.setattr(user_service, "mark_payment_failed", _mark_failed)

    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    assert await payment_checker.check_payment_by_id(payment.id, "auto_check") == "failed"
    await _reload(db, payment, user)
    assert payment.status == "failed" and payment.provider_confirmed_status == "CANCELED"
    assert user.balance == 0 and fetches == ["plg-tx-1"]


async def test_terminal_provider_status_is_logged(db, make_user, monkeypatch, caplog):
    user = await make_user()
    payment = await _payment(db, user)
    _provider(monkeypatch, "CANCELED")

    with caplog.at_level("INFO", logger="app.services.payment_checker"):
        assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "failed"

    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.payment_checker"]
    assert (
        f"Payment {payment.id} (platega) finalized: status=failed provider_status=CANCELED confirmed_by=webhook"
        in lines
    )


async def test_pending_provider_status_does_not_store_confirmation(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(db, user)
    _provider(monkeypatch, "PENDING")

    assert await payment_checker.check_payment_by_id(payment.id, "manual_check") == "pending"
    await _reload(db, payment)
    assert payment.status == "pending" and payment.provider_confirmed_status is None


@pytest.mark.parametrize("methods", [("webhook", "auto_check"), ("webhook", "webhook", "manual_check")])
async def test_concurrent_webhook_and_polling_credit_once(db, make_user, monkeypatch, methods):
    user = await make_user()
    payment = await _payment(db, user)
    _provider(monkeypatch, platega_svc.SUCCESS_STATUS)

    results = await asyncio.gather(
        *(payment_checker.check_payment_by_id(payment.id, method) for method in methods)
    )
    assert set(results) == {"completed"}
    await _reload(db, payment, user)
    assert payment.status == "completed" and user.balance == Decimal("100")


async def test_concurrent_retries_after_failed_finalization_credit_once(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(db, user)
    _provider(monkeypatch, platega_svc.SUCCESS_STATUS)
    _fail_balance_completion(monkeypatch)

    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    results = await asyncio.gather(
        payment_checker.check_payment_by_id(payment.id, "auto_check"),
        payment_checker.check_payment_by_id(payment.id, "manual_check"),
        payment_checker.check_payment_by_id(payment.id, "webhook"),
    )
    assert set(results) == {"completed"}
    await _reload(db, payment, user)
    assert user.balance == Decimal("100")


async def test_poller_retries_confirmed_payment_instead_of_timing_it_out(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(
        db, user,
        created_at=datetime.now(timezone.utc) - timedelta(hours=settings.payment_check_max_hours + 1),
        provider_confirmed_status=platega_svc.SUCCESS_STATUS,
        provider_confirmed_at=datetime.now(timezone.utc),
    )
    fetches = _provider(monkeypatch, "CANCELED")
    _fail_balance_completion(monkeypatch)

    await payment_checker._run_once()
    await _reload(db, payment, user)
    assert payment.status == "pending" and user.balance == 0

    await payment_checker._run_once()
    await _reload(db, payment, user)
    assert payment.status == "completed" and user.balance == Decimal("100") and fetches == []


async def test_poller_still_times_out_unconfirmed_payment(db, make_user, monkeypatch):
    user = await make_user()
    payment = await _payment(
        db, user,
        created_at=datetime.now(timezone.utc) - timedelta(hours=settings.payment_check_max_hours + 1),
    )
    fetches = _provider(monkeypatch, platega_svc.SUCCESS_STATUS)

    await payment_checker._run_once()
    await _reload(db, payment, user)
    assert payment.status == "failed" and payment.confirmation_method == "timeout"
    assert user.balance == 0 and fetches == []


async def test_poller_applies_sql_timeout_boundaries_and_webhook_priority(
    db, make_user, monkeypatch
):
    user = await make_user()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    max_age = timedelta(hours=2)
    payment_settings = SimpleNamespace(check_interval_minutes=1, check_max_hours=2)

    async def _settings(_db):
        return payment_settings

    monkeypatch.setattr(payment_checker, "get_payment_settings", _settings)
    exact_boundary = await _payment(
        db,
        user,
        external_id="exact-timeout-boundary",
        created_at=now - max_age,
        last_checked_at=now,
    )
    overdue = await _payment(
        db,
        user,
        external_id="just-past-timeout-boundary",
        created_at=now - max_age - timedelta(microseconds=1),
        last_checked_at=now,
    )
    expiry_protected = await _payment(
        db,
        user,
        external_id="provider-expiry-protects-payment",
        created_at=now - max_age - timedelta(hours=2),
        provider_expires_at=now - max_age + timedelta(microseconds=1),
        last_checked_at=now,
    )
    webhook_requested = await _payment(
        db,
        user,
        external_id="webhook-priority-over-timeout",
        created_at=now - max_age - timedelta(hours=2),
        last_checked_at=now,
        status_check_requested_at=now,
    )
    checks = []

    async def _check(payment_id, confirmation_method):
        checks.append((payment_id, confirmation_method))

    monkeypatch.setattr(payment_checker, "check_payment_by_id", _check)
    await payment_checker._run_once(now=now)
    await _reload(db, exact_boundary, overdue, expiry_protected, webhook_requested)

    assert exact_boundary.status == "pending"
    assert overdue.status == "failed" and overdue.confirmation_method == "timeout"
    assert expiry_protected.status == "pending"
    assert webhook_requested.status == "pending"
    assert checks == [(webhook_requested.id, "webhook")]


async def test_poller_uses_500_id_pages_and_fixed_max_id(db, make_user, monkeypatch):
    user = await make_user()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    due_at = now - timedelta(minutes=1)
    payment_settings = SimpleNamespace(check_interval_minutes=1, check_max_hours=24)

    async def _settings(_db):
        return payment_settings

    monkeypatch.setattr(payment_checker, "get_payment_settings", _settings)
    payments = [
        Payment(
            user_id=user.id,
            amount=Decimal("100"),
            provider="platega",
            payment_type="balance",
            currency="RUB",
            status="pending",
            external_id=f"poll-page-{index}",
            created_at=now - timedelta(hours=1),
            last_checked_at=due_at,
        )
        for index in range(payment_checker._PAYMENT_CHECK_PAGE_SIZE + 1)
    ]
    db.add_all(payments)
    await db.commit()
    initial_ids = sorted(payment.id for payment in payments)
    checked_ids = []
    inserted_ids = []

    async def _check(payment_id, confirmation_method):
        assert confirmation_method == "auto_check"
        checked_ids.append(payment_id)
        if len(checked_ids) == 1:
            async with payment_checker.AsyncSessionFactory() as write_db:
                inserted = Payment(
                    user_id=user.id,
                    amount=Decimal("100"),
                    provider="platega",
                    payment_type="balance",
                    currency="RUB",
                    status="pending",
                    external_id="created-after-poller-cutoff",
                    created_at=now - timedelta(hours=1),
                    last_checked_at=due_at,
                )
                write_db.add(inserted)
                await write_db.commit()
                await write_db.refresh(inserted)
                inserted_ids.append(inserted.id)

    monkeypatch.setattr(payment_checker, "check_payment_by_id", _check)
    await payment_checker._run_once(now=now)

    assert len(initial_ids) == payment_checker._PAYMENT_CHECK_PAGE_SIZE + 1
    assert checked_ids == initial_ids
    assert inserted_ids[0] > initial_ids[-1]
    assert inserted_ids[0] not in checked_ids


async def test_webhook_marker_set_during_provider_call_survives_status_apply(
    db, make_user, monkeypatch
):
    user = await make_user()
    payment = await _payment(db, user)
    provider_started = asyncio.Event()
    release_provider = asyncio.Event()

    async def _status(_transaction_id):
        provider_started.set()
        await release_provider.wait()
        return {"status": "PENDING"}

    monkeypatch.setattr(platega_svc, "get_transaction_status", _status)
    checking = asyncio.create_task(
        payment_checker.check_payment_by_id(payment.id, "auto_check")
    )
    try:
        await asyncio.wait_for(provider_started.wait(), 2)
        async with payment_checker.AsyncSessionFactory() as write_db:
            current = await write_db.get(Payment, payment.id)
            current.status_check_requested_at = datetime.now(timezone.utc)
            await write_db.commit()
        release_provider.set()
        assert await asyncio.wait_for(checking, 2) == "processing"
    finally:
        release_provider.set()
        await checking

    await db.refresh(payment)
    assert payment.status == "pending"
    assert payment.status_check_requested_at is not None


async def test_webhook_request_protects_old_invoice_while_provider_call_is_in_flight(db, make_user, monkeypatch):
    now = datetime.now(timezone.utc)
    user = await make_user()
    payment = await _payment(db, user, created_at=now - timedelta(days=2), status_check_requested_at=now)
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed(_transaction_id):
        started.set()
        await release.wait()
        return {"status": "PENDING"}

    monkeypatch.setattr(platega_svc, "get_transaction_status", delayed)
    checking = asyncio.create_task(payment_checker.check_payment_by_id(payment.id, "webhook"))
    try:
        await asyncio.wait_for(started.wait(), 2)
        timed_out, _, _ = await payment_checker._timeout_payment(
            payment.id, now, timedelta(minutes=1), timedelta(hours=1)
        )
        assert not timed_out
        release.set()
        assert await asyncio.wait_for(checking, 2) == "pending"
    finally:
        release.set()
        await checking
    await db.refresh(payment)
    assert payment.status == "pending" and payment.status_check_requested_at == now


async def test_new_webhook_prevents_stale_final_provider_response_from_failing_payment(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user)
    started = asyncio.Event()
    release = asyncio.Event()

    async def stale(_transaction_id):
        started.set()
        await release.wait()
        return {"status": "CANCELED"}

    monkeypatch.setattr(platega_svc, "get_transaction_status", stale)
    checking = asyncio.create_task(payment_checker.check_payment_by_id(payment.id, "auto_check"))
    try:
        await asyncio.wait_for(started.wait(), 2)
        async with payment_checker.AsyncSessionFactory() as write_db:
            current = await write_db.get(Payment, payment.id, with_for_update=True)
            current.status_check_requested_at = datetime.now(timezone.utc)
            await write_db.commit()
        release.set()
        assert await asyncio.wait_for(checking, 2) == "processing"
    finally:
        release.set()
        await checking
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status is None
    _provider(monkeypatch, "CONFIRMED")
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("100")


async def test_webhook_request_survives_failed_provider_lookup(db, make_user, monkeypatch):
    now = datetime.now(timezone.utc)
    user = await make_user()
    payment = await _payment(db, user, created_at=now - timedelta(days=2), status_check_requested_at=now)

    async def unavailable(_transaction_id):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(platega_svc, "get_transaction_status", unavailable)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "error"
    await db.refresh(payment)
    assert payment.status == "pending" and payment.status_check_requested_at == now
    timed_out, _, _ = await payment_checker._timeout_payment(
        payment.id, now, timedelta(minutes=1), timedelta(hours=1)
    )
    assert not timed_out


async def test_parallel_pending_check_cannot_expire_invoice_while_paid_check_is_in_flight(db, make_user, monkeypatch):
    now = datetime.now(timezone.utc)
    user = await make_user(balance=Decimal("0"))
    payment = await _payment(db, user, created_at=now - timedelta(days=2), status_check_requested_at=now)
    second_started = asyncio.Event()
    release_paid = asyncio.Event()
    calls = 0

    async def status(_transaction_id):
        nonlocal calls
        calls += 1
        if calls == 1:
            await second_started.wait()
            return {"status": "PENDING"}
        second_started.set()
        await release_paid.wait()
        return {"status": "CONFIRMED"}

    monkeypatch.setattr(platega_svc, "get_transaction_status", status)
    first = asyncio.create_task(payment_checker.check_payment_by_id(payment.id, "webhook"))
    second = asyncio.create_task(payment_checker.check_payment_by_id(payment.id, "webhook"))
    try:
        await asyncio.wait_for(second_started.wait(), 2)
        assert await asyncio.wait_for(first, 2) == "pending"
        timed_out, _, _ = await payment_checker._timeout_payment(
            payment.id, datetime.now(timezone.utc), timedelta(minutes=1), timedelta(hours=1)
        )
        assert not timed_out
        release_paid.set()
        assert await asyncio.wait_for(second, 2) == "completed"
    finally:
        release_paid.set()
        await asyncio.gather(first, second)
    await db.refresh(user)
    assert user.balance == Decimal("100")


# ─── Recreate countdown ──────────────────────────────────────────────────────

@pytest.mark.parametrize("cooldown", [0, 45])
async def test_invoice_reports_recreate_countdown_from_settings(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch, cooldown
):
    await _platega_method(db)
    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", cooldown)
    cabinet_user = await make_user(telegram_id=500200001)
    bot_user = await make_user(telegram_id=500200002)

    cabinet = await client.post(
        "/api/me/balance/topup/platega", json={"amount": "700.00", "method_id": 2},
        headers=cabinet_auth(cabinet_user),
    )
    bot = await client.post(
        "/api/payments/platega/topup",
        json={"telegram_id": bot_user.telegram_id, "amount_rub": 700, "method_id": 2},
        headers=internal_auth,
    )
    assert cabinet.status_code == 200 and cabinet.json()["recreate_after_seconds"] == cooldown
    assert bot.status_code == 200 and bot.json()["recreate_after_seconds"] == cooldown


async def test_recreate_cooldown_returns_rounded_up_retry_after(
    db, client, make_user, cabinet_auth, monkeypatch
):
    await _platega_method(db)
    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 30)
    user = await make_user(telegram_id=500200003)
    payload = {"amount": "700.00", "method_id": 2}

    first = await client.post("/api/me/balance/topup/platega", json=payload, headers=cabinet_auth(user))
    second = await client.post("/api/me/balance/topup/platega", json=payload, headers=cabinet_auth(user))

    assert first.json()["recreate_after_seconds"] == 30
    assert second.status_code == 429
    remaining = int(second.headers["Retry-After"])
    assert second.json()["detail"] == f"cooldown:{remaining}"
    assert 1 <= remaining <= 30


async def test_provider_error_does_not_start_countdown(db, client, make_user, cabinet_auth, monkeypatch):
    await _platega_method(db)
    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 30)
    user = await make_user(telegram_id=500200004)

    async def _broken(**kwargs):
        raise platega_svc.PlategaError("provider down")

    monkeypatch.setattr(platega_svc, "create_invoice", _broken)
    payload = {"amount": "700.00", "method_id": 2}
    failed = await client.post("/api/me/balance/topup/platega", json=payload, headers=cabinet_auth(user))
    assert failed.status_code == 502 and "recreate_after_seconds" not in failed.json()

    monkeypatch.setattr(platega_svc, "create_invoice", _platega_ok())
    retry = await client.post("/api/me/balance/topup/platega", json=payload, headers=cabinet_auth(user))
    assert retry.status_code == 200 and retry.json()["recreate_after_seconds"] == 30
