from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import GiftCode, InvoiceCallback, Payment
from app.config import settings
from app.services import payment_checker
from app.services.invoice_dispatch import track_invoice_dispatch


async def test_matching_signed_cash_callback_is_reconciled_without_repeat_credit(db, make_user, monkeypatch):
    user = await make_user(telegram_id=902222, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="moxin",
                      payment_type="gift", status="pending", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_shop_id=42, provider_amount=Decimal("105"))
    db.add(payment)
    db.add(InvoiceCallback(provider="moxin", external_id="provider-id", fingerprint="a" * 64, payload={
        "payment_link_id": "provider-id", "id": "provider-id", "order_id": "ttx_ref",
        "shop_id": 42, "amount": "105.00", "status": "paid",
    }))
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return SimpleNamespace(auth_mode="cash")

    monkeypatch.setattr(payment_checker.moxin_svc, "get_credentials", credentials)
    await payment_checker._reconcile_early_callbacks()
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.provider_confirmed_status == "paid"
    assert payment.status == "pending" and user.balance == Decimal("0")
    assert not (await db.scalars(select(InvoiceCallback))).all()
    await payment_checker._reconcile_early_callbacks()
    await db.refresh(user)
    assert user.balance == Decimal("0")


async def test_mismatching_cash_callback_remains_unsettled(db, make_user, monkeypatch):
    user = await make_user(telegram_id=902223, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="moxin",
                      payment_type="gift", status="pending", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_shop_id=42, provider_amount=Decimal("105"))
    db.add_all([payment, InvoiceCallback(provider="moxin", external_id="provider-id", fingerprint="b" * 64, payload={
        "id": "provider-id", "order_id": "wrong", "shop_id": 42, "amount": "105", "status": "paid",
    })])
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return SimpleNamespace(auth_mode="cash")

    monkeypatch.setattr(payment_checker.moxin_svc, "get_credentials", credentials)
    await payment_checker._reconcile_early_callbacks()
    await db.refresh(payment)
    assert payment.provider_confirmed_status is None and payment.status == "pending"
    assert (await db.scalars(select(InvoiceCallback))).one().external_id == "provider-id"


async def test_cash_creation_recovers_already_verified_callback(db, make_user, monkeypatch):
    from datetime import datetime, timezone

    user = await make_user(telegram_id=902226)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="moxin",
                      payment_type="gift", status="creating", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_shop_id=42, provider_amount=Decimal("105"),
                      provider_confirmed_status="paid", status_check_requested_at=datetime.now(timezone.utc))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return SimpleNamespace(auth_mode="cash")

    monkeypatch.setattr(payment_checker.moxin_svc, "get_credentials", credentials)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status == "paid"


async def test_verified_cash_callback_finalizes_without_requery(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="moxin",
                      payment_type="balance", status="pending", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_shop_id=42, provider_amount=Decimal("105"))
    db.add_all([payment, InvoiceCallback(provider="moxin", external_id="provider-id", fingerprint="c" * 64, payload={
        "id": "provider-id", "order_id": "ttx_ref", "shop_id": 42, "amount": "105", "status": "paid",
    })])
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return SimpleNamespace(auth_mode="cash")

    async def no_provider_query(*_args, **_kwargs):
        raise AssertionError("signed cash confirmation must not require a provider query")

    monkeypatch.setattr(payment_checker.moxin_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_checker, "_fetch_provider_status", no_provider_query)
    await payment_checker._reconcile_early_callbacks()
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("100")


