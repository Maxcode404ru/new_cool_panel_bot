from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Payment
from app.services import account_merge
from app.services.user_service import link_external_login, try_bind_referral


async def test_provider_overlap_different_subject_blocks(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    await link_external_login(db, canonical, "discord", "subject-a")
    await link_external_login(db, secondary, "discord", "subject-b")

    conflict = await account_merge.check_provider_overlap(db, canonical, secondary)
    assert conflict is not None
    assert conflict.code == "provider_identity_conflict_support_required"


@pytest.mark.parametrize("provider", ("telegram", "google", "yandex", "discord", "github"))
async def test_existing_requested_provider_profile_requires_support(db, make_user, provider):
    canonical = await make_user(telegram_id=700000001)
    secondary = await make_user(telegram_id=700000002 if provider == "telegram" else None)
    if provider != "telegram":
        await link_external_login(db, secondary, provider, f"{provider}-subject")

    conflict = await account_merge.check_merge_conflicts(
        db, canonical, secondary, requested_provider=provider
    )

    assert conflict is not None
    assert conflict.code == f"{provider}_profile_exists_support_required"


async def test_telegram_case_a_canonical_none_secondary_set(make_user):
    canonical = await make_user()
    secondary = await make_user(telegram_id=111222333)
    assert account_merge.classify_telegram_case(canonical, secondary) == "A"


async def test_telegram_case_b_canonical_set_secondary_none(make_user):
    canonical = await make_user(telegram_id=111222333)
    secondary = await make_user()
    assert account_merge.classify_telegram_case(canonical, secondary) == "B"


async def test_telegram_case_c_both_set_and_different_blocks(db, make_user):
    canonical = await make_user(telegram_id=111)
    secondary = await make_user(telegram_id=222)
    assert account_merge.classify_telegram_case(canonical, secondary) == "C"
    conflict = await account_merge.check_provider_overlap(db, canonical, secondary)
    assert conflict is not None
    assert conflict.code == "telegram_identity_conflict_support_required"


async def test_secondary_with_subscription_history_blocks_merge(db, make_user):
    canonical = await make_user()
    secondary = await make_user(subscription_expires_at=None, current_plan_name="Pro")

    conflict = await account_merge.check_merge_conflicts(db, canonical, secondary)
    assert conflict is not None
    assert conflict.code == "subscription_conflict_support_required"


async def test_canonical_with_subscription_history_secondary_without_is_allowed(db, make_user):
    canonical = await make_user(current_plan_name="Pro")
    secondary = await make_user()

    conflict = await account_merge.check_merge_conflicts(db, canonical, secondary)
    assert conflict is None


async def _do_full_merge(db, canonical, secondary, provider="discord"):
    token = await account_merge.create_merge_challenge(db, canonical, secondary, provider)
    return await account_merge.execute_merge(db, token, caller_user_id=canonical.id)


async def test_full_merge_sums_balance_once(db, make_user):
    canonical = await make_user(balance=Decimal("100.00"))
    secondary = await make_user(balance=Decimal("50.00"))

    await _do_full_merge(db, canonical, secondary)

    await db.refresh(canonical)
    assert canonical.balance == Decimal("150.00")


async def test_repeated_confirm_with_same_consumed_token_never_double_sums(db, make_user):
    canonical = await make_user(balance=Decimal("100.00"))
    secondary = await make_user(balance=Decimal("50.00"))

    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    await account_merge.execute_merge(db, token, caller_user_id=canonical.id)

    with pytest.raises(account_merge.MergeError) as exc_info:
        await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    assert exc_info.value.code == "challenge_invalid_or_expired"

    await db.refresh(canonical)
    assert canonical.balance == Decimal("150.00")


async def test_merge_moves_payments_to_canonical(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    db.add(Payment(
        user_id=secondary.id, amount=Decimal("10.00"), status="completed",
        payment_type="balance", provider="test",
    ))
    await db.commit()

    await _do_full_merge(db, canonical, secondary)

    result = await db.execute(select(Payment).where(Payment.user_id == canonical.id))
    assert len(result.scalars().all()) == 1


async def test_telegram_transfer_case_a(db, make_user):
    canonical = await make_user()
    secondary = await make_user(telegram_id=999888777)

    await _do_full_merge(db, canonical, secondary)

    await db.refresh(canonical)
    await db.refresh(secondary)
    assert canonical.telegram_id == 999888777
    assert secondary.telegram_id is None


async def test_telegram_transfer_case_b_is_noop(db, make_user):
    canonical = await make_user(telegram_id=123123123)
    secondary = await make_user()

    await _do_full_merge(db, canonical, secondary)

    await db.refresh(canonical)
    assert canonical.telegram_id == 123123123


async def test_secondary_becomes_a_merged_shell_not_deleted(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    secondary_id = secondary.id

    await _do_full_merge(db, canonical, secondary)

    await db.refresh(secondary)
    assert secondary.merged_into_user_id == canonical.id
    still_there = await db.get(type(secondary), secondary_id)
    assert still_there is not None


async def test_secondarys_old_referral_code_resolves_new_signups_to_canonical(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    secondary_code = secondary.referral_code

    await _do_full_merge(db, canonical, secondary)

    newcomer = await make_user()
    ok, reason = await try_bind_referral(db, newcomer, secondary_code)
    assert ok is True
    assert reason == "ok"

    await db.refresh(newcomer)
    assert newcomer.referred_by_id == canonical.id


async def test_referral_conflict_when_both_have_different_referrers_blocks(db, make_user):
    referrer_a = await make_user()
    referrer_b = await make_user()
    canonical = await make_user(referred_by_id=referrer_a.id, was_referred=True)
    secondary = await make_user(referred_by_id=referrer_b.id, was_referred=True)

    with pytest.raises(account_merge.MergeError) as exc_info:
        await _do_full_merge(db, canonical, secondary)
    assert exc_info.value.code == "referral_conflict_support_required"


async def test_expired_or_invalid_challenge_token_is_rejected(db, make_user):
    canonical = await make_user()
    with pytest.raises(account_merge.MergeError) as exc_info:
        await account_merge.execute_merge(db, "not-a-real-token", caller_user_id=canonical.id)
    assert exc_info.value.code == "challenge_invalid_or_expired"


async def test_challenge_owner_mismatch_is_rejected(db, make_user):
    canonical = await make_user()
    secondary = await make_user()
    impostor = await make_user()

    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    with pytest.raises(account_merge.MergeError) as exc_info:
        await account_merge.execute_merge(db, token, caller_user_id=impostor.id)
    assert exc_info.value.code == "challenge_owner_mismatch"
