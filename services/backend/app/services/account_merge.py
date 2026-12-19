import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AccountMerge, AccountMergeChallenge, ExternalLogin, Payment, SubscriptionProvisioning, User
from app.services import user_service
from app.services.external_auth.providers import PROVIDER_NAMES
from app.services.user.moderation import is_ban_active

_MAX_REFERRAL_CYCLE_HOPS = 20


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class MergeConflict:
    code: str


async def check_provider_overlap(
    db: AsyncSession, canonical: User, secondary: User, requested_provider: str | None = None
) -> MergeConflict | None:
    result = await db.execute(
        select(ExternalLogin).where(ExternalLogin.user_id.in_([canonical.id, secondary.id]))
    )
    rows = result.scalars().all()
    canonical_by_provider = {r.provider: r.provider_subject for r in rows if r.user_id == canonical.id}
    secondary_by_provider = {r.provider: r.provider_subject for r in rows if r.user_id == secondary.id}

    if requested_provider is not None:
        provider_exists = requested_provider in secondary_by_provider
        if requested_provider == "telegram":
            provider_exists = provider_exists or secondary.telegram_id is not None
        if provider_exists:
            return MergeConflict(f"{requested_provider}_profile_exists_support_required")

    for provider in PROVIDER_NAMES:
        if provider in canonical_by_provider and provider in secondary_by_provider:
            if canonical_by_provider[provider] != secondary_by_provider[provider]:
                return MergeConflict("provider_identity_conflict_support_required")

    telegram_case = classify_telegram_case(canonical, secondary)
    if telegram_case == "C":
        return MergeConflict("telegram_identity_conflict_support_required")

    return None


def classify_telegram_case(canonical: User, secondary: User) -> str:
    if canonical.telegram_id is None and secondary.telegram_id is not None:
        return "A"
    if canonical.telegram_id is not None and secondary.telegram_id is None:
        return "B"
    if canonical.telegram_id is not None and secondary.telegram_id is not None:
        if canonical.telegram_id != secondary.telegram_id:
            return "C"
    return "B"


async def check_merge_conflicts(
    db: AsyncSession, canonical: User, secondary: User, requested_provider: str | None = None
) -> MergeConflict | None:
    if await user_service.user_has_subscription_history(db, secondary):
        return MergeConflict("subscription_conflict_support_required")

    from app.services.telegram_auth import is_admin_telegram_id

    if secondary.telegram_id is not None and is_admin_telegram_id(secondary.telegram_id):
        return MergeConflict("account_merge_support_required")
    from app.models import AdminEmployee
    if await db.get(AdminEmployee, secondary.id) is not None:
        return MergeConflict("account_merge_support_required")

    overlap_conflict = await check_provider_overlap(db, canonical, secondary, requested_provider=requested_provider)
    if overlap_conflict is not None:
        return overlap_conflict

    return None


