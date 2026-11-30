"""RollyPay merchant API transport for one-off RUB payments."""

import hashlib
import hmac
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

BASE_URL = "https://rollypay.io/api/v1"
_PAYMENT_ID = re.compile(
    r"(?:pay_[A-Za-z0-9-]{1,100}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)
_SIGNATURE = re.compile(r"[0-9a-fA-F]{64}")


class RollyPayError(Exception):
    pass


@dataclass(frozen=True)
class Invoice:
    payment_id: str
    pay_url: str


def verify_webhook_signature(
    raw_body: bytes, timestamp: str, signature: str, signing_secret: str
) -> bool:
    if not signing_secret or not re.fullmatch(r"[0-9]{1,16}", timestamp):
        return False
    if not _SIGNATURE.fullmatch(signature):
        return False
    signed = timestamp.encode("ascii") + b"." + raw_body
    expected = hmac.new(signing_secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.lower())


async def _request(
    client: httpx.AsyncClient, api_key: str, method: str, path: str, **kwargs
) -> dict:
    if not api_key:
        raise RollyPayError("rollypay_not_configured")
    try:
        response = await client.request(
            method, BASE_URL + path,
            headers={"X-API-Key": api_key, "X-Nonce": str(uuid4())},
            timeout=8.0, follow_redirects=False, **kwargs,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        raise RollyPayError("rollypay_request_failed") from None
    if not isinstance(payload, dict):
        raise RollyPayError("rollypay_invalid_response")
    return payload


def _verify_payment(payload: dict, order_id: str, amount: Decimal) -> str:
    try:
        actual_amount = Decimal(str(payload["amount"]))
    except (InvalidOperation, KeyError):
        raise RollyPayError("rollypay_invalid_amount") from None
    payment_id = payload.get("payment_id")
    if (
        not isinstance(payment_id, str) or not _PAYMENT_ID.fullmatch(payment_id)
        or payload.get("order_id") != order_id
        or payload.get("payment_currency") != "RUB"
        or not actual_amount.is_finite()
        or actual_amount != amount
    ):
        raise RollyPayError("rollypay_payment_mismatch")
    return payment_id


async def create_invoice(
    client: httpx.AsyncClient, api_key: str, order_id: str, amount: Decimal,
    *, test: bool = True, callback_url: str | None = None,
    return_url: str | None = None,
) -> Invoice:
    if not order_id or not amount.is_finite() or amount <= 0 or amount != round(amount, 2):
        raise RollyPayError("rollypay_invalid_invoice")
    request_body = {
        "order_id": order_id, "amount": format(amount, ".2f"),
        "payment_currency": "RUB", "payment_method": "sbp", "test": test,
    }
    if callback_url:
        request_body["callback_url"] = callback_url
    if return_url:
        request_body["success_redirect_url"] = return_url
        request_body["fail_redirect_url"] = return_url
    payload = await _request(client, api_key, "POST", "/payments", json=request_body)
    payment_id = _verify_payment(payload, order_id, amount)
    pay_url = payload.get("pay_url")
    if not isinstance(pay_url, str):
        raise RollyPayError("rollypay_invalid_checkout_url")
    parsed = urlsplit(pay_url)
    if parsed.scheme != "https" or parsed.netloc != "pay.rollypay.io" or not parsed.path.startswith("/pay/"):
        raise RollyPayError("rollypay_invalid_checkout_url")
    return Invoice(payment_id, pay_url)


async def fetch_payment(
    client: httpx.AsyncClient, api_key: str, payment_id: str, order_id: str, amount: Decimal,
) -> dict:
    if not _PAYMENT_ID.fullmatch(payment_id):
        raise RollyPayError("rollypay_invalid_payment_id")
    payload = await _request(client, api_key, "GET", "/payments/" + payment_id)
    if _verify_payment(payload, order_id, amount) != payment_id:
        raise RollyPayError("rollypay_payment_mismatch")
    return payload


@dataclass(frozen=True)
class ExpectedPayment:
    order_id: str
    amount: Decimal


def expected_payment(payment) -> ExpectedPayment:
    return ExpectedPayment(payment.provider_order_id or "", payment.provider_amount or Decimal(0))
