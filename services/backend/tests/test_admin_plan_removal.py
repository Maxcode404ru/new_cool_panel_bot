from datetime import datetime, timedelta, timezone
from decimal import Decimal
import asyncio

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models import GiftCode, Notification, Payment, Plan, PlanPeriod, RemnawaveSquad, User
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.exc import DBAPIError
from app.services import remnawave, user_service
from app.services.payment_invoice import _reserve_plan_invoice, _persist_created_payment
from app.services.invoice_dispatch import mark_dispatched, track_invoice_dispatch
from app.services.user import checkout, subscriptions

SQUAD_UUID = "5b0f9d6e-2c77-4d0a-9b8f-7c1c1f2a9e01"


async def test_plan_rename_retries_when_user_lock_and_payment_fk_conflict(db, make_user):
    from app.api.v1.admin_plans import AdminPlanUpdate, update_admin_plan

    plan, _ = await _plan(db)
    user = await make_user(current_plan_name=plan.name)
    plan_id, user_id = plan.id, user.id
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as holding, factory() as admin:
        await holding.scalar(select(User.id).where(User.id == user_id).with_for_update())
        pid = await admin.scalar(text("SELECT pg_backend_pid()"))
        task = asyncio.create_task(update_admin_plan(plan_id, AdminPlanUpdate(name_en="Renamed"), db=admin))
        try:
            async def wait_until_blocked():
                async with factory() as observer:
                    while not await observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}):
                        await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_until_blocked(), timeout=5)
            holding.add(Payment(user_id=user_id, plan_id=plan_id, amount=Decimal("100"), currency="RUB",
                                provider="balance", payment_type="subscription", status="pending"))
            await asyncio.wait_for(holding.flush(), timeout=5)
            await holding.commit()
            result = await asyncio.wait_for(task, timeout=5)
            assert result.name_en == "Renamed"
        finally:
            await holding.rollback()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_tariff_cannot_be_deleted_even_without_subscribers(db, client, make_user, cabinet_auth, monkeypatch):
    plan, _ = await _plan(db)
    plan_id = plan.id
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.delete(f"/api/admin/plans/{plan_id}", headers=cabinet_auth(admin))
    assert response.status_code == 409 and response.json()["detail"] == "plan_deletion_disabled"
    assert await db.get(Plan, plan_id) is not None


async def test_deadlock_retry_restarts_the_whole_transaction():
    from app.api.v1.admin_plans import _retry_deadlock

    class Deadlock(Exception):
        sqlstate = "40P01"

    class Session:
        rollbacks = 0

        async def rollback(self):
            self.rollbacks += 1

    calls = []

    @_retry_deadlock
    async def operation(*, db):
        calls.append(1)
        if len(calls) == 1:
            raise DBAPIError("UPDATE", {}, Deadlock())
        return "ok"

    db = Session()
    assert await operation(db=db) == "ok"
    assert len(calls) == 2 and db.rollbacks == 1


@pytest.mark.parametrize("operation", ["delete", "replace"])
@pytest.mark.parametrize(("provider", "currency"), [("balance", "RUB"), ("anore", "RUB"),
                                                    ("telegram_stars", "XTR"), ("heleket", "USDT")])
async def test_unused_gift_is_preserved_when_terms_change_or_plan_delete_is_rejected(
    db, client, make_user, cabinet_auth, monkeypatch, operation, provider, currency,
):
    plan, period = await _plan(db)
    plan_id, period_id = plan.id, period.id
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002, balance=Decimal("20.00"))
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    payment = Payment(user_id=buyer.id, plan_id=plan_id, plan_period_id=period_id,
                      amount=Decimal("250.00"), currency=currency, provider=provider,
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ABCDEFGHIJKLMN", payment_id=payment.id, purchaser_user_id=buyer.id,
                    plan_id=plan_id, plan_period_id=period_id, status="available")
    db.add(gift)
    await db.commit()
    url = f"/api/admin/plans/{plan_id}"
    if operation == "delete":
        response = await client.delete(url, headers=cabinet_auth(admin))
        assert response.status_code == 409 and response.json()["detail"] == "plan_deletion_disabled"
    else:
        response = await client.patch(url, headers=cabinet_auth(admin), json={
            "periods": [{"duration_days": 31, "price": "299.00"}],
        })
        assert response.status_code == 200, response.text
        assert (await client.patch(url, headers=cabinet_auth(admin), json={
            "periods": [{"duration_days": 31, "price": "299.00"}],
        })).status_code == 200
    await db.refresh(buyer)
    await db.refresh(gift)
    assert buyer.balance == Decimal("20.00")
    assert gift.status == "available"
    if operation == "replace":
        assert gift.plan_period_id is None and gift.purchased_duration_days == 30
    else:
        assert gift.plan_period_id == period_id
    assert not (await db.scalars(select(Payment).where(Payment.provider == "gift_refund"))).all()
    assert not (await db.scalars(select(Notification).where(Notification.type == "gift_refunded"))).all()


