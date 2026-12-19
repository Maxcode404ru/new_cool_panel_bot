import asyncio
import logging
import re
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import InvoiceCallback, Payment, Plan, User
from app.services import gifts
from app.services import heleket as heleket_svc
from app.services import pay2328 as pay2328_svc
from app.services import notify
from app.services import remnawave
from app.services import payment_disputes
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import cispay as cispay_svc
from app.services import anore as anore_svc
from app.services import rollypay as rollypay_svc
from app.services import telegram_notify
from app.services import user_service
from app.services.user import subscription_freeze
from app.services.payment_settings import get_payment_settings
from app.services.worker_lock import run_singleton
from app.services.refund_observation_lock import lock_refund_observation
from app.services.status_observations import has_status_observations, resolve_status_observations
from app.services.subscription_segments import lock_accounting

logger = logging.getLogger(__name__)
_CHECK_INTERVAL_SECONDS = 60
_IMMEDIATE_SHUTDOWN_TIMEOUT_SECONDS = 5
_PAYMENT_CHECK_PAGE_SIZE = 500
_IMMEDIATE_QUEUE_MAXSIZE = 500
_IMMEDIATE_WORKER_COUNT = 4
_CHECKABLE_PROVIDERS = ("heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay")
_SETTLED_CHECK_PROVIDERS = ("platega", "cispay", "rollypay")


def mark_payment_check_requested(payment: Payment, now: datetime | None = None) -> None:
    """Advance the row-locked request marker even if clocks repeat or move backwards."""
    marker = now or datetime.now(timezone.utc)
    for previous in (payment.status_check_requested_at, payment.last_checked_at, payment.provider_confirmed_at):
        if previous is not None and marker <= previous:
            marker = previous + timedelta(microseconds=1)
    payment.status_check_requested_at = marker


async def _get_user_telegram_id(db: AsyncSession, payment: Payment) -> int | None:
    return await db.scalar(select(User.telegram_id).where(
        User.id == payment.user_id,
        User.is_banned.is_(False),
    ))


async def _notify_webhook_balance_completion(payment: Payment, user: User) -> None:
    if user.telegram_id is None or user.is_banned:
        return
    now = datetime.now(timezone.utc)
    has_subscription = bool(user.subscription_expires_at and user.subscription_expires_at > now)
    sub_text = "💎 Продлить подписку" if has_subscription else "💎 Купить подписку"
    await telegram_notify.send_to_user(
        user.telegram_id,
        f"✅ <b>Баланс пополнен на {int(payment.amount)} ₽!</b>\n\n"
        f"Ваш баланс: <b>{int(user.balance)} ₽</b>",
        reply_markup={
            "inline_keyboard": [
                [{"text": "👤 Профиль", "callback_data": "ui:close"}],
                [{"text": sub_text, "callback_data": "menu:subscribe"}],
            ]
        },
    )


async def _notify_webhook_terminal_status(
    telegram_id: int | None, provider_status: str
) -> None:
    if telegram_id is None:
        return
    if provider_status == heleket_svc.STATUS_WRONG_AMOUNT:
        text = (
            "⚠️ <b>Платёж получен, но сумма не совпадает.</b>\n\n"
            "Подписка не активирована. Обратитесь в поддержку — мы разберёмся."
        )
    elif provider_status == heleket_svc.STATUS_CANCEL:
        text = "❌ <b>Платёж отменён.</b>\n\nЕсли хотите попробовать снова — вернитесь в бот."
    else:
        return
    await telegram_notify.send_to_user(telegram_id, text)


async def _fetch_provider_status(
    provider: str,
    external_id: str | None,
    expected: (
        moxin_svc.ExpectedPayment
        | pay2328_svc.ExpectedPayment
        | cispay_svc.ExpectedPayment
        | rollypay_svc.ExpectedPayment
        | None
    ) = None,
) -> str:
    if not external_id:
        raise ValueError("payment has no external_id")

    if provider == "heleket":
        info = await heleket_svc.get_payment_info(external_id)
        return info.get("payment_status") or info.get("status") or ""
    if provider == "platega":
        info = await platega_svc.get_transaction_status(external_id)
        return info.get("status") or ""
    if provider == "moxin" and expected is not None:
        async with AsyncSessionFactory() as db:
            credentials = await moxin_svc.get_credentials(db)
        return await moxin_svc.get_payment_status(credentials, expected)
    if provider == "2328pay" and expected is not None:
        async with AsyncSessionFactory() as db:
            credentials = await pay2328_svc.get_credentials(db)
        return await pay2328_svc.get_payment_status(credentials, expected)
    if provider == "cispay" and expected is not None:
        async with AsyncSessionFactory() as db:
            credentials = await cispay_svc.get_credentials(db)
        return await cispay_svc.get_payment_status(credentials, expected)
    if provider == "rollypay" and expected is not None:
        async with AsyncSessionFactory() as db:
            credentials = await rollypay_svc.get_credentials(db)
        return await rollypay_svc.get_payment_status(credentials, expected)
    raise ValueError(f"unsupported payment provider: {provider}")


TERMINAL_STATUSES = ("completed", "failed", "cancelled", "wrong_amount", "refunded")


