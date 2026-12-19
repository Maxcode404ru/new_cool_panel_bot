import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import StarsReceipt


async def test_receipt_survives_panel_outage_and_rejects_conflicting_replay(
    db, client, make_user, internal_auth, monkeypatch
):
    await make_user(telegram_id=987654321)
    async def unavailable(*args, **kwargs):
        raise HTTPException(status_code=503, detail="Temporary refund failure")

    monkeypatch.setattr("app.api.v1.payments._refund_unavailable_legacy_stars_purchase", unavailable)
    body = {"telegram_id": 987654321, "plan_id": 42, "period_id": 11,
            "stars_amount": 150, "telegram_charge_id": "stars-outage",
            "is_gift": True, "quoted_total_rub": "100.00"}
    first = await client.post("/api/payments/stars/activate", json=body, headers=internal_auth)
    replay = await client.post("/api/payments/stars/activate", json=body, headers=internal_auth)
    conflict = await client.post("/api/payments/stars/activate", json={**body, "stars_amount": 151}, headers=internal_auth)
    assert (first.status_code, replay.status_code, conflict.status_code) == (503, 503, 409)
    records = (await db.scalars(select(StarsReceipt))).all()
    assert len(records) == 1
    assert records[0].charge_id == "stars-outage"
    assert records[0].payload["stars_amount"] == 150


async def test_charge_id_cannot_be_reused_across_stars_operations(db, client, internal_auth):
    body = {"telegram_id": 987654321, "stars_amount": 50, "telegram_charge_id": "same-charge"}
    first = await client.post("/api/payments/stars/topup", json=body, headers=internal_auth)
    second = await client.post("/api/payments/stars/activate", json={**body, "plan_id": 1}, headers=internal_auth)
    assert first.status_code == 404
    assert second.status_code == 409


async def test_stars_reservation_checks_amount_and_settles_once(db, client, make_user, internal_auth):
    from decimal import Decimal
    from app.models import Payment, PaymentMethod

    user = await make_user(telegram_id=987654322, balance=Decimal("0"))
    db.add(PaymentMethod(provider="stars", method_key="stars", display_name_ru="Stars", display_name_en="Stars",
                         enabled=True, scope="both", rate_to_rub=Decimal("2")))
    await db.commit()
    reserved = await client.post("/api/payments/stars/reserve", headers=internal_auth,
                                 json={"request_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1", "telegram_id": user.telegram_id, "payment_type": "balance", "amount_rub": "101.00"})
    assert reserved.status_code == 200, reserved.text
    result = reserved.json()
    assert result["stars_amount"] == 51
    retry = await client.post("/api/payments/stars/reserve", headers=internal_auth,
                              json={"request_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1", "telegram_id": user.telegram_id,
                                    "payment_type": "balance", "amount_rub": "101.00"})
    assert retry.status_code == 200 and retry.json()["reservation_id"] == result["reservation_id"]
    conflict = await client.post("/api/payments/stars/reserve", headers=internal_auth,
                                 json={"request_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1", "telegram_id": user.telegram_id,
                                       "payment_type": "balance", "amount_rub": "103.00"})
    assert conflict.status_code == 409
    method = await db.scalar(select(PaymentMethod).where(PaymentMethod.provider == "stars"))
    method.enabled = False
    await db.commit()
    same_after_disable = await client.post("/api/payments/stars/reserve", headers=internal_auth,
                                           json={"request_id": "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1", "telegram_id": user.telegram_id,
                                                 "payment_type": "balance", "amount_rub": "101.00"})
    assert same_after_disable.status_code == 200 and same_after_disable.json()["reservation_id"] == result["reservation_id"]
    pre = {"reservation_id": result["reservation_id"], "telegram_id": user.telegram_id,
           "stars_amount": 51, "pre_checkout_id": "checkout-a"}
    mismatch = await client.post("/api/payments/stars/pre-checkout", headers=internal_auth,
                                 json={**pre, "stars_amount": 50})
    assert mismatch.status_code == 409
    approved = await client.post("/api/payments/stars/pre-checkout", headers=internal_auth, json=pre)
    assert approved.status_code == 200
    assert (await client.post("/api/payments/stars/pre-checkout", headers=internal_auth, json=pre)).status_code == 200
    assert (await client.post("/api/payments/stars/pre-checkout", headers=internal_auth,
                              json={**pre, "pre_checkout_id": "checkout-b"})).status_code == 409
    receipt = {"reservation_id": result["reservation_id"], "telegram_id": user.telegram_id,
               "stars_amount": 51, "telegram_charge_id": "charge-reserved-a"}
    invalid = await client.post("/api/payments/stars/settle", headers=internal_auth,
                                json={**receipt, "reservation_id": "4e79ca84-a178-469c-91b5-b677a683255c"})
    assert invalid.status_code == 404
    first = await client.post("/api/payments/stars/settle", headers=internal_auth, json=receipt)
    assert first.status_code == 200, first.text
    second = await client.post("/api/payments/stars/settle", headers=internal_auth, json=receipt)
    assert second.status_code == 200, second.text
    await db.refresh(user)
    assert user.balance == Decimal("102.00")
    payment = await db.scalar(select(Payment).where(Payment.external_id == "charge-reserved-a"))
    assert payment.status == "completed"