async def test_in_progress_gift_prevents_period_change_without_refund(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    plan, period = await _plan(db)
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002, balance=Decimal("20.00"))
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    db.add(GiftCode(code="GIFT-ABCDEFGHIJKLMN", purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id, status="activating"))
    await db.commit()
    response = await client.patch(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin), json={
        "periods": [{"duration_days": 31, "price": "299.00"}],
    })
    assert response.status_code == 409 and response.json()["detail"] == "gift_activation_in_progress"
    await db.refresh(buyer)
    assert buyer.balance == Decimal("20.00")


async def test_equivalent_period_is_preserved_when_it_has_an_unused_gift(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    plan, old_period = await _plan(db)
    gift_period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299"))
    db.add(gift_period)
    await db.flush()
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002, balance=Decimal("20"))
    payment = Payment(user_id=buyer.id, plan_id=plan.id, plan_period_id=gift_period.id,
                      amount=Decimal("250"), currency="RUB", provider="balance",
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ABCDEFGHIJKLMN", payment_id=payment.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=gift_period.id)
    db.add(gift)
    await db.commit()
    period_id = gift_period.id
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.patch(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin), json={
        "periods": [{"duration_days": 30, "price": "299"}],
    })
    assert response.status_code == 200 and response.json()["periods"][0]["id"] == period_id
    await db.refresh(gift)
    await db.refresh(buyer)
    assert gift.status == "available" and buyer.balance == Decimal("20")


async def test_delete_is_rejected_for_merged_gift_purchaser(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    plan, period = await _plan(db)
    admin = await make_user(telegram_id=905000)
    original = await make_user(telegram_id=905002, balance=Decimal("0"))
    canonical = await make_user(telegram_id=905003, balance=Decimal("10"))
    original.merged_into_user_id = canonical.id
    payment = Payment(user_id=canonical.id, plan_id=plan.id, plan_period_id=period.id,
                      amount=Decimal("250"), currency="RUB", provider="balance",
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    db.add(GiftCode(code="GIFT-ABCDEFGHIJKLMN", payment_id=payment.id,
                    purchaser_user_id=original.id, plan_id=plan.id, plan_period_id=period.id))
    await db.commit()
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.delete(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin))
    assert response.status_code == 409 and response.json()["detail"] == "plan_deletion_disabled"
    await db.refresh(canonical)
    await db.refresh(original)
    assert canonical.balance == Decimal("10") and original.balance == Decimal("0")


async def test_failed_plan_edit_rolls_back_refund_and_revocation(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    plan, period = await _plan(db)
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002, balance=Decimal("20"))
    payment = Payment(user_id=buyer.id, plan_id=plan.id, plan_period_id=period.id,
                      amount=Decimal("250"), currency="RUB", provider="balance",
                      payment_type="gift", status="completed")
    db.add(payment)
    await db.flush()
    gift = GiftCode(code="GIFT-ABCDEFGHIJKLMN", payment_id=payment.id, purchaser_user_id=buyer.id,
                    plan_id=plan.id, plan_period_id=period.id)
    db.add(gift)
    await db.commit()
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.patch(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin), json={
        "periods": [{"duration_days": 31, "price": "299"}], "plan_type": "invalid",
    })
    assert response.status_code == 422
    # The client fixture shares this session; production closes it on error.
    await db.rollback()
    await db.refresh(buyer)
    await db.refresh(gift)
    assert buyer.balance == Decimal("20") and gift.status == "available"
    assert not (await db.scalars(select(Payment).where(Payment.provider == "gift_refund"))).all()