async def test_new_signed_cash_confirmation_survives_previous_confirmation_commit(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="moxin",
                      payment_type="balance", status="pending", external_id="provider-id",
                      provider_confirmed_status="paid")
    db.add(payment)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", factory)
    original_lock = payment_checker._lock_payment_for_status
    calls = 0

    async def inject_signed_event(session, payment_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            async with factory() as concurrent:
                current = await concurrent.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
                current.provider_confirmed_status = "paid"
                payment_checker.mark_payment_check_requested(current)
                current.provider_confirmed_at = current.status_check_requested_at
                await concurrent.commit()
        return await original_lock(session, payment_id)

    monkeypatch.setattr(payment_checker, "_lock_payment_for_status", inject_signed_event)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    assert payment.provider_confirmed_status == "paid"
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "completed"
    await db.refresh(user)
    assert user.balance == Decimal("100")


async def test_2328_uncertain_invoice_is_recovered_by_order_without_recreating(db, make_user, monkeypatch):
    from datetime import datetime, timedelta, timezone

    user = await make_user(telegram_id=902227)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="2328pay",
                      payment_type="balance", status="creating", provider_order_id="ttx_ref",
                      provider_amount=Decimal("105"), created_at=datetime.now(timezone.utc) - timedelta(minutes=2))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return object()

    async def request(path, _credentials, body):
        assert path == "/v1/payment/info" and body == {"order_id": "ttx_ref"}
        return {"uuid": "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6", "order_id": "ttx_ref",
                "amount": "105.00", "currency": "RUB", "payment_status": "pending"}

    monkeypatch.setattr(payment_checker.pay2328_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_checker.pay2328_svc, "_request", request)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.external_id == "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6"
    assert payment.provider_confirmed_status is None


async def test_uncertain_heleket_invoice_with_refund_status_is_fenced(db, make_user, monkeypatch):
    from datetime import datetime, timedelta, timezone

    user = await make_user()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="creating", external_id="refund-order",
                      provider_order_id="refund-order", provider_amount=Decimal("105"),
                      created_at=datetime.now(timezone.utc) - timedelta(minutes=2))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def info(order_id):
        assert order_id == "refund-order"
        return {"order_id": order_id, "amount": "105.00", "currency": "RUB", "status": "refund_fail"}

    monkeypatch.setattr(payment_checker.heleket_svc, "get_payment_info", info)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "reconciliation" and payment.status_check_requested_at is not None
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    assert payment.status == "reconciliation" and payment.provider_dispute_status == "refund_fail"


async def test_legacy_heleket_refund_report_fences_pending_payment(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="pending", external_id="legacy-order", provider_order_id=None)
    db.add_all([payment, InvoiceCallback(provider="heleket", external_id="legacy-order", fingerprint="d" * 64,
                                         payload={"event_type": "refund_report", "order_id": "legacy-order"})])
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")


async def test_timeout_does_not_discard_recorded_paid_status(db, make_user, monkeypatch):
    from datetime import datetime, timedelta, timezone

    user = await make_user(balance=Decimal("0"))
    now = datetime.now(timezone.utc)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="pending", external_id="old-order",
                      provider_order_id="old-order", created_at=now - timedelta(days=2))
    db.add_all([payment, InvoiceCallback(provider="heleket", external_id="old-order", fingerprint="f" * 64,
                                         payload={"event_type": "status_report", "order_id": "old-order",
                                                  "claimed_status": "paid"})])
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    timed_out, requested_at, due = await payment_checker._timeout_payment(
        payment.id, now, timedelta(minutes=5), timedelta(hours=1))
    await db.refresh(payment)
    assert not timed_out and due and requested_at is not None and payment.status == "pending"


async def test_heleket_paid_report_against_cancelled_api_requires_reconciliation(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="pending", external_id="order-1", provider_order_id="order-1",
                      provider_amount=Decimal("100"))
    db.add_all([payment, InvoiceCallback(provider="heleket", external_id="order-1", fingerprint="c" * 64,
                                         payload={"event_type": "status_report", "order_id": "order-1",
                                                  "claimed_status": "paid"})])
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def stale_status(_order_id):
        return {"order_id": "order-1", "amount": "100", "currency": "RUB", "status": "cancel"}

    monkeypatch.setattr(payment_checker.heleket_svc, "get_payment_info", stale_status)
    assert await payment_checker.check_payment_by_id(payment.id, "webhook") == "processing"
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "reconciliation" and user.balance == Decimal("0")
    assert await db.scalar(select(InvoiceCallback.id).where(InvoiceCallback.external_id == "order-1"))


async def test_heleket_wrong_invoice_amount_cannot_credit(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="pending", external_id="order-1", provider_order_id="order-1",
                      provider_amount=Decimal("100"))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def wrong_amount(_order_id):
        return {"order_id": "order-1", "amount": "101", "currency": "RUB", "status": "paid"}

    monkeypatch.setattr(payment_checker.heleket_svc, "get_payment_info", wrong_amount)
    assert (await payment_checker.check_payment_outcome(payment.id, "webhook")).status == "error"
    await db.refresh(user)
    assert user.balance == Decimal("0")


