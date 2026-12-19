from datetime import datetime, timedelta, timezone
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


async def test_two_challenges_cannot_merge_the_same_balance_twice(db, make_user):
    first, second, shared = await make_user(balance=Decimal("10")), await make_user(balance=Decimal("20")), await make_user(balance=Decimal("50"))
    first_id, second_id, shared_id = first.id, second.id, shared.id
    stale = await account_merge.create_merge_challenge(db, first, shared, "discord")
    current = await account_merge.create_merge_challenge(db, second, shared, "discord")
    await account_merge.execute_merge(db, current, caller_user_id=second_id)
    with pytest.raises(account_merge.MergeError, match="account_changed_retry"):
        await account_merge.execute_merge(db, stale, caller_user_id=first_id)
    await db.rollback()
    first, second, shared = await db.get(type(first), first_id), await db.get(type(second), second_id), await db.get(type(shared), shared_id)
    assert first.balance == Decimal("10") and second.balance == Decimal("70")
    assert shared.merged_into_user_id == second_id


@pytest.mark.parametrize("owner", ["canonical", "secondary"])
@pytest.mark.parametrize("delivery_status", ["prepared", "dispatching", "reconciliation_required"])
async def test_merge_refuses_active_subscription_delivery(db, make_user, owner, delivery_status):
    from app.models import SubscriptionProvisioning

    canonical = await make_user(balance=Decimal("100"))
    secondary = await make_user(balance=Decimal("50"))
    user_id = canonical.id if owner == "canonical" else secondary.id
    db.add(SubscriptionProvisioning(user_id=user_id, status=delivery_status, baseline={},
                                    entitlement={}, request_snapshot={}))
    await db.commit()
    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    with pytest.raises(account_merge.MergeError, match="user_provisioning_in_progress"):
        await account_merge.execute_merge(db, token, caller_user_id=canonical.id)
    await db.rollback()
    await db.refresh(canonical)
    await db.refresh(secondary)
    assert canonical.balance == Decimal("100") and secondary.balance == Decimal("50")
    assert secondary.merged_into_user_id is None


async def test_merge_waits_for_concurrent_subscription_stage(db, make_user):
    import asyncio
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models import User
    from app.services.subscription_provisioning import charge_and_stage_balance_subscription, snapshot_user_entitlement

    canonical = await make_user(balance=Decimal("100"))
    secondary = await make_user(balance=Decimal("50"))
    canonical_id, secondary_id = canonical.id, secondary.id
    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    staged = asyncio.Event()
    merge_started = asyncio.Event()
    release = asyncio.Event()
    merge_pid = None

    async def stage():
        async with factory() as session:
            user = await session.get(User, secondary_id)
            payment = Payment(user_id=secondary_id, amount=Decimal("10"), currency="RUB", provider="balance",
                              payment_method="balance", payment_type="subscription", status="pending")
            await charge_and_stage_balance_subscription(
                session, payment, secondary_id, baseline=snapshot_user_entitlement(user),
                entitlement={}, request_snapshot={},
            )
            staged.set()
            await release.wait()
            await session.commit()

    async def merge():
        nonlocal merge_pid
        async with factory() as session:
            from sqlalchemy import text
            merge_pid = await session.scalar(text("SELECT pg_backend_pid()"))
            merge_started.set()
            with pytest.raises(account_merge.MergeError, match="user_provisioning_in_progress"):
                await account_merge.execute_merge(session, token, caller_user_id=canonical_id)

    staging = asyncio.create_task(stage())
    merging = None
    try:
        await asyncio.wait_for(staged.wait(), timeout=5)
        merging = asyncio.create_task(merge())
        await asyncio.wait_for(merge_started.wait(), timeout=5)
        async def wait_for_database_lock():
            from sqlalchemy import text
            async with factory() as observer:
                while True:
                    waiting = await observer.scalar(text(
                        "SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = :pid"
                    ), {"pid": merge_pid})
                    await observer.commit()
                    if waiting:
                        return
                    if merging.done():
                        raise AssertionError("merge finished before waiting for the user lock")
                    await asyncio.sleep(0.02)
        await asyncio.wait_for(wait_for_database_lock(), timeout=5)
        release.set()
        await asyncio.wait_for(asyncio.gather(staging, merging), timeout=5)
    finally:
        release.set()
        await asyncio.gather(staging, return_exceptions=True)
        if merging is not None:
            if not merging.done():
                merging.cancel()
            await asyncio.gather(merging, return_exceptions=True)