async def test_delete_rejects_even_when_subscriber_is_present(db, client, make_user, cabinet_auth, monkeypatch):
    plan, _ = await _plan(db)
    admin = await make_user(telegram_id=905000)
    await make_user(telegram_id=905002, current_plan_name=plan.name)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.delete(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin))
    assert response.status_code == 409 and response.json()["detail"] == "plan_deletion_disabled"
    assert await db.get(Plan, plan.id) is not None


@pytest.mark.parametrize("shortfall", [False, True])
async def test_invoice_reservation_blocks_plan_edits_until_provider_response(
    db, client, make_user, cabinet_auth, monkeypatch, shortfall,
):
    plan, period = await _plan(db)
    plan_id, period_id = plan.id, period.id
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    target = ({"pending_purchase_plan_id": plan_id, "pending_purchase_period_id": period_id}
              if shortfall else {"plan_id": plan_id, "plan_period_id": period_id})
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as invoice_db:
        payment = Payment(user_id=buyer.id, amount=Decimal("250"), currency="RUB", provider="anore",
                          payment_type="balance" if shortfall else "gift", status="pending", **target)
        assert await _reserve_plan_invoice(invoice_db, payment, "ttx_reservation")
        payment_id = payment.id
        response = await client.patch(f"/api/admin/plans/{plan_id}", headers=cabinet_auth(admin), json={
            "periods": [{"duration_days": 31, "price": "299"}],
        })
        assert response.status_code == 409 and response.json()["detail"] == "plan_period_has_open_payments"
        await db.rollback()
        persisted = await db.get(Payment, payment_id)
        assert persisted.status == "creating" and persisted.provider_order_id == "ttx_reservation"
        await _persist_created_payment(invoice_db, payment, external_id="provider-id", payment_url="https://example.test")
        await db.refresh(persisted)
        assert persisted.status == "pending" and persisted.external_id == "provider-id"


async def test_uncertain_invoice_remains_reserved_and_cannot_be_recreated(db, make_user):
    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=905002)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as first:
        payment = Payment(user_id=buyer.id, plan_id=plan.id, plan_period_id=period.id,
                          amount=Decimal("250"), currency="RUB", provider="anore",
                          payment_type="gift", status="pending")
        await _reserve_plan_invoice(first, payment, "ttx_unknown")
        # A lost provider response or worker exit leaves the durable intent intact.
    async with factory() as retry:
        duplicate = Payment(user_id=buyer.id, plan_id=plan.id, plan_period_id=period.id,
                            amount=Decimal("250"), currency="RUB", provider="anore",
                            payment_type="gift", status="pending")
        with pytest.raises(HTTPException) as exc:
            await _reserve_plan_invoice(retry, duplicate, "ttx_new_attempt")
        assert exc.value.status_code == 409 and exc.value.detail == "invoice_creation_unresolved"
        await retry.rollback()
    await db.refresh(plan)
    saved = (await db.scalars(select(Payment).where(Payment.provider_order_id == "ttx_unknown"))).one()
    assert saved.status == "creating" and saved.external_id is None


async def test_conflicting_callback_identity_never_gets_overwritten(db, make_user):
    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=905002)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as invoice_db:
        payment = Payment(user_id=buyer.id, plan_id=plan.id, plan_period_id=period.id,
                          amount=Decimal("250"), currency="RUB", provider="anore",
                          payment_type="gift", status="pending")
        await _reserve_plan_invoice(invoice_db, payment, "ttx_unknown")
        payment_id = payment.id
        async with factory() as callback_db:
            recorded = await callback_db.get(Payment, payment_id)
            recorded.external_id = "callback-id"
            await callback_db.commit()
        with pytest.raises(HTTPException) as exc:
            await _persist_created_payment(invoice_db, payment, external_id="different-id",
                                           payment_url="https://example.test")
        assert exc.value.status_code == 502
    stored = await db.get(Payment, payment_id)
    assert stored.external_id == "callback-id" and stored.status == "creating"