@pytest.mark.parametrize("run_checker", [True, False])
async def test_late_stars_charge_after_expired_approval_refunds_balance_once(
    db, client, make_user, internal_auth, monkeypatch, run_checker
):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models import Payment
    from app.services import payment_checker

    user = await make_user(telegram_id=987654323, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="XTR", provider="telegram_stars",
                      payment_type="gift", status="stars_approved", provider_amount=Decimal("50"),
                      provider_order_id="approved-query", provider_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    db.add(payment)
    await db.commit()
    monkeypatch.setattr(payment_checker, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    if run_checker:
        await payment_checker._run_once()
        await db.refresh(payment)
        assert payment.status == "failed" and payment.confirmation_method == "stars_expired"
    receipt = {"reservation_id": str(payment.uuid), "telegram_id": user.telegram_id,
               "stars_amount": 50, "telegram_charge_id": "charge-late"}
    first = await client.post("/api/payments/stars/settle", headers=internal_auth, json=receipt)
    assert first.status_code == 200 and first.json()["status"] == "balance_refunded", first.text
    second = await client.post("/api/payments/stars/settle", headers=internal_auth, json=receipt)
    assert second.status_code == 200 and second.json()["status"] == "balance_refunded", second.text
    await db.refresh(user)
    assert user.balance == Decimal("100.00")
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_stars_receipt_observations_require_admin(db, client, make_user, cabinet_auth, monkeypatch):
    from app.config import settings
    from app.models import StarsReceiptObservation

    admin = await make_user(telegram_id=987654331)
    user = await make_user(telegram_id=987654332)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    db.add(StarsReceiptObservation(fingerprint="a" * 64, charge_id="unmatched-charge",
                                   payload={"telegram_id": user.telegram_id, "stars_amount": 50}))
    await db.commit()
    path = "/api/admin/invoice-reconciliations/stars-receipts"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=cabinet_auth(user))).status_code == 403
    response = await client.get(path, headers=cabinet_auth(admin))
    assert response.status_code == 200 and response.json()[0]["charge_id"] == "unmatched-charge"
    assert response.json()[0]["payment_status"] is None


async def test_legacy_paid_gift_with_deleted_plan_refunds_buyer_even_when_panel_is_down(
    db, client, make_user, internal_auth, monkeypatch
):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment

    user = await make_user(telegram_id=987654335, balance=Decimal("20.00"))
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("1.0000")))
    def unavailable():
        raise HTTPException(status_code=503, detail="Remnawave unavailable")
    monkeypatch.setattr("app.services.user.checkout.require_remnawave_online", unavailable)
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "period_id": 987655,
            "stars_amount": 150, "telegram_charge_id": "legacy-gift-deleted",
            "is_gift": True, "quoted_total_rub": "100.00"}
    await db.commit()
    for _ in range(2):
        response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
        assert response.status_code == 409 and response.json()["detail"] == "gift_refunded_to_balance"
    await db.refresh(user)
    assert user.balance == Decimal("120.00")
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_worker_retries_a_recorded_pending_stars_charge_once(db, make_user):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models import Payment
    from app.services.stars_reconciliation import retry_stars_receipts

    user = await make_user(telegram_id=987654336, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="XTR", provider="telegram_stars",
                      payment_type="balance", status="pending", provider_amount=Decimal("50"),
                      external_id="worker-charge")
    db.add(payment)
    await db.flush()
    receipt = StarsReceipt(charge_id="worker-charge", kind="reservation", created_at=datetime.now(timezone.utc) - timedelta(minutes=2),
                           payload={"reservation_id": str(payment.uuid), "telegram_id": user.telegram_id,
                                    "stars_amount": 50, "telegram_charge_id": "worker-charge"})
    db.add(receipt)
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    await retry_stars_receipts(factory)
    await retry_stars_receipts(factory)
    await db.refresh(user)
    await db.refresh(payment)
    assert payment.status == "completed" and user.balance == Decimal("100.00")


