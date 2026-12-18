from datetime import datetime, timedelta, timezone
import asyncio
from decimal import Decimal
import re

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.models import (
    GiftCode,
    InvoiceCallback,
    Notification,
    Payment,
    PaymentMethod,
    PaymentMethodOption,
    Plan,
    PlanPeriod,
    Privilege,
    User,
)
from app.models.gift import (
    GIFT_STATUS_ACTIVATED,
    GIFT_STATUS_AVAILABLE,
)
from app.services import gifts
from app.services.health import health

GIFT_CODE_RE = re.compile(r"^GIFT-[A-Z0-9]{14}$")


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _remnawave_online(monkeypatch):
    monkeypatch.setattr(health, "remnawave_online", True)


@pytest.fixture(autouse=True)
def _no_maintenance(monkeypatch):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr("app.middleware.maintenance.is_maintenance_active", _quiet)


@pytest.fixture(autouse=True)
def _no_payment_cooldown(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "payment_recreate_cooldown_seconds", 0)


@pytest.fixture
def provisioned(monkeypatch):
    calls = []

    async def _provision(*args, db=None, user=None, expire_at=None, plan=None, **kwargs):
        calls.append({"user_id": user.id, "expire_at": expire_at, "plan": plan.name if plan else None})
        user.subscription_expires_at = expire_at
        user.subscription_status = "active"
        if plan is not None:
            user.current_plan_name = plan.name
        await db.commit()
        await db.refresh(user)
        return user

    monkeypatch.setattr(
        "app.services.user.subscriptions.provision_remnawave", _provision
    )
    return calls


@pytest.fixture
def telegram_messages(monkeypatch):
    sent = []

    async def _send(telegram_id, text, reply_markup=None, disable_notification=False):
        sent.append({"telegram_id": telegram_id, "text": text})
        return True

    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _send)
    async def _quiet_send(*args, **kwargs):
        return True
    monkeypatch.setattr("app.services.notify._send", _quiet_send)
    return sent


async def _plan(
    db,
    *,
    name="PLUS",
    price=Decimal("300.00"),
    duration_days=30,
    device_limit_default=3,
    device_limit_max=10,
    addon_price=Decimal("50.00"),
    privilege_ids: list[int] | None = None,
) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name=name,
        short_name=name,
        price=price,
        duration_days=duration_days,
        plan_type="periodic",
        name_ru=name,
        name_en=name,
        device_limit_default=device_limit_default,
        device_limit_max=device_limit_max,
        device_addon_price_per_30_days=addon_price,
        privilege_ids=privilege_ids or [],
        is_active=True,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=duration_days, price=price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


def _zero_referral(user):
    user.referral_cashback_percent_override = Decimal("0")
    user.referral_bonus_min_topup_override = 0
    user.referral_referrer_bonus_override = 0
    user.referral_referred_bonus_override = 0


async def _create_gift(
    db,
    purchaser,
    plan,
    period,
    *,
    quantity=0,
    code="GIFT-ABCDEFGHIJKLMN",
    status=GIFT_STATUS_AVAILABLE,
) -> GiftCode:
    gift = GiftCode(
        code=code,
        purchaser_user_id=purchaser.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        device_addon_quantity=quantity,
        status=status,
    )
    db.add(gift)
    await db.commit()
    await db.refresh(gift)
    return gift


async def _activate(client, user, auth, code, *, confirm=False):
    return await client.post(
        "/api/me/promo/apply",
        json={"code": code, "confirm": confirm},
        headers=auth(user),
    )


async def test_failed_activation_cannot_restore_a_revoked_gift(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    buyer = await make_user()
    recipient = await make_user()
    gift = await _create_gift(db, buyer, plan, period)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift.payment_id = purchase.id
    await db.commit()

    async def failed_after_refund(session, activation, **_kwargs):
        activation.status = "failed"
        await session.commit()
        refunded = await session.get(GiftCode, gift.id)
        refunded.status = "revoked"
        await session.commit()
        return None

    monkeypatch.setattr(gifts, "complete_subscription_payment", failed_after_refund)
    result = await gifts.apply_gift_code(db, recipient, gift.code, confirm=True)
    await db.refresh(gift)
    assert result["status"] == "error"
    assert gift.status == "revoked"


@pytest.mark.parametrize("provider,order_id", [("2328pay", "order-1"), ("heleket", "tx-1"), ("heleket", None)])
async def test_gift_activation_waits_for_recorded_provider_refund_report(db, make_user, provider, order_id):
    plan, period = await _plan(db)
    buyer, recipient = await make_user(), await make_user()
    gift = await _create_gift(db, buyer, plan, period)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300"), currency="RUB", provider=provider,
                       external_id="tx-1", provider_order_id=order_id, payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift.payment_id = purchase.id
    db.add(InvoiceCallback(provider=provider, external_id="tx-1", fingerprint="a" * 64,
                           payload={"event_type": "refund_report", "order_id": "tx-1" if provider == "heleket" else "order-1"}))
    await db.commit()
    result = await gifts.apply_gift_code(db, recipient, gift.code, confirm=True)
    assert result["status"] == "error" and result["reason"] == "gift_review_required"
    await db.refresh(gift)
    assert gift.status == GIFT_STATUS_AVAILABLE


async def test_activation_waits_for_buyer_before_locking_purchase(db, make_user):
    plan, period = await _plan(db)
    buyer = await make_user()
    recipient = await make_user()
    gift = await _create_gift(db, buyer, plan, period)
    purchase = Payment(user_id=buyer.id, amount=Decimal("300"), currency="RUB", provider="balance",
                       payment_type="gift", status="completed")
    db.add(purchase)
    await db.flush()
    gift.payment_id = purchase.id
    await db.commit()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as holding, factory() as worker:
        await holding.scalar(select(User.id).where(User.id == buyer.id).with_for_update())
        worker_user = await worker.get(User, recipient.id)
        pid = await worker.scalar(text("SELECT pg_backend_pid()"))
        task = asyncio.create_task(gifts.apply_gift_code(worker, worker_user, gift.code, confirm=True))
        try:
            async def wait_until_blocked():
                async with factory() as observer:
                    while not await observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}):
                        await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_until_blocked(), timeout=5)
            original = await asyncio.wait_for(holding.scalar(select(Payment).where(
                Payment.id == purchase.id).with_for_update()), timeout=5)
            original.status = "refunded"
            await holding.commit()
            result = await asyncio.wait_for(task, timeout=5)
            assert result["reason"] == "revoked"
        finally:
            await holding.rollback()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_gift_activation_rejects_recipient_merged_after_authentication(db, make_user):
    plan, period = await _plan(db)
    buyer, recipient, canonical = await make_user(), await make_user(), await make_user()
    gift = await _create_gift(db, buyer, plan, period)
    recipient.merged_into_user_id = canonical.id
    await db.commit()
    result = await gifts.apply_gift_code(db, recipient, gift.code, confirm=True)
    assert result["status"] == "error" and result["reason"] == "gift_activation_failed"
    await db.refresh(gift)
    assert gift.status == GIFT_STATUS_AVAILABLE


