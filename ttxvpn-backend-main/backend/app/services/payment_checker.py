import httpx
import asyncio
import logging
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import Payment, User
from app.services import heleket as heleket_svc
from app.services import pay2328 as pay2328_svc
from app.services import notify
from app.services import payment_disputes
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import cispay as cispay_svc
from app.services import rollypay
from app.services.secret_store import get_secret
from app.services.secret_encryption import SecretCategory
from app.services import telegram_notify
from app.services import user_service
from app.services.user import subscription_freeze
from app.services.payment_settings import get_payment_settings
from app.services.worker_lock import run_singleton

logger = logging.getLogger(__name__)
_CHECK_INTERVAL_SECONDS = 60
_IMMEDIATE_SHUTDOWN_TIMEOUT_SECONDS = 5
_PAYMENT_CHECK_PAGE_SIZE = 500
_IMMEDIATE_QUEUE_MAXSIZE = 500
_IMMEDIATE_WORKER_COUNT = 4
_CHECKABLE_PROVIDERS = ("heleket", "platega", "moxin", "2328pay", "cispay", "rollypay")
_SETTLED_CHECK_PROVIDERS = ("platega", "cispay")


async def _get_user_telegram_id(db: AsyncSession, payment: Payment) -> int | None:
    return await db.scalar(select(User.telegram_id).where(User.id == payment.user_id))


async def _notify_webhook_balance_completion(payment: Payment, user: User) -> None:
    if user.telegram_id is None:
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
    expected: moxin_svc.ExpectedPayment | pay2328_svc.ExpectedPayment | cispay_svc.ExpectedPayment | rollypay.ExpectedPayment | None = None,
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
    if provider == "rollypay" and isinstance(expected, rollypay.ExpectedPayment):
        async with AsyncSessionFactory() as db:
            key = await get_secret(db, "rollypay_api_key", SecretCategory.PAYMENTS)
        async with httpx.AsyncClient() as client:
            info = await rollypay.fetch_payment(client, key or "", external_id, expected.order_id, expected.amount)
        # Only live invoices are persisted locally. Some status responses omit
        # the test flag, so check it when present and reject sandbox explicitly.
        if info.get("test", False) is not False or info.get("environment") == "sandbox":
            raise ValueError("RollyPay status indicates a test payment or invalid test flag")
        return info.get("status") or ""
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
        success, fail = {"paid", "overpaid"}, {"cancel", "aml_lock", "refund_paid", "refund_fail"}
    elif provider == "rollypay":
        success, fail = {"paid"}, set()
    elif provider == "cispay":
        success, fail = {cispay_svc.SUCCESS_STATUS}, cispay_svc.FAIL_STATUSES
    else:
        return None
    if provider_status in success:
        return "success"
    if provider_status in fail:
        return "fail"
    return "pending"


def _track_pending_dispute(payment: Payment, provider_status: str, now: datetime) -> None:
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
    db: AsyncSession, payment: Payment, provider_status: str, confirmation_method: str
) -> str:
    now = datetime.now(timezone.utc)
    payment.last_checked_at = now
    payment.check_count += 1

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
            return "pending"
        _track_pending_dispute(payment, provider_status, now)
        payment.provider_confirmed_status = provider_status
        payment.provider_confirmed_at = now

    await db.commit()
    await db.refresh(payment, with_for_update=True)
    if payment.status in TERMINAL_STATUSES:
        return payment.status
    return await _finalize_confirmed(db, payment, confirmation_method)


async def check_payment_by_id(payment_id: int, confirmation_method: str) -> str:
    async with AsyncSessionFactory() as db:
        result = await db.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
        payment = result.scalar_one_or_none()
        if (
            payment is not None
            and payment.status == "completed"
            and payment.provider in _SETTLED_CHECK_PROVIDERS
            and payment.status_check_requested_at is not None
        ):
            await db.commit()
            return await payment_disputes.check_settled_payment(payment_id)
        if payment is None or payment.status in TERMINAL_STATUSES:
            return payment.status if payment is not None else "not_found"

        payment.status_check_requested_at = None
        payment.last_checked_at = datetime.now(timezone.utc)
        if payment.provider_confirmed_status is not None:
            await db.commit()
            await db.refresh(payment, with_for_update=True)
            if payment.status in TERMINAL_STATUSES:
                return payment.status
            return await _finalize_confirmed(db, payment, confirmation_method)

        provider = payment.provider
        external_id = payment.external_id
        expected = (
            moxin_svc.expected_payment(payment) if provider == "moxin" else
            pay2328_svc.expected_payment(payment) if provider == "2328pay" else
            cispay_svc.expected_payment(payment) if provider == "cispay" else
            rollypay.expected_payment(payment) if provider == "rollypay" else None
        )
        await db.commit()

    try:
        if provider in {"moxin", "2328pay", "cispay", "rollypay"}:
            provider_status = await _fetch_provider_status(provider, external_id, expected)
        else:
            provider_status = await _fetch_provider_status(provider, external_id)
    except Exception as exc:
        logger.warning(
            "Payment status check failed for payment %s (%s): %s (%s)",
            payment_id, provider, exc, getattr(exc, "detail", None) or "no provider detail",
        )
        async with AsyncSessionFactory() as db:
            result = await db.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
            payment = result.scalar_one_or_none()
            if payment is None or payment.status in TERMINAL_STATUSES:
                return payment.status if payment is not None else "not_found"
            payment.last_checked_at = datetime.now(timezone.utc)
            payment.check_count += 1
            await db.commit()
            if payment.provider_confirmed_status is not None:
                return "processing"
        return "error"

    async with AsyncSessionFactory() as db:
        result = await db.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
        payment = result.scalar_one_or_none()
        if payment is None or payment.status in TERMINAL_STATUSES:
            return payment.status if payment is not None else "not_found"
        return await _apply_provider_status(db, payment, provider_status, confirmation_method)


def _payment_check_predicates(now: datetime, interval: timedelta, max_age: timedelta):
    due_at = now - interval
    timeout_at = now - max_age
    requested = Payment.status_check_requested_at.is_not(None)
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
        result = await db.execute(
            select(Payment).where(Payment.id == payment_id).with_for_update()
        )
        payment = result.scalar_one_or_none()
        if payment is None or payment.status != "pending":
            return False, None, False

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


async def _run_once(*, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)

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
