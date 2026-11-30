import logging
import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

import httpx
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Payment, User
from app.services import heleket as heleket_svc
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import pay2328 as pay2328_svc
from app.services import cispay as cispay_svc
from app.services import rollypay
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret
from app.services.payment_provider_settings import (
    get_provider_snapshot,
    localized_description,
    require_provider_enabled,
)
from app.services.payment_settings import DEFAULT_PAYMENT_WEBHOOK_BASE_URL, get_payment_settings
from app.services.user.accounts import get_preferred_email

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PaymentCheckStatus:
    status: str
    payment_type: str | None = None
    retry_after: int | None = None

PROVIDER_ERROR_DETAIL = "Payment provider error — try again later"


async def check_payment_cooldown(
    db: AsyncSession, user_id: int, provider: str, payment_type: str | None = None
) -> None:
    payment_settings = await get_payment_settings(db)
    if payment_settings.recreate_cooldown_seconds <= 0:
        return
    now_utc = datetime.now(timezone.utc)
    conditions = [Payment.user_id == user_id, Payment.provider == provider, Payment.status != "completed"]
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

    try:
        result = await heleket_svc.create_invoice(
            amount_rub=amount_rub,
            currency=currency,
            order_id=order_id,
            url_callback=callback_url,
            markup_pct=markup_pct,
            networks=networks,
        )
    except heleket_svc.HeleketError as exc:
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

    try:
        result = await platega_svc.create_invoice(
            amount_rub=amount_rub,
            method_id=method_id,
            payment_type=invoice_type,
            telegram_id=user.telegram_id,
            db_number=user.id,
            markup_pct=markup_pct,
            username=user.username,
            email=email,
            tariff_name=tariff_name,
            description=description,
            payload_id=payload_id,
        )
    except platega_svc.PlategaError as exc:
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
    try:
        result = await moxin_svc.create_invoice(
            credentials=credentials, amount_rub=Decimal(str(amount_rub)),
            method_key=method_key, markup_pct=Decimal(str(markup_pct)),
            order_id=order_id, description=description,
        )
    except moxin_svc.MoxinError as exc:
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
    try:
        result = await pay2328_svc.create_invoice(
            credentials=credentials, amount_rub=amount_rub, markup_pct=markup_pct,
            order_id=_new_provider_reference(), description=description,
            url_callback=payment_settings.webhook_base_url + snapshot.webhook_path,
        )
    except pay2328_svc.Pay2328Error as exc:
        logger.warning(
            "2328 Pay invoice creation failed for user %s: %s (%s)", user.id, exc, exc.detail or "no provider detail",
        )
        raise HTTPException(status_code=502, detail="payment_provider_error") from exc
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
    try:
        description = localized_description(provider_settings, invoice_type, user)
        order_id = _new_provider_reference()
        result = await cispay_svc.create_invoice(
            credentials=credentials,
            amount_rub=amount_rub,
            markup_pct=markup_pct,
            order_id=order_id,
            method_key=method_key,
            customer_id=str(user.id),
            description=description,
            payload=order_id,
        )
    except cispay_svc.CisPayError as exc:
        if str(exc) == "payment_amount_below_minimum":
            raise HTTPException(status_code=400, detail="payment_amount_below_minimum") from exc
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


async def create_rollypay_invoice(
    db: AsyncSession, payment: Payment, *, amount_rub: Decimal,
    method_key: str, markup_pct: Decimal,
) -> dict:
    await require_provider_enabled(db, "rollypay")
    api_key = await get_secret(db, "rollypay_api_key", SecretCategory.PAYMENTS)
    signing_secret = await get_secret(db, "rollypay_webhook_secret", SecretCategory.PAYMENTS)
    if not api_key or not signing_secret:
        raise HTTPException(status_code=503, detail="rollypay_not_configured")
    payment_settings = await get_payment_settings(db)
    provider = await get_provider_snapshot(db, "rollypay")
    if payment_settings.webhook_base_url == DEFAULT_PAYMENT_WEBHOOK_BASE_URL:
        raise HTTPException(status_code=503, detail="rollypay_webhook_url_not_configured")
    callback_url = payment_settings.webhook_base_url + provider.webhook_path
    order_id = _new_provider_reference()
    provider_amount = (amount_rub * (1 + markup_pct / 100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )
    try:
        async with httpx.AsyncClient() as client:
            invoice = await rollypay.create_invoice(
                client, api_key, order_id, provider_amount, test=False, callback_url=callback_url,
            )
    except rollypay.RollyPayError as exc:
        raise HTTPException(status_code=502, detail=PROVIDER_ERROR_DETAIL) from exc
    payment.provider_order_id = order_id
    payment.provider_amount = provider_amount
    await _persist_created_payment(
        db, payment, external_id=invoice.payment_id, payment_url=invoice.pay_url,
        display_amount=provider_amount, display_currency="RUB",
    )
    return {
        "url": invoice.pay_url, "transaction_id": invoice.payment_id,
        "order_id": order_id, "method_key": method_key, "rub_amount": amount_rub,
        "display_amount": provider_amount, "display_currency": "RUB",
        "markup_percent": markup_pct, "recreate_after_seconds": await recreate_after_seconds(db),
    }


async def check_payment_status(db: AsyncSession, payment: Payment) -> "PaymentCheckStatus":
    from app.services import payment_checker

    if payment.status in payment_checker.TERMINAL_STATUSES:
        return PaymentCheckStatus(status=payment.status, payment_type=payment.payment_type)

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
    new_status = await payment_checker.check_payment_by_id(payment_id, confirmation_method="manual_check")
    if new_status in ("pending", "error"):
        current = (
            await db.execute(
                select(Payment.status, Payment.provider_confirmed_status).where(Payment.id == payment_id)
            )
        ).one_or_none()
        if current is not None and current.status in payment_checker.TERMINAL_STATUSES:
            new_status = current.status
        elif current is not None and current.provider_confirmed_status is not None:
            new_status = "processing"
    return PaymentCheckStatus(status=new_status, payment_type=payment_type)
