"""Durable subscription delivery intent and its dispatch fence.

This module deliberately does not perform network I/O. A caller must commit the
intent together with the charge, start dispatch under locks, and only then call
Remnawave outside the transaction. An already-started dispatch has an unknown
outcome and must be reconciled before another send.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AutopayAttempt, GiftCode, Payment, StarsReceipt, SubscriptionBalanceDebit, SubscriptionProvisioning, User,
)


# Only fields which affect the purchased entitlement are included. Unrelated
# activity timestamps and balance updates must not invalidate an operation.
ENTITLEMENT_USER_FIELDS = (
    "subscription_status", "subscription_expires_at", "subscription_state_locked",
    "subscription_frozen_at", "subscription_frozen_seconds", "subscription_segments_accounted_at", "current_plan_name",
    "current_plan_period_id", "plan_config_revision", "planless_migration_pending",
    "traffic_limit_override_bytes", "traffic_limit_override_permanent", "traffic_limit_override_source",
    "device_limit_override", "device_limit_override_permanent", "device_limit_override_source",
    "device_addon_count", "device_addon_pending_count", "device_addon_expires_at",
    "traffic_reset_anchor_at", "traffic_reset_last_at", "active_discount_promo_code",
    "active_discount_percent", "active_discount_plan_id", "active_discount_expires_at",
    "is_banned", "ban_until", "merged_into_user_id", "telegram_id", "username", "privilege_id",
    "remnawave_numeric_id", "remnawave_uuid", "remnawave_username", "remnawave_short_uuid",
    "remnawave_restore_pending", "remnawave_description", "remnawave_description_synced",
    "subscription_url", "traffic_limit_bytes", "referred_by_id", "was_referred",
)


class SubscriptionProvisioningConflict(Exception):
    """The saved operation is no longer safe to send automatically."""


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f"Unsupported subscription snapshot value: {type(value).__name__}")


def snapshot_user_entitlement(user: User) -> dict[str, Any]:
    return {field: _json_value(getattr(user, field)) for field in ENTITLEMENT_USER_FIELDS}


async def has_unresolved_autopay(db: AsyncSession, user_id: int) -> bool:
    """Call with the user locked to serialize against a new autopay charge."""
    return (await db.scalar(select(AutopayAttempt.id).where(
        AutopayAttempt.user_id == user_id,
        AutopayAttempt.status.in_(("charged_pending_provision", "autopay_reconciliation_required")),
    ).limit(1))) is not None


async def _has_paid_evidence(db: AsyncSession, payment: Payment, user: User) -> bool:
    # A recorded success is not sufficient while the provider reports a dispute.
    if payment.provider_dispute_status is not None or payment.status_check_requested_at is not None:
        return False
    if payment.provider == "balance":
        debit = await db.scalar(select(SubscriptionBalanceDebit).where(
            SubscriptionBalanceDebit.payment_id == payment.id,
            SubscriptionBalanceDebit.user_id == user.id,
        ))
        return bool(payment.currency == "RUB" and payment.payment_method == "balance"
                    and debit is not None and debit.amount == payment.amount
                    and debit.balance_after == debit.balance_before - debit.amount)
    if payment.provider == "gift":
        gift = await db.scalar(select(GiftCode).where(
            GiftCode.activation_payment_id == payment.id, GiftCode.activated_by_user_id == user.id,
            GiftCode.status == "activating",
        ))
        if (gift is None or gift.payment_id is None or gift.plan_id is None
                or payment.amount != 0
                or payment.plan_id != gift.plan_id or payment.plan_period_id != gift.plan_period_id):
            return False
        if gift.purchased_duration_days is not None and payment.gift_duration_days != gift.purchased_duration_days:
            return False
        purchase = await db.get(Payment, gift.payment_id)
        return bool(purchase is not None and purchase.payment_type == "gift" and purchase.status == "completed"
                    and purchase.provider_dispute_status is None and purchase.status_check_requested_at is None)
    if payment.provider == "telegram_stars":
        if not payment.external_id:
            return False
        receipt = await db.scalar(select(StarsReceipt).where(
            StarsReceipt.charge_id == payment.external_id, StarsReceipt.kind == "reservation",
        ))
        stars_amount = receipt.payload.get("stars_amount") if receipt is not None else None
        return bool(receipt is not None and receipt.payload.get("reservation_id") == str(payment.uuid)
                    and receipt.payload.get("telegram_id") == user.telegram_id
                    and type(stars_amount) is int and stars_amount > 0
                    and Decimal(stars_amount) == payment.provider_amount)
    from app.services.payment_checker import _provider_outcome
    return bool(payment.provider_confirmed_status and
                _provider_outcome(payment.provider, payment.provider_confirmed_status) == "success")


async def stage_subscription_provisioning(
    db: AsyncSession, payment: Payment, user: User, *, baseline: dict,
    entitlement: dict, request_snapshot: dict,
) -> SubscriptionProvisioning:
    """Stage an intent in the caller's locked business transaction; do not commit."""
    if payment.id is None or user.id is None or payment.user_id != user.id:
        raise SubscriptionProvisioningConflict("payment_owner_mismatch")
    locked_user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                                  .execution_options(populate_existing=True))
    locked_payment = await db.scalar(select(Payment).where(Payment.id == payment.id).with_for_update()
                                     .execution_options(populate_existing=True))
    if (locked_user is None or locked_payment is None or locked_payment.user_id != locked_user.id
            or locked_user.merged_into_user_id is not None):
        raise SubscriptionProvisioningConflict("payment_owner_mismatch")
    user, payment = locked_user, locked_payment
    if snapshot_user_entitlement(user) != baseline:
        raise SubscriptionProvisioningConflict("account_changed_retry")
    existing = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.payment_id == payment.id
    ))
    if existing is not None:
        if (existing.user_id != user.id or existing.baseline != baseline
                or existing.entitlement != entitlement or existing.request_snapshot != request_snapshot):
            raise SubscriptionProvisioningConflict("provisioning_intent_mismatch")
        return existing
    if payment.status != "pending" or payment.payment_type != "subscription" or payment.amount < 0:
        raise SubscriptionProvisioningConflict("payment_not_deliverable")
    if await has_unresolved_autopay(db, user.id):
        raise SubscriptionProvisioningConflict("autopay_in_progress")
    if not await _has_paid_evidence(db, payment, user):
        raise SubscriptionProvisioningConflict("payment_not_confirmed")
    active = await db.scalar(select(SubscriptionProvisioning.id).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
    ).limit(1))
    if active is not None:
        raise SubscriptionProvisioningConflict("user_provisioning_in_progress")
    intent = SubscriptionProvisioning(
        payment_id=payment.id, user_id=user.id, status="prepared", baseline=baseline,
        entitlement=entitlement, request_snapshot=request_snapshot,
    )
    payment.status = "provisioning"
    db.add(intent)
    await db.flush()
    return intent