@pytest.mark.parametrize("sent", [False, True])
async def test_invoice_dispatch_failure_preserves_only_uncertain_reservations(db, make_user, sent):
    buyer = await make_user(telegram_id=905002)
    payment = Payment(user_id=buyer.id, amount=Decimal("250"), currency="RUB", provider="anore",
                      payment_type="balance", status="pending")
    await _reserve_plan_invoice(db, payment, "ttx_dispatch")
    with pytest.raises(ValueError):
        async with track_invoice_dispatch(db, payment):
            if sent:
                mark_dispatched()
            raise ValueError("synthetic failure")
    await db.refresh(payment)
    assert payment.status == ("creating" if sent else "failed")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)
    monkeypatch.setattr("app.services.notify._send", _quiet)


async def _plan(db) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="removal-plan", short_name="R", price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru="Тариф", name_en="Plan", device_limit_default=3,
        squad_ids=[SQUAD_UUID],
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal("299.00"))
    db.add(period)
    await db.commit()
    return plan, period


async def _subscribed_user(db, make_user, plan: Plan):
    return await make_user(
        telegram_id=905001,
        current_plan_name=plan.name,
        subscription_status="active",
        subscription_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
        remnawave_numeric_id=77,
        device_addon_count=2,
        device_addon_expires_at=datetime.now(timezone.utc) + timedelta(days=20),
    )


def _capture_update(monkeypatch):
    calls = []

    async def _update_user(**kwargs):
        calls.append(kwargs)
        return {
            "id": kwargs["remnawave_id"], "status": "ACTIVE",
            "expireAt": kwargs["expire_at"].isoformat(), "activeInternalSquads": [],
        }

    monkeypatch.setattr(remnawave, "update_user", _update_user)
    return calls


async def test_admin_plan_removal_clears_squads_and_shows_no_plan(
    db, client, make_user, cabinet_auth, monkeypatch
):
    plan, _ = await _plan(db)
    db.add(RemnawaveSquad(uuid=SQUAD_UUID, name="Shared"))
    await db.commit()
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await _subscribed_user(db, make_user, plan)
    calls = _capture_update(monkeypatch)

    async def _no_devices(*args, **kwargs):
        return []

    monkeypatch.setattr(remnawave, "get_user_hwid_devices", _no_devices)
    before = datetime.now(timezone.utc)

    response = await client.post(
        f"/api/admin/users/{user.id}/subscription/disable", headers=cabinet_auth(admin)
    )

    assert response.status_code == 200, response.text
    card = response.json()
    assert card["current_plan_name"] is None
    assert card["subscription_status"] == "inactive"
    assert len(calls) == 1
    assert calls[0]["remnawave_id"] == 77
    assert calls[0]["active_internal_squads"] == []
    sentinel = calls[0]["expire_at"]
    assert before + timedelta(seconds=55) <= sentinel <= datetime.now(timezone.utc) + timedelta(seconds=65)

    await db.refresh(user)
    await db.refresh(plan)
    assert user.remnawave_numeric_id == 77
    assert user.subscription_state_locked is True
    assert user.device_addon_count == 0 and user.device_addon_expires_at is None
    assert plan.squad_ids == [SQUAD_UUID]
    assert await db.get(RemnawaveSquad, SQUAD_UUID) is not None


async def test_remnawave_pull_keeps_removed_plan_state(db, make_user, monkeypatch):
    plan, _ = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)
    _capture_update(monkeypatch)
    await subscriptions.remove_user_plan(db, user)

    user_service._apply_remnawave_data(user, {
        "status": "ACTIVE",
        "expireAt": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
    })

    assert user.subscription_status == "inactive"
    assert user.subscription_expires_at is None