async def test_legacy_heleket_wrong_order_cannot_credit(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="heleket",
                      payment_type="balance", status="pending", external_id="legacy-order", provider_order_id=None)
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def wrong_order(_order_id):
        return {"order_id": "other-order", "currency": "RUB", "status": "paid"}

    monkeypatch.setattr(payment_checker.heleket_svc, "get_payment_info", wrong_order)
    assert (await payment_checker.check_payment_outcome(payment.id, "webhook")).status == "error"
    await db.refresh(user)
    assert user.balance == Decimal("0")


@pytest.mark.parametrize("provider_status", ["cancel", "aml_lock"])
async def test_uncertain_2328_invoice_remembers_provider_hold_before_next_network_call(
    db, make_user, monkeypatch, provider_status,
):
    from datetime import datetime, timedelta, timezone

    user = await make_user()
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="2328pay",
                      payment_type="balance", status="creating", provider_order_id="late_order",
                      provider_amount=Decimal("105"), created_at=datetime.now(timezone.utc) - timedelta(days=2))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return object()

    async def lookup(_credentials, _order, _amount):
        return "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6", provider_status

    monkeypatch.setattr(payment_checker.pay2328_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_checker.pay2328_svc, "lookup_payment_by_order", lookup)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_dispute_status == provider_status
    payment.status_check_requested_at = None
    await db.commit()
    timed_out, _, _ = await payment_checker._timeout_payment(
        payment.id, datetime.now(timezone.utc), timedelta(minutes=1), timedelta(hours=1)
    )
    assert not timed_out


async def test_verified_early_callback_recovers_uncertain_creation(db, make_user, monkeypatch):
    user = await make_user(telegram_id=902224, balance=Decimal("0"))
    from datetime import datetime, timezone
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="anore",
                      payment_type="gift", status="creating", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_amount=Decimal("105"),
                      status_check_requested_at=datetime.now(timezone.utc))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))

    async def credentials(_db):
        return object()

    async def status(_credentials, expected):
        assert expected.external_id == "provider-id" and expected.order_id == "ttx_ref"
        assert expected.amount == Decimal("105")
        return SimpleNamespace(status="paid")

    monkeypatch.setattr(payment_checker.anore_svc, "get_credentials", credentials)
    monkeypatch.setattr(payment_checker.anore_svc, "fetch_payment_status", status)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status == "paid"
    assert payment.status_check_requested_at is not None
    await payment_checker._recover_creating_payments()
    await db.refresh(user)
    assert user.balance == Decimal("0")


async def test_abandoned_undispatched_invoice_is_fenced_before_retry(db, make_user, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from fastapi import HTTPException
    import pytest

    user = await make_user(telegram_id=902225)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="anore",
                      payment_type="balance", status="creating", provider_order_id="ttx_ref",
                      created_at=datetime.now(timezone.utc) - timedelta(minutes=6))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    await payment_checker._fail_abandoned_undispatched_invoices()
    with pytest.raises(HTTPException) as exc:
        async with track_invoice_dispatch(db, payment):
            pytest.fail("a stale dispatcher must not send")
    assert exc.value.status_code == 409
    await db.rollback()
    await db.refresh(payment)
    assert payment.status == "failed" and payment.invoice_dispatch_started_at is None


async def test_platega_recovery_requires_matching_reference_and_amount(db, make_user, monkeypatch):
    from datetime import datetime, timezone

    user = await make_user(telegram_id=902227)
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="platega",
                      payment_type="gift", status="creating", external_id="provider-id",
                      provider_order_id="ttx_ref", provider_amount=Decimal("105"),
                      status_check_requested_at=datetime.now(timezone.utc))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    result = {"id": "provider-id", "payload": "ttx_ref", "status": "CONFIRMED",
              "paymentDetails": {"amount": 104, "currency": "RUB"}}

    async def get_status(_external_id):
        return result

    monkeypatch.setattr(payment_checker.platega_svc, "get_transaction_status", get_status)
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "creating" and payment.provider_confirmed_status is None
    result["paymentDetails"]["amount"] = 105
    await payment_checker._recover_creating_payments()
    await db.refresh(payment)
    assert payment.status == "pending" and payment.provider_confirmed_status == "CONFIRMED"