async def charge_and_stage_balance_subscription(
    db: AsyncSession, payment: Payment, user_id: int, *, baseline: dict,
    entitlement: dict, request_snapshot: dict,
) -> SubscriptionProvisioning:
    """Lock, debit, record proof, and stage together; the caller commits once."""
    from sqlalchemy import inspect

    if (not inspect(payment).transient or payment.id is not None or payment.provider != "balance"
            or payment.currency != "RUB" or payment.payment_method != "balance"
            or payment.payment_type != "subscription" or payment.status != "pending"
            or payment.user_id != user_id or payment.amount is None or payment.amount < 0):
        raise SubscriptionProvisioningConflict("invalid_balance_purchase")
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None or user.merged_into_user_id is not None or snapshot_user_entitlement(user) != baseline:
        raise SubscriptionProvisioningConflict("account_changed_retry")
    if user.balance < payment.amount:
        raise SubscriptionProvisioningConflict("insufficient_balance")
    if await has_unresolved_autopay(db, user_id):
        raise SubscriptionProvisioningConflict("autopay_in_progress")
    active = await db.scalar(select(SubscriptionProvisioning.id).where(
        SubscriptionProvisioning.user_id == user_id,
        SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
    ).limit(1))
    if active is not None:
        raise SubscriptionProvisioningConflict("user_provisioning_in_progress")
    before = user.balance
    user.balance = before - payment.amount
    db.add(payment)
    await db.flush()
    db.add(SubscriptionBalanceDebit(payment_id=payment.id, user_id=user.id, amount=payment.amount,
                                    balance_before=before, balance_after=user.balance))
    await db.flush()
    return await stage_subscription_provisioning(
        db, payment, user, baseline=baseline, entitlement=entitlement, request_snapshot=request_snapshot,
    )