def _provider_outcome(provider: str, provider_status: str) -> str | None:
    if provider == "heleket":
        success, fail = heleket_svc.FINAL_SUCCESS_STATUSES, heleket_svc.FINAL_FAIL_STATUSES
    elif provider == "platega":
        success, fail = {platega_svc.SUCCESS_STATUS}, platega_svc.FAIL_STATUSES
    elif provider == "moxin":
        success, fail = {moxin_svc.SUCCESS_STATUS}, moxin_svc.FAIL_STATUSES
    elif provider == "2328pay":
        success, fail = {"paid", "overpaid"}, set()
    elif provider == "cispay":
        success, fail = {cispay_svc.SUCCESS_STATUS}, cispay_svc.FAIL_STATUSES
    elif provider == "anore":
        success, fail = {anore_svc.SUCCESS_STATUS}, anore_svc.FAIL_STATUSES
    elif provider == "rollypay":
        success = {rollypay_svc.SUCCESS_STATUS}
        fail = rollypay_svc.FAIL_STATUSES | rollypay_svc.REFUND_STATUSES
    else:
        return None
    if provider_status in success:
        return "success"
    if provider_status in fail:
        return "fail"
    return "pending"


def _track_pending_dispute(payment: Payment, provider_status: str, now: datetime) -> None:
    if payment.provider in ("2328pay", "heleket"):
        if provider_status in ("refund_process", "refund_paid", "refund_fail"):
            # A refund status does not establish that the original payment
            # was never received, nor the amount actually refunded.
            payment.status = "reconciliation"
            payment.provider_dispute_status = provider_status
            payment.provider_dispute_at = now
            logger.error("%s payment %s has refund status %s and requires reconciliation",
                         payment.provider, payment.id, provider_status)
            return
    if payment.provider == "2328pay":
        if provider_status in ("cancel", "aml_lock"):
            if provider_status == "aml_lock" and payment.provider_dispute_status != "aml_lock":
                logger.error("2328 Pay payment %s is held for provider review", payment.id)
            payment.provider_dispute_status = provider_status
            payment.provider_dispute_at = now
        elif provider_status in ("paid", "overpaid"):
            payment.provider_dispute_status = None
            payment.provider_dispute_at = now
        return
    if payment.provider != "platega":
        return
    disputed = provider_status == platega_svc.DISPUTED_STATUS
    if disputed and payment.provider_dispute_status is None:
        payment.provider_dispute_status = platega_svc.DISPUTED_STATUS
        payment.provider_dispute_at = now
        logger.warning("Pending payment %s (%s) is disputed by the provider", payment.id, payment.provider)
    elif not disputed and payment.provider_dispute_status is not None:
        payment.provider_dispute_status = None
        payment.provider_dispute_at = now


def _log_terminal_status(payment: Payment, provider_status: str, confirmation_method: str) -> None:
    logger.info(
        "Payment %s (%s) finalized: status=%s provider_status=%s confirmed_by=%s",
        payment.id, payment.provider, payment.status, provider_status or "unknown", confirmation_method,
    )


async def _mark_wrong_amount(
    db: AsyncSession, payment: Payment, provider_status: str, confirmation_method: str
) -> str:
    user = await db.get(User, payment.user_id) if payment.user_id is not None else None
    telegram_id = await _get_user_telegram_id(db, payment) if confirmation_method == "webhook" else None
    payment.status = "wrong_amount"
    payment.completed_at = datetime.now(timezone.utc)
    payment.confirmation_method = confirmation_method
    await db.commit()
    _log_terminal_status(payment, provider_status, confirmation_method)
    try:
        await notify.notify_payment_failed(
            name=f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None,
            username=user.username if user else None,
            telegram_id=user.telegram_id if user else telegram_id,
            payment_id=payment.id,
            provider=payment.provider,
            amount=payment.amount,
            reason="wrong_amount",
        )
    except Exception as exc:
        logger.warning("Failed to send payment-failed notification for %s: %s", payment.id, exc)
    await _notify_webhook_terminal_status(telegram_id, provider_status)
    return "wrong_amount"


async def _finalize_confirmed(db: AsyncSession, payment: Payment, confirmation_method: str) -> str:
    provider_status = payment.provider_confirmed_status or ""
    outcome = _provider_outcome(payment.provider, provider_status)
    if payment.provider == "2328pay" and provider_status in ("refund_process", "refund_paid", "refund_fail"):
        _track_pending_dispute(payment, provider_status, datetime.now(timezone.utc))
        await db.commit()
        return "processing"
    if outcome not in ("success", "fail"):
        return "unsupported"

    payment_id, provider = payment.id, payment.provider
    updated_user: User | None = None
    telegram_id: int | None = None
    try:
        if outcome == "success":
            if payment.payment_type == "balance":
                updated_user = await user_service.complete_balance_payment(
                    db, payment, confirmation_method=confirmation_method
                )
            elif payment.payment_type == "gift":
                updated_user, _ = await gifts.complete_gift_payment(
                    db, payment, confirmation_method=confirmation_method
                )
            else:
                updated_user = await user_service.complete_subscription_payment(
                    db, payment, confirmation_method=confirmation_method
                )
            await db.commit()
            if updated_user is not None and updated_user.balance < 0:
                await subscription_freeze.enforce_balance_hold(db, updated_user.id)
        else:
            if confirmation_method == "webhook" and provider_status == heleket_svc.STATUS_CANCEL:
                telegram_id = await _get_user_telegram_id(db, payment)
            await user_service.mark_payment_failed(db, payment, confirmation_method=confirmation_method)
    except remnawave.RemnawaveSquadNotFound:
        plan = await db.get(Plan, payment.plan_id) if payment.plan_id is not None else None
        snapshot = (SimpleNamespace(id=plan.id, name=plan.name, config_revision=plan.config_revision,
                                    squad_ids=list(plan.squad_ids or [])) if plan else None)
        await db.rollback()
        if snapshot is not None:
            from app.services.user.provisioning import _auto_disable_plan_for_squad_failure

            try:
                await _auto_disable_plan_for_squad_failure(snapshot, attempts=3)
            except Exception:
                logger.exception("Failed to disable plan %s after payment delivery failed", snapshot.id)
        await lock_accounting(db)
        current, identity_valid = await _lock_payment_for_status(db, payment_id)
        if current is not None and identity_valid and current.status == "pending":
            current.status = "reconciliation"
            logger.error("Payment %s needs reconciliation: plan squad unavailable during delivery", payment_id)
            await db.commit()
        return "processing"
    except Exception:
        logger.exception(
            "Payment finalization failed for payment %s (%s); provider confirmation retained for retry",
            payment_id,
            provider,
        )
        await db.rollback()
        current = await db.scalar(select(Payment.status).where(Payment.id == payment_id))
        return current if current in TERMINAL_STATUSES else "processing"

    if payment.status not in TERMINAL_STATUSES:
        return "processing"
    _log_terminal_status(payment, provider_status, confirmation_method)
    if payment.status == "completed":
        if confirmation_method == "webhook" and payment.payment_type == "balance" and updated_user:
            await _notify_webhook_balance_completion(payment, updated_user)
    elif payment.status == "failed":
        await _notify_webhook_terminal_status(telegram_id, provider_status)
    return payment.status