async def test_full_merge_sums_balance_once(db, make_user):
    canonical = await make_user(balance=Decimal("100.00"))
    secondary = await make_user(balance=Decimal("50.00"))

    await _do_full_merge(db, canonical, secondary)

    await db.refresh(canonical)
    assert canonical.balance == Decimal("150.00")


async def test_integrations_use_active_ban_and_allow_expired_bans(client, db, make_user, cabinet_auth):
    now = datetime.now(timezone.utc)
    user = await make_user(is_banned=True, ban_until=now + timedelta(hours=1))
    headers = cabinet_auth(user)
    response = await client.get("/api/me/integrations", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == "user_banned"

    user.ban_until = now - timedelta(hours=1)
    await db.commit()
    response = await client.get("/api/me/integrations", headers=headers)
    assert response.status_code == 200, response.text
    await db.refresh(user)
    assert not user.is_banned


async def test_merge_confirmation_does_not_merge_a_banned_account(client, db, make_user, cabinet_auth):
    canonical = await make_user(balance=Decimal("100"))
    secondary = await make_user(balance=Decimal("50"), is_banned=True)
    token = await account_merge.create_merge_challenge(db, canonical, secondary, "discord")

    response = await client.post(
        "/api/me/integrations/merge/confirm", headers=cabinet_auth(canonical),
        json={"challenge_token": token},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "user_banned"
    await db.refresh(canonical)
    await db.refresh(secondary)
    assert canonical.balance == Decimal("100") and secondary.merged_into_user_id is None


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


@pytest.mark.parametrize("canonical_key,secondary_key,expected", [
    ("canonical@mail.ru", "secondary@mail.ru", "canonical@mail.ru"),
    (None, "secondary@mail.ru", "secondary@mail.ru"),
])
async def test_merge_preserves_platega_customer_key(db, make_user, canonical_key, secondary_key, expected):
    canonical = await make_user(platega_customer_key=canonical_key)
    secondary = await make_user(platega_customer_key=secondary_key)
    await _do_full_merge(db, canonical, secondary)
    await db.refresh(canonical)
    assert canonical.platega_customer_key == expected


async def test_platega_customer_key_not_transferred_when_only_preparing_merge(db, make_user):
    canonical = await make_user()
    secondary = await make_user(platega_customer_key="secondary@mail.ru", platega_customer_id="42")
    await account_merge.create_merge_challenge(db, canonical, secondary, "discord")
    await db.refresh(canonical)
    assert canonical.platega_customer_key is None
    assert canonical.platega_customer_id is None


async def test_merge_confirm_retries_deadlock_with_original_user_id(monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy.exc import DBAPIError
    from app.api.v1 import me_integrations

    class Deadlock(Exception):
        sqlstate = "40P01"

    class Session:
        rollbacks = 0
        async def rollback(self):
            self.rollbacks += 1

    async def allow(*args):
        return None

    calls = []
    async def merge(session, token, user_id):
        calls.append(user_id)
        if len(calls) == 1:
            raise DBAPIError("UPDATE", {}, Deadlock())
        return SimpleNamespace(canonical_user_id=user_id)

    monkeypatch.setattr(me_integrations, "reject_banned_user", allow)
    monkeypatch.setattr(me_integrations.account_merge, "execute_merge", merge)
    db = Session()
    result = await me_integrations.confirm_merge(me_integrations.MergeConfirmBody(challenge_token="token"),
                                                  current_user=SimpleNamespace(id=12), db=db)
    assert result.canonical_user_id == 12 and calls == [12, 12] and db.rollbacks == 1