async def start_subscription_dispatch(db: AsyncSession, intent_id: int) -> bool:
    """Fence dispatch with User → Payment → intent locks, then commit before I/O."""
    identity = (await db.execute(select(
        SubscriptionProvisioning.user_id, SubscriptionProvisioning.payment_id,
    ).where(SubscriptionProvisioning.id == intent_id))).one_or_none()
    if identity is None or identity.user_id is None or identity.payment_id is None:
        await db.rollback()
        raise SubscriptionProvisioningConflict("provisioning_intent_missing")
    user = await db.scalar(select(User).where(User.id == identity.user_id).with_for_update()
                           .execution_options(populate_existing=True))
    payment = await db.scalar(select(Payment).where(Payment.id == identity.payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.id == intent_id
    ).with_for_update().execution_options(populate_existing=True))
    if (user is None or payment is None or intent is None or intent.user_id != user.id
            or intent.payment_id != payment.id or payment.user_id != user.id):
        await db.rollback()
        raise SubscriptionProvisioningConflict("provisioning_owner_changed")
    if payment.status != "provisioning":
        await db.rollback()
        raise SubscriptionProvisioningConflict("payment_not_deliverable")
    if intent.status != "prepared" or intent.dispatch_started_at is not None:
        await db.rollback()
        return False
    if (user.merged_into_user_id is not None or snapshot_user_entitlement(user) != intent.baseline
            or not await _has_paid_evidence(db, payment, user)):
        intent.status = "reconciliation_required"
        await db.commit()
        return False
    intent.status = "dispatching"
    intent.dispatch_started_at = datetime.now(timezone.utc)
    await db.commit()
    return True


async def finish_subscription_dispatch(db: AsyncSession, intent_id: int, apply_result) -> bool:
    """Apply a verified panel result under locks; ``apply_result`` must be synchronous.

    If the account changed while the panel was processing, preserve both the
    payment and intent for reconciliation instead of overwriting newer state.
    """
    import inspect

    identity = (await db.execute(select(
        SubscriptionProvisioning.user_id, SubscriptionProvisioning.payment_id,
    ).where(SubscriptionProvisioning.id == intent_id))).one_or_none()
    if identity is None or identity.user_id is None or identity.payment_id is None:
        await db.rollback()
        raise SubscriptionProvisioningConflict("provisioning_intent_missing")
    user = await db.scalar(select(User).where(User.id == identity.user_id).with_for_update()
                           .execution_options(populate_existing=True))
    payment = await db.scalar(select(Payment).where(Payment.id == identity.payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.id == intent_id
    ).with_for_update().execution_options(populate_existing=True))
    if (user is None or payment is None or intent is None or intent.user_id != user.id
            or intent.payment_id != payment.id or payment.user_id != user.id):
        await db.rollback()
        raise SubscriptionProvisioningConflict("provisioning_owner_changed")
    if intent.status == "completed" and payment.status == "completed":
        await db.commit()
        return True
    if intent.status != "dispatching" or intent.dispatch_started_at is None or payment.status != "provisioning":
        await db.rollback()
        raise SubscriptionProvisioningConflict("provisioning_not_in_flight")
    if (user.merged_into_user_id is not None or snapshot_user_entitlement(user) != intent.baseline
            or not await _has_paid_evidence(db, payment, user)):
        intent.status = "reconciliation_required"
        await db.commit()
        return False
    try:
        result = apply_result(user, payment, intent)
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError("apply_result must not perform asynchronous I/O")
        payment.status = "completed"
        payment.completed_at = datetime.now(timezone.utc)
        intent.status = "completed"
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return True