async def _apply_provider_status(
    db: AsyncSession,
    payment: Payment,
    provider_status: str,
    confirmation_method: str,
    rub_amount: Decimal | None = None,
) -> str:
    await lock_accounting(db)
    now = datetime.now(timezone.utc)
    payment.last_checked_at = now
    payment.check_count += 1
    if rub_amount is not None:
        payment.provider_rub_amount = rub_amount

    if (payment.provider == "heleket" and payment.status == "pending"
            and payment.provider_order_id is None and payment.provider_amount is None
            and provider_status in heleket_svc.FINAL_SUCCESS_STATUSES):
        # Legacy Heleket rows predate the amount/reference snapshot. Their
        # paid status cannot prove the credited amount safely.
        payment.status = "reconciliation"
        payment.provider_dispute_status = "legacy_amount_unverified"
        payment.provider_dispute_at = now
        await db.commit()
        logger.error(
            "Heleket legacy payment %s has no stored amount snapshot and requires reconciliation",
            payment.id,
        )
        return "processing"
    if payment.provider_confirmed_status is None:
        if (payment.provider == "heleket" and provider_status == heleket_svc.STATUS_WRONG_AMOUNT) or (
            payment.provider == "2328pay" and provider_status == "underpaid"
        ):
            return await _mark_wrong_amount(db, payment, provider_status, confirmation_method)
        outcome = _provider_outcome(payment.provider, provider_status)
        if outcome is None:
            return "unsupported"
        if outcome == "pending":
            _track_pending_dispute(payment, provider_status, now)
            await db.commit()
            return "processing" if payment.status == "reconciliation" else "pending"
        _track_pending_dispute(payment, provider_status, now)
        payment.provider_confirmed_status = provider_status
        payment.provider_confirmed_at = now

    payment_id = payment.id
    request_marker = payment.status_check_requested_at
    await db.commit()
    await lock_accounting(db)
    payment, identity_valid = await _lock_payment_for_status(db, payment_id)
    if payment is None or not identity_valid:
        return "processing"
    if payment.status in TERMINAL_STATUSES:
        return payment.status
    if payment.status in ("creating", "provisioning", "reconciliation") or await _fence_refund_observation(db, payment):
        return "processing"
    if await has_status_observations(db, payment):
        mark_payment_check_requested(payment)
        await db.commit()
        return "processing"
    if payment.status_check_requested_at != request_marker:
        # A newer event arrived after the confirmation was saved. Recheck the
        # provider rather than settle using a response that may be stale. A
        # newly verified signed cash event can itself be fresher evidence.
        if (payment.provider_confirmed_at is None or payment.status_check_requested_at is None
                or payment.provider_confirmed_at < payment.status_check_requested_at):
            payment.provider_confirmed_status = None
            payment.provider_confirmed_at = None
        await db.commit()
        return "processing"
    return await _finalize_confirmed(db, payment, confirmation_method)


@dataclass(frozen=True)
class CheckOutcome:
    status: str
    reason: str | None = None


_FAILURE_REASON_PATTERN = re.compile(r"[a-z0-9_]{1,64}")


def _failure_reason(exc: Exception) -> str:
    code = str(exc)
    if _FAILURE_REASON_PATTERN.fullmatch(code):
        return code
    return "provider_check_failed"


async def _fence_refund_observation(db: AsyncSession, payment: Payment) -> bool:
    from app.services.refund_observation_lock import has_refund_observation

    if not await has_refund_observation(db, payment):
        return False
    payment.status = "reconciliation"
    if payment.provider_dispute_status is None:
        payment.provider_dispute_status = "refund_reported"
        payment.provider_dispute_at = datetime.now(timezone.utc)
    await db.commit()
    return True


async def _lock_payment_for_status(db: AsyncSession, payment_id: int) -> tuple[Payment | None, bool]:
    identity = (await db.execute(select(Payment.provider, Payment.external_id, Payment.user_id)
                                 .where(Payment.id == payment_id))).one_or_none()
    if identity is None:
        return None, True
    await lock_refund_observation(db, identity.provider, identity.external_id)
    if identity.user_id is not None:
        # Account merges lock User before Payment. Follow the same order and
        # revalidate ownership after both locks have been acquired.
        await db.scalar(select(User.id).where(User.id == identity.user_id).with_for_update())
    payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    return payment, payment is None or (payment.provider, payment.external_id, payment.user_id) == tuple(identity)


