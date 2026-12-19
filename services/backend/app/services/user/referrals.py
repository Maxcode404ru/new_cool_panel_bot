from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
import logging
import re
import secrets

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PAYMENT_SYSTEM_PROVIDERS, Campaign, Payment, ReferralCode, ReferralEarning, User
from app.services import notify

logger = logging.getLogger(__name__)


_REFERRAL_CODE_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


_REFERRAL_CODE_LENGTH = 8


_REFERRAL_CODE_GEN_MAX_ATTEMPTS = 20


_CUSTOM_REFERRAL_CODE_MIN_LENGTH = 3


_CUSTOM_REFERRAL_CODE_MAX_LENGTH = 20


_CUSTOM_REFERRAL_CODE_RE = re.compile(
    rf"^[A-Z0-9]{{{_CUSTOM_REFERRAL_CODE_MIN_LENGTH},{_CUSTOM_REFERRAL_CODE_MAX_LENGTH}}}$"
)


_RESERVED_CUSTOM_REFERRAL_CODE_PREFIX = "login"


_REFERRAL_CODE_UNIQUE_CONSTRAINTS = ("users_referral_code_key", "referral_codes_code_key")


def is_referral_payment(payment: Payment) -> bool:
    return (
        payment.status == "completed"
        and payment.provider in PAYMENT_SYSTEM_PROVIDERS
        and payment.amount is not None
        and payment.amount > 0
    )


@dataclass(frozen=True)
class _ReferralRewardOutcome:
    user: User
    referrer: User | None
    topup_amount: Decimal
    cashback: Decimal
    referrer_bonus: Decimal
    referred_bonus: Decimal
    referrer_total: Decimal
    is_first: bool