async def test_purchase_after_plan_removal_starts_from_purchase_time(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)
    _capture_update(monkeypatch)
    user = await subscriptions.remove_user_plan(db, user)

    quote = await user_service.quote_subscription_purchase(db, user, plan, period, 0)
    assert quote.mode == "fresh"

    provisioned = {}

    async def _provision(db, user, expire_at, **kwargs):
        provisioned["expire_at"] = expire_at
        provisioned["clear"] = kwargs.get("clear_non_permanent_overrides")
        return user

    monkeypatch.setattr(subscriptions, "provision_remnawave", _provision)
    payment = Payment(
        user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=Decimal("299.00"),
        currency="RUB", provider="platega", payment_type="subscription", status="pending",
    )
    db.add(payment)
    await db.commit()
    started = datetime.now(timezone.utc)

    await subscriptions.complete_subscription_payment(db, payment, "webhook")

    expected = started + timedelta(days=30)
    assert expected - timedelta(seconds=5) <= provisioned["expire_at"] <= expected + timedelta(seconds=5)
    assert provisioned["clear"] is True


async def test_plan_removal_without_panel_profile_updates_local_state(db, make_user, monkeypatch):
    plan, _ = await _plan(db)
    user = await _subscribed_user(db, make_user, plan)

    async def _missing(**kwargs):
        raise remnawave.RemnawaveNotFound("gone")

    monkeypatch.setattr(remnawave, "update_user", _missing)

    user = await subscriptions.remove_user_plan(db, user)

    assert user.current_plan_name is None
    assert user.subscription_status == "inactive"


async def test_plan_removal_reports_unavailable_panel(db, client, make_user, cabinet_auth, monkeypatch):
    plan, _ = await _plan(db)
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    user = await _subscribed_user(db, make_user, plan)

    async def _down(**kwargs):
        raise remnawave.RemnawaveUnavailable("down")

    monkeypatch.setattr(remnawave, "update_user", _down)

    response = await client.post(
        f"/api/admin/users/{user.id}/subscription/disable", headers=cabinet_auth(admin)
    )

    assert response.status_code == 502
    await db.refresh(user)
    assert user.current_plan_name == plan.name


@pytest.mark.parametrize("payment_type", ["subscription", "balance"])
async def test_open_invoice_preserves_its_period_and_allows_archiving(
    db, client, make_user, cabinet_auth, monkeypatch, payment_type,
):
    plan, period = await _plan(db)
    plan_id, period_id = plan.id, period.id
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    headers = cabinet_auth(admin)
    target = (
        {"plan_id": plan_id, "plan_period_id": period_id}
        if payment_type == "subscription"
        else {"pending_purchase_plan_id": plan_id, "pending_purchase_period_id": period_id}
    )
    payment = Payment(
        user_id=buyer.id, amount=Decimal("250"), provider="platega",
        payment_type=payment_type, status="pending", **target,
    )
    db.add(payment)
    await db.commit()
    url = f"/api/admin/plans/{plan_id}"

    rejected_delete = await client.delete(url, headers=headers)
    assert rejected_delete.status_code == 409
    assert rejected_delete.json()["detail"] == "plan_deletion_disabled"
    rejected_replace = await client.patch(url, headers=headers, json={
        "periods": [{"duration_days": 31, "price": "299.00"}],
    })
    assert rejected_replace.status_code == 409
    assert rejected_replace.json()["detail"] == "plan_period_has_open_payments"

    accepted = await client.patch(url, headers=headers, json={
        "is_active": False,
        "is_archived": True,
        "periods": [{"duration_days": 30, "price": "299.00"}, {"duration_days": 60, "price": "499.00"}],
    })
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["is_archived"] is True
    assert accepted.json()["periods"][0]["id"] == period_id
    await db.refresh(payment)
    assert payment.amount == Decimal("250")
    for field, value in target.items():
        assert getattr(payment, field) == value

    payment.status = "completed"
    await db.commit()
    assert (await client.delete(url, headers=headers)).status_code == 409
    await db.refresh(payment)
    assert payment.amount == Decimal("250") and payment.status == "completed"


