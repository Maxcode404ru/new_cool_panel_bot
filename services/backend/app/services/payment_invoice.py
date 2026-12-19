import logging
import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import DBAPIError

from app.api.exceptions import ProviderHTTPException
from app.config import settings
from app.models import InvoiceCallback, Payment, Plan, PlanPeriod, User
from app.services import heleket as heleket_svc
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import pay2328 as pay2328_svc
from app.services import cispay as cispay_svc
from app.services import anore as anore_svc
from app.services import rollypay as rollypay_svc
from app.services.payment_provider_settings import (
    get_provider_snapshot,
    localized_description,
    require_provider_enabled,
)
from app.services.payment_settings import get_payment_settings
from app.services.user.accounts import get_preferred_email
from app.services.invoice_dispatch import track_invoice_dispatch

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PaymentCheckStatus:
    status: str
    payment_type: str | None = None
    retry_after: int | None = None
    reason: str | None = None

PROVIDER_ERROR_DETAIL = "Payment provider error — try again later"


def _raise_provider_minimum(exc: Exception, provider: str) -> None:
    if str(exc) == "payment_amount_below_minimum":
        if getattr(exc, "invoice_definitively_rejected", False):
            logger.error("%s rejected invoice amount below the provider minimum", provider)
            raise HTTPException(status_code=400, detail="payment_amount_below_minimum") from exc
        if getattr(exc, "invoice_minimum_rejected", False):
            logger.error(
                "%s rejected invoice amount below the provider minimum; existing reservation retained for reconciliation",
                provider,
            )
            raise HTTPException(status_code=400, detail="payment_amount_below_minimum") from exc
        logger.error("%s reported an amount below minimum, but invoice outcome is unresolved", provider)


async def check_payment_cooldown(
    db: AsyncSession, user_id: int, provider: str, payment_type: str | None = None
) -> None:
    payment_settings = await get_payment_settings(db)
    if payment_settings.recreate_cooldown_seconds <= 0:
        return
    now_utc = datetime.now(timezone.utc)
    conditions = [
        Payment.user_id == user_id, Payment.provider == provider, Payment.status != "completed",
        ~((Payment.status == "failed") & Payment.payment_url.is_(None)),
    ]
    if payment_type is not None:
        conditions.append(Payment.payment_type == payment_type)
    last_pay = await db.execute(
        select(Payment).where(*conditions).order_by(Payment.created_at.desc()).limit(1)
    )
    last = last_pay.scalar_one_or_none()
    if last and (now_utc - last.created_at).total_seconds() < payment_settings.recreate_cooldown_seconds:
        remaining = max(
            1, math.ceil(payment_settings.recreate_cooldown_seconds - (now_utc - last.created_at).total_seconds())
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"cooldown:{remaining}",
            headers={"Retry-After": str(remaining)},
        )


async def recreate_after_seconds(db: AsyncSession) -> int:
    payment_settings = await get_payment_settings(db)
    return max(0, int(payment_settings.recreate_cooldown_seconds))


def _new_provider_reference() -> str:
    return f"ttx_{uuid4().hex}"


