from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api.v1.admin_commerce import (
    AdminPaymentSettingsUpdate,
    AdminReferralSettingsUpdate,
    get_admin_payment_settings,
    get_admin_referral_settings,
    update_admin_payment_settings,
    update_admin_referral_settings,
)
from app.api.v1.admin_users import (
    AdminUserReferralSettingsUpdate,
    get_admin_user_referral_settings,
    update_admin_user_referral_settings,
)
from app.models import AdminPaymentSettings, AdminReferralSettings
from app.services.payment_settings import default_payment_settings, get_payment_settings
from app.services.referral_settings import get_effective_referral_settings, get_referral_settings
from app.services.user.referrals import process_referral_reward


async def test_payment_settings_defaults_match_the_new_admin_configuration(db):
    defaults = default_payment_settings()
    assert defaults.webhook_base_url == "https://payment.example.com"
    assert defaults.check_interval_minutes == 10
    assert defaults.check_max_hours == 24
    assert defaults.check_cooldown_seconds == 60
    assert defaults.recreate_cooldown_seconds == 60
    assert defaults.balance_topup_max_amount == 1_000_000

    db.add(AdminPaymentSettings(
        id=1,
        webhook_base_url=defaults.webhook_base_url,
        check_interval_minutes=defaults.check_interval_minutes,
        check_max_hours=defaults.check_max_hours,
        check_cooldown_seconds=defaults.check_cooldown_seconds,
        recreate_cooldown_seconds=defaults.recreate_cooldown_seconds,
        balance_topup_max_amount=defaults.balance_topup_max_amount,
    ))
    await db.commit()

    output = await get_admin_payment_settings(db=db)
    assert output.model_dump(exclude={"updated_at"}) == {
        "webhook_base_url": "https://payment.example.com",
        "check_interval_minutes": 10,
        "check_max_hours": 24,
        "check_cooldown_seconds": 60,
        "recreate_cooldown_seconds": 60,
        "balance_topup_max_amount": 1_000_000,
    }


async def test_payment_settings_update_is_read_immediately(db, make_user):
    admin = await make_user(telegram_id=940000001)
    output = await update_admin_payment_settings(
        AdminPaymentSettingsUpdate(
            webhook_base_url="https://payments.example.test/",
            check_interval_minutes=15,
            check_max_hours=48,
            check_cooldown_seconds=20,
            recreate_cooldown_seconds=120,
            balance_topup_max_amount=2_000_000,
        ),
        db=db,
        session={"user_id": admin.id},
    )

    assert output.webhook_base_url == "https://payments.example.test"
    assert output.check_interval_minutes == 15
    assert output.check_max_hours == 48
    assert output.check_cooldown_seconds == 20
    assert output.recreate_cooldown_seconds == 120
    assert output.balance_topup_max_amount == 2_000_000
    snapshot = await get_payment_settings(db)
    assert snapshot.webhook_base_url == "https://payments.example.test"
    assert snapshot.recreate_cooldown_seconds == 120


async def test_payment_settings_reject_invalid_webhook_url(db, make_user):
    admin = await make_user(telegram_id=940000002)

    with pytest.raises(HTTPException) as exc_info:
        await update_admin_payment_settings(
            AdminPaymentSettingsUpdate(webhook_base_url="javascript:alert(1)"),
            db=db,
            session={"user_id": admin.id},
        )

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "invalid_payment_webhook_base_url"


async def test_referral_settings_update_and_user_override_precedence(db, make_user):
    admin = await make_user(telegram_id=940000003)
    global_output = await update_admin_referral_settings(
        AdminReferralSettingsUpdate(
            cashback_percent=Decimal("15.50"),
            bonus_min_topup=200,
            referrer_bonus=40,
            referred_bonus=35,
        ),
        db=db,
        session={"user_id": admin.id},
    )
    assert global_output.cashback_percent == 15.5
    assert global_output.bonus_min_topup == 200

    user = await make_user(telegram_id=940000004)
    inherited = await get_admin_user_referral_settings(user.id, db=db)
    assert inherited.overrides.model_dump() == {
        "cashback_percent": None,
        "bonus_min_topup": None,
        "referrer_bonus": None,
        "referred_bonus": None,
    }
    assert inherited.effective.model_dump() == {
        "cashback_percent": 15.5,
        "bonus_min_topup": 200,
        "referrer_bonus": 40,
        "referred_bonus": 35,
    }

    custom = await update_admin_user_referral_settings(
        user.id,
        AdminUserReferralSettingsUpdate(
            cashback_percent=Decimal("25.00"),
            referred_bonus=70,
        ),
        db=db,
        session={"user_id": admin.id},
    )
    assert custom.overrides.cashback_percent == 25.0
    assert custom.overrides.referred_bonus == 70
    assert custom.effective.cashback_percent == 25.0
    assert custom.effective.bonus_min_topup == 200
    assert custom.effective.referrer_bonus == 40
    assert custom.effective.referred_bonus == 70

    await update_admin_referral_settings(
        AdminReferralSettingsUpdate(
            cashback_percent=Decimal("17.00"),
            bonus_min_topup=300,
            referrer_bonus=50,
            referred_bonus=45,
        ),
        db=db,
        session={"user_id": admin.id},
    )
    after_global_change = await get_admin_user_referral_settings(user.id, db=db)
    assert after_global_change.effective.model_dump() == {
        "cashback_percent": 25.0,
        "bonus_min_topup": 300,
        "referrer_bonus": 50,
        "referred_bonus": 70,
    }

    cleared = await update_admin_user_referral_settings(
        user.id,
        AdminUserReferralSettingsUpdate(cashback_percent=None),
        db=db,
        session={"user_id": admin.id},
    )
    assert cleared.overrides.cashback_percent is None
    assert cleared.effective.cashback_percent == 17.0


async def test_referral_rewards_use_global_values_and_per_user_overrides(db, make_user, monkeypatch):
    db.add(AdminReferralSettings(
        id=1,
        cashback_percent=Decimal("10.00"),
        bonus_min_topup=100,
        referrer_bonus=30,
        referred_bonus=30,
    ))
    await db.commit()
    referrer = await make_user(
        telegram_id=940000005,
        referral_cashback_percent_override=Decimal("20.00"),
    )
    referred = await make_user(
        telegram_id=940000006,
        referred_by_id=referrer.id,
        was_referred=True,
        referral_referred_bonus_override=50,
    )

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.user.referrals.notify.notify_referral_reward", _noop)
    monkeypatch.setattr("app.services.telegram_notify.send_to_user", _noop)

    await process_referral_reward(db, referred, Decimal("100.00"))
    await db.refresh(referrer)
    await db.refresh(referred)

    assert referrer.balance == Decimal("50.00")
    assert referrer.referral_cashback_total == Decimal("50.00")
    assert referred.balance == Decimal("50.00")
    assert (await get_effective_referral_settings(db, referrer)).cashback_percent == Decimal("20.00")
    assert (await get_effective_referral_settings(db, referred)).referred_bonus == 50