async def check_payment_outcome(payment_id: int, confirmation_method: str) -> CheckOutcome:
    async with AsyncSessionFactory() as db:
        await lock_accounting(db)
        payment, identity_valid = await _lock_payment_for_status(db, payment_id)
        if not identity_valid:
            return CheckOutcome("processing")
        if (
            payment is not None
            and payment.status == "completed"
            and payment.provider in _SETTLED_CHECK_PROVIDERS
            and payment.status_check_requested_at is not None
        ):
            await db.commit()
            return CheckOutcome(await payment_disputes.check_settled_payment(payment_id))
        if payment is None or payment.status in TERMINAL_STATUSES:
            return CheckOutcome(payment.status if payment is not None else "not_found")
        if payment.status in ("creating", "provisioning", "reconciliation"):
            # A provisioning payment is owned by the durable delivery workflow.
            # Never finalize it again through the legacy payment path, and retain
            # any pending status check for reconciliation.
            return CheckOutcome("processing")

        if await _fence_refund_observation(db, payment):
            return CheckOutcome("processing")
        if await has_status_observations(db, payment):
            mark_payment_check_requested(payment)

        # Keep a webhook's durable request while the provider call is in
        # flight: a timeout worker must not discard the invoice meanwhile.
        requested_at = payment.status_check_requested_at
        payment.last_checked_at = datetime.now(timezone.utc)
        if (payment.provider_confirmed_status is not None and requested_at is not None
                and (payment.provider_confirmed_at is None or requested_at > payment.provider_confirmed_at)):
            # A callback received after confirmation invalidates the cached
            # outcome. Preserve its request and fetch the provider again.
            payment.provider_confirmed_status = None
            payment.provider_confirmed_at = None
        if payment.provider_confirmed_status is not None:
            payment.status_check_requested_at = None
            await db.commit()
            await lock_accounting(db)
            payment, identity_valid = await _lock_payment_for_status(db, payment_id)
            if payment is None or not identity_valid:
                return CheckOutcome("processing")
            if payment.status in TERMINAL_STATUSES:
                return CheckOutcome(payment.status)
            if payment.status in ("creating", "provisioning", "reconciliation") or await _fence_refund_observation(db, payment):
                return CheckOutcome("processing")
            if await has_status_observations(db, payment):
                mark_payment_check_requested(payment)
                await db.commit()
                return CheckOutcome("processing")
            if payment.status_check_requested_at is not None:
                if (payment.provider_confirmed_at is None
                        or payment.provider_confirmed_at < payment.status_check_requested_at):
                    payment.provider_confirmed_status = None
                    payment.provider_confirmed_at = None
                await db.commit()
                return CheckOutcome("processing")
            return CheckOutcome(
                await _finalize_confirmed(db, payment, confirmation_method)
            )

        provider = payment.provider
        external_id = payment.external_id
        provider_order_id = payment.provider_order_id
        provider_amount = payment.provider_amount
        expected = (
            moxin_svc.expected_payment(payment) if provider == "moxin" else
            pay2328_svc.expected_payment(payment) if provider == "2328pay" else
            cispay_svc.expected_payment(payment) if provider == "cispay" else
            anore_svc.expected_payment(payment) if provider == "anore" else
            rollypay_svc.expected_payment(payment) if provider == "rollypay" else None
        )
        await db.commit()

    rub_amount: Decimal | None = None
    try:
        if provider == "anore":
            if expected is None:
                raise ValueError(f"unsupported payment provider: {provider}")
            async with AsyncSessionFactory() as db:
                credentials = await anore_svc.get_credentials(db)
            snapshot = await anore_svc.fetch_payment_status(credentials, expected)
            provider_status = snapshot.status
            rub_amount = snapshot.rub_amount
            if snapshot.rub_warning is not None:
                logger.warning(
                    "Anore payment %s status check advisory: %s",
                    payment_id,
                    snapshot.rub_warning,
                )
        elif provider == "rollypay":
            if expected is None:
                raise ValueError(f"unsupported payment provider: {provider}")
            async with AsyncSessionFactory() as db:
                credentials = await rollypay_svc.get_credentials(db)
            provider_status = (await rollypay_svc.fetch_payment_status(
                credentials, expected
            )).status
        elif provider == "heleket":
            info = await heleket_svc.get_payment_info(external_id)
            provider_status = heleket_svc.verified_status(info, external_id, provider_order_id, provider_amount)
        elif provider == "platega":
            info = await platega_svc.get_transaction_status(external_id)
            provider_status = platega_svc.verified_status(info, external_id, provider_order_id, provider_amount)
        elif provider in {"moxin", "2328pay", "cispay"}:
            provider_status = await _fetch_provider_status(provider, external_id, expected)
        else:
            provider_status = await _fetch_provider_status(provider, external_id)
    except Exception as exc:
        logger.warning(
            "Payment status check failed for payment %s (%s): %s (%s)",
            payment_id, provider, exc, getattr(exc, "detail", None) or "no provider detail",
        )
        async with AsyncSessionFactory() as db:
            await lock_accounting(db)
            result = await db.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
            payment = result.scalar_one_or_none()
            if payment is None or payment.status in TERMINAL_STATUSES:
                return CheckOutcome(payment.status if payment is not None else "not_found")
            if payment.status in ("creating", "provisioning", "reconciliation"):
                return CheckOutcome("processing")
            payment.last_checked_at = datetime.now(timezone.utc)
            payment.check_count += 1
            await db.commit()
            if payment.provider_confirmed_status is not None:
                return CheckOutcome("processing")
        return CheckOutcome("error", _failure_reason(exc))

    async with AsyncSessionFactory() as db:
        await lock_accounting(db)
        payment, identity_valid = await _lock_payment_for_status(db, payment_id)
        if not identity_valid:
            return CheckOutcome("processing")
        if payment is None or payment.status in TERMINAL_STATUSES:
            return CheckOutcome(payment.status if payment is not None else "not_found")
        if payment.status in ("creating", "provisioning", "reconciliation"):
            return CheckOutcome("processing")
        if await _fence_refund_observation(db, payment):
            return CheckOutcome("processing")
        observation_result = await resolve_status_observations(db, payment, provider_status)
        if observation_result != "clear":
            mark_payment_check_requested(payment)
            if observation_result == "conflict":
                payment.status = "reconciliation"
                payment.provider_dispute_status = payment.provider_dispute_status or "status_reported"
                payment.provider_dispute_at = datetime.now(timezone.utc)
            await db.commit()
            return CheckOutcome("processing")
        if payment.status_check_requested_at != requested_at:
            # A webhook arrived while the provider request was in flight.
            # Its state may be newer than this response, even if the response
            # is terminal. Leave the newer request for a fresh lookup.
            return CheckOutcome("processing")
        # A newer webhook must remain queued. A non-final status may be an
        # eventually consistent response to a signed event, so retain that
        # request until the provider confirms a final outcome.
        outcome = _provider_outcome(provider, provider_status)
        final_status = outcome in ("success", "fail") or (
            provider == "heleket" and provider_status == heleket_svc.STATUS_WRONG_AMOUNT
        ) or (provider == "2328pay" and provider_status == "underpaid")
        if final_status and payment.status_check_requested_at == requested_at:
            payment.status_check_requested_at = None
        return CheckOutcome(
            await _apply_provider_status(
                db, payment, provider_status, confirmation_method, rub_amount=rub_amount
            )
        )


