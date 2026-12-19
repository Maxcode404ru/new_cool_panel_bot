import asyncio
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import AdminReferralSettings, Payment, Plan, PlanPeriod, ReferralEarning, User
from app.services.user.accounts import link_external_login
from app.services.user.payments import complete_balance_payment
from app.services.user.referrals import process_referral_payment, reconcile_referral_rewards, try_bind_referral
from app.services.user import subscriptions
from tests.test_payment_methods import _rw_response


async def test_referral_binding_rejects_direct_payment_before_referral_bookkeeping(db, make_user, monkeypatch):
    async def no_notification(*args, **kwargs):
        return None

    async def fake_update(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.notify._send", no_notification)
    monkeypatch.setattr("app.services.remnawave.update_user", fake_update)
    plan = Plan(
        name="paid", short_name="paid", name_ru="Paid", name_en="Paid", plan_type="periodic",
        price=Decimal("100.00"), duration_days=30, device_limit_default=3,
    )
    db.add(plan)
    await db.flush()
    period = PlanPeriod(plan_id=plan.id, price=plan.price, duration_days=30)
    db.add(period)
    await db.commit()
    referrer = await make_user()
    customer = await make_user(telegram_id=950000008, remnawave_numeric_id=555)
    payment = Payment(
        user_id=customer.id, provider="heleket", status="pending", payment_type="subscription",
        plan_id=plan.id, plan_period_id=period.id, amount=Decimal("100.00"), currency="RUB",
    )
    db.add(payment)
    await db.commit()
    payment_committed = asyncio.Event()
    finish_referral = asyncio.Event()
    original_process = subscriptions.process_referral_payment

    async def pause_referral(session, paid):
        payment_committed.set()
        await asyncio.wait_for(finish_referral.wait(), timeout=5)
        await original_process(session, paid)

    monkeypatch.setattr(subscriptions, "process_referral_payment", pause_referral)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as payer:
        pending = await payer.get(Payment, payment.id)
        task = asyncio.create_task(subscriptions.complete_subscription_payment(payer, pending, "test"))
        try:
            await asyncio.wait_for(payment_committed.wait(), timeout=5)
            async with factory() as binder:
                current = await binder.get(User, customer.id)
                paid = await binder.get(Payment, payment.id)
                assert paid.status == "completed"
                assert current.first_topup_at is None
                assert await try_bind_referral(binder, current, referrer.referral_code) == (False, "topup_locked")
        finally:
            finish_referral.set()
            await asyncio.wait_for(task, timeout=5)
    await db.refresh(customer)
    assert customer.first_topup_at is not None
    assert customer.referred_by_id is None


@pytest.mark.parametrize("provider,status,amount", (
    ("balance", "completed", "100.00"),
    ("heleket", "completed", "0.00"),
    ("heleket", "pending", "100.00"),
    ("heleket", "failed", "100.00"),
))
async def test_referral_binding_ignores_ineligible_payment_rows(db, make_user, provider, status, amount):
    referrer = await make_user()
    customer = await make_user()
    db.add(Payment(
        user_id=customer.id, provider=provider, status=status, payment_type="balance",
        amount=Decimal(amount), currency="RUB",
    ))
    await db.commit()
    assert await try_bind_referral(db, customer, referrer.referral_code) == (True, "ok")


async def test_referral_binding_reloads_first_payment_after_stale_user_read(db, make_user, monkeypatch):
    async def no_notification(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.notify._send", no_notification)
    referrer = await make_user()
    customer = await make_user()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as payer:
        payment = Payment(
            user_id=customer.id, provider="heleket", status="pending", payment_type="balance",
            amount=Decimal("10.00"), currency="RUB",
        )
        payer.add(payment)
        await payer.flush()
        await complete_balance_payment(payer, payment, "test")

    assert customer.first_topup_at is None
    assert await try_bind_referral(db, customer, referrer.referral_code) == (False, "topup_locked")
    await db.refresh(customer)
    assert customer.first_topup_at is not None
    assert customer.referred_by_id is None


async def test_referral_binding_waits_for_concurrent_payment_commit(db, make_user, monkeypatch):
    async def no_notification(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.notify._send", no_notification)
    referrer = await make_user()
    customer = await make_user()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as payer, factory() as binder:
        stale_customer = await binder.get(User, customer.id)
        await payer.execute(
            select(User).where(User.id == customer.id).with_for_update().execution_options(populate_existing=True)
        )
        payment = Payment(
            user_id=customer.id, provider="heleket", status="pending", payment_type="balance",
            amount=Decimal("10.00"), currency="RUB",
        )
        payer.add(payment)
        await payer.flush()
        lock_requested = asyncio.Event()
        original_execute = binder.execute

        async def observe_lock(statement, *args, **kwargs):
            if "FOR UPDATE" in str(statement):
                lock_requested.set()
            return await original_execute(statement, *args, **kwargs)

        monkeypatch.setattr(binder, "execute", observe_lock)
        task = asyncio.create_task(try_bind_referral(binder, stale_customer, referrer.referral_code))
        try:
            await asyncio.wait_for(lock_requested.wait(), timeout=5)
            await complete_balance_payment(payer, payment, "test")
            assert await asyncio.wait_for(task, timeout=5) == (False, "topup_locked")
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    await db.refresh(customer)
    assert customer.first_topup_at is not None
    assert customer.referred_by_id is None


async def test_referral_binding_preserves_attribution_committed_after_stale_read(db, make_user):
    first = await make_user()
    second = await make_user()
    customer = await make_user()
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as binder:
        current = await binder.get(User, customer.id)
        assert await try_bind_referral(binder, current, first.referral_code) == (True, "ok")
    assert customer.referred_by_id is None
    assert await try_bind_referral(db, customer, second.referral_code) == (False, "already_bound")
    assert customer.referred_by_id == first.id


@pytest.mark.parametrize("provider", ("google", "yandex", "discord", "github"))
async def test_openid_referral_identity_is_used_in_invited_and_operations_views(
    db, client, make_user, cabinet_auth, provider
):
    referrer = await make_user(telegram_id=950000001)
    referred = await make_user(telegram_id=None, referred_by_id=referrer.id, was_referred=True)
    await link_external_login(
        db,
        referred,
        provider,
        f"{provider}-subject",
        email=f"{provider}@example.com",
        email_verified=True,
        display_name=f"{provider.title()} User",
    )
    db.add(
        ReferralEarning(
            referrer_id=referrer.id,
            referred_id=referred.id,
            amount=Decimal("10.00"),
            is_bonus=False,
        )
    )
    await db.commit()

    invited = await client.get("/api/me/referral/invited", headers=cabinet_auth(referrer))
    operations = await client.get("/api/me/referral/operations", headers=cabinet_auth(referrer))

    assert invited.status_code == 200
    assert operations.status_code == 200
    assert invited.json()["items"][0]["name"] == f"{provider.title()} User"
    assert operations.json()["items"][0]["referred_user_name"] == f"{provider.title()} User"


async def test_openid_referral_email_is_masked_when_no_display_name(db, client, make_user, cabinet_auth):
    referrer = await make_user(telegram_id=950000002)
    referred = await make_user(telegram_id=None, referred_by_id=referrer.id, was_referred=True)
    await link_external_login(
        db,
        referred,
        "yandex",
        "masked-email-subject",
        email="example@gmail.com",
        email_verified=True,
        display_name=None,
    )

    response = await client.get("/api/me/referral/invited", headers=cabinet_auth(referrer))

    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "exa****@gmail.com"


async def test_referral_reconciliation_repairs_all_missing_payment_rewards_once(
    db, make_user, monkeypatch
):
    db.add(
        AdminReferralSettings(
            id=1,
            cashback_percent=Decimal("10.00"),
            bonus_min_topup=100,
            referrer_bonus=30,
            referred_bonus=30,
        )
    )
    await db.commit()
    referrer = await make_user(telegram_id=950000003)
    referred = await make_user(telegram_id=None, referred_by_id=referrer.id, was_referred=True)
    balance_payment = Payment(
        user_id=referred.id,
        amount=Decimal("100.00"),
        currency="RUB",
        provider="heleket",
        status="completed",
        payment_type="balance",
        completed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    subscription_payment = Payment(
        user_id=referred.id,
        amount=Decimal("300.00"),
        currency="RUB",
        provider="heleket",
        status="completed",
        payment_type="subscription",
        completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    db.add_all([balance_payment, subscription_payment])
    await db.commit()
    await db.refresh(balance_payment)
    await db.refresh(subscription_payment)

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.user.referrals.notify.notify_referral_reward", _noop)
    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop)

    first = await reconcile_referral_rewards(db)
    await db.refresh(referrer)
    await db.refresh(referred)
    earnings = (await db.execute(select(ReferralEarning))).scalars().all()

    assert first == {"scanned": 2, "repaired": 2, "already_recorded": 0}
    assert referrer.balance == Decimal("70.00")
    assert referrer.referral_cashback_total == Decimal("70.00")
    assert referred.balance == Decimal("30.00")
    assert referred.first_topup_at is not None
    assert sorted((earning.payment_id, earning.kind, earning.amount) for earning in earnings) == sorted([
        (balance_payment.id, "cashback", Decimal("10.00")),
        (balance_payment.id, "referrer_bonus", Decimal("30.00")),
        (balance_payment.id, "referred_bonus", Decimal("30.00")),
        (subscription_payment.id, "cashback", Decimal("30.00")),
    ])

    second = await reconcile_referral_rewards(db)
    await db.refresh(referrer)
    await db.refresh(referred)
    earnings_after = (await db.execute(select(ReferralEarning))).scalars().all()

    assert second == {"scanned": 0, "repaired": 0, "already_recorded": 0}
    assert referrer.balance == Decimal("70.00")
    assert referrer.referral_cashback_total == Decimal("70.00")
    assert referred.balance == Decimal("30.00")
    assert len(earnings_after) == 4


async def test_referral_reconciliation_ignores_promo_and_admin_records_and_bonus_is_only_for_first_payment(
    db, make_user, monkeypatch
):
    db.add(
        AdminReferralSettings(
            id=1,
            cashback_percent=Decimal("10.00"),
            bonus_min_topup=100,
            referrer_bonus=30,
            referred_bonus=30,
        )
    )
    await db.commit()
    referrer = await make_user(telegram_id=950000004)
    referred = await make_user(telegram_id=950000005, referred_by_id=referrer.id, was_referred=True)
    db.add_all([
        Payment(
            user_id=referred.id,
            amount=Decimal("100.00"),
            currency="RUB",
            provider="promo",
            status="completed",
            payment_type="promo",
            promo_type="balance_topup",
            completed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
        Payment(
            user_id=referred.id,
            amount=Decimal("50.00"),
            currency="RUB",
            provider="heleket",
            status="completed",
            payment_type="subscription",
            completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        ),
        Payment(
            user_id=referred.id,
            amount=Decimal("100.00"),
            currency="RUB",
            provider="platega",
            status="completed",
            payment_type="subscription",
            completed_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        ),
        Payment(
            user_id=referred.id,
            amount=Decimal("500.00"),
            currency="RUB",
            provider="admin",
            status="completed",
            payment_type="subscription",
            completed_at=datetime(2026, 1, 4, tzinfo=timezone.utc),
        ),
    ])
    await db.commit()

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.user.referrals.notify.notify_referral_reward", _noop)
    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop)

    summary = await reconcile_referral_rewards(db)
    await db.refresh(referrer)
    await db.refresh(referred)

    assert summary == {"scanned": 2, "repaired": 2, "already_recorded": 0}
    assert referrer.balance == Decimal("15.00")
    assert referred.balance == Decimal("0.00")
    assert referred.first_topup_at == datetime(2026, 1, 2, tzinfo=timezone.utc)


def _noop_referral_notifications(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.user.referrals.notify.notify_referral_reward", _noop)
    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop)


async def test_concurrent_referral_paths_credit_each_payment_once(db, make_user, monkeypatch):
    _noop_referral_notifications(monkeypatch)
    db.add(AdminReferralSettings(
        id=1, cashback_percent=Decimal("10"), bonus_min_topup=1000,
        referrer_bonus=0, referred_bonus=0,
    ))
    await db.commit()
    referrer = await make_user()
    payer = await make_user(referred_by_id=referrer.id, was_referred=True)
    payment = Payment(
        user_id=payer.id, provider="heleket", status="completed", payment_type="subscription",
        amount=Decimal("100"), currency="RUB",
    )
    db.add(payment)
    await db.commit()

    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    async with factory() as processing, factory() as reconciliation:
        await processing.execute(select(User).where(User.id == payer.id).with_for_update())
        lock_requested = asyncio.Event()
        execute = reconciliation.execute

        async def observe(statement, *args, **kwargs):
            if "FOR UPDATE" in str(statement):
                lock_requested.set()
            return await execute(statement, *args, **kwargs)

        monkeypatch.setattr(reconciliation, "execute", observe)
        task = asyncio.create_task(reconcile_referral_rewards(reconciliation))
        try:
            await asyncio.wait_for(lock_requested.wait(), timeout=5)
            await process_referral_payment(processing, await processing.get(Payment, payment.id))
            summary = await asyncio.wait_for(task, timeout=5)
            assert summary["scanned"] == 1 and summary["repaired"] == 0
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    await db.refresh(referrer)
    assert referrer.balance == Decimal("10")
    earnings = (await db.scalars(select(ReferralEarning).where(ReferralEarning.payment_id == payment.id))).all()
    assert [entry.amount for entry in earnings] == [Decimal("10")]


async def test_referral_cashback_ignores_purchases_paid_from_balance(db, make_user, monkeypatch):
    db.add(
        AdminReferralSettings(
            id=1,
            cashback_percent=Decimal("10.00"),
            bonus_min_topup=100000,
            referrer_bonus=0,
            referred_bonus=0,
        )
    )
    await db.commit()
    referrer = await make_user(telegram_id=950000006)
    referred = await make_user(telegram_id=950000007, referred_by_id=referrer.id, was_referred=True)
    topup = Payment(
        user_id=referred.id,
        amount=Decimal("150.00"),
        currency="RUB",
        provider="heleket",
        status="completed",
        payment_type="balance",
        completed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    balance_purchases = [
        Payment(
            user_id=referred.id,
            amount=Decimal("100.00"),
            currency="RUB",
            provider="balance",
            status="completed",
            payment_type="subscription",
            payment_method="balance",
            completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        ),
        Payment(
            user_id=referred.id,
            amount=Decimal("50.00"),
            currency="RUB",
            provider="balance",
            status="completed",
            payment_type="device_addon",
            payment_method="balance",
            completed_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        ),
    ]
    db.add_all([topup, *balance_purchases])
    await db.commit()
    _noop_referral_notifications(monkeypatch)

    summary = await reconcile_referral_rewards(db)
    for payment in balance_purchases:
        await process_referral_payment(db, payment)
    await db.refresh(referrer)
    earnings = (await db.execute(select(ReferralEarning))).scalars().all()

    assert summary == {"scanned": 1, "repaired": 1, "already_recorded": 0}
    assert referrer.balance == Decimal("15.00")
    assert [earning.payment_id for earning in earnings] == [topup.id]
    for payment in balance_purchases:
        await db.refresh(payment)
        assert payment.referral_reward_processed_at is None


async def test_referral_reconciliation_does_not_repeat_a_paid_first_topup_bonus(
    db, make_user, monkeypatch
):
    db.add(
        AdminReferralSettings(
            id=1,
            cashback_percent=Decimal("10.00"),
            bonus_min_topup=100,
            referrer_bonus=50,
            referred_bonus=50,
        )
    )
    await db.commit()
    referrer = await make_user(telegram_id=950000008, balance=Decimal("70.00"))
    referred = await make_user(
        telegram_id=950000009,
        referred_by_id=referrer.id,
        was_referred=True,
        balance=Decimal("50.00"),
        first_topup_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    direct_purchase = Payment(
        user_id=referred.id,
        amount=Decimal("200.00"),
        currency="RUB",
        provider="platega",
        status="completed",
        payment_type="subscription",
        completed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    legacy_topup = Payment(
        user_id=referred.id,
        amount=Decimal("200.00"),
        currency="RUB",
        provider="heleket",
        status="completed",
        payment_type="balance",
        completed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    db.add_all([direct_purchase, legacy_topup])
    await db.flush()
    db.add(
        ReferralEarning(
            referrer_id=referrer.id,
            referred_id=referred.id,
            payment_id=legacy_topup.id,
            amount=Decimal("70.00"),
            is_bonus=True,
        )
    )
    await db.commit()
    _noop_referral_notifications(monkeypatch)

    summary = await reconcile_referral_rewards(db)
    await db.refresh(referrer)
    await db.refresh(referred)

    assert summary == {"scanned": 2, "repaired": 1, "already_recorded": 1}
    assert referrer.balance == Decimal("90.00")
    assert referred.balance == Decimal("50.00")
    assert referred.first_topup_at == datetime(2026, 1, 2, tzinfo=timezone.utc)
    direct_earning = await db.scalar(
        select(ReferralEarning).where(ReferralEarning.payment_id == direct_purchase.id)
    )
    assert direct_earning.amount == Decimal("20.00")
    assert direct_earning.is_bonus is False