@pytest.mark.parametrize("patch", [
    {"periods": [{"duration_days": 0, "price": "0"}]},
    {"periods": [{"duration_days": 30, "price": "-1"}]},
    {"daily_price": "-1"},
    {"device_addon_price_per_30_days": "-1"},
    {"traffic_addon_price_per_gb": "-1"},
    {"trial_days": -1},
])
async def test_admin_cannot_save_invalid_plan_terms(db, client, make_user, cabinet_auth, monkeypatch, patch):
    plan, _ = await _plan(db)
    admin = await make_user(telegram_id=905000)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    headers = cabinet_auth(admin)
    result = await client.post("/api/admin/plans", headers=headers, json={
        "plan_type": "periodic", "name_ru": "Free", "name_en": "Free", **patch,
    })
    assert result.status_code == 422
    result = await client.patch(f"/api/admin/plans/{plan.id}", headers=headers, json=patch)
    assert result.status_code == 422


@pytest.mark.parametrize("payment_type", ["subscription", "balance"])
async def test_open_invoice_without_period_protects_only_the_default_terms(
    db, client, make_user, cabinet_auth, monkeypatch, payment_type,
):
    plan, period = await _plan(db)
    plan_id = plan.id
    await db.delete(period)
    await db.commit()
    admin = await make_user(telegram_id=905000)
    buyer = await make_user(telegram_id=905002)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    headers = cabinet_auth(admin)
    target = {"plan_id": plan_id} if payment_type == "subscription" else {"pending_purchase_plan_id": plan_id}
    payment = Payment(
        user_id=buyer.id, amount=Decimal("250"), provider="platega",
        payment_type=payment_type, status="pending", **target,
    )
    db.add(payment)
    await db.commit()
    payment_id = payment.id
    url = f"/api/admin/plans/{plan_id}"

    for period in ({"duration_days": 31, "price": "299"}, {"duration_days": 30, "price": "300"}):
        rejected = await client.patch(url, headers=headers, json={"periods": [period]})
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == "plan_defaults_have_open_payments"
        await db.rollback()

    accepted = await client.patch(url, headers=headers, json={
        "description_ru": "Updated", "is_active": False,
        "periods": [{"duration_days": 30, "price": "299"}, {"duration_days": 60, "price": "499"}],
    })
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["description_ru"] == "Updated"
    assert accepted.json()["is_active"] is False
    await db.refresh(plan)
    assert (plan.duration_days, plan.price) == (30, Decimal("299"))
    payment = await db.get(Payment, payment_id)
    payment.status = "completed"
    await db.commit()

    changed = await client.patch(url, headers=headers, json={"periods": [{"duration_days": 31, "price": "300"}]})
    assert changed.status_code == 200, changed.text
    await db.refresh(plan)
    await db.refresh(payment)
    assert (plan.duration_days, plan.price) == (31, Decimal("300"))
    assert payment.amount == Decimal("250") and payment.status == "completed"


async def test_balance_purchase_rejects_invalid_stored_amount_and_allows_zero(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=905002, balance=Decimal("1"))
    completed = []

    async def complete(db, payment, confirmation_method):
        completed.append(payment.amount)
        return user

    monkeypatch.setattr(checkout, "complete_subscription_payment", complete)
    with pytest.raises(HTTPException) as rejected:
        await checkout.purchase_from_balance(
            db, user, plan, period, amount=Decimal("-1"), promo_code=None, device_addon_target=None,
        )
    assert rejected.value.detail == "invalid_quoted_plan_price"
    assert user.balance == Decimal("1") and completed == []

    await checkout.purchase_from_balance(
        db, user, plan, period, amount=Decimal("0"), promo_code=None, device_addon_target=None,
    )
    assert user.balance == Decimal("1") and completed == [Decimal("0")]


@pytest.mark.parametrize("payment_status", ["stars_reserved", "stars_approved", "pending"])
async def test_open_stars_reservation_blocks_plan_edit(db, client, make_user, cabinet_auth, monkeypatch, payment_status):
    plan, period = await _plan(db)
    admin = await make_user(telegram_id=906980)
    user = await make_user(telegram_id=906981)
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    db.add(Payment(user_id=user.id, plan_id=plan.id, plan_period_id=period.id, amount=Decimal("250"),
                   currency="XTR", provider="telegram_stars", payment_type="gift", status=payment_status))
    await db.commit()
    result = await client.patch(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin),
                                json={"name_ru": "Изменённый тариф"})
    assert result.status_code == 409 and result.json()["detail"] == "plan_has_open_stars_reservation"