async def check_payment_by_id(payment_id: int, confirmation_method: str) -> str:
    outcome = await check_payment_outcome(payment_id, confirmation_method)
    return outcome.status


def _payment_check_predicates(now: datetime, interval: timedelta, max_age: timedelta):
    due_at = now - interval
    timeout_at = now - max_age
    requested = and_(
        Payment.status_check_requested_at.is_not(None),
        or_(Payment.last_checked_at.is_(None), Payment.status_check_requested_at >= Payment.last_checked_at),
    )
    confirmed = Payment.provider_confirmed_status.is_not(None)
    last_activity_at = func.coalesce(Payment.last_checked_at, Payment.created_at)
    timeout_base = func.greatest(
        Payment.created_at,
        func.coalesce(Payment.provider_expires_at, Payment.created_at),
    )
    due = or_(requested, confirmed, last_activity_at <= due_at)
    timed_out = and_(
        Payment.status_check_requested_at.is_(None),
        Payment.provider_confirmed_status.is_(None),
        Payment.provider_dispute_status.is_(None),
        timeout_base < timeout_at,
    )
    return due, timed_out


async def _timeout_payment(
    payment_id: int,
    now: datetime,
    interval: timedelta,
    max_age: timedelta,
) -> tuple[bool, datetime | None, bool]:
    async with AsyncSessionFactory() as db:
        await lock_accounting(db)
        payment, identity_valid = await _lock_payment_for_status(db, payment_id)
        if not identity_valid or payment is None or payment.status != "pending":
            return False, None, False
        if await _fence_refund_observation(db, payment):
            return False, None, False
        if await has_status_observations(db, payment):
            mark_payment_check_requested(payment)
            requested_at = payment.status_check_requested_at
            await db.commit()
            return False, requested_at, True

        requested_at = payment.status_check_requested_at
        confirmed_status = payment.provider_confirmed_status
        is_due = (
            requested_at is not None
            or confirmed_status is not None
            or now - (payment.last_checked_at or payment.created_at) >= interval
        )

        if requested_at is None and confirmed_status is None and payment.provider_dispute_status is None:
            timeout_base = max(
                payment.created_at,
                payment.provider_expires_at or payment.created_at,
            )
            if now - timeout_base > max_age:
                logger.info(
                    "Payment %s timed out after %s, marking failed",
                    payment.id,
                    now - payment.created_at,
                )
                await user_service.mark_payment_failed(db, payment, confirmation_method="timeout")
                return True, requested_at, False

        return False, requested_at, is_due


async def _run_settled_checks() -> None:
    cursor_id = 0
    while True:
        async with AsyncSessionFactory() as db:
            payment_ids = (
                await db.scalars(
                    select(Payment.id)
                    .where(
                        Payment.id > cursor_id,
                        Payment.status == "completed",
                        Payment.provider.in_(_SETTLED_CHECK_PROVIDERS),
                        Payment.status_check_requested_at.is_not(None),
                    )
                    .order_by(Payment.id)
                    .limit(_PAYMENT_CHECK_PAGE_SIZE)
                )
            ).all()
        if not payment_ids:
            return
        for payment_id in payment_ids:
            cursor_id = payment_id
            await payment_disputes.check_settled_payment(payment_id)