async def _reserve_plan_invoice(
    db: AsyncSession, payment: Payment, order_id: str, *, initial_status: str = "creating"
) -> bool:
    """Commit plan-bound invoice intent before contacting an external provider.

    A creating payment is intentionally non-terminal until an uncertain provider
    outcome has been reconciled. The plan lock serializes this reservation with
    administrator edits; the recorded payment protects its terms after commit.
    """
    plan_id = payment.plan_id or payment.pending_purchase_plan_id
    period_id = payment.plan_period_id or payment.pending_purchase_period_id
    if plan_id is None:
        # Some internal callers pass an already persisted payment. Real invoice
        # creation passes a new object; never turn an existing record back into
        # a reservation.
        if inspect(payment).persistent:
            return False
        user = await db.scalar(select(User.id).where(User.id == payment.user_id).with_for_update())
        if user is None:
            raise HTTPException(status_code=404, detail="user_not_found")
        existing = await db.scalar(select(Payment.id).where(
            Payment.user_id == payment.user_id, Payment.payment_type == payment.payment_type,
            Payment.status == "creating",
            Payment.plan_id.is_(None), Payment.pending_purchase_plan_id.is_(None),
        ).limit(1))
        if existing is not None:
            raise HTTPException(status_code=409, detail="invoice_creation_unresolved")
        payment.status = initial_status
        payment.provider_order_id = order_id
        if payment.provider == "heleket":
            payment.external_id = order_id
        db.add(payment)
        await db.commit()
        return True
    original_plan = await db.get(Plan, plan_id)
    original_period = await db.get(PlanPeriod, period_id) if period_id is not None else None
    if original_plan is None or (period_id is not None and original_period is None):
        raise HTTPException(status_code=409, detail="plan_terms_changed")
    expected_plan = (
        original_plan.name, original_plan.name_en, original_plan.name_ru,
        original_plan.config_revision, original_plan.plan_type, original_plan.price,
        original_plan.duration_days, original_plan.is_active, original_plan.is_archived,
        tuple(original_plan.privilege_ids or []), original_plan.device_addon_price_per_30_days,
    )
    expected_period = (
        (original_period.plan_id, original_period.duration_days, original_period.price)
        if original_period is not None else None
    )
    try:
        row = (await db.execute(select(
            Plan.name, Plan.name_en, Plan.name_ru, Plan.config_revision, Plan.plan_type, Plan.price, Plan.duration_days,
            Plan.is_active, Plan.is_archived, Plan.privilege_ids, Plan.device_addon_price_per_30_days,
        ).where(Plan.id == plan_id).with_for_update(nowait=True))).one_or_none()
    except DBAPIError as exc:
        cause = exc.orig
        code = getattr(cause, "sqlstate", None) or getattr(getattr(cause, "__cause__", None), "sqlstate", None)
        if code != "55P03":
            raise
        await db.rollback()
        raise HTTPException(status_code=409, detail="account_changed_retry") from exc
    if row is None:
        raise HTTPException(status_code=409, detail="plan_terms_changed")
    current_plan = (*row[:9], tuple(row[9] or []), row[10])
    current_period = None
    if period_id is not None:
        period_row = (await db.execute(select(
            PlanPeriod.plan_id, PlanPeriod.duration_days, PlanPeriod.price,
        ).where(PlanPeriod.id == period_id))).one_or_none()
        current_period = tuple(period_row) if period_row is not None else None
    if current_plan != expected_plan or current_period != expected_period:
        raise HTTPException(status_code=409, detail="plan_terms_changed")
    existing = await db.scalar(select(Payment.id).where(
        Payment.user_id == payment.user_id, Payment.status == "creating",
        (Payment.plan_id == plan_id) | (Payment.pending_purchase_plan_id == plan_id),
    ).limit(1))
    if existing is not None:
        raise HTTPException(status_code=409, detail="invoice_creation_unresolved")
    payment.status = initial_status
    payment.provider_order_id = order_id
    if payment.provider == "heleket":
        payment.external_id = order_id
    db.add(payment)
    await db.commit()
    return True


async def _persist_created_payment(
    db: AsyncSession,
    payment: Payment,
    *,
    external_id: str,
    payment_url: str,
    display_amount: Decimal | float | int | None = None,
    display_currency: str | None = None,
    qr_data: str | None = None,
) -> None:
    if not external_id or not payment_url:
        raise ValueError("Created payment must have an external ID and payment URL")

    if payment.id is not None and payment.status == "creating":
        from app.services.refund_observation_lock import lock_refund_observation

        await lock_refund_observation(db, payment.provider, external_id)
        # A signed callback may have recorded the provider ID while the HTTP
        # request was in flight. Never overwrite a conflicting identity.
        with db.no_autoflush:
            recorded = (await db.execute(select(Payment.external_id, Payment.status).where(
                Payment.id == payment.id
            ).with_for_update())).one_or_none()
        if recorded is None or recorded.status not in ("creating", "pending", *payment_checker_terminal_statuses()) or (
            recorded.external_id is not None and recorded.external_id != external_id
        ):
            payment_id = payment.id
            await db.rollback()
            logger.error("Provider invoice identity conflict for payment %s", payment_id)
            raise HTTPException(status_code=502, detail=PROVIDER_ERROR_DETAIL)
        # A verified callback may already have advanced the reservation while
        # this response was in flight. Preserve that state and its settlement.
        payment.status = "pending" if recorded.status == "creating" else recorded.status
        if payment.status == "pending" and payment.provider in ("heleket", "2328pay"):
            observed = await db.scalar(select(InvoiceCallback.id).where(
                InvoiceCallback.provider == payment.provider,
                InvoiceCallback.external_id == external_id,
                InvoiceCallback.payload["event_type"].astext == "refund_report",
                InvoiceCallback.payload["order_id"].astext == payment.provider_order_id,
            ).limit(1))
            if observed is not None:
                payment.status = "reconciliation"
                if payment.provider_dispute_status is None:
                    payment.provider_dispute_status = "refund_reported"
                    payment.provider_dispute_at = datetime.now(timezone.utc)
    payment.external_id = external_id
    payment.payment_url = payment_url
    payment.display_amount = Decimal(str(display_amount)) if display_amount is not None else None
    payment.display_currency = display_currency
    payment.qr_data = qr_data
    db.add(payment)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to persist created payment for provider %s", payment.provider)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=PROVIDER_ERROR_DETAIL)