async def test_gift_activation_retries_when_plan_is_being_edited(db, make_user):
    plan, period = await _plan(db)
    buyer, recipient = await make_user(), await make_user()
    gift = await _create_gift(db, buyer, plan, period)
    plan_id, code = plan.id, gift.code
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as holding:
        await holding.scalar(select(Plan.id).where(Plan.id == plan_id).with_for_update())
        with pytest.raises(HTTPException) as error:
            await asyncio.wait_for(gifts.apply_gift_code(db, recipient, code, confirm=True), timeout=5)
        assert error.value.status_code == 409 and error.value.detail == "account_changed_retry"
        await holding.rollback()


async def test_invoice_reservation_retries_when_plan_is_being_edited(db, make_user):
    from app.services.payment_invoice import _reserve_plan_invoice

    plan, period = await _plan(db)
    buyer = await make_user()
    plan_id, period_id, buyer_id = plan.id, period.id, buyer.id
    payment = Payment(user_id=buyer_id, plan_id=plan_id, plan_period_id=period_id,
                      amount=Decimal("300"), currency="RUB", provider="heleket",
                      payment_type="subscription")
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as holding:
        await holding.scalar(select(Plan.id).where(Plan.id == plan_id).with_for_update())
        with pytest.raises(HTTPException) as error:
            await asyncio.wait_for(_reserve_plan_invoice(db, payment, "order-1"), timeout=5)
        assert error.value.status_code == 409 and error.value.detail == "account_changed_retry"
        await holding.rollback()


async def test_purchase_rejects_plan_renamed_after_its_quote(db, make_user):
    from app.services.plan_purchase_lock import lock_purchase_terms

    plan, period = await _plan(db)
    plan_id = plan.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as concurrent:
        await concurrent.execute(update(Plan).where(Plan.id == plan_id).values(name="renamed", name_en="renamed"))
        await concurrent.commit()
    with pytest.raises(HTTPException) as error:
        await lock_purchase_terms(db, plan, period)
    assert error.value.status_code == 409 and error.value.detail == "plan_terms_changed"