async def _reconcile_early_callbacks() -> None:
    """Requeue retained callbacks only after provider identity is persisted."""
    async with AsyncSessionFactory() as db:
        max_id = await db.scalar(select(func.max(InvoiceCallback.id)))
    cursor_id = 0
    while max_id is not None and cursor_id < max_id:
        async with AsyncSessionFactory() as db:
            rows = (await db.execute(
                select(InvoiceCallback, Payment)
                .join(Payment, and_(Payment.provider == InvoiceCallback.provider,
                                    Payment.external_id == InvoiceCallback.external_id))
                .where(Payment.status == "pending", InvoiceCallback.id > cursor_id, InvoiceCallback.id <= max_id,
                       InvoiceCallback.payload["event_type"].astext.is_distinct_from("refund_report"),
                       InvoiceCallback.payload["event_type"].astext.is_distinct_from("status_report"))
                .order_by(InvoiceCallback.id)
                .limit(_PAYMENT_CHECK_PAGE_SIZE)
                .with_for_update(of=(InvoiceCallback, Payment), skip_locked=True)
            )).all()
            if not rows:
                return
            cursor_id = rows[-1][0].id
            for callback, payment in rows:
                verified_confirmation = False
                if payment.provider == "moxin":
                    try:
                        credentials = await moxin_svc.get_credentials(db)
                    except Exception:
                        logger.exception("Cannot reconcile early Moxin callback %s", callback.id)
                        continue
                    if credentials.auth_mode == "cash":
                        if not callback.payload or not moxin_svc.signed_webhook_confirms(
                            callback.payload, moxin_svc.expected_payment(payment)
                        ):
                            logger.warning("Early Moxin callback %s does not match payment %s", callback.id, payment.id)
                            continue
                        payment.provider_confirmed_status = moxin_svc.SUCCESS_STATUS
                        payment.provider_confirmed_at = datetime.now(timezone.utc)
                        verified_confirmation = True
                mark_payment_check_requested(payment)
                if verified_confirmation:
                    payment.provider_confirmed_at = payment.status_check_requested_at
                await db.delete(callback)
            await db.commit()


async def _touch_creating_payment(payment_id: int) -> None:
    async with AsyncSessionFactory() as db:
        payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
        if payment is not None and payment.status == "creating":
            payment.last_checked_at = datetime.now(timezone.utc)
            await db.commit()


async def _fail_abandoned_undispatched_invoices() -> None:
    """Release reservations only if no dispatcher ever crossed its DB fence."""
    now = datetime.now(timezone.utc)
    async with AsyncSessionFactory() as db:
        rows = (await db.scalars(select(Payment).where(
            Payment.status == "creating", Payment.invoice_dispatch_started_at.is_(None),
            Payment.status_check_requested_at.is_(None), Payment.created_at < now - timedelta(minutes=5),
        ).order_by(Payment.id).limit(_PAYMENT_CHECK_PAGE_SIZE).with_for_update(skip_locked=True))).all()
        for payment in rows:
            payment.status = "failed"
            payment.terminal_at = now
            payment.confirmation_method = "invoice_not_dispatched"
        await db.commit()