def mask_referral_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    local, domain = email.rsplit("@", 1)
    if not local or not domain:
        return None
    visible_length = max(1, len(local) // 2)
    masked_length = max(1, len(local) - visible_length)
    return f"{local[:visible_length]}{'*' * masked_length}@{domain}"


def referral_display_name(
    user: User, openid_identity: tuple[str | None, str | None] | None = None
) -> str:
    if user.first_name:
        return user.first_name
    if user.username:
        return user.username

    display_name, email = openid_identity or (None, None)
    if display_name:
        return mask_referral_email(display_name) or display_name
    return mask_referral_email(email) or "Пользователь"


def _is_referral_code_conflict(exc: IntegrityError) -> bool:
    return any(name in str(exc.orig) for name in _REFERRAL_CODE_UNIQUE_CONSTRAINTS)


def _generate_referral_code_candidate() -> str:
    return "".join(secrets.choice(_REFERRAL_CODE_ALPHABET) for _ in range(_REFERRAL_CODE_LENGTH))


async def generate_unique_referral_code(db: AsyncSession) -> str:
    from app.services.campaigns import acquire_campaign_link_lock

    await acquire_campaign_link_lock(db)
    for _ in range(_REFERRAL_CODE_GEN_MAX_ATTEMPTS):
        candidate = _generate_referral_code_candidate()
        referral = await db.scalar(
            select(ReferralCode.id).where(func.lower(ReferralCode.code) == candidate.lower()).limit(1)
        )
        if referral is not None:
            continue
        campaign = await db.scalar(
            select(Campaign.id).where(func.lower(Campaign.label) == candidate.lower()).limit(1)
        )
        if campaign is not None:
            continue
        user_conflict = await db.scalar(
            select(User.id).where(func.lower(User.referral_code) == candidate.lower()).limit(1)
        )
        if user_conflict is None:
            return candidate
    raise RuntimeError("failed to generate a unique referral code after max attempts")


async def set_custom_referral_code(db: AsyncSession, user: User, new_code: str) -> tuple[bool, str]:
    code = (new_code or "").strip().upper()
    if not _CUSTOM_REFERRAL_CODE_RE.match(code):
        return False, "invalid_format"
    from app.services.campaigns import acquire_campaign_link_lock

    await acquire_campaign_link_lock(db)
    campaign_conflict = await db.scalar(
        select(Campaign.id).where(func.lower(Campaign.label) == code.lower()).limit(1)
    )
    if campaign_conflict is not None:
        return False, "taken"
    if code == user.referral_code:
        return True, "ok"

    original_result = await db.execute(
        select(ReferralCode).where(ReferralCode.user_id == user.id, ReferralCode.kind == "auto")
    )
    original = original_result.scalar_one()

    custom_result = await db.execute(
        select(ReferralCode).where(ReferralCode.user_id == user.id, ReferralCode.kind == "custom")
    )
    custom_row = custom_result.scalar_one_or_none()

    if code == original.code:
        if custom_row is not None:
            await db.delete(custom_row)
        user.referral_code = code
        await db.commit()
        await db.refresh(user)
        return True, "ok"

    if code.lower().startswith(_RESERVED_CUSTOM_REFERRAL_CODE_PREFIX):
        return False, "invalid_format"

    owner_result = await db.execute(select(ReferralCode.user_id).where(ReferralCode.code == code))
    owner_id = owner_result.scalar_one_or_none()
    if owner_id is not None and owner_id != user.id:
        return False, "taken"

    if custom_row is not None:
        custom_row.code = code
    else:
        db.add(ReferralCode(user_id=user.id, code=code, kind="custom"))
    user.referral_code = code
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if _is_referral_code_conflict(exc):
            return False, "taken"
        raise
    await db.refresh(user)
    return True, "ok"


async def try_bind_referral(db: AsyncSession, user: User, code: str) -> tuple[bool, str]:
    code = (code or "").strip().upper()
    if not code:
        return False, "empty"
    result = await db.execute(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if user is None:
        return False, "not_found"
    if user.referred_by_id is not None or user.was_referred:
        return False, "already_bound"
    if user.first_topup_at is not None:
        return False, "topup_locked"
    paid_id = await db.scalar(
        select(Payment.id).where(
            Payment.user_id == user.id, Payment.status == "completed",
            Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS), Payment.amount > 0,
        ).limit(1)
    )
    if paid_id is not None:
        return False, "topup_locked"

    campaign_conflict = await db.scalar(
        select(Campaign.id).where(func.lower(Campaign.label) == code.lower()).limit(1)
    )
    if campaign_conflict is not None:
        return False, "not_found"

    result = await db.execute(
        select(User).join(ReferralCode, ReferralCode.user_id == User.id).where(ReferralCode.code == code)
    )
    referrer = result.scalar_one_or_none()
    if not referrer:
        return False, "not_found"
    hops = 0
    while referrer.merged_into_user_id is not None and hops < 5:
        referrer = await db.get(User, referrer.merged_into_user_id)
        hops += 1
    if not referrer:
        return False, "not_found"
    if referrer.id == user.id:
        return False, "self_referral"

    user.referred_by_id = referrer.id
    user.was_referred = True
    await db.commit()
    await db.refresh(user)
    return True, "ok"


async def mark_first_topup(db: AsyncSession, user: User) -> None:
    if user.first_topup_at is not None:
        return
    user.first_topup_at = datetime.now(timezone.utc)


def _payment_time(payment: Payment) -> datetime:
    return payment.completed_at or payment.created_at or datetime.now(timezone.utc)


async def _has_referral_bonus(db: AsyncSession, user_id: int) -> bool:
    bonus_id = await db.scalar(
        select(ReferralEarning.id)
        .where(ReferralEarning.referred_id == user_id, ReferralEarning.is_bonus.is_(True))
        .limit(1)
    )
    return bonus_id is not None


async def _apply_referral_reward(
    db: AsyncSession,
    user: User,
    topup_amount: Decimal,
    payment_id: int | None = None,
    first_topup_at: datetime | None = None,
) -> _ReferralRewardOutcome | None:
    payment = await db.get(Payment, payment_id) if payment_id is not None else None
    if payment_id is not None:
        if payment is None or not is_referral_payment(payment):
            return None
        if payment.referral_reward_processed_at is not None:
            return None

    locked_user_result = await db.execute(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    user = locked_user_result.scalar_one_or_none()
    if user is None:
        if payment is not None:
            payment.referral_reward_processed_at = datetime.now(timezone.utc)
            await db.commit()
        return None

    if payment is not None:
        # Another transaction can complete the reward while we wait for the user lock.
        await db.refresh(payment, attribute_names=["referral_reward_processed_at"])
        if payment.referral_reward_processed_at is not None:
            return None
        existing_reward = await db.scalar(
            select(ReferralEarning.id).where(ReferralEarning.payment_id == payment.id).limit(1)
        )
        if existing_reward is not None:
            payment.referral_reward_processed_at = datetime.now(timezone.utc)
            await db.commit()
            return None

    is_first = user.first_topup_at is None and not await _has_referral_bonus(db, user.id)
    if user.first_topup_at is None:
        user.first_topup_at = first_topup_at or datetime.now(timezone.utc)

    if payment is not None:
        payment.referral_reward_processed_at = datetime.now(timezone.utc)

    if not user.referred_by_id and not user.was_referred:
        await db.commit()
        return None

    from app.services.referral_settings import get_effective_referral_settings

    referrer: User | None = None
    if user.referred_by_id:
        referrer_result = await db.execute(
            select(User).where(User.id == user.referred_by_id).with_for_update().execution_options(populate_existing=True)
        )
        referrer = referrer_result.scalar_one_or_none()

    referred_settings = await get_effective_referral_settings(db, user)
    referrer_settings = await get_effective_referral_settings(db, referrer)

    meets_bonus_threshold = is_first and topup_amount >= Decimal(str(referred_settings.bonus_min_topup))

    cashback = Decimal("0")
    referrer_bonus = Decimal("0")
    referred_bonus = Decimal("0")

    if referrer:
        cashback = (
            topup_amount * referrer_settings.cashback_percent / Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        if meets_bonus_threshold:
            referrer_bonus = Decimal(str(referrer_settings.referrer_bonus))
            referred_bonus = Decimal(str(referred_settings.referred_bonus))
    elif meets_bonus_threshold:
        referred_bonus = Decimal(str(referred_settings.referred_bonus))

    referrer_total = cashback + referrer_bonus
    from app.services.subscription_state import dispatch_panel_intents, mutate_user_balance
    reward_intents: list[int] = []

    if referrer and referrer_total > 0:
        reward_intents.extend(await mutate_user_balance(db, referrer, delta=referrer_total))
        referrer.referral_cashback_total += referrer_total
        for kind, amount in (("cashback", cashback), ("referrer_bonus", referrer_bonus)):
            if amount > 0:
                db.add(
                    ReferralEarning(
                        referrer_id=referrer.id,
                        referred_id=user.id,
                        payment_id=payment_id,
                        amount=amount,
                        is_bonus=kind == "referrer_bonus",
                        kind=kind,
                    )
                )
        logger.info(
            "Referral reward: referrer=user:%s +%s RUB (cashback=%s bonus=%s) ← user:%s topup=%s",
            referrer.id, referrer_total, cashback, referrer_bonus,
            user.id, topup_amount,
        )

    if referred_bonus > 0:
        reward_intents.extend(await mutate_user_balance(db, user, delta=referred_bonus))
        db.add(
            ReferralEarning(
                referrer_id=None,
                referred_id=user.id,
                payment_id=payment_id,
                amount=referred_bonus,
                is_bonus=True,
                kind="referred_bonus",
            )
        )
        logger.info(
            "Referral first-topup bonus: referred=user:%s +%s RUB%s",
            user.id, referred_bonus, "" if referrer else " (original referrer deleted)",
        )

    await db.commit()
    await dispatch_panel_intents(db, reward_intents)

    return _ReferralRewardOutcome(
        user=user,
        referrer=referrer,
        topup_amount=topup_amount,
        cashback=cashback,
        referrer_bonus=referrer_bonus,
        referred_bonus=referred_bonus,
        referrer_total=referrer_total,
        is_first=is_first,
    )


async def _notify_referral_reward(outcome: _ReferralRewardOutcome) -> None:
    try:
        from app.services.telegram_notify import send_to_user

        if (
            outcome.referrer
            and outcome.referrer_total > 0
            and outcome.referrer.telegram_id is not None
            and not outcome.referrer.is_banned
        ):
            parts = [f"💰 <b>+{int(outcome.cashback)} ₽</b> — реферальный кэшбэк"]
            if outcome.referrer_bonus > 0:
                parts.append(f"🎁 <b>+{int(outcome.referrer_bonus)} ₽</b> — бонус за первое пополнение реферала")
            parts.append(f"\nВаш баланс: <b>{int(outcome.referrer.balance)} ₽</b>")
            await send_to_user(outcome.referrer.telegram_id, "\n".join(parts))
        if (
            outcome.referred_bonus > 0
            and outcome.user.telegram_id is not None
            and not outcome.user.is_banned
        ):
            await send_to_user(
                outcome.user.telegram_id,
                f"🎁 <b>+{int(outcome.referred_bonus)} ₽</b> — бонус за первое пополнение!\n"
                f"\nВаш баланс: <b>{int(outcome.user.balance)} ₽</b>",
            )
    except Exception as exc:
        logger.warning("Failed to send referral bot notifications: %s", exc)

    if outcome.referrer and outcome.referrer_total > 0 and outcome.referrer.telegram_id is not None:
        await notify.notify_referral_reward(
            referrer_name=outcome.referrer.first_name or "—",
            referrer_username=outcome.referrer.username,
            referrer_telegram_id=outcome.referrer.telegram_id,
            referrer_reward=outcome.referrer_total,
            referred_name=outcome.user.first_name or "—",
            referred_username=outcome.user.username,
            referred_telegram_id=outcome.user.telegram_id or 0,
            topup_amount=outcome.topup_amount,
            cashback=outcome.cashback,
            referrer_bonus=outcome.referrer_bonus,
            referred_bonus=outcome.referred_bonus,
            is_first=outcome.is_first,
        )


async def process_referral_reward(
    db: AsyncSession,
    user: User,
    topup_amount: Decimal,
    payment_id: int | None = None,
) -> None:
    outcome = await _apply_referral_reward(db, user, topup_amount, payment_id=payment_id)
    if outcome is not None:
        await _notify_referral_reward(outcome)


async def process_referral_payment(db: AsyncSession, payment: Payment) -> None:
    if not is_referral_payment(payment) or payment.user_id is None:
        return

    user = await db.get(User, payment.user_id)
    if user is None:
        payment.referral_reward_processed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    outcome = await _apply_referral_reward(
        db,
        user,
        payment.amount,
        payment_id=payment.id,
        first_topup_at=_payment_time(payment),
    )
    if outcome is not None:
        await _notify_referral_reward(outcome)


async def reconcile_referral_rewards(
    db: AsyncSession, *, batch_size: int = 200
) -> dict[str, int]:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")

    summary = {"scanned": 0, "repaired": 0, "already_recorded": 0}
    last_payment_id = 0

    while True:
        result = await db.execute(
            select(Payment)
            .where(
                Payment.id > last_payment_id,
                Payment.status == "completed",
                Payment.referral_reward_processed_at.is_(None),
                Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS),
                Payment.amount > 0,
            )
            .order_by(Payment.id)
            .limit(batch_size)
        )
        payments = list(result.scalars().all())
        if not payments:
            break

        for payment in payments:
            last_payment_id = payment.id
            summary["scanned"] += 1
            user = await db.get(User, payment.user_id)
            if user is None:
                payment.referral_reward_processed_at = datetime.now(timezone.utc)
                await db.commit()
                summary["already_recorded"] += 1
                continue

            existing_reward = await db.scalar(
                select(ReferralEarning.id)
                .where(ReferralEarning.payment_id == payment.id)
                .limit(1)
            )
            if existing_reward is not None:
                payment.referral_reward_processed_at = datetime.now(timezone.utc)
                await db.commit()
                summary["already_recorded"] += 1
                continue

            outcome = await _apply_referral_reward(
                db,
                user,
                payment.amount,
                payment_id=payment.id,
                first_topup_at=_payment_time(payment),
            )
            if outcome is not None and (outcome.referrer_total > 0 or outcome.referred_bonus > 0):
                summary["repaired"] += 1

    return summary