def payment_checker_terminal_statuses() -> tuple[str, ...]:
    from app.services.payment_checker import TERMINAL_STATUSES
    return TERMINAL_STATUSES


async def create_heleket_invoice(
    db: AsyncSession,
    payment: Payment,
    *,
    user: User,
    amount_rub: float,
    currency: str,
    markup_pct: float,
    networks: list[str] | None = None,
) -> dict:
    await require_provider_enabled(db, "heleket")
    order_id = _new_provider_reference()
    payment_settings = await get_payment_settings(db)

    callback_url = f"{payment_settings.webhook_base_url}{settings.heleket_webhook_path}"

    payment.provider_amount = Decimal(str(round(amount_rub * (1 + markup_pct / 100), 2) if markup_pct > 0 else amount_rub))
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await heleket_svc.create_invoice(
                amount_rub=amount_rub, currency=currency, order_id=order_id,
                url_callback=callback_url, markup_pct=markup_pct, networks=networks,
            )
    except heleket_svc.HeleketError as exc:
        _raise_provider_minimum(exc, "Heleket")
        logger.error("Heleket error for user %s: %s", user.telegram_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=PROVIDER_ERROR_DETAIL)

    await _persist_created_payment(
        db,
        payment,
        external_id=result.get("order_id") or order_id,
        payment_url=result["url"],
        display_amount=result.get("display_amount"),
        display_currency=result.get("display_currency") or currency,
        qr_data=result.get("qr_data"),
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_platega_invoice(
    db: AsyncSession,
    payment: Payment,
    *,
    user: User,
    amount_rub: float,
    method_id: int,
    invoice_type: str,
    tariff_name: str | None,
    markup_pct: float,
) -> dict:
    await require_provider_enabled(db, "platega")
    email, _ = await get_preferred_email(db, user)
    provider_settings = await get_provider_snapshot(db, "platega")
    description = localized_description(provider_settings, invoice_type, user, email)
    payload_id = _new_provider_reference()

    # Freeze the identity under the account lock so concurrent requests and
    # account merges cannot select a different identifier for this invoice.
    locked_user = await db.scalar(select(User).where(User.id == user.id).with_for_update()
                                  .execution_options(populate_existing=True))
    if locked_user is None:
        raise HTTPException(status_code=404, detail="user_not_found")
    if locked_user.merged_into_user_id is not None:
        raise HTTPException(status_code=409, detail="account_changed_retry")
    if locked_user.platega_customer_key is None:
        locked_user.platega_customer_key = platega_svc._customer_email(
            locked_user.telegram_id, email, locked_user.id
        )
    if locked_user.platega_customer_id is None:
        locked_user.platega_customer_id = str(locked_user.id)
    payment.platega_customer_key = locked_user.platega_customer_key
    payment.platega_customer_id = locked_user.platega_customer_id
    payment.provider_amount = Decimal(str(platega_svc._apply_markup(amount_rub, markup_pct)))
    await _reserve_plan_invoice(db, payment, payload_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await platega_svc.create_invoice(
                amount_rub=amount_rub, method_id=method_id, payment_type=invoice_type,
                telegram_id=user.telegram_id, db_number=user.id, markup_pct=markup_pct,
                username=user.username, email=email, tariff_name=tariff_name,
                description=description, payload_id=payload_id, customer_key=payment.platega_customer_key,
                customer_id=payment.platega_customer_id,
            )
    except platega_svc.PlategaError as exc:
        _raise_provider_minimum(exc, "Platega")
        logger.error("Platega error for user %s: %s", user.telegram_id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=PROVIDER_ERROR_DETAIL)

    await _persist_created_payment(
        db,
        payment,
        external_id=result["transaction_id"],
        payment_url=result["url"],
        display_amount=result.get("display_amount"),
        display_currency=result.get("display_currency"),
        qr_data=result.get("qr_data"),
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_moxin_invoice(
    db: AsyncSession, payment: Payment, *, user: User,
    amount_rub: Decimal, method_key: str, invoice_type: str, markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "moxin")
    try:
        credentials = await moxin_svc.get_credentials(db)
    except moxin_svc.MoxinError as exc:
        raise HTTPException(status_code=503, detail="moxin_configuration_error") from exc
    if not credentials.configured:
        raise HTTPException(status_code=503, detail="moxin_not_configured")
    email, _ = await get_preferred_email(db, user)
    snapshot = await get_provider_snapshot(db, "moxin")
    try:
        description = localized_description(snapshot, invoice_type, user, email)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="moxin_configuration_error") from exc
    order_id = _new_provider_reference()
    payment.provider_amount = (Decimal(str(amount_rub)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                               * (1 + Decimal(str(markup_pct)) / Decimal(100))).quantize(
                                   Decimal("0.01"), rounding=ROUND_HALF_UP)
    payment.provider_shop_id = credentials.shop_id
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await moxin_svc.create_invoice(
                credentials=credentials, amount_rub=Decimal(str(amount_rub)),
                method_key=method_key, markup_pct=Decimal(str(markup_pct)),
                order_id=order_id, description=description,
            )
    except moxin_svc.MoxinError as exc:
        _raise_provider_minimum(exc, "Moxin")
        logger.warning(
            "Moxin invoice creation failed for user %s: %s (%s)", user.id, exc, exc.detail or "no provider detail",
        )
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
    payment.provider_amount = result["provider_amount"]
    payment.provider_shop_id = result["provider_shop_id"]
    payment.provider_order_id = result["provider_order_id"]
    expires_at = result.get("expires_at")
    payment.provider_expires_at = expires_at if expires_at is not None and expires_at.tzinfo else None
    result["expires_at"] = payment.provider_expires_at
    await _persist_created_payment(
        db, payment,
        external_id=result["payment_link_id"],
        payment_url=result["url"],
        display_amount=result.get("display_amount"),
        display_currency=result.get("display_currency"),
        qr_data=result.get("qr_data"),
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_2328pay_invoice(
    db: AsyncSession, payment: Payment, *, user: User,
    amount_rub: Decimal, invoice_type: str, markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "2328pay")
    try:
        credentials = await pay2328_svc.get_credentials(db)
    except pay2328_svc.Pay2328Error as exc:
        raise HTTPException(status_code=503, detail="2328pay_configuration_error") from exc
    if not credentials.configured:
        raise HTTPException(status_code=503, detail="2328pay_not_configured")
    email, _ = await get_preferred_email(db, user)
    snapshot = await get_provider_snapshot(db, "2328pay")
    payment_settings = await get_payment_settings(db)
    try:
        description = localized_description(snapshot, invoice_type, user, email)
        if len(description) > 500:
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="2328pay_configuration_error") from exc
    order_id = _new_provider_reference()
    _, payment.provider_amount = pay2328_svc._invoice_amount(amount_rub, markup_pct)
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await pay2328_svc.create_invoice(
                credentials=credentials, amount_rub=amount_rub, markup_pct=markup_pct,
                order_id=order_id, description=description,
                url_callback=payment_settings.webhook_base_url + snapshot.webhook_path,
            )
    except pay2328_svc.Pay2328Error as exc:
        _raise_provider_minimum(exc, "2328 Pay")
        logger.warning(
            "2328 Pay invoice creation failed for user %s: %s (%s)", user.id, exc, exc.detail or "no provider detail",
        )
        raise ProviderHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="payment_provider_error",
            provider_detail=exc.detail,
        ) from exc
    payment.provider_amount = result["provider_amount"]
    payment.provider_order_id = result["provider_order_id"]
    payment.provider_expires_at = result.get("expires_at")
    await _persist_created_payment(
        db, payment, external_id=result["payment_uuid"], payment_url=result["url"],
        display_amount=result.get("display_amount"), display_currency=result.get("display_currency"),
        qr_data=result.get("qr_data"),
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_cispay_invoice(
    db: AsyncSession,
    payment: Payment,
    *,
    user: User,
    amount_rub: Decimal,
    method_key: str,
    invoice_type: str,
    tariff_name: str | None,
    markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "cispay")
    try:
        credentials = await cispay_svc.get_credentials(db)
    except cispay_svc.CisPayError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    provider_settings = await get_provider_snapshot(db, "cispay")
    order_id = _new_provider_reference()
    try:
        description = localized_description(provider_settings, invoice_type, user)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="cispay_configuration_error") from exc
    payment.provider_amount = (Decimal(str(amount_rub)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                               * (1 + Decimal(str(markup_pct)) / Decimal(100))).quantize(
                                   Decimal("0.01"), rounding=ROUND_HALF_UP)
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await cispay_svc.create_invoice(
                credentials=credentials, amount_rub=amount_rub, markup_pct=markup_pct,
                order_id=order_id, method_key=method_key, customer_id=str(user.id),
                description=description, payload=order_id,
            )
    except cispay_svc.CisPayError as exc:
        _raise_provider_minimum(exc, "cisPay")
        if str(exc) == "cispay_invalid_payment_description":
            raise HTTPException(status_code=503, detail="cispay_configuration_error") from exc
        logger.warning(
            "cisPay invoice creation failed for user %s: %s (%s)",
            user.id,
            exc,
            exc.detail or "no provider detail",
        )
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="cispay_configuration_error") from exc

    payment.provider_amount = result["provider_amount"]
    payment.provider_order_id = result["order_id"]
    if result.get("usd_amount") is not None:
        payment.usd_amount = result["usd_amount"]
        payment.usd_rub_rate_at_payment = result.get("fx_rate")
        payment.settles_in_rub = False
    await _persist_created_payment(
        db,
        payment,
        external_id=result["transaction_id"],
        payment_url=result["url"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_anore_invoice(
    db: AsyncSession,
    payment: Payment,
    *,
    user: User,
    amount_rub: Decimal,
    method_key: str,
    invoice_type: str,
    markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "anore")
    try:
        credentials = await anore_svc.get_credentials(db)
    except anore_svc.AnoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    provider_settings = await get_provider_snapshot(db, "anore")
    payment_settings = await get_payment_settings(db)
    email, _ = await get_preferred_email(db, user)
    order_id = _new_provider_reference()
    try:
        description = localized_description(provider_settings, invoice_type, user, email)
        user_identity = anore_svc.build_user_identity(
            telegram_id=user.telegram_id,
            telegram_username=user.username,
            email=email,
            user_id=user.id,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="anore_configuration_error") from exc
    payment.provider_amount = anore_svc.provider_amount(
        anore_svc.amount_in_rubles(amount_rub), Decimal(str(markup_pct))
    )
    payment.provider_shop_id = credentials.shop_id
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await anore_svc.create_invoice(
                credentials=credentials, amount_rub=amount_rub, markup_pct=markup_pct,
                order_id=order_id, method_key=method_key, description=description,
                callback_url=payment_settings.webhook_base_url + provider_settings.webhook_path,
                user_identity=user_identity,
            )
    except anore_svc.AnoreError as exc:
        _raise_provider_minimum(exc, "Anore")
        logger.warning(
            "Anore invoice creation failed for user %s: %s (%s)",
            user.id,
            exc,
            exc.detail or "no provider detail",
        )
        if str(exc) == "anore_configuration_error":
            raise HTTPException(status_code=503, detail="anore_configuration_error") from exc
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="anore_configuration_error") from exc

    payment.provider_amount = result["provider_amount"]
    payment.provider_shop_id = credentials.shop_id
    payment.provider_order_id = result["order_id"]
    payment.provider_expires_at = result["expires_at"]
    await _persist_created_payment(
        db,
        payment,
        external_id=result["transaction_id"],
        payment_url=result["url"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def create_rollypay_invoice(
    db: AsyncSession,
    payment: Payment,
    *,
    user: User,
    amount_rub: Decimal,
    method_key: str,
    invoice_type: str,
    markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "rollypay")
    try:
        credentials = await rollypay_svc.get_credentials(db)
    except rollypay_svc.RollyPayError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    provider_settings = await get_provider_snapshot(db, "rollypay")
    email, _ = await get_preferred_email(db, user)
    order_id = _new_provider_reference()
    try:
        description = localized_description(provider_settings, invoice_type, user, email)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="rollypay_configuration_error") from exc
    if not description.strip() or len(description) > 1000:
        raise HTTPException(status_code=503, detail="rollypay_configuration_error")
    try:
        payment.provider_amount = rollypay_svc.provider_amount(
            rollypay_svc.amount_in_rubles(amount_rub), Decimal(str(markup_pct))
        )
    except rollypay_svc.RollyPayError as exc:
        raise HTTPException(status_code=503, detail="rollypay_configuration_error") from exc
    await _reserve_plan_invoice(db, payment, order_id)
    try:
        async with track_invoice_dispatch(db, payment):
            result = await rollypay_svc.create_invoice(
                credentials=credentials, amount_rub=amount_rub, markup_pct=markup_pct,
                order_id=order_id, method_key=method_key, description=description,
            )
    except rollypay_svc.RollyPayError as exc:
        _raise_provider_minimum(exc, "RollyPay")
        logger.warning(
            "RollyPay invoice creation failed for user %s: %s (%s)",
            user.id,
            exc,
            exc.detail or "no provider detail",
        )
        if str(exc) in ("rollypay_configuration_error", "rollypay_not_configured"):
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if str(exc) in ("rollypay_invalid_payment_description", "rollypay_invalid_payment_amount"):
            raise HTTPException(status_code=503, detail="rollypay_configuration_error") from exc
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="rollypay_configuration_error") from exc

    payment.provider_amount = result["provider_amount"]
    payment.provider_order_id = result["order_id"]
    expires_at = result.get("expires_at")
    payment.provider_expires_at = expires_at if expires_at is not None and expires_at.tzinfo else None
    result["expires_at"] = payment.provider_expires_at
    await _persist_created_payment(
        db,
        payment,
        external_id=result["transaction_id"],
        payment_url=result["url"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
    )
    result["recreate_after_seconds"] = await recreate_after_seconds(db)
    return result


async def check_payment_status(db: AsyncSession, payment: Payment) -> "PaymentCheckStatus":
    from app.services import payment_checker

    if payment.status in payment_checker.TERMINAL_STATUSES:
        return PaymentCheckStatus(status=payment.status, payment_type=payment.payment_type)
    if payment.status in ("creating", "provisioning", "reconciliation"):
        return PaymentCheckStatus(status="processing", payment_type=payment.payment_type)

    payment_settings = await get_payment_settings(db)
    if payment.last_checked_at:
        elapsed = (datetime.now(timezone.utc) - payment.last_checked_at).total_seconds()
        if elapsed < payment_settings.check_cooldown_seconds:
            if payment.provider_confirmed_status is not None:
                return PaymentCheckStatus(status="processing", payment_type=payment.payment_type)
            return PaymentCheckStatus(
                status="cooldown",
                retry_after=int(payment_settings.check_cooldown_seconds - elapsed),
            )

    payment_type = payment.payment_type
    payment_id = payment.id
    await db.commit()
    outcome = await payment_checker.check_payment_outcome(payment_id, confirmation_method="manual_check")
    new_status = outcome.status
    reason = outcome.reason if outcome.status == "error" else None
    if new_status in ("pending", "error"):
        current = (
            await db.execute(
                select(Payment.status, Payment.provider_confirmed_status).where(Payment.id == payment_id)
            )
        ).one_or_none()
        if current is not None and current.status in payment_checker.TERMINAL_STATUSES:
            new_status = current.status
            reason = None
        elif current is not None and current.provider_confirmed_status is not None:
            new_status = "processing"
            reason = None
    return PaymentCheckStatus(
        status=new_status, payment_type=payment_type, reason=reason
    )