async def test_late_stars_subscription_returns_original_rate_value(db, client, make_user, internal_auth):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from app.models import Payment

    user = await make_user(telegram_id=987654337, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="XTR", provider="telegram_stars",
                      payment_type="subscription", status="stars_approved", provider_amount=Decimal("67"),
                      provider_rub_amount=Decimal("100.50"), provider_order_id="approved-query",
                      provider_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    db.add(payment)
    await db.commit()
    body = {"reservation_id": str(payment.uuid), "telegram_id": user.telegram_id,
            "stars_amount": 67, "telegram_charge_id": "subscription-late"}
    response = await client.post("/api/payments/stars/settle", headers=internal_auth, json=body)
    assert response.status_code == 200 and response.json()["status"] == "balance_refunded", response.text
    await db.refresh(user)
    assert user.balance == Decimal("100.50")


async def test_stars_unavailable_plan_returns_saved_rubles_once(db, client, make_user, internal_auth, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from app.models import Payment
    from app.services.remnawave import RemnawaveSquadNotFound

    user = await make_user(telegram_id=987654339, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="XTR", provider="telegram_stars",
                      payment_type="subscription", status="stars_approved", provider_amount=Decimal("67"),
                      provider_rub_amount=Decimal("100.50"), provider_order_id="approved-query",
                      provider_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    db.add(payment)
    await db.commit()
    body = {"reservation_id": str(payment.uuid), "telegram_id": user.telegram_id,
            "stars_amount": 67, "telegram_charge_id": "subscription-missing-squad"}

    async def unavailable(*_args, **_kwargs):
        raise RemnawaveSquadNotFound("squad missing")

    monkeypatch.setattr("app.api.v1.payments.user_service.complete_subscription_payment", unavailable)
    first = await client.post("/api/payments/stars/settle", headers=internal_auth, json=body)
    second = await client.post("/api/payments/stars/settle", headers=internal_auth, json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["status"] == second.json()["status"] == "balance_refunded"
    await db.refresh(user)
    assert user.balance == Decimal("100.50")
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_legacy_missing_plan_returns_stars_at_frozen_rate(db, client, make_user, internal_auth):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment, PaymentMethod

    user = await make_user(telegram_id=987654338, balance=Decimal("0"))
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000")))
    db.add(PaymentMethod(provider="stars", method_key="stars", display_name_ru="Stars", display_name_en="Stars",
                         enabled=True, scope="both", rate_to_rub=Decimal("9.0000")))
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "period_id": 987655,
            "stars_amount": 67, "telegram_charge_id": "legacy-subscription-deleted"}
    for _ in range(2):
        response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
        assert response.status_code == 409 and response.json()["detail"] == "payment_refunded_to_balance", response.text
    await db.refresh(user)
    assert user.balance == Decimal("100.50")
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_legacy_subscription_is_credited_even_if_plan_still_exists(db, client, make_user, internal_auth):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Plan

    user = await make_user(telegram_id=987654339, balance=Decimal("0"))
    plan = Plan(name="legacy-current", name_ru="Тариф", name_en="Plan", price=Decimal("50"), duration_days=60)
    db.add_all([plan, LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000"))])
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": plan.id, "stars_amount": 67,
            "quoted_plan_price_rub": "100.00", "telegram_charge_id": "legacy-current-plan"}
    response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
    assert response.status_code == 409 and response.json()["detail"] == "payment_refunded_to_balance", response.text
    await db.refresh(user)
    assert user.balance == Decimal("100.50") and user.current_plan_name is None


async def test_legacy_topup_uses_frozen_original_rate_after_rate_change(db, client, make_user, internal_auth):
    from decimal import Decimal
    from app.models import LegacyStarsRate, PaymentMethod

    user = await make_user(telegram_id=987654340, balance=Decimal("0"))
    db.add_all([LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000")),
                PaymentMethod(provider="stars", method_key="stars", display_name_ru="Stars", display_name_en="Stars",
                              enabled=True, scope="both", rate_to_rub=Decimal("9.0000"))])
    await db.commit()
    body = {"telegram_id": user.telegram_id, "stars_amount": 67, "telegram_charge_id": "legacy-topup-original-rate"}
    for _ in range(2):
        response = await client.post("/api/payments/stars/topup", headers=internal_auth, json=body)
        assert response.status_code == 200, response.text
    await db.refresh(user)
    assert user.balance == Decimal("100.50")


@pytest.mark.parametrize("is_gift,expected", [(True, "75.00"), (False, "100.50")])
async def test_existing_pending_legacy_purchase_is_returned_once(
    db, client, make_user, internal_auth, is_gift, expected
):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment

    user = await make_user(telegram_id=987654341, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("75"), currency="XTR", provider="telegram_stars",
                      payment_type="gift" if is_gift else "subscription", status="pending", external_id="legacy-pending")
    db.add_all([payment, LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000"))])
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "stars_amount": 67,
            "telegram_charge_id": "legacy-pending", "is_gift": is_gift, "quoted_total_rub": "75.00"}
    for _ in range(2):
        response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
        assert response.status_code == 409, response.text
    await db.refresh(user)
    await db.refresh(payment)
    assert payment.status == "refunded" and user.balance == Decimal(expected)
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_legacy_stars_credit_rounds_half_up_to_kopecks(db, client, make_user, internal_auth):
    from decimal import Decimal
    from app.models import LegacyStarsRate

    user = await make_user(telegram_id=987654342, balance=Decimal("0"))
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("1.0050")))
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "stars_amount": 1,
            "telegram_charge_id": "legacy-rounding"}
    response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
    assert response.status_code == 409 and response.json()["detail"] == "payment_refunded_to_balance"
    await db.refresh(user)
    assert user.balance == Decimal("1.01")


async def test_concurrent_legacy_refunds_credit_balance_once(db, make_user):
    import asyncio
    from decimal import Decimal
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.api.v1.payments import StarsActivateRequest, _refund_pending_legacy_stars_purchase
    from app.models import Payment

    user = await make_user(telegram_id=987654343, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("75"), currency="XTR", provider="telegram_stars",
                      payment_type="gift", status="pending", external_id="concurrent-legacy")
    db.add(payment)
    await db.commit()
    body = StarsActivateRequest(telegram_id=user.telegram_id, plan_id=1, stars_amount=67,
                                telegram_charge_id="concurrent-legacy", is_gift=True)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)

    async def refund():
        async with factory() as session:
            record = await session.get(Payment, payment.id)
            try:
                await _refund_pending_legacy_stars_purchase(session, record, body)
            except HTTPException as exc:
                return exc.detail
        raise AssertionError("Expected refund result")

    assert await asyncio.gather(refund(), refund()) == ["gift_refunded_to_balance"] * 2
    await db.refresh(user)
    assert user.balance == Decimal("75.00")
    assert len((await db.scalars(select(Payment).where(Payment.provider == "stars_refund"))).all()) == 1


async def test_legacy_gift_refund_rejects_quote_above_catalog_price(
    db, client, make_user, internal_auth,
):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment, Plan, PlanPeriod

    user = await make_user(telegram_id=987654345, balance=Decimal("0"))
    plan = Plan(name="legacy-gift", name_ru="Подарок", name_en="Gift", price=Decimal("100"),
                duration_days=30, plan_type="periodic")
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("100"))
    db.add_all([period, LegacyStarsRate(id=1, rate_to_rub=Decimal("1.0000"))])
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": plan.id, "period_id": period.id,
            "stars_amount": 500, "telegram_charge_id": "legacy-gift-overquote",
            "is_gift": True, "quoted_total_rub": "999.00"}
    response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
    assert response.status_code == 400 and response.json()["detail"] == "invalid_quoted_plan_price"
    payments = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert payments == []


