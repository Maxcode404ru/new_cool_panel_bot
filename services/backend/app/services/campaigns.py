import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Campaign,
    CampaignAttribution,
    CampaignReward,
    PAYMENT_SYSTEM_PROVIDERS,
    Payment,
    Plan,
    PlanPeriod,
    Privilege,
    User,
)

logger = logging.getLogger(__name__)

_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,62}$")
_RESERVED_BOT_PAYLOAD_PREFIXES = ("login", "topup_", "pay_", "c_")
_CAMPAIGN_LINK_LOCK_NAMESPACE = 20261216
_CAMPAIGN_LINK_LOCK_KEY = 1
_REGISTRATION_METHODS = {"telegram", "google", "yandex", "discord", "github"}
CAMPAIGN_DISCOUNT_PAYMENT_CODE = "CAMPAIGN"


@dataclass(frozen=True)
class RegistrationPlanGrant:
    plan: Plan
    expires_at: datetime


def is_reserved_bot_payload(label: str) -> bool:
    lowered = label.lower()
    return any(lowered.startswith(prefix) for prefix in _RESERVED_BOT_PAYLOAD_PREFIXES)


def normalized_label(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not _LABEL_PATTERN.fullmatch(value):
        return None
    normalized = value.lower()
    if is_reserved_bot_payload(normalized):
        return None
    return normalized


async def acquire_campaign_link_lock(db: AsyncSession) -> None:
    """Serialize campaign-label/referral-code checks and writes in one transaction."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:namespace, :key)"),
        {"namespace": _CAMPAIGN_LINK_LOCK_NAMESPACE, "key": _CAMPAIGN_LINK_LOCK_KEY},
    )


async def resolve_campaign_id(db: AsyncSession, label: str | None) -> int | None:
    normalized = normalized_label(label)
    if normalized is None:
        return None
    return await db.scalar(select(Campaign.id).where(Campaign.label == normalized))


async def _load_registration_campaign(
    db: AsyncSession, campaign_id: int | None, campaign_label: str | None
) -> Campaign | None:
    if campaign_id is not None:
        return await db.scalar(
            select(Campaign).where(Campaign.id == campaign_id).with_for_update()
        )
    normalized = normalized_label(campaign_label)
    if normalized is None:
        return None
    return await db.scalar(
        select(Campaign).where(Campaign.label == normalized).with_for_update()
    )


async def apply_registration_campaign(
    db: AsyncSession,
    user: User,
    *,
    registration_method: str,
    campaign_id: int | None = None,
    campaign_label: str | None = None,
) -> RegistrationPlanGrant | None:
    if registration_method not in _REGISTRATION_METHODS:
        raise ValueError("invalid_registration_method")
    if user.registration_method is None:
        user.registration_method = registration_method

    existing = await db.get(CampaignAttribution, user.id)
    if existing is not None or user.campaign_id is not None:
        return None

    campaign = await _load_registration_campaign(db, campaign_id, campaign_label)
    if campaign is None:
        return None

    bonus_snapshot = [dict(bonus) for bonus in (campaign.bonuses or [{"type": "none"}])]
    user.campaign_id = campaign.id
    db.add(CampaignAttribution(
        user_id=user.id,
        campaign_id=campaign.id,
        registration_method=registration_method,
        bonus_snapshot=bonus_snapshot,
    ))

    plan_grant = None
    now = datetime.now(timezone.utc)
    for bonus in bonus_snapshot:
        kind = bonus.get("type")
        if kind == "none":
            continue
        if kind == "balance":
            amount = Decimal(str(bonus["amount_rub"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            from app.services.subscription_state import mutate_user_balance
            await mutate_user_balance(db, user, delta=amount)
            ledger = Payment(
                user_id=user.id,
                amount=amount,
                currency="RUB",
                provider="campaign",
                status="completed",
                payment_type="promo",
                payment_method="campaign",
                promo_type="balance_topup",
                completed_at=now,
                confirmation_method="campaign_registration_bonus",
            )
            db.add(ledger)
            reward = CampaignReward(
                user_id=user.id,
                campaign_id=campaign.id,
                kind=kind,
                status="granted",
                snapshot=dict(bonus),
                processed_at=now,
            )
            db.add(reward)
            await db.flush()
            reward.payment_id = ledger.id
        elif kind == "plan":
            plan = await db.get(Plan, bonus["plan_id"])
            if plan is None:
                logger.error("Campaign %s has an unavailable plan bonus %s", campaign.id, bonus["plan_id"])
                continue
            duration = bonus["duration"]
            period_id = None
            if duration["mode"] == "days":
                days = duration["days"]
            else:
                period = await db.scalar(
                    select(PlanPeriod).where(
                        PlanPeriod.id == duration["period_id"],
                        PlanPeriod.plan_id == plan.id,
                    )
                )
                if period is None:
                    logger.error(
                        "Campaign %s has an unavailable period bonus %s",
                        campaign.id,
                        duration["period_id"],
                    )
                    continue
                days = period.duration_days
                period_id = period.id
            expiry = now + timedelta(days=days)
            from app.services.subscription_segments import grant_personal_time
            await db.flush()
            await grant_personal_time(db, user, days * 86400, now)
            user.subscription_status = "active"
            user.subscription_expires_at = expiry
            user.current_plan_name = plan.name
            user.current_plan_period_id = period_id
            user.traffic_limit_bytes = plan.traffic_limit_bytes
            user.subscription_state_locked = False
            user.planless_migration_pending = False
            plan_grant = RegistrationPlanGrant(plan=plan, expires_at=expiry)
            db.add(CampaignReward(
                user_id=user.id,
                campaign_id=campaign.id,
                kind=kind,
                status="granted",
                snapshot={**bonus, "granted_at": now.isoformat(), "expires_at": expiry.isoformat()},
                processed_at=now,
            ))
        elif kind == "privilege":
            privilege = await db.get(Privilege, bonus["privilege_id"])
            if privilege is None:
                logger.error(
                    "Campaign %s has an unavailable privilege bonus %s",
                    campaign.id,
                    bonus["privilege_id"],
                )
                continue
            user.privilege_id = privilege.id
            db.add(CampaignReward(
                user_id=user.id,
                campaign_id=campaign.id,
                kind=kind,
                status="granted",
                snapshot=dict(bonus),
                processed_at=now,
            ))
        elif kind == "discount":
            db.add(CampaignReward(
                user_id=user.id,
                campaign_id=campaign.id,
                kind=kind,
                status="active",
                snapshot=dict(bonus),
            ))
        elif kind == "cashback":
            db.add(CampaignReward(
                user_id=user.id,
                campaign_id=campaign.id,
                kind=kind,
                status="pending",
                snapshot=dict(bonus),
            ))
    await db.flush()
    return plan_grant


async def provision_registration_plan(
    db: AsyncSession, user: User, grant: RegistrationPlanGrant | None
) -> None:
    if grant is None:
        return
    await db.commit()
    try:
        from app.services.user.provisioning import provision_remnawave

        await provision_remnawave(
            db,
            user,
            expire_at=grant.expires_at,
            traffic_limit_bytes=grant.plan.traffic_limit_bytes,
            plan=grant.plan,
        )
    except Exception as exc:
        logger.warning("Campaign plan bonus provisioning failed for user %s: %s", user.id, exc)


async def discount_percent(db: AsyncSession, user_id: int, plan_id: int) -> int:
    attribution = await db.get(CampaignAttribution, user_id)
    if attribution is None:
        return 0
    for bonus in attribution.bonus_snapshot:
        if bonus.get("type") == "discount":
            return int(bonus["percent"])
    return 0


async def apply_first_topup_cashback(
    db: AsyncSession, user: User, payment: Payment
) -> Decimal | None:
    if payment.payment_type != "balance" or payment.provider not in PAYMENT_SYSTEM_PROVIDERS:
        return None
    reward = await db.scalar(
        select(CampaignReward)
        .where(
            CampaignReward.user_id == user.id,
            CampaignReward.kind == "cashback",
            CampaignReward.status == "pending",
        )
        .with_for_update()
    )
    if reward is None:
        return None

    now = datetime.now(timezone.utc)
    value = Decimal(str(reward.snapshot["value"]))
    minimum = Decimal(str(reward.snapshot["min_topup_rub"]))
    reward.status = "skipped"
    reward.processed_at = now
    if payment.amount < minimum:
        return Decimal("0.00")

    if reward.snapshot["mode"] == "percent":
        amount = (payment.amount * value / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        amount = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if amount <= 0:
        return Decimal("0.00")

    from app.services.subscription_state import mutate_user_balance
    balance_intents = await mutate_user_balance(db, user, delta=amount)
    credit = Payment(
        user_id=user.id,
        amount=amount,
        currency="RUB",
        provider="campaign",
        status="completed",
        payment_type="promo",
        payment_method="campaign",
        promo_type="balance_topup",
        completed_at=now,
        confirmation_method="campaign_cashback",
    )
    db.add(credit)
    reward.status = "granted"
    await db.flush()
    reward.payment_id = credit.id
    return balance_intents
