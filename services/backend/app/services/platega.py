import hmac
import logging
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from app.services.provider_minimum_error import response_has_minimum_rejection

from app.config import settings
from app.services.qr import generate_qr_png_b64

logger = logging.getLogger(__name__)

_BASE_URL = "https://app.platega.io"

SUCCESS_STATUS = "CONFIRMED"
DISPUTED_STATUS = "DISPUTED"
CHARGEBACKED_STATUS = "CHARGEBACKED"
FAIL_STATUSES = {"CANCELED", CHARGEBACKED_STATUS}

_CRYPTO_METHOD_ID = 13

METHOD_NAMES: dict[int, str] = {
    2: "SBP",
    11: "CARD MIR",
    13: "CRYPTO",
}

METHOD_SLUGS: dict[int, str] = {
    2: "sbp",
    11: "card_mir",
    13: "crypto",
}


class PlategaError(Exception):
    pass


def verified_status(info: dict, external_id: str, order_id: str | None, amount: Decimal | None) -> str:
    """Validate the identity of new invoices; legacy invoices lack our reference."""
    if order_id is not None:
        details = info.get("paymentDetails")
        try:
            valid_amount = (amount is not None and isinstance(details, dict)
                            and details.get("currency") == "RUB"
                            and Decimal(str(details.get("amount"))) == amount)
        except (InvalidOperation, ValueError):
            valid_amount = False
        if str(info.get("id")) != external_id or info.get("payload") != order_id or not valid_amount:
            raise PlategaError("platega_invoice_identity_or_amount_mismatch")
    return info.get("status") or ""


def _headers() -> dict[str, str]:
    return {
        "X-MerchantId": settings.platega_merchant_id,
        "X-Secret": settings.platega_api_key,
        "Content-Type": "application/json",
    }


def verify_webhook_headers(merchant_id: str | None, secret: str | None) -> bool:
    if not merchant_id or not secret:
        return False
    merchant_ok = hmac.compare_digest(merchant_id, settings.platega_merchant_id)
    secret_ok = hmac.compare_digest(secret, settings.platega_api_key)
    return merchant_ok and secret_ok


def _apply_markup(amount_rub: float, markup_pct: float) -> float:
    if markup_pct > 0:
        return round(amount_rub * (1 + markup_pct / 100), 2)
    return amount_rub


def _customer_email(telegram_id: int | None, email: str | None, db_number: int | None) -> str:
    # Platega requires one stable customer identity. Telegram IDs do not change
    # when a user links or changes an email address.
    if telegram_id is not None and telegram_id > 0:
        return f"{telegram_id}@telegram.org"
    if email and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return email
    if db_number is not None and db_number > 0:
        return f"{db_number}@mail.ru"
    raise PlategaError("Missing stable customer identity")


async def create_invoice(
    *,
    amount_rub: float,
    method_id: int,
    payment_type: str,
    telegram_id: int | None,
    db_number: int | None = None,
    markup_pct: float = 0.0,
    username: str | None = None,
    email: str | None = None,
    tariff_name: str | None = None,
    payload_id: str,
    customer_key: str | None = None,
    customer_id: str | None = None,
    description: str | None = None,
    return_url: str | None = None,
    failed_url: str | None = None,
) -> dict[str, Any]:
    method_name = METHOD_NAMES.get(method_id)
    if method_name is None:
        raise PlategaError(f"Unsupported Platega payment method: {method_id}")

    if description is None:
        if payment_type == "subscription":
            template = settings.platega_description_subscription
        else:
            template = settings.platega_description_topup
        description = template.format(
            db_number=str(db_number or ""),
            telegram_id=str(telegram_id or ""),
            telegram_username=username or "",
            email=email or "",
        )

    payment_amount = _apply_markup(amount_rub, markup_pct)
    display_currency = "RUB"
    display_amount = payment_amount

    body: dict[str, Any] = {
        "paymentMethod": method_id,
        "paymentDetails": {"amount": payment_amount, "currency": display_currency},
        "description": description,
        # Returned by the status API and callbacks, including after a lost
        # create response. The user-facing text is in description.
        "payload": payload_id,
        "metadata": {
            "userId": customer_id or str(db_number if db_number is not None else telegram_id or ""),
            "user_email": customer_key or _customer_email(telegram_id, email, db_number),
            "ref": payload_id,
        },
    }
    if telegram_id is not None:
        body["metadata"]["telegramId"] = str(telegram_id)
    if username:
        body["metadata"]["userName"] = username
    if email:
        body["metadata"]["email"] = email
    if return_url:
        body["return"] = return_url
    if failed_url:
        body["failedUrl"] = failed_url

    async with httpx.AsyncClient(headers=_headers(), timeout=30.0) as client:
        mark_dispatched()
        resp = await client.post(f"{_BASE_URL}/transaction/process", json=body)

    if resp.status_code != 200:
        if 400 <= resp.status_code < 500 and resp.status_code not in (408, 425, 429):
            mark_definitive_rejection()
        if response_has_minimum_rejection(resp):
            mark_minimum_rejection()
            mark_definitive_rejection()
            raise PlategaError("payment_amount_below_minimum")
        raise PlategaError(f"Platega API error {resp.status_code}: {resp.text}")

    data = resp.json()
    transaction_id = data.get("transactionId")
    if not transaction_id:
        raise PlategaError("Platega response did not contain a transaction ID")
    url = data.get("redirect") or data.get("url")
    if not url:
        raise PlategaError("Platega response did not contain a payment URL")

    if method_id == _CRYPTO_METHOD_ID:
        usdt_rate = data.get("usdtRate") or data.get("rate")
        if usdt_rate:
            display_currency = "USDT"
            display_amount = round(payment_amount / float(usdt_rate), 8)

    qr_data: str | None = None
    if method_id == 2:
        try:
            qr_data = generate_qr_png_b64(url)
        except Exception as exc:
            logger.warning("QR generation failed for transaction %s: %s", transaction_id, exc)

    return {
        "transaction_id": transaction_id,
        "url": url,
        "status": data.get("status"),
        "expires_in": data.get("expiresIn"),
        "qr_data": qr_data,
        "method_id": method_id,
        "method_name": method_name,
        "method_slug": METHOD_SLUGS.get(method_id, str(method_id)),
        "rub_amount": amount_rub,
        "display_amount": display_amount,
        "display_currency": display_currency,
        "markup_percent": markup_pct,
    }


async def get_transaction_status(transaction_id: str) -> dict:
    async with httpx.AsyncClient(headers=_headers(), timeout=20.0) as client:
        resp = await client.get(f"{_BASE_URL}/transaction/{transaction_id}")

    if resp.status_code == 404:
        raise PlategaError(f"Platega transaction {transaction_id} not found")
    if resp.status_code != 200:
        raise PlategaError(f"Platega API error {resp.status_code}: {resp.text}")

    return resp.json()
