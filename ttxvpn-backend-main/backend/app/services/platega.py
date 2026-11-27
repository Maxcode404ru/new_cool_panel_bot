import hmac
import logging
from typing import Any

import httpx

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

    if payment_type == "subscription":
        plan_label = tariff_name or "—"
        payload_text = f"Оплата тарифа {plan_label} через {method_name} на сумму {amount_rub}₽."
    else:
        payload_text = f"Пополнение баланса через {method_name} на сумму {amount_rub}₽."

    payment_amount = _apply_markup(amount_rub, markup_pct)
    display_currency = "RUB"
    display_amount = payment_amount

    body: dict[str, Any] = {
        "paymentMethod": method_id,
        "paymentDetails": {"amount": payment_amount, "currency": display_currency},
        "description": description,
        "payload": payload_text,
        "metadata": {
            "userId": str(db_number if db_number is not None else telegram_id or ""),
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
        resp = await client.post(f"{_BASE_URL}/transaction/process", json=body)

    if resp.status_code != 200:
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