async def _recover_creating_payments() -> None:
    """Verify early callback identities before advancing uncertain creations."""
    async with AsyncSessionFactory() as db:
        ids = (await db.scalars(select(Payment.id).where(
            Payment.status == "creating",
            or_(and_(Payment.external_id.is_not(None), Payment.status_check_requested_at.is_not(None)),
                and_(Payment.provider.in_(("heleket", "cispay", "2328pay")),
                     or_(Payment.created_at < datetime.now(timezone.utc) - timedelta(minutes=1),
                         Payment.status_check_requested_at.is_not(None)))),
            Payment.provider.in_(("anore", "2328pay", "cispay", "moxin", "heleket", "platega", "rollypay")),
        ).order_by(func.coalesce(Payment.last_checked_at, Payment.created_at), Payment.id)
          .limit(_PAYMENT_CHECK_PAGE_SIZE))).all()
    for payment_id in ids:
        async with AsyncSessionFactory() as db:
            payment = await db.get(Payment, payment_id)
            if payment is None or payment.status != "creating":
                continue
            provider, external_id, order_id, amount = (
                payment.provider, payment.external_id, payment.provider_order_id, payment.provider_amount
            )
            requested_at = payment.status_check_requested_at
            previously_confirmed = payment.provider_confirmed_status
            expected = (
                anore_svc.expected_payment(payment) if provider == "anore" else
                pay2328_svc.expected_payment(payment) if provider == "2328pay" else
                cispay_svc.expected_payment(payment) if provider == "cispay" else
                moxin_svc.expected_payment(payment) if provider == "moxin" else
                rollypay_svc.expected_payment(payment) if provider == "rollypay" else None
            )
            credentials = None
            callbacks = []
            if provider == "moxin":
                try:
                    credentials = await moxin_svc.get_credentials(db)
                except Exception:
                    logger.exception("Cannot load Moxin credentials for creating payment %s", payment_id)
                    await _touch_creating_payment(payment_id)
                    continue
                if credentials.auth_mode == "cash":
                    callbacks = (await db.scalars(select(InvoiceCallback).where(
                        InvoiceCallback.provider == provider, InvoiceCallback.external_id == external_id
                    ).order_by(InvoiceCallback.id))).all()
        recovered_usd = recovered_rate = None
        matched_callback_id = None
        try:
            if provider == "moxin" and credentials is not None and credentials.auth_mode == "cash":
                if previously_confirmed != moxin_svc.SUCCESS_STATUS:
                    matched = next((callback for callback in callbacks if callback.payload
                                    and moxin_svc.signed_webhook_confirms(callback.payload, expected)), None)
                    if matched is None:
                        await _touch_creating_payment(payment_id)
                        continue
                    matched_callback_id = matched.id
                provider_status = moxin_svc.SUCCESS_STATUS
            elif provider == "anore":
                async with AsyncSessionFactory() as db:
                    credentials = await anore_svc.get_credentials(db)
                provider_status = (await anore_svc.fetch_payment_status(credentials, expected)).status
            elif provider == "rollypay":
                async with AsyncSessionFactory() as db:
                    credentials = await rollypay_svc.get_credentials(db)
                provider_status = (await rollypay_svc.fetch_payment_status(
                    credentials, expected
                )).status
            elif provider == "cispay":
                async with AsyncSessionFactory() as db:
                    credentials = await cispay_svc.get_credentials(db)
                if not external_id:
                    external_id = await cispay_svc.lookup_payment_id_by_order(credentials, order_id)
                    expected = cispay_svc.ExpectedPayment(
                        external_id, expected.order_id, expected.amount, expected.payment_method, expected.usd_amount,
                    )
                provider_status, recovered_usd, recovered_rate = await cispay_svc.fetch_payment_status(
                    credentials, expected, recover_crypto=True,
                )
            elif provider == "heleket":
                result = await heleket_svc.get_payment_info(order_id)
                if (result.get("order_id") != order_id or amount is None
                        or Decimal(str(result.get("amount"))) != amount or result.get("currency") != "RUB"):
                    raise ValueError("heleket_invoice_identity_or_amount_mismatch")
                provider_status = result.get("payment_status") or result.get("status") or ""
                if provider_status not in (
                    heleket_svc.FINAL_SUCCESS_STATUSES | heleket_svc.FINAL_FAIL_STATUSES
                    | {"check", "process", "confirm_check", "wrong_amount_waiting",
                       "refund_process", "refund_paid", "refund_fail"}
                ):
                    raise ValueError("heleket_unknown_payment_status")
            elif provider == "2328pay" and not external_id:
                async with AsyncSessionFactory() as db:
                    credentials = await pay2328_svc.get_credentials(db)
                external_id, provider_status = await pay2328_svc.lookup_payment_by_order(credentials, order_id, amount)
            elif provider == "platega":
                result = await platega_svc.get_transaction_status(external_id)
                details = result.get("paymentDetails")
                if (str(result.get("id")) != external_id or result.get("payload") != order_id
                        or not isinstance(details, dict) or details.get("currency") != "RUB"
                        or amount is None or Decimal(str(details.get("amount"))) != amount):
                    raise ValueError("platega_invoice_identity_or_amount_mismatch")
                provider_status = result.get("status")
                if provider_status not in {"PENDING", "CONFIRMED", "CANCELED", "DISPUTED", "CHARGEBACKED"}:
                    raise ValueError("platega_unknown_payment_status")
            else:
                provider_status = await _fetch_provider_status(provider, external_id, expected)
        except Exception as exc:
            logger.warning("Cannot reconcile creating payment %s (%s): %s", payment_id, provider, exc)
            await _touch_creating_payment(payment_id)
            continue
        async with AsyncSessionFactory() as db:
            await lock_refund_observation(db, provider, external_id)
            current = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
            if (current is None or current.status != "creating"
                    or (current.external_id is not None and current.external_id != external_id)
                    or current.provider_order_id != order_id or current.provider_amount != amount
                    or current.status_check_requested_at != requested_at):
                continue
            current.external_id = external_id
            observation_result = await resolve_status_observations(db, current, provider_status)
            if observation_result != "clear":
                mark_payment_check_requested(current)
                if observation_result == "conflict":
                    current.status = "reconciliation"
                    current.provider_dispute_status = current.provider_dispute_status or "status_reported"
                    current.provider_dispute_at = datetime.now(timezone.utc)
                await db.commit()
                continue
            current.status = "pending"
            if recovered_usd is not None:
                current.usd_amount = recovered_usd
                current.usd_rub_rate_at_payment = recovered_rate
                current.settles_in_rub = False
            mark_payment_check_requested(current)
            refund_observed = None
            if provider in ("heleket", "2328pay") and external_id:
                refund_observed = await db.scalar(select(InvoiceCallback.id).where(
                    InvoiceCallback.provider == provider, InvoiceCallback.external_id == external_id,
                    InvoiceCallback.payload["event_type"].astext == "refund_report",
                    InvoiceCallback.payload["order_id"].astext == order_id,
                ).limit(1))
            if refund_observed is not None:
                # A verified paid status cannot erase a signed refund report;
                # partial refunds and provider ordering still need review.
                current.status = "reconciliation"
                if current.provider_dispute_status is None:
                    current.provider_dispute_status = "refund_reported"
                    current.provider_dispute_at = datetime.now(timezone.utc)
            elif (provider in ("heleket", "2328pay") and provider_status in (
                "refund_process", "refund_paid", "refund_fail",
            )) or (provider == "2328pay" and provider_status in ("cancel", "aml_lock")):
                _track_pending_dispute(current, provider_status, datetime.now(timezone.utc))
            if _provider_outcome(provider, provider_status) in ("success", "fail"):
                current.provider_confirmed_status = provider_status
                current.provider_confirmed_at = max(datetime.now(timezone.utc), current.status_check_requested_at)
            if matched_callback_id is not None:
                callback = await db.scalar(select(InvoiceCallback).where(
                    InvoiceCallback.id == matched_callback_id
                ).with_for_update())
                if callback is not None:
                    await db.delete(callback)
            await db.commit()