async def test_gift_long_merge_chain_does_not_bind_self_as_referrer(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    users = [await make_user() for _ in range(7)]
    for previous, following in zip(users, users[1:]):
        previous.merged_into_user_id = following.id
    await db.commit()
    recipient = users[-1]
    gift = await _create_gift(db, users[0], plan, period)

    async def fail_activation(session, payment, **_kwargs):
        payment.status = "failed"
        await session.commit()
        return None

    monkeypatch.setattr(gifts, "complete_subscription_payment", fail_activation)
    result = await gifts.apply_gift_code(db, recipient, gift.code, confirm=True)
    assert result["status"] == "error"
    await db.refresh(recipient)
    assert recipient.referred_by_id is None


async def test_gift_does_not_create_referral_cycle(db, make_user, monkeypatch):
    plan, period = await _plan(db)
    buyer, recipient = await make_user(), await make_user()
    buyer.referred_by_id = recipient.id
    await db.commit()
    gift = await _create_gift(db, buyer, plan, period)

    async def fail_activation(session, payment, **_kwargs):
        payment.status = "failed"
        await session.commit()
        return None

    monkeypatch.setattr(gifts, "complete_subscription_payment", fail_activation)
    await gifts.apply_gift_code(db, recipient, gift.code, confirm=True)
    await db.refresh(recipient)
    assert recipient.referred_by_id is None


async def test_shortfall_without_original_period_keeps_topup_on_balance(db, make_user):
    from app.services.user.payments import _attempt_pending_purchase_from_balance

    plan, _ = await _plan(db)
    buyer = await make_user(balance=Decimal("300"))
    payment = Payment(user_id=buyer.id, amount=Decimal("300"), currency="RUB", provider="platega",
                      payment_type="balance", status="completed", pending_purchase_plan_id=plan.id,
                      pending_purchase_period_id=None)
    db.add(payment)
    await db.commit()
    await _attempt_pending_purchase_from_balance(db, buyer, payment)
    await db.refresh(buyer)
    await db.refresh(payment)
    assert buyer.balance == Decimal("300") and payment.pending_purchase_result_payment_id is None


async def test_gift_preserves_paid_days_and_devices_when_disabled_period_is_replaced(
    db, client, make_user, cabinet_auth, monkeypatch, provisioned, telegram_messages,
):
    plan, period = await _plan(db, duration_days=30, device_limit_max=10)
    buyer = await make_user(telegram_id=940000091)
    recipient = await make_user(telegram_id=940000092)
    admin = await make_user(telegram_id=940000093)
    gift = await _create_gift(db, buyer, plan, period, quantity=2)
    gift.purchased_duration_days = 30
    await db.commit()
    monkeypatch.setattr(settings, "owner_id", str(admin.telegram_id))
    response = await client.patch(f"/api/admin/plans/{plan.id}", headers=cabinet_auth(admin), json={
        "is_active": False, "device_limit_max": 3, "traffic_limit_bytes": 123456,
        "periods": [{"duration_days": 60, "price": "400.00"}],
    })
    assert response.status_code == 200, response.text
    await db.refresh(gift)
    assert gift.status == GIFT_STATUS_AVAILABLE and gift.plan_period_id is None
    assert gift.purchased_duration_days == 30
    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    assert response.json()["change"]["duration_days"] == 30
    assert response.json()["change"]["device_addon_quantity"] == 2
    await db.refresh(recipient)
    assert recipient.device_addon_count == 2 and recipient.current_plan_name == plan.name
    assert provisioned[-1]["plan"] == plan.name


# ─── Pricing and checkout ────────────────────────────────────────────────────

async def test_gift_quote_applies_buyer_discount_without_switch_surcharges(
    db, make_user
):
    old_plan, _ = await _plan(db, name="BASE", price=Decimal("200.00"))
    plan, period = await _plan(db, name="PLUS")
    expiry = datetime.now(timezone.utc) + timedelta(days=10)
    user = await make_user(
        telegram_id=940000001,
        subscription_status="active",
        current_plan_name=old_plan.name,
        subscription_expires_at=expiry,
        device_addon_count=2,
        device_addon_expires_at=expiry,
        active_discount_percent=20,
        active_discount_plan_id=plan.id,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        active_discount_promo_code="PERSONAL",
    )

    quote = await gifts.quote_gift_purchase(db, user, plan, period, 1)

    assert quote.mode == "gift"
    assert quote.plan_price == Decimal("240")
    assert quote.discount_percent == 20
    assert quote.discount_code == "PERSONAL"
    assert quote.explicit_addon_price == Decimal("50.10")
    assert quote.auto_renew_addon_price == Decimal("0")
    assert quote.switch_addon_surcharge == Decimal("0")
    assert quote.total == Decimal("290.10")
    assert quote.resulting_device_addon_count == 1


async def _privilege_plan(db, *, name="VIP") -> tuple[Privilege, Plan, PlanPeriod]:
    privilege = Privilege(name=f"{name} privilege", is_default=False)
    db.add(privilege)
    await db.commit()
    await db.refresh(privilege)
    plan, period = await _plan(db, name=name, privilege_ids=[privilege.id])
    return privilege, plan, period


async def test_gift_quote_rejects_privilege_plan_even_for_member(db, make_user):
    privilege, plan, period = await _privilege_plan(db)
    member = await make_user(telegram_id=940000080, privilege_id=privilege.id)

    quote = await gifts.quote_gift_purchase(db, member, plan, period, 0)

    assert quote.error_code == "gift_plan_not_public"
    assert quote.total == Decimal("0")


async def test_archived_plan_gift_is_rejected_even_for_its_owner(
    db, client, make_user, cabinet_auth
):
    plan, period = await _plan(db, name="ARCHIVED-GIFT")
    plan.is_archived = True
    await db.commit()
    owner = await make_user(
        telegram_id=940000082,
        current_plan_name=plan.name,
        subscription_status="expired",
        subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        balance=Decimal("1000.00"),
    )

    quote = await gifts.quote_gift_purchase(db, owner, plan, period, 0)
    cabinet_quote = await client.post(
        "/api/me/subscription/quote",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": True},
        headers=cabinet_auth(owner),
    )
    purchase = await client.post(
        "/api/me/subscription/purchase/balance",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": True},
        headers=cabinet_auth(owner),
    )

    assert quote.error_code == "gift_plan_not_public"
    assert cabinet_quote.status_code == 400, cabinet_quote.text
    assert cabinet_quote.json()["detail"] == "gift_plan_not_public"
    assert purchase.status_code == 400, purchase.text
    assert purchase.json()["detail"] == "gift_plan_not_public"
    await db.refresh(owner)
    assert owner.balance == Decimal("1000.00")

    self_quote = await client.post(
        "/api/me/subscription/quote",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": False},
        headers=cabinet_auth(owner),
    )
    assert self_quote.status_code == 200, self_quote.text


async def test_privilege_plan_gift_is_rejected_on_quote_and_balance_purchase(
    db, client, make_user, cabinet_auth, internal_auth
):
    privilege, plan, period = await _privilege_plan(db)
    member = await make_user(
        telegram_id=940000081, privilege_id=privilege.id, balance=Decimal("1000.00")
    )

    cabinet_quote = await client.post(
        "/api/me/subscription/quote",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": True},
        headers=cabinet_auth(member),
    )
    bot_quote = await client.post(
        "/api/payments/subscription/quote",
        json={
            "telegram_id": member.telegram_id,
            "plan_id": plan.id,
            "period_id": period.id,
            "is_gift": True,
        },
        headers=internal_auth,
    )
    purchase = await client.post(
        "/api/me/subscription/purchase/balance",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": True},
        headers=cabinet_auth(member),
    )

    assert cabinet_quote.status_code == 400, cabinet_quote.text
    assert cabinet_quote.json()["detail"] == "gift_plan_not_public"
    assert bot_quote.status_code == 400, bot_quote.text
    assert bot_quote.json()["detail"] == "gift_plan_not_public"
    assert purchase.status_code == 400, purchase.text
    assert purchase.json()["detail"] == "gift_plan_not_public"
    assert (await db.execute(select(Payment))).scalars().all() == []
    assert (await db.execute(select(GiftCode))).scalars().all() == []
    await db.refresh(member)
    assert member.balance == Decimal("1000.00")

    self_quote = await client.post(
        "/api/me/subscription/quote",
        json={"plan_id": plan.id, "period_id": period.id, "is_gift": False},
        headers=cabinet_auth(member),
    )
    assert self_quote.status_code == 200, self_quote.text
    assert self_quote.json()["mode"] == "fresh"


async def test_privilege_plan_gift_is_rejected_on_every_purchase_route(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch
):
    from types import SimpleNamespace

    privilege, plan, period = await _privilege_plan(db)
    member = await make_user(
        telegram_id=940000083, privilege_id=privilege.id, balance=Decimal("1000.00")
    )

    async def _provider_enabled(*args, **kwargs):
        return None

    async def _method(*args, **kwargs):
        return SimpleNamespace(markup_percent=Decimal("0"))

    for module in (
        "app.api.v1.me_anore",
        "app.api.v1.me_cispay",
        "app.api.v1.me_2328pay",
        "app.api.v1.payments_anore",
        "app.api.v1.payments_cispay",
        "app.api.v1.payments_2328pay",
        "app.api.v1.me_payments",
    ):
        monkeypatch.setattr(f"{module}.require_provider_enabled", _provider_enabled)
    for name in ("require_anore_method", "require_cispay_method", "require_2328pay_method"):
        monkeypatch.setattr(f"app.services.user.checkout.{name}", _method)

    requests = [
        (
            "/api/me/subscription/purchase/anore",
            {"plan_id": plan.id, "period_id": period.id, "payment_method": "sbp", "is_gift": True},
            cabinet_auth(member),
        ),
        (
            "/api/me/subscription/purchase/cispay",
            {"plan_id": plan.id, "period_id": period.id, "payment_method": "sbp", "is_gift": True},
            cabinet_auth(member),
        ),
        (
            "/api/me/subscription/purchase/2328pay",
            {"plan_id": plan.id, "period_id": period.id, "is_gift": True},
            cabinet_auth(member),
        ),
        (
            "/api/payments/anore/create",
            {
                "telegram_id": member.telegram_id, "plan_id": plan.id,
                "period_id": period.id, "payment_method": "sbp", "is_gift": True,
            },
            internal_auth,
        ),
        (
            "/api/payments/cispay/create",
            {
                "telegram_id": member.telegram_id, "plan_id": plan.id,
                "period_id": period.id, "payment_method": "sbp", "is_gift": True,
            },
            internal_auth,
        ),
        (
            "/api/payments/2328pay/create",
            {
                "telegram_id": member.telegram_id, "plan_id": plan.id,
                "period_id": period.id, "is_gift": True,
            },
            internal_auth,
        ),
        (
            "/api/me/subscription/purchase/topup-shortfall",
            {
                "plan_id": plan.id, "period_id": period.id, "payment_provider": "anore",
                "payment_method": "sbp", "is_gift": True,
            },
            cabinet_auth(member),
        ),
        (
            "/api/payments/stars/activate",
            {
                "telegram_id": member.telegram_id, "plan_id": plan.id,
                "period_id": period.id, "telegram_charge_id": "gift-stars-privilege",
                "stars_amount": 100, "quoted_total_rub": "300.00", "is_gift": True,
            },
            internal_auth,
        ),
    ]
    for path, payload, headers in requests:
        response = await client.post(path, json=payload, headers=headers)
        if path == "/api/payments/stars/activate":
            # This route receives an already charged Telegram payment.
            assert response.status_code == 409 and response.json()["detail"] == "gift_refunded_to_balance"
        else:
            assert response.status_code == 400, (path, response.text)
            assert response.json()["detail"] == "gift_plan_not_public", (path, response.text)

    payments = (await db.execute(select(Payment))).scalars().all()
    assert len(payments) == 2 and {p.provider for p in payments} == {"telegram_stars", "stars_refund"}
    assert (await db.execute(select(GiftCode))).scalars().all() == []
    await db.refresh(member)
    assert member.balance == Decimal("1300.00")


async def test_existing_gift_for_privilege_plan_still_activates(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    privilege, plan, period = await _privilege_plan(db)
    purchaser = await make_user(telegram_id=940000084)
    recipient = await make_user(telegram_id=940000085, privilege_id=privilege.id)
    gift = await _create_gift(db, purchaser, plan, period)

    response = await _activate(client, recipient, cabinet_auth, gift.code)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "success"
    await db.refresh(recipient)
    assert recipient.current_plan_name == plan.name


async def test_pending_shortfall_gift_skips_a_restricted_plan(db, make_user):
    from app.services import user_service

    privilege, plan, period = await _privilege_plan(db)
    buyer = await make_user(
        telegram_id=940000082, privilege_id=privilege.id, balance=Decimal("0.00")
    )
    _zero_referral(buyer)
    await db.commit()
    topup = Payment(
        user_id=buyer.id,
        amount=Decimal("300.00"),
        currency="RUB",
        provider="platega",
        status="pending",
        payment_type="balance",
        payment_method="sbp",
        pending_purchase_plan_id=plan.id,
        pending_purchase_period_id=period.id,
        pending_purchase_is_gift=True,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated = await user_service.complete_balance_payment(db, topup, "webhook")

    assert updated is not None
    await db.refresh(updated)
    assert updated.balance == Decimal("300.00")
    assert (await db.execute(select(GiftCode))).scalars().all() == []
    assert (await db.execute(
        select(Payment).where(Payment.payment_type == "gift")
    )).scalars().all() == []


async def test_balance_gift_wiring_creates_code_site_and_telegram_notifications(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    buyer = await make_user(
        telegram_id=940000002,
        balance=Decimal("1000.00"),
        active_discount_percent=25,
        active_discount_plan_id=plan.id,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        active_discount_promo_code="PERSONAL",
    )
    _zero_referral(buyer)
    await db.commit()

    response = await client.post(
        "/api/me/subscription/purchase/balance",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "device_addon_quantity": 1,
            "is_gift": True,
        },
        headers=cabinet_auth(buyer),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["subscription_expires_at"] is None
    assert GIFT_CODE_RE.match(body["gift_code"]), body

    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.payment_type == "gift"
    assert payment.provider == "balance"
    assert payment.status == "completed"
    assert payment.amount == Decimal("275.10")
    assert payment.promo_code == "PERSONAL"

    gift = (await db.execute(select(GiftCode))).scalars().one()
    assert gift.code == body["gift_code"]
    assert gift.purchaser_user_id == buyer.id
    assert gift.plan_id == plan.id
    assert gift.plan_period_id == period.id
    assert gift.device_addon_quantity == 1
    assert gift.status == GIFT_STATUS_AVAILABLE

    await db.refresh(buyer)
    assert buyer.balance == Decimal("724.90")
    assert buyer.active_discount_percent is None
    assert provisioned == []

    notification = (await db.execute(select(Notification))).scalars().one()
    assert notification.type == "gift_purchased"
    assert gift.code in notification.message
    assert any(gift.code in message["text"] for message in telegram_messages)


async def test_shortfall_topup_auto_purchases_a_gift(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    from app.services import payment_disputes, user_service

    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=940000004, balance=Decimal("200.00"))
    _zero_referral(buyer)
    await db.commit()
    topup = Payment(
        user_id=buyer.id,
        amount=Decimal("200.00"),
        currency="RUB",
        provider="platega",
        status="pending",
        payment_type="balance",
        payment_method="sbp",
        pending_purchase_plan_id=plan.id,
        pending_purchase_period_id=period.id,
        pending_purchase_is_gift=True,
        pending_purchase_device_addon_quantity=1,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated = await user_service.complete_balance_payment(db, topup, "webhook")

    assert updated is not None
    gift = (await db.execute(select(GiftCode))).scalars().one()
    assert GIFT_CODE_RE.match(gift.code)
    assert gift.device_addon_quantity == 1
    await db.refresh(buyer)
    assert buyer.balance == Decimal("49.90")
    assert buyer.subscription_expires_at is None
    gift_payment = (await db.execute(
        select(Payment).where(Payment.payment_type == "gift")
    )).scalars().one()
    assert gift_payment.provider == "balance"
    assert gift_payment.amount == Decimal("350.10")
    assert provisioned == []
    await db.refresh(topup)
    assert topup.pending_purchase_result_payment_id == gift_payment.id

    await payment_disputes._reverse_chargeback(db, topup)
    await db.refresh(gift)
    assert gift.status == "revoked"

    recipient = await make_user(telegram_id=940000012)
    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.status_code == 200
    assert response.json()["status"] == "ineligible"
    assert response.json()["reason"] == "revoked"
    await db.refresh(recipient)
    assert recipient.subscription_expires_at is None


async def test_bot_balance_purchase_grants_selected_device_addons(
    db, client, make_user, internal_auth, provisioned
):
    plan, period = await _plan(db)
    user = await make_user(telegram_id=940000005, balance=Decimal("1000.00"))

    response = await client.post(
        "/api/payments/balance/purchase",
        json={
            "telegram_id": user.telegram_id,
            "plan_id": plan.id,
            "period_id": period.id,
            "device_addon_quantity": 1,
        },
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.payment_type == "subscription"
    assert payment.amount == Decimal("350.10")
    assert payment.device_addon_quantity == 1
    assert payment.device_addon_target == 1
    await db.refresh(user)
    assert user.device_addon_count == 1


async def test_personal_discount_cannot_be_reused_by_two_gift_payments(
    db, make_user, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    buyer = await make_user(
        telegram_id=940000006,
        balance=Decimal("1000.00"),
        active_discount_percent=50,
        active_discount_plan_id=plan.id,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        active_discount_promo_code="PERSONAL",
    )
    _zero_referral(buyer)
    await db.commit()
    payments = []
    for _ in range(2):
        payment = Payment(
            user_id=buyer.id,
            plan_id=plan.id,
            plan_period_id=period.id,
            amount=Decimal("150.00"),
            currency="RUB",
            provider="heleket",
            status="pending",
            payment_type="gift",
            payment_method="crypto",
            promo_code="PERSONAL",
        )
        db.add(payment)
        payments.append(payment)
    await db.commit()
    for payment in payments:
        await db.refresh(payment)

    first_user, first_gift = await gifts.complete_gift_payment(
        db, payments[0], "webhook"
    )
    second_user, second_gift = await gifts.complete_gift_payment(
        db, payments[1], "webhook"
    )

    assert first_user is not None
    assert first_gift is not None
    assert second_user is None
    assert second_gift is None
    await db.refresh(payments[0])
    await db.refresh(payments[1])
    assert payments[0].status == "completed"
    assert payments[1].status == "reconciliation"
    assert len((await db.execute(select(GiftCode))).scalars().all()) == 1
    await db.refresh(buyer)
    assert buyer.active_discount_promo_code is None


async def test_refund_revokes_unactivated_gift_and_blocks_activation(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    from app.services import payment_disputes

    plan, period = await _plan(db)
    buyer = await make_user(
        telegram_id=940000007, balance=Decimal("1000.00")
    )
    _zero_referral(buyer)
    await db.commit()
    payment = Payment(
        user_id=buyer.id,
        plan_id=plan.id,
        plan_period_id=period.id,
        amount=Decimal("350.10"),
        currency="RUB",
        provider="heleket",
        status="pending",
        payment_type="gift",
        payment_method="crypto",
        device_addon_quantity=1,
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    _, gift = await gifts.complete_gift_payment(db, payment, "webhook")
    assert gift is not None

    await payment_disputes._reverse_chargeback(db, payment)

    await db.refresh(payment)
    await db.refresh(gift)
    assert payment.status == "refunded"
    assert gift.status == "revoked"

    recipient = await make_user(telegram_id=940000008)
    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.status_code == 200
    assert response.json()["status"] == "ineligible"
    assert response.json()["reason"] == "revoked"
    await db.refresh(recipient)
    assert recipient.subscription_expires_at is None


async def test_bot_quote_for_nonperiodic_plan_reports_discount_details(
    db, client, make_user, internal_auth
):
    plan = Plan(
        name="LEGACY",
        short_name="LEGACY",
        price=Decimal("300.00"),
        duration_days=30,
        plan_type="one_time",
        name_ru="LEGACY",
        name_en="LEGACY",
        device_limit_default=3,
        is_active=True,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    user = await make_user(
        telegram_id=940000009,
        active_discount_percent=20,
        active_discount_plan_id=plan.id,
        active_discount_expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        active_discount_promo_code="PERSONAL",
    )
    _zero_referral(user)
    await db.commit()

    response = await client.post(
        "/api/payments/subscription/quote",
        json={"telegram_id": user.telegram_id, "plan_id": plan.id},
        headers=internal_auth,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "fresh"
    assert Decimal(body["plan_price"]) == Decimal("240")
    assert body["discount_percent"] == 20
    assert Decimal(body["discount_amount"]) == Decimal("60")
    assert Decimal(body["total"]) == Decimal("240")


async def test_stars_gift_activation_issues_code(
    db, client, make_user, internal_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=940000013)
    _zero_referral(buyer)
    db.add(PaymentMethod(provider="stars", method_key="stars", display_name_ru="Stars", display_name_en="Stars",
                         enabled=True, scope="both", rate_to_rub=Decimal("1.0")))
    await db.commit()
    reserve = await client.post("/api/payments/stars/reserve", headers=internal_auth, json={
        "request_id": "ddc538f4-4d7a-4a05-87db-660416a405dc", "telegram_id": buyer.telegram_id,
        "payment_type": "gift", "plan_id": plan.id, "period_id": period.id, "device_addon_quantity": 1,
    })
    assert reserve.status_code == 200, reserve.text
    reserved = reserve.json()
    pre = await client.post("/api/payments/stars/pre-checkout", headers=internal_auth, json={
        "reservation_id": reserved["reservation_id"], "telegram_id": buyer.telegram_id,
        "stars_amount": reserved["stars_amount"], "pre_checkout_id": "gift-checkout",
    })
    assert pre.status_code == 200, pre.text
    response = await client.post("/api/payments/stars/settle", headers=internal_auth, json={
        "reservation_id": reserved["reservation_id"], "telegram_id": buyer.telegram_id,
        "stars_amount": reserved["stars_amount"], "telegram_charge_id": "gift-stars-charge-1",
    })
    assert response.status_code == 200 and response.json()["status"] == "completed", response.text
    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.payment_type == "gift"
    assert payment.provider == "telegram_stars"
    assert payment.device_addon_quantity == 1
    gift = (await db.execute(select(GiftCode))).scalars().one()
    assert GIFT_CODE_RE.match(gift.code)
    assert gift.device_addon_quantity == 1
    await db.refresh(buyer)
    assert buyer.subscription_expires_at is None
    assert provisioned == []


async def test_heleket_gift_invoice_is_gift_payment_and_completion_issues_code(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages, monkeypatch
):
    from app.services import heleket as heleket_svc

    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=940000003, balance=Decimal("0.00"))
    _zero_referral(buyer)
    method = PaymentMethod(
        provider="heleket",
        method_key="crypto",
        display_name_ru="Крипто",
        display_name_en="Crypto",
        enabled=True,
        scope="both",
        priority=30,
        min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add(PaymentMethodOption(
        payment_method_id=method.id,
        option_key="USDT",
        display_name="USDT",
        enabled=True,
        min_amount_rub=100,
        markup_percent=Decimal("2.50"),
    ))
    await db.commit()

    async def _create_invoice(**kwargs):
        return {
            "url": "https://pay.heleket.test/invoice/gift",
            "uuid": "hel-gift-uuid",
            "qr_data": "qr",
            "display_amount": 3.21,
            "markup_percent": 2.5,
        }

    monkeypatch.setattr(heleket_svc, "create_invoice", _create_invoice)

    response = await client.post(
        "/api/me/subscription/purchase/heleket",
        json={
            "plan_id": plan.id,
            "period_id": period.id,
            "device_addon_quantity": 1,
            "is_gift": True,
        },
        headers=cabinet_auth(buyer),
    )

    assert response.status_code == 200, response.text
    payment = (await db.execute(select(Payment))).scalars().one()
    assert payment.payment_type == "gift"
    assert payment.provider == "heleket"
    assert payment.status == "pending"
    assert payment.amount == Decimal("350.10")
    assert payment.device_addon_quantity == 1

    completed, issued_gift = await gifts.complete_gift_payment(db, payment, "webhook")
    assert completed is not None
    assert issued_gift is not None
    gift = (await db.execute(select(GiftCode))).scalars().one()
    assert GIFT_CODE_RE.match(gift.code)
    assert gift.payment_id == payment.id
    assert provisioned == []
    await db.refresh(buyer)
    assert buyer.subscription_expires_at is None


# ─── Activation and confirmation ─────────────────────────────────────────────

async def test_gift_activation_without_plan_is_immediate_and_binds_referral(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000010)
    recipient = await make_user(telegram_id=940000011)
    gift = await _create_gift(db, purchaser, plan, period, quantity=1)

    response = await _activate(client, recipient, cabinet_auth, gift.code)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "success"
    assert body["promo_type"] == "gift"
    assert body["change"]["mode"] == "fresh"
    assert body["change"]["converted_days"] == 0
    assert body["gift"]["device_addon_quantity"] == 1

    await db.refresh(recipient)
    await db.refresh(gift)
    assert recipient.subscription_status == "active"
    assert recipient.current_plan_name == plan.name
    assert recipient.current_plan_period_id == period.id
    assert recipient.referred_by_id == purchaser.id
    assert recipient.was_referred is True
    assert gift.status == GIFT_STATUS_ACTIVATED
    assert gift.activated_by_user_id == recipient.id
    assert gift.activation_payment_id is not None
    assert len(provisioned) == 1

    activation_payment = await db.get(Payment, gift.activation_payment_id)
    assert activation_payment.payment_type == "subscription"
    assert activation_payment.provider == "gift"
    assert activation_payment.amount == Decimal("0.00")
    assert activation_payment.status == "completed"

    notification = (await db.execute(
        select(Notification).where(Notification.type == "gift_activated")
    )).scalars().one()
    assert recipient.current_plan_name in notification.message
    assert any("Подарок активирован" in message["text"] for message in telegram_messages)


async def test_gift_activation_with_active_plan_requires_confirmation_then_switches(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    old_plan, _ = await _plan(db, name="BASE", price=Decimal("200.00"))
    plan, period = await _plan(db, name="PLUS")
    purchaser = await make_user(telegram_id=940000020)
    expires_at = datetime.now(timezone.utc) + timedelta(days=10)
    recipient = await make_user(
        telegram_id=940000021,
        subscription_status="active",
        current_plan_name=old_plan.name,
        subscription_expires_at=expires_at,
        device_addon_count=1,
        device_addon_expires_at=expires_at,
    )
    gift = await _create_gift(db, purchaser, plan, period, quantity=2)

    preview = await _activate(client, recipient, cabinet_auth, gift.code)
    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["status"] == "confirmation_required"
    assert preview_body["change"]["mode"] == "switch"
    assert preview_body["change"]["current_plan_name"] == old_plan.name
    assert preview_body["change"]["new_plan_name"] == plan.name
    assert preview_body["change"]["resulting_device_addon_count"] == 3
    assert preview_body["change"]["converted_days"] >= 5

    await db.refresh(recipient)
    await db.refresh(gift)
    assert recipient.current_plan_name == old_plan.name
    assert recipient.subscription_expires_at == expires_at
    assert gift.status == GIFT_STATUS_AVAILABLE
    assert gift.activated_by_user_id is None

    confirmed = await _activate(
        client, recipient, cabinet_auth, gift.code, confirm=True
    )
    assert confirmed.status_code == 200, confirmed.text
    confirmed_body = confirmed.json()
    assert confirmed_body["status"] == "success"
    assert confirmed_body["change"]["mode"] == "switch"
    assert confirmed_body["change"]["resulting_device_addon_count"] == 3

    await db.refresh(recipient)
    await db.refresh(gift)
    assert recipient.subscription_status == "active"
    assert recipient.current_plan_name == plan.name
    assert recipient.device_addon_count == 3
    assert gift.status == GIFT_STATUS_ACTIVATED

    converted = preview_body["change"]["converted_days"]
    expected = datetime.now(timezone.utc) + timedelta(days=30 + converted)
    assert abs((recipient.subscription_expires_at - expected).total_seconds()) < 120


async def test_gift_code_is_idempotent_for_the_same_user_and_single_use_for_others(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000030)
    recipient = await make_user(telegram_id=940000031)
    other = await make_user(telegram_id=940000032)
    gift = await _create_gift(db, purchaser, plan, period)

    first = await _activate(client, recipient, cabinet_auth, gift.code)
    assert first.json()["status"] == "success"

    second = await _activate(client, recipient, cabinet_auth, gift.code)
    assert second.status_code == 200
    assert second.json()["status"] == "success"
    assert second.json()["change"]["mode"] == "already_activated"

    third = await _activate(client, other, cabinet_auth, gift.code)
    assert third.status_code == 200
    assert third.json()["status"] == "ineligible"
    assert third.json()["reason"] == "already_used"

    await db.refresh(other)
    assert other.current_plan_name is None


async def test_existing_referral_is_preserved_on_gift_activation(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000040)
    existing_referrer = await make_user(telegram_id=940000041)
    recipient = await make_user(
        telegram_id=940000042,
        referred_by_id=existing_referrer.id,
        was_referred=True,
    )
    gift = await _create_gift(db, purchaser, plan, period)

    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.json()["status"] == "success"

    await db.refresh(recipient)
    assert recipient.referred_by_id == existing_referrer.id


async def test_gift_activation_binds_unbound_recipient_even_after_first_topup(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000050)
    recipient = await make_user(
        telegram_id=940000051,
        first_topup_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(Payment(
        user_id=recipient.id,
        amount=Decimal("500.00"),
        currency="RUB",
        provider="heleket",
        status="completed",
        payment_type="subscription",
        payment_method="crypto",
        completed_at=datetime.now(timezone.utc) - timedelta(days=1),
    ))
    await db.commit()
    gift = await _create_gift(db, purchaser, plan, period)

    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.json()["status"] == "success"

    await db.refresh(recipient)
    assert recipient.referred_by_id == purchaser.id
    assert recipient.was_referred is True


async def test_gift_activation_with_unavailable_plan_keeps_code_usable(
    db, client, make_user, cabinet_auth, telegram_messages, monkeypatch
):
    from app.services import remnawave

    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000070)
    recipient = await make_user(telegram_id=940000071)
    gift = await _create_gift(db, purchaser, plan, period)
    monkeypatch.setattr("app.services.user.provisioning.AsyncSessionFactory",
                        async_sessionmaker(db.bind, expire_on_commit=False))

    async def _squad_missing(*args, **kwargs):
        raise remnawave.RemnawaveSquadNotFound("squad missing")

    monkeypatch.setattr(
        "app.services.user.subscriptions.provision_remnawave", _squad_missing
    )

    response = await _activate(client, recipient, cabinet_auth, gift.code)

    assert response.status_code == 503
    assert response.json()["detail"] == "plan_unavailable"
    await db.refresh(gift)
    assert gift.status == GIFT_STATUS_AVAILABLE
    assert gift.activated_by_user_id is None
    assert gift.activation_payment_id is None
    await db.refresh(recipient)
    assert recipient.subscription_expires_at is None
    assert recipient.referred_by_id is None and recipient.was_referred is False


async def test_existing_profile_missing_squad_does_not_consume_gift(
    db, client, make_user, cabinet_auth, telegram_messages, monkeypatch
):
    from app.services import remnawave

    plan, period = await _plan(db)
    purchaser = await make_user(telegram_id=940000074)
    recipient = await make_user(telegram_id=940000075)
    recipient.remnawave_numeric_id = 12345
    await db.commit()
    gift = await _create_gift(db, purchaser, plan, period)

    async def _squad_missing(*args, **kwargs):
        raise remnawave.RemnawaveSquadNotFound("squad missing")

    async def _disable(*args, **kwargs):
        pass

    monkeypatch.setattr(remnawave, "update_user", _squad_missing)
    monkeypatch.setattr("app.services.user.provisioning._auto_disable_plan_for_squad_failure", _disable)
    response = await _activate(client, recipient, cabinet_auth, gift.code)

    assert response.status_code == 503
    assert response.json()["detail"] == "plan_unavailable"
    await db.refresh(gift)
    await db.refresh(recipient)
    assert gift.status == GIFT_STATUS_AVAILABLE
    assert gift.activation_payment_id is None
    assert recipient.subscription_expires_at is None


async def test_missing_squad_does_not_deadlock_plan_auto_disable(db, make_user, monkeypatch):
    from app.services import remnawave

    plan, period = await _plan(db)
    buyer, recipient = await make_user(), await make_user(remnawave_numeric_id=12345)
    gift = await _create_gift(db, buyer, plan, period)
    plan_id, gift_id, code = plan.id, gift.id, gift.code
    monkeypatch.setattr("app.services.user.provisioning.AsyncSessionFactory",
                        async_sessionmaker(db.bind, expire_on_commit=False))

    async def missing_squad(*_args, **_kwargs):
        raise remnawave.RemnawaveSquadNotFound("squad missing")

    monkeypatch.setattr(remnawave, "update_user", missing_squad)
    result = await asyncio.wait_for(gifts.apply_gift_code(db, recipient, code, confirm=True), timeout=5)
    assert result["status"] == "error" and result["reason"] == "plan_unavailable"
    await db.rollback()
    plan = await db.get(Plan, plan_id)
    gift = await db.get(GiftCode, gift_id)
    assert not plan.is_active and gift.status == GIFT_STATUS_AVAILABLE


async def test_squad_failure_does_not_disable_plan_fixed_by_admin(db, monkeypatch):
    from types import SimpleNamespace
    from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

    plan, _ = await _plan(db)
    plan_id = plan.id
    snapshot = SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                               squad_ids=list(plan.squad_ids or []))
    plan.config_revision += 1
    await db.commit()
    monkeypatch.setattr("app.services.user.provisioning.AsyncSessionFactory",
                        async_sessionmaker(db.bind, expire_on_commit=False))
    await _auto_disable_plan_for_squad_failure(snapshot, attempts=3)
    await db.refresh(plan)
    assert plan.id == plan_id and plan.is_active


async def test_gifted_subscription_is_frozen_if_recipient_has_negative_balance(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages, monkeypatch
):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.tasks import balance_hold_sweep

    plan, period = await _plan(db)
    buyer = await make_user(telegram_id=940000076)
    recipient = await make_user(telegram_id=940000077, balance=Decimal("-1.00"))
    gift = await _create_gift(db, buyer, plan, period)
    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.status_code == 200

    monkeypatch.setattr(balance_hold_sweep, "AsyncSessionFactory", async_sessionmaker(db.bind, expire_on_commit=False))
    await balance_hold_sweep.sweep_balance_holds()
    await db.refresh(recipient)
    assert recipient.subscription_status == "inactive"
    assert recipient.subscription_frozen_seconds > 29 * 86400
    assert recipient.subscription_expires_at is None


async def test_gift_activation_keeps_all_purchased_addons_after_limit_reduction(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(
        db, device_limit_default=3, device_limit_max=5, addon_price=Decimal("50.00")
    )
    purchaser = await make_user(telegram_id=940000062)
    recipient = await make_user(telegram_id=940000063)
    gift = await _create_gift(db, purchaser, plan, period, quantity=25)

    response = await _activate(client, recipient, cabinet_auth, gift.code)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "success"
    assert body["change"]["device_addon_quantity"] == 25
    assert body["change"]["resulting_device_addon_count"] == 25

    await db.refresh(recipient)
    assert recipient.device_addon_count == 25


async def test_gift_activation_adds_purchased_devices_even_if_plan_limit_was_lowered(
    db, client, make_user, cabinet_auth, provisioned, telegram_messages
):
    plan, period = await _plan(
        db, device_limit_default=3, device_limit_max=4, addon_price=Decimal("50.00")
    )
    purchaser = await make_user(telegram_id=940000060)
    expiry = datetime.now(timezone.utc) + timedelta(days=10)
    recipient = await make_user(
        telegram_id=940000061,
        subscription_status="active",
        current_plan_name=plan.name,
        subscription_expires_at=expiry,
        device_addon_count=1,
        device_addon_expires_at=expiry,
    )
    gift = await _create_gift(db, purchaser, plan, period, quantity=3)

    response = await _activate(
        client, recipient, cabinet_auth, gift.code, confirm=True
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "success"
    assert body["change"]["device_addon_quantity"] == 3
    assert body["change"]["resulting_device_addon_count"] == 4

    await db.refresh(recipient)
    assert recipient.device_addon_count == 4
