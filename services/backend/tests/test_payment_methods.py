from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.payments import StarsTopupRequest, topup_stars
from app.models import LegacyStarsRate, Payment, PaymentMethod, PaymentMethodOption, Plan, PlanPeriod, User
from app.schemas.payment_method import to_public_payment_method
from app.services import payment_methods as payment_methods_svc
from app.services import platega as platega_svc
from app.services import user_service
from app.services.user import provisioning as user_provisioning
from app.services.remnawave import RemnawaveSquadNotFound
from tests.conftest import _BASE_TEST_URL


def _rw_response(**overrides) -> dict:
    base = {
        "id": 555, "username": "twx_test", "shortUuid": "abc", "subscriptionUrl": "https://x/get/abc",
        "status": "ACTIVE", "expireAt": "2099-01-01T00:00:00+00:00", "trafficLimitBytes": None, "userTraffic": {},
    }
    base.update(overrides)
    return base


async def _make_plan_and_period(db, price=Decimal("300.00"), duration_days=30) -> tuple[Plan, PlanPeriod]:
    plan = Plan(
        name="pro", short_name="pro", price=price, duration_days=duration_days, plan_type="periodic",
        name_ru="Pro", name_en="Pro", device_limit_default=3,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    period = PlanPeriod(plan_id=plan.id, duration_days=duration_days, price=price)
    db.add(period)
    await db.commit()
    await db.refresh(period)
    return plan, period


# ─── Display names ───────────────────────────────────────────────────────────

async def test_public_payment_method_exposes_canonical_english_display_name(db):
    method = PaymentMethod(
        provider="platega", method_key="card_mir",
        display_name_ru="Карты РФ", display_name_en="RU Cards",
        enabled=True, scope="both", priority=0,
        min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.commit()
    await db.refresh(method, attribute_names=["options"])

    public = to_public_payment_method(method)

    assert public.display_name == "CARD MIR"
    assert public.display_name_ru == "Карты РФ"
    assert public.display_name_en == "RU Cards"


def test_supported_payment_methods_are_mir_only_for_cards():
    assert payment_methods_svc.SUPPORTED_PAYMENT_METHODS == {
        "2328pay": frozenset({"crypto"}),
        "anore": frozenset({"sbp", "card_mir", "yoomoney", "crypto"}),
        "cispay": frozenset({"sbp", "card_mir", "crypto"}),
        "rollypay": frozenset({"sbp", "card_mir", "crypto"}),
        "moxin": frozenset({"sbp", "crypto"}),
        "platega": frozenset({"sbp", "card_mir", "crypto"}),
        "heleket": frozenset({"crypto"}),
        "stars": frozenset({"stars"}),
    }
    assert payment_methods_svc.PAYMENT_METHOD_KEYS == {
        "sbp", "card_mir", "yoomoney", "crypto", "stars",
    }
    assert payment_methods_svc.is_supported_payment_method("cispay", "card_mir")
    assert payment_methods_svc.is_supported_payment_method("platega", "card_mir")
    assert payment_methods_svc.is_supported_payment_method("anore", "card_mir")
    assert payment_methods_svc.is_supported_payment_method("anore", "yoomoney")
    assert payment_methods_svc.is_supported_payment_method("rollypay", "card_mir")
    assert not payment_methods_svc.is_supported_payment_method("platega", "card")
    assert not payment_methods_svc.is_supported_payment_method("platega", "erip")
    assert payment_methods_svc.payment_method_display_name("cispay", "card_mir") == "CARD MIR"
    assert payment_methods_svc.payment_method_display_name("platega", "card_mir") == "CARD MIR"
    assert payment_methods_svc.payment_method_display_name("anore", "yoomoney") == "YOOMONEY"
    assert payment_methods_svc.payment_method_display_name("rollypay", "card_mir") == "CARD MIR"
    assert payment_methods_svc.payment_method_display_name(None, "card") == "CARD"


def test_supported_payment_method_normalizes_provider_and_key_case():
    assert payment_methods_svc.is_supported_payment_method("Platega", "SBP")
    assert payment_methods_svc.is_supported_payment_method("  CISPAY  ", "Card_Mir")
    assert not payment_methods_svc.is_supported_payment_method("PLATEGA", "ERIP")
    assert not payment_methods_svc.is_supported_payment_method(None, "sbp")
    assert not payment_methods_svc.is_supported_payment_method("unknown", "sbp")


def test_reserved_future_payment_method_labels_are_not_selectable():
    assert payment_methods_svc.payment_method_display_name(None, "google_pay") == "GOOGLE PAY"
    assert payment_methods_svc.payment_method_display_name(None, "apple_pay") == "APPLE PAY"
    assert payment_methods_svc.payment_method_display_name(None, "paypal") == "PAYPAL"
    assert payment_methods_svc.payment_method_display_name(None, "alipay") == "ALIPAY"
    assert payment_methods_svc.RESERVED_PAYMENT_METHOD_KEYS == {
        "google_pay", "apple_pay", "paypal", "alipay",
    }
    assert not payment_methods_svc.RESERVED_PAYMENT_METHOD_KEYS & payment_methods_svc.PAYMENT_METHOD_KEYS


# ─── Config resolution ───────────────────────────────────────────────────────

async def test_heleket_option_markup_overrides_parent_without_minimum(db):
    method = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="both", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    option = PaymentMethodOption(
        payment_method_id=method.id, option_key="USDT", display_name="USDT",
        enabled=True, min_amount_rub=250, markup_percent=Decimal("2.5"),
    )
    db.add(option)
    await db.commit()
    await db.refresh(method, attribute_names=["options"])

    found = payment_methods_svc.find_heleket_option(method, "USDT")
    assert found is not None and found.id == option.id

    min_amount, markup = payment_methods_svc.effective_min_markup(method, found)
    assert (min_amount, markup) == (0, Decimal("2.5"))

    parent_min, parent_markup = payment_methods_svc.effective_min_markup(method, None)
    assert (parent_min, parent_markup) == (0, Decimal("0"))


async def test_find_heleket_option_unknown_currency_returns_none(db):
    method = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="both", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    db.add(method)
    await db.flush()
    db.add(PaymentMethodOption(
        payment_method_id=method.id, option_key="USDT", display_name="USDT",
        enabled=True, min_amount_rub=100, markup_percent=Decimal("0"),
    ))
    await db.commit()
    await db.refresh(method, attribute_names=["options"])

    assert payment_methods_svc.find_heleket_option(method, "USDT") is not None
    assert payment_methods_svc.find_heleket_option(method, "BTC") is None


async def test_get_enabled_method_by_key_prefers_heleket_on_collision(db):
    heleket = PaymentMethod(
        provider="heleket", method_key="crypto", display_name_ru="Крипто", display_name_en="Crypto",
        enabled=True, scope="site", priority=30, min_amount_rub=100, markup_percent=Decimal("0"),
    )
    platega_crypto = PaymentMethod(
        provider="platega", method_key="crypto", display_name_ru="Крипто (Platega)", display_name_en="Crypto (Platega)",
        enabled=True, scope="site", priority=70, min_amount_rub=100, markup_percent=Decimal("3"),
    )
    db.add_all([heleket, platega_crypto])
    await db.commit()

    resolved = await payment_methods_svc.get_enabled_method_by_key(db, "crypto", scope="site")
    assert resolved is not None and resolved.provider == "heleket"


async def test_platega_apply_markup_uses_caller_supplied_percent():
    assert platega_svc._apply_markup(1000.0, 0.0) == 1000.0
    assert platega_svc._apply_markup(1000.0, 10.0) == 1100.0


# ─── Stars rate_to_rub ───────────────────────────────────────────────────────

async def test_stars_method_rate_to_rub_serialized_publicly(db):
    method = PaymentMethod(
        provider="stars", method_key="stars", display_name_ru="Telegram Stars", display_name_en="Telegram Stars",
        enabled=True, scope="both", priority=40, min_amount_rub=100, markup_percent=Decimal("0"),
        rate_to_rub=Decimal("1.5000"),
    )
    db.add(method)
    await db.commit()
    await db.refresh(method, attribute_names=["options"])

    public = to_public_payment_method(method)
    assert public.rate_to_rub == Decimal("1.5000")
    assert public.min_amount_rub == 0


async def test_legacy_topup_stars_uses_frozen_rate_not_current_settings(db, make_user, monkeypatch):
    monkeypatch.setattr("app.config.settings.stars_to_rub_rate", 1.0)
    db.add(PaymentMethod(
        provider="stars", method_key="stars", display_name_ru="Stars", display_name_en="Stars",
        enabled=True, scope="both", priority=40, min_amount_rub=100, markup_percent=Decimal("0"),
        rate_to_rub=Decimal("9.0000"),
    ))
    db.add(LegacyStarsRate(id=1, rate_to_rub=Decimal("2.5000")))
    await db.commit()

    user = await make_user(telegram_id=910000010, balance=Decimal("0.00"))
    body = StarsTopupRequest(telegram_id=user.telegram_id, telegram_charge_id="charge_1", stars_amount=100)

    updated = await topup_stars(body, db)

    assert updated.balance == Decimal("250.00")


async def test_legacy_topup_stars_without_frozen_rate_requires_reconciliation(db, make_user, monkeypatch):
    monkeypatch.setattr("app.config.settings.stars_to_rub_rate", 3.0)
    user = await make_user(telegram_id=910000011, balance=Decimal("0.00"))
    body = StarsTopupRequest(telegram_id=user.telegram_id, telegram_charge_id="charge_2", stars_amount=10)

    with pytest.raises(HTTPException) as exc:
        await topup_stars(body, db)
    assert exc.value.status_code == 409 and exc.value.detail == "stars_rate_reconciliation_required"
    await db.refresh(user)
    assert user.balance == Decimal("0.00")


# ─── Shortfall top-up auto-complete ──────────────────────────────────────────

async def test_pending_purchase_auto_completes_on_balance_credit(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    user = await make_user(telegram_id=910000001, balance=Decimal("50.00"))

    async def fake_create_user(**kwargs):
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("250.00"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
        pending_purchase_plan_id=plan.id, pending_purchase_period_id=period.id,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated_user = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")

    assert updated_user is not None
    assert updated_user.current_plan_name == plan.name
    assert updated_user.subscription_status == "active"
    assert updated_user.balance == Decimal("0.00")

    await db.refresh(topup)
    assert topup.pending_purchase_consumed_at is not None

    sub_payment_result = await db.execute(
        select(Payment).where(Payment.user_id == user.id, Payment.payment_type == "subscription")
    )
    sub_payments = sub_payment_result.scalars().all()
    assert len(sub_payments) == 1
    assert sub_payments[0].amount == Decimal("300.00")
    assert sub_payments[0].status == "completed"


async def test_pending_archived_purchase_outside_grace_is_not_charged(db, make_user):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    plan.is_archived = True
    await db.commit()
    user = await make_user(
        telegram_id=910000005,
        balance=Decimal("50.00"),
        current_plan_name=plan.name,
        subscription_status="expired",
        subscription_expires_at=datetime.now(timezone.utc) - timedelta(days=30),
    )
    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("250.00"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
        pending_purchase_plan_id=plan.id, pending_purchase_period_id=period.id,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated_user = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")

    assert updated_user is not None
    assert updated_user.balance == Decimal("300.00")
    assert updated_user.current_plan_name == plan.name
    await db.refresh(topup)
    assert topup.pending_purchase_consumed_at is not None
    sub_payment_result = await db.execute(
        select(Payment).where(Payment.user_id == user.id, Payment.payment_type == "subscription")
    )
    assert sub_payment_result.scalars().all() == []


async def test_pending_purchase_failure_leaves_topup_credit_intact(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    user = await make_user(telegram_id=910000002, balance=Decimal("50.00"))

    async def fake_create_user(**kwargs):
        raise RemnawaveSquadNotFound("squad missing")

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    engine = create_async_engine(_BASE_TEST_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr(user_provisioning, "AsyncSessionFactory", session_factory)

    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("250.00"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
        pending_purchase_plan_id=plan.id, pending_purchase_period_id=period.id,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated_user = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")

    assert updated_user is not None
    assert updated_user.balance == Decimal("300.00")
    assert updated_user.current_plan_name is None

    await db.refresh(topup)
    assert topup.pending_purchase_consumed_at is not None

    sub_payment_result = await db.execute(
        select(Payment).where(Payment.user_id == user.id, Payment.payment_type == "subscription")
    )
    assert sub_payment_result.scalars().all() == []

    await engine.dispose()


async def test_ordinary_topup_without_pending_purchase_is_unaffected(db, make_user):
    user = await make_user(telegram_id=910000003, balance=Decimal("0.00"))
    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("100.00"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    updated_user = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")

    assert updated_user is not None
    assert updated_user.balance == Decimal("100.00")
    assert updated_user.current_plan_name is None
    await db.refresh(topup)
    assert topup.pending_purchase_consumed_at is None


async def test_second_completion_attempt_on_already_completed_payment_is_noop(db, make_user, monkeypatch):
    plan, period = await _make_plan_and_period(db, price=Decimal("300.00"))
    user = await make_user(telegram_id=910000004, balance=Decimal("300.00"))

    calls = {"count": 0}

    async def fake_create_user(**kwargs):
        calls["count"] += 1
        return _rw_response(expireAt=kwargs["expire_at"].isoformat())

    monkeypatch.setattr("app.services.remnawave.create_user", fake_create_user)

    topup = Payment(
        user_id=user.id, plan_id=None, amount=Decimal("0.00"), currency="RUB", provider="platega",
        status="pending", payment_type="balance", payment_method="sbp",
        pending_purchase_plan_id=plan.id, pending_purchase_period_id=period.id,
    )
    db.add(topup)
    await db.commit()
    await db.refresh(topup)

    first = await user_service.complete_balance_payment(db, topup, confirmation_method="webhook")
    assert first is not None
    assert calls["count"] == 1

    second = await user_service.complete_balance_payment(db, topup, confirmation_method="manual_check")
    assert second is None
    assert calls["count"] == 1