async def test_legacy_gift_refund_without_catalog_terms_rejects_quote_above_stars_value(
    db, client, make_user, internal_auth,
):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment

    user = await make_user(telegram_id=987654346, balance=Decimal("0"))
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000")))
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "period_id": 987655,
            "stars_amount": 50, "telegram_charge_id": "legacy-gift-unbounded",
            "is_gift": True, "quoted_total_rub": "500.00"}
    response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
    assert response.status_code == 400 and response.json()["detail"] == "invalid_quoted_plan_price"
    payments = (await db.scalars(select(Payment).where(Payment.user_id == user.id))).all()
    assert payments == []


async def test_pending_legacy_subscription_rejects_mismatched_provider_amount(
    db, client, make_user, internal_auth,
):
    from decimal import Decimal
    from app.models import LegacyStarsRate, Payment

    user = await make_user(telegram_id=987654347, balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("75"), currency="XTR", provider="telegram_stars",
                      payment_type="subscription", status="pending", external_id="legacy-mismatch",
                      provider_amount=Decimal("50"))
    db.add_all([payment, LegacyStarsRate(id=1, rate_to_rub=Decimal("1.5000"))])
    await db.commit()
    body = {"telegram_id": user.telegram_id, "plan_id": 987654, "stars_amount": 67,
            "telegram_charge_id": "legacy-mismatch"}
    response = await client.post("/api/payments/stars/activate", headers=internal_auth, json=body)
    assert response.status_code == 409 and response.json()["detail"] == "stars_charge_conflict"
    await db.refresh(payment)
    assert payment.status == "pending"