async def create_merge_challenge(db: AsyncSession, canonical: User, secondary: User, provider: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.add(AccountMergeChallenge(
        challenge_hash=_hash(raw_token),
        canonical_user_id=canonical.id,
        secondary_user_id=secondary.id,
        provider=provider,
        expires_at=now + timedelta(minutes=10),
    ))
    await db.commit()
    return raw_token


class MergeError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


async def _walk_referrer_chain_has_cycle(db: AsyncSession, start_user_id: int, target_user_id: int) -> bool:
    current_id = start_user_id
    for _ in range(_MAX_REFERRAL_CYCLE_HOPS):
        if current_id == target_user_id:
            return True
        user = await db.get(User, current_id)
        if user is None or user.referred_by_id is None:
            return False
        current_id = user.referred_by_id
    return True


async def execute_merge(db: AsyncSession, raw_challenge_token: str, caller_user_id: int) -> AccountMerge:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)
    challenge_hash = _hash(raw_challenge_token)

    result = await db.execute(
        select(AccountMergeChallenge).where(AccountMergeChallenge.challenge_hash == challenge_hash).with_for_update()
    )
    challenge = result.scalar_one_or_none()
    if challenge is None or challenge.consumed_at is not None or challenge.expires_at < datetime.now(timezone.utc):
        raise MergeError("challenge_invalid_or_expired")
    if challenge.canonical_user_id != caller_user_id:
        raise MergeError("challenge_owner_mismatch")

    canonical_id, secondary_id = challenge.canonical_user_id, challenge.secondary_user_id
    lower_id, higher_id = sorted((canonical_id, secondary_id))
    await db.execute(
        select(User).where(User.id == lower_id).with_for_update().execution_options(populate_existing=True)
    )
    await db.execute(
        select(User).where(User.id == higher_id).with_for_update().execution_options(populate_existing=True)
    )

    canonical = await db.get(User, canonical_id)
    secondary = await db.get(User, secondary_id)
    if canonical is None or secondary is None:
        raise MergeError("account_missing")
    if canonical.id == secondary.id or canonical.merged_into_user_id is not None or secondary.merged_into_user_id is not None:
        raise MergeError("account_changed_retry")
    # Staging a subscription also locks its user first. Holding both users here
    # makes this check atomic with respect to a new delivery intent.
    active_delivery = await db.scalar(select(SubscriptionProvisioning.id).where(
        SubscriptionProvisioning.user_id.in_((canonical_id, secondary_id)),
        SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
    ).limit(1))
    if active_delivery is not None:
        raise MergeError("user_provisioning_in_progress")
    # Expiring a ban through refresh_ban_state would commit and release the merge locks.
    if is_ban_active(canonical) or is_ban_active(secondary):
        raise MergeError("user_banned")

    conflict = await check_merge_conflicts(
        db, canonical, secondary, requested_provider=challenge.provider
    )
    if conflict is not None:
        raise MergeError(conflict.code)

    # Retain the canonical identity; inherit the secondary key only when the
    # canonical account has never created a Platega invoice.
    if canonical.platega_customer_key is None:
        canonical.platega_customer_key = secondary.platega_customer_key
        canonical.platega_customer_id = secondary.platega_customer_id

    telegram_case = classify_telegram_case(canonical, secondary)

    if telegram_case == "A":
        transferred_telegram_id = secondary.telegram_id
        secondary.telegram_id = None
        await db.flush()
        canonical.telegram_id = transferred_telegram_id
        telegram_login_result = await db.execute(
            select(ExternalLogin).where(ExternalLogin.user_id == secondary.id, ExternalLogin.provider == "telegram")
        )
        telegram_login = telegram_login_result.scalar_one_or_none()
        if telegram_login is not None:
            telegram_login.user_id = canonical.id

    # Both accounts' gift recipients depend on the merged balance/sign and
    # canonical payer identity. Prepare old holds before moving payments and
    # balance so elapsed time is settled under the previous owners.
    from app.services.subscription_state import prepare_buyer_hold_transition, finish_buyer_hold_transition
    now = datetime.now(timezone.utc)
    before_canonical = await prepare_buyer_hold_transition(db, canonical.id, now)
    before_secondary = await prepare_buyer_hold_transition(db, secondary.id, now)
    canonical.balance = canonical.balance + secondary.balance
    await db.execute(update(Payment).where(Payment.user_id == secondary.id).values(user_id=canonical.id))
    await db.flush()
    merge_intents = await finish_buyer_hold_transition(db, canonical.id, before_canonical, now=now)
    merge_intents.extend(await finish_buyer_hold_transition(db, secondary.id, before_secondary, now=now))

    if canonical.referred_by_id is None and secondary.referred_by_id is not None:
        has_cycle = await _walk_referrer_chain_has_cycle(db, secondary.referred_by_id, canonical.id)
        if has_cycle:
            raise MergeError("referral_conflict_support_required")
        canonical.referred_by_id = secondary.referred_by_id
        canonical.was_referred = True
    elif canonical.referred_by_id is not None and secondary.referred_by_id is not None:
        if canonical.referred_by_id != secondary.referred_by_id:
            raise MergeError("referral_conflict_support_required")

    referred_users_result = await db.execute(select(User).where(User.referred_by_id == secondary.id))
    for referred_user in referred_users_result.scalars().all():
        has_cycle = await _walk_referrer_chain_has_cycle(db, canonical.id, referred_user.id)
        if not has_cycle:
            referred_user.referred_by_id = canonical.id

    if secondary.is_banned:
        canonical.is_banned = True
    if secondary.trial_used:
        canonical.trial_used = True
    if secondary.first_topup_at is not None:
        if canonical.first_topup_at is None or secondary.first_topup_at < canonical.first_topup_at:
            canonical.first_topup_at = secondary.first_topup_at
    if canonical.username is None:
        canonical.username = secondary.username
    if canonical.first_name is None:
        canonical.first_name = secondary.first_name
    if canonical.last_name is None:
        canonical.last_name = secondary.last_name
    if canonical.terms_accepted_at is None:
        canonical.terms_accepted_at = secondary.terms_accepted_at

    other_logins_result = await db.execute(
        select(ExternalLogin).where(ExternalLogin.user_id == secondary.id, ExternalLogin.provider != "telegram")
    )
    for login in other_logins_result.scalars().all():
        login.user_id = canonical.id

    secondary_remote_id = secondary.remnawave_numeric_id
    merge_record = AccountMerge(
        canonical_user_id=canonical.id,
        secondary_user_id=secondary.id,
        canonical_user_id_snapshot=canonical.id,
        secondary_user_id_snapshot=secondary.id,
        provider=challenge.provider,
        actor_user_id=canonical.id,
        status="completed",
    )
    if secondary_remote_id is not None:
        from app.services import remnawave_profile_cleanup

        if remnawave_profile_cleanup.valid_profile_id(secondary_remote_id) is None:
            await db.rollback()
            raise MergeError("remnawave_cleanup_conflict")
        try:
            await remnawave_profile_cleanup.enqueue_account_merge_cleanup(
                db,
                profile_id=secondary_remote_id,
                source_user=secondary,
                canonical_user_id=canonical.id,
            )
        except remnawave_profile_cleanup.CleanupIntentConflict:
            await db.rollback()
            raise MergeError("remnawave_cleanup_conflict") from None
        except IntegrityError:
            await db.rollback()
            raise MergeError("merge_failed") from None

    secondary.merged_into_user_id = canonical.id
    secondary.remnawave_numeric_id = None
    secondary.remnawave_username = None
    secondary.remnawave_short_uuid = None
    secondary.subscription_url = None
    secondary.remnawave_profile_snapshot = None
    secondary.remnawave_description_synced = False
    db.add(merge_record)

    challenge.consumed_at = datetime.now(timezone.utc)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise MergeError("merge_failed")

    from app.services.subscription_state import dispatch_panel_intents
    await dispatch_panel_intents(db, merge_intents)
    await db.commit()
    from app.services.user import subscription_freeze
    await subscription_freeze.enforce_balance_hold(db, canonical.id)
    await db.refresh(merge_record)
    return merge_record