async def _run_once(*, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)

    async with AsyncSessionFactory() as db:
        await db.execute(update(Payment).where(
            Payment.provider == "telegram_stars", Payment.status == "stars_reserved",
            Payment.provider_expires_at <= now,
        ).values(status="failed", terminal_at=now, confirmation_method="stars_unapproved"))
        await db.execute(update(Payment).where(
            Payment.provider == "telegram_stars", Payment.status == "stars_approved",
            Payment.provider_expires_at <= now, Payment.external_id.is_(None),
        ).values(status="failed", terminal_at=now, confirmation_method="stars_expired"))
        await db.commit()

    from app.services.panel_delivery import process_panel_deliveries
    from app.services.stars_reconciliation import retry_stars_receipts
    from app.services.gift_reconciliation import refund_legacy_orphan_gifts
    await retry_stars_receipts(AsyncSessionFactory, now=now)
    await refund_legacy_orphan_gifts(AsyncSessionFactory)
    await process_panel_deliveries(AsyncSessionFactory, now=now)

    await _fail_abandoned_undispatched_invoices()
    await _recover_creating_payments()
    await _reconcile_early_callbacks()
    await _run_settled_checks()

    async with AsyncSessionFactory() as db:
        payment_settings = await get_payment_settings(db)
        max_id = await db.scalar(
            select(func.max(Payment.id)).where(
                Payment.status == "pending",
                Payment.provider.in_(_CHECKABLE_PROVIDERS),
            )
        )

    if max_id is None:
        return

    interval = timedelta(minutes=payment_settings.check_interval_minutes)
    max_age = timedelta(hours=payment_settings.check_max_hours)
    due, timed_out = _payment_check_predicates(now, interval, max_age)
    cursor_id = 0

    while cursor_id < max_id:
        async with AsyncSessionFactory() as db:
            result = await db.execute(
                select(
                    Payment.id,
                    Payment.status_check_requested_at,
                    timed_out.label("timed_out"),
                )
                .where(
                    Payment.id > cursor_id,
                    Payment.id <= max_id,
                    Payment.status == "pending",
                    Payment.provider.in_(_CHECKABLE_PROVIDERS),
                    or_(due, timed_out),
                )
                .order_by(Payment.id)
                .limit(_PAYMENT_CHECK_PAGE_SIZE)
            )
            page = result.all()

        if not page:
            return

        for payment_id, requested_at, should_timeout in page:
            cursor_id = payment_id
            if should_timeout:
                did_timeout, requested_at, is_due = await _timeout_payment(
                    payment_id, now, interval, max_age
                )
                if did_timeout or not is_due:
                    continue

            method = "webhook" if requested_at is not None else "auto_check"
            await check_payment_by_id(payment_id, confirmation_method=method)


class PaymentCheckerState:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._immediate_tasks: set[asyncio.Task] = set()
        self._immediate_queue: asyncio.Queue[int] = asyncio.Queue(maxsize=_IMMEDIATE_QUEUE_MAXSIZE)
        self._immediate_payment_ids: set[int] = set()
        self._active_payment_ids: set[int] = set()
        self._immediate_rerun_ids: set[int] = set()
        self._draining = False
        self._stopping = False

    async def _run_immediate_check(self, payment_id: int) -> None:
        try:
            await check_payment_by_id(payment_id, confirmation_method="webhook")
        except Exception:
            logger.exception("Immediate payment check failed for payment %s", payment_id)

    async def _immediate_worker(self) -> None:
        while True:
            payment_id = await self._immediate_queue.get()
            self._active_payment_ids.add(payment_id)
            rerun = False
            try:
                await self._run_immediate_check(payment_id)
            finally:
                self._active_payment_ids.discard(payment_id)
                rerun = payment_id in self._immediate_rerun_ids
                self._immediate_rerun_ids.discard(payment_id)
                self._immediate_payment_ids.discard(payment_id)
                self._immediate_queue.task_done()

            if rerun:
                self._enqueue_check(payment_id, allow_stopping=True)

    def _ensure_immediate_workers(self) -> None:
        while len(self._immediate_tasks) < _IMMEDIATE_WORKER_COUNT:
            task = asyncio.create_task(self._immediate_worker())
            self._immediate_tasks.add(task)
            task.add_done_callback(self._immediate_tasks.discard)

    def _enqueue_check(self, payment_id: int, *, allow_stopping: bool = False) -> bool:
        if self._stopping and not allow_stopping:
            return False
        if payment_id in self._immediate_payment_ids:
            if payment_id in self._active_payment_ids:
                self._immediate_rerun_ids.add(payment_id)
            return False
        if self._immediate_queue.full():
            return False

        self._ensure_immediate_workers()
        self._immediate_payment_ids.add(payment_id)
        self._immediate_queue.put_nowait(payment_id)
        return True

    def request_check(self, payment_id: int) -> bool:
        return self._enqueue_check(payment_id)

    async def _loop(self) -> None:
        failures = 0
        while not self._draining:
            await asyncio.sleep(_CHECK_INTERVAL_SECONDS)
            if self._draining:
                return
            stage = "acquire_lock"

            async def check_pending_payments() -> None:
                nonlocal stage
                stage = "check_pending_payments"
                await _run_once()

            try:
                await run_singleton("payment_checker", check_pending_payments)
            except Exception as exc:
                failures += 1
                frames = "\n".join(
                    f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}'
                    for frame in traceback.extract_tb(exc.__traceback__)
                )
                logger.error(
                    "Payment checker loop failed: stage=%s error_type=%s consecutive_failures=%d; "
                    "retry in %ss. Traceback (exception messages and source omitted):\n%s",
                    stage, type(exc).__name__, failures, _CHECK_INTERVAL_SECONDS, frames,
                )
            else:
                if failures and stage == "check_pending_payments":
                    logger.info("Payment checker recovered after %d failed pass(es)", failures)
                    failures = 0

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._draining = False
        self._task = asyncio.create_task(self._loop())

    def begin_drain(self) -> None:
        if self._draining:
            return
        self._draining = True
        if self._task and not self._task.done():
            self._task.cancel()

    async def stop(self) -> None:
        self._stopping = True
        self.begin_drain()
        try:
            await asyncio.wait_for(
                self._immediate_queue.join(),
                timeout=_IMMEDIATE_SHUTDOWN_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            pass

        tasks = list(self._immediate_tasks)
        for task in tasks:
            task.cancel()
        if self._task is not None:
            tasks.append(self._task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._immediate_tasks.clear()
        self._immediate_payment_ids.clear()
        self._active_payment_ids.clear()
        self._immediate_rerun_ids.clear()
        self._immediate_queue = asyncio.Queue(maxsize=_IMMEDIATE_QUEUE_MAXSIZE)
        self._task = None
        self._stopping = False


payment_checker = PaymentCheckerState()