async def test_reconciliation_inventory_requires_admin(db, client, make_user, cabinet_auth, monkeypatch):
    admin = await make_user(telegram_id=902228)
    user = await make_user(telegram_id=902229)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="anore",
                      payment_type="balance", status="creating", provider_order_id="ttx_ref")
    db.add(payment)
    historical = Payment(user_id=user.id, amount=Decimal("200"), currency="RUB", provider="2328pay",
                         payment_type="balance", status="reconciliation", provider_confirmed_status="cancel",
                         provider_dispute_status="cancel")
    db.add(historical)
    reported = Payment(user_id=user.id, amount=Decimal("300"), currency="RUB", provider="2328pay",
                       payment_type="balance", status="completed", external_id="refund-external",
                       provider_order_id="refund-order-id", provider_dispute_status="cancel")
    db.add(reported)
    reported_pending = Payment(user_id=user.id, amount=Decimal("400"), currency="RUB", provider="heleket",
                               payment_type="balance", status="pending", external_id="pending-refund-external")
    db.add(reported_pending)
    reported_provisioning = Payment(user_id=user.id, amount=Decimal("500"), currency="RUB", provider="heleket",
                                    payment_type="subscription", status="provisioning", external_id="provision-refund-external")
    db.add(reported_provisioning)
    gift = GiftCode(code="GIFT-REVIEWLIST", purchaser_user_id=user.id, status="review")
    db.add(gift)
    await db.flush()
    db.add(InvoiceCallback(provider="2328pay", external_id="refund-external", fingerprint="d" * 64,
                           payload={"event_type": "refund_report", "payment_id": reported.id,
                                    "claimed_status": "refund_paid", "reported_refund_amount": "12.50",
                                    "reported_refund_id": "refund-123", "order_id": "refund-order-id"}))
    db.add(InvoiceCallback(provider="heleket", external_id="pending-refund-external", fingerprint="e" * 64,
                           payload={"event_type": "refund_report", "payment_id": reported_pending.id,
                                    "claimed_status": "refund_process", "order_id": "pending-refund-external"}))
    db.add(InvoiceCallback(provider="heleket", external_id="provision-refund-external", fingerprint="f" * 64,
                           payload={"event_type": "refund_report", "payment_id": reported_provisioning.id,
                                    "claimed_status": "refund_paid", "order_id": "provision-refund-external"}))
    db.add(InvoiceCallback(provider="2328pay", external_id="refund-external", fingerprint="c" * 64,
                           payload={"event_type": "status_report", "claimed_status": "cancel",
                                    "order_id": "refund-order-id"}))
    await db.commit()
    path = "/api/admin/invoice-reconciliations"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=cabinet_auth(user))).status_code == 403
    result = await client.get(path, headers=cabinet_auth(admin))
    assert result.status_code == 200 and result.json()[0]["order_id"] == "ttx_ref"
    row = next(item for item in result.json() if item["id"] == historical.id)
    assert row["status"] == "reconciliation"
    assert row["provider_confirmed_status"] == row["provider_dispute_status"] == "cancel"
    assert any(item["id"] == reported.id and item["status"] == "completed" for item in result.json())
    assert any(item["id"] == reported_pending.id and item["status"] == "pending" for item in result.json())
    assert any(item["id"] == reported_provisioning.id and item["status"] == "provisioning" for item in result.json())
    assert (await client.get(path + "/gifts", headers=cabinet_auth(user))).status_code == 403
    gifts_result = await client.get(path + "/gifts", headers=cabinet_auth(admin))
    assert gifts_result.status_code == 200 and gifts_result.json()[0]["id"] == gift.id
    assert (await client.get(path + "/callbacks", headers=cabinet_auth(user))).status_code == 403
    callbacks = await client.get(path + "/callbacks", headers=cabinet_auth(admin))
    assert callbacks.status_code == 200
    assert callbacks.json()[0]["claimed_status"] == "refund_paid"
    assert callbacks.json()[0]["payment_id"] == reported.id
    assert callbacks.json()[0]["reported_refund_amount"] == "12.50"
    assert callbacks.json()[0]["reported_refund_id"] == "refund-123"
    assert callbacks.json()[0]["reported_order_id"] == "refund-order-id"
    assert any(item["event_type"] == "status_report" and item["claimed_status"] == "cancel"
               for item in callbacks.json())
