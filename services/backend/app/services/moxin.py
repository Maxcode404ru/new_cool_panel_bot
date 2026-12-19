import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from urllib.parse import urlsplit

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from app.services.provider_minimum_error import response_has_minimum_rejection
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PaymentProviderSettings
from app.services.qr import generate_qr_png_b64
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

BASE_URL = "https://api.moxin.io"
# The provider's own legacy domain still hosts payment pages and redirects
# to moxin.io/pay/{id}; checkout links are accepted on both hosts.
CHECKOUT_HOSTS = frozenset({"moxin.io", "datagio.finance"})
SUCCESS_STATUS = "paid"
FAIL_STATUSES = frozenset({"expired", "canceled", "failed"})
METHOD_KEYS = frozenset({"sbp", "crypto"})
CASH_KEY_PREFIX = "dg_live_"
WEBHOOK_SECRET_PREFIX = "whsec_"
DEFAULT_PAYMENT_TIMEOUT_MINUTES = 60
MIN_PAYMENT_TIMEOUT_MINUTES = 5
MAX_PAYMENT_TIMEOUT_MINUTES = 10080
ERROR_DETAIL_LIMIT = 200


class MoxinError(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.detail = detail[:ERROR_DETAIL_LIMIT] if detail else None


@dataclass(frozen=True)
class MoxinCredentials:
    shop_id: int | None
    public_key: str
    api_key: str
    webhook_secret: str
    cash_key: str = ""
    payment_timeout_minutes: int = DEFAULT_PAYMENT_TIMEOUT_MINUTES

    @property
    def auth_mode(self) -> str | None:
        if self.public_key and self.api_key:
            return "account"
        if self.cash_key:
            return "cash"
        return None

    @property
    def configured(self) -> bool:
        return bool(self.shop_id and self.webhook_secret and self.auth_mode)

    def headers(self) -> dict[str, str]:
        if not self.configured:
            raise MoxinError("moxin_not_configured")
        if self.auth_mode == "account":
            return {"X-API-Key": self.public_key, "X-API-Secret": self.api_key}
        return {"Authorization": f"Bearer {self.cash_key}"}

    def create_path(self) -> str:
        return "/merchant/v1/payment-links" if self.auth_mode == "account" else "/api/v1/merchant/payments"

    def link_path(self, link_id: str) -> str:
        prefix = "/merchant/v1" if self.auth_mode == "account" else "/api/v1"
        return f"{prefix}/payment-links/{link_id}"


@dataclass(frozen=True)
class ExpectedPayment:
    external_id: str
    shop_id: int
    order_id: str
    amount: Decimal


def expected_payment(payment) -> ExpectedPayment:
    return ExpectedPayment(
        external_id=payment.external_id or "", shop_id=payment.provider_shop_id or 0,
        order_id=payment.provider_order_id or "", amount=payment.provider_amount or Decimal(-1),
    )


class PaymentLink(BaseModel):
    id: UUID
    shop_id: int = Field(gt=0)
    order_id: str | None = None
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str
    status: str
    payer_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    checkout_url: str | None = None
    pay_url: str | None = None
    paymentUrl: str | None = None
    expires_at: datetime | None = None


def payment_timeout_minutes(row: PaymentProviderSettings | None) -> int:
    value = row.payment_timeout_minutes if row is not None else None
    return value or DEFAULT_PAYMENT_TIMEOUT_MINUTES


async def get_credentials(db: AsyncSession) -> MoxinCredentials:
    row = await db.get(PaymentProviderSettings, "moxin")
    try:
        return MoxinCredentials(
            shop_id=row.shop_id if row else None,
            public_key=await get_secret(db, "moxin_public_key", SecretCategory.PAYMENTS) or "",
            api_key=await get_secret(db, "moxin_api_key", SecretCategory.PAYMENTS) or "",
            webhook_secret=await get_secret(db, "moxin_webhook_secret", SecretCategory.PAYMENTS) or "",
            cash_key=await get_secret(db, "moxin_cash_key", SecretCategory.PAYMENTS) or "",
            payment_timeout_minutes=payment_timeout_minutes(row),
        )
    except ValueError as exc:
        raise MoxinError("moxin_configuration_error") from exc


def verify_webhook_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    if not secret or not signature or len(signature) != 64:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.lower().encode())


def signed_webhook_confirms(data: dict, expected: ExpectedPayment) -> bool:
    try:
        amount = Decimal(str(data.get("amount")))
    except ArithmeticError:
        return False
    link_ids = {value for value in (data.get("payment_link_id"), data.get("id")) if value is not None}
    return (
        link_ids == {expected.external_id}
        and type(data.get("shop_id")) is int and data.get("shop_id") == expected.shop_id
        and data.get("order_id") == expected.order_id
        and amount.is_finite() and amount == expected.amount
        and data.get("status") == SUCCESS_STATUS
    )


def _http_error_detail(response: httpx.Response) -> str:
    parts = [f"http={response.status_code}"]
    if response.is_redirect:
        parts.append(f"location={response.headers.get('location', '')}")
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    if isinstance(error, dict):
        parts.append(f"code={error.get('code')}")
        parts.append(f"message={error.get('message')}")
    return " ".join(parts)


async def _request(method: str, path: str, credentials: MoxinCredentials, **kwargs) -> PaymentLink:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if method == "POST":
                mark_dispatched()
            response = await client.request(
                method, BASE_URL + path, headers=credentials.headers(), **kwargs
            )
    except httpx.HTTPError as exc:
        raise MoxinError("moxin_provider_error", f"transport={type(exc).__name__}") from exc
    if not response.is_success:
        if (method == "POST" and 400 <= response.status_code < 500
                and response.status_code not in (408, 425, 429)):
            mark_definitive_rejection()
        if method == "POST" and response_has_minimum_rejection(response):
            mark_minimum_rejection()
            mark_definitive_rejection()
            raise MoxinError("payment_amount_below_minimum")
        raise MoxinError("moxin_provider_error", _http_error_detail(response))
    try:
        data = response.json()
        if isinstance(data, dict) and "id" not in data:
            nested = data.get("payment_link") or data.get("payment")
            if isinstance(nested, dict):
                data = nested
        return PaymentLink.model_validate(data)
    except (ValueError, ValidationError) as exc:
        raise MoxinError(
            "moxin_provider_error", f"http={response.status_code} invalid_response={type(exc).__name__}"
        ) from exc


def _url_host(url: str | None) -> str:
    try:
        return urlsplit(url or "").hostname or "-"
    except ValueError:
        return "-"


def _checkout_url_valid(url: str | None) -> bool:
    try:
        parsed = urlsplit(url or "")
        port = parsed.port
    except ValueError:
        return False
    return bool(
        url and len(url) <= 512 and parsed.scheme == "https"
        and parsed.hostname in CHECKOUT_HOSTS and not parsed.username and not parsed.password
        and port in (None, 443)
    )


async def create_invoice(
    *, credentials: MoxinCredentials, amount_rub: Decimal, method_key: str,
    markup_pct: Decimal, order_id: str, description: str,
) -> dict:
    if method_key not in METHOD_KEYS:
        raise MoxinError("invalid_payment_method_key")
    amount_rub = amount_rub.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amount = (amount_rub * (1 + markup_pct / Decimal(100))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if not amount.is_finite() or amount <= 0:
        raise MoxinError("invalid_payment_amount")
    body = {
        "amount": str(amount), "order_id": order_id, "description": description,
        "expires_in_minutes": credentials.payment_timeout_minutes,
    }
    if credentials.auth_mode == "account":
        body = {"shop_id": credentials.shop_id, **body}
    link = await _request("POST", credentials.create_path(), credentials, json=body)
    url = link.checkout_url or link.pay_url or link.paymentUrl
    mismatched = [
        field for field, valid in (
            ("checkout_url", _checkout_url_valid(url)),
            ("shop_id", link.shop_id == credentials.shop_id),
            ("order_id", link.order_id == order_id),
            ("amount", link.amount == amount),
            ("currency", link.currency == "RUB"),
            ("status", link.status == "pending"),
        ) if not valid
    ]
    if mismatched:
        detail = "fields=" + ",".join(mismatched)
        if "checkout_url" in mismatched:
            detail += f" checkout_host={_url_host(url)}"
        raise MoxinError("moxin_invalid_invoice", detail)
    return {
        "payment_link_id": str(link.id), "url": url,
        "qr_data": generate_qr_png_b64(url), "method_key": method_key,
        "rub_amount": amount_rub, "display_amount": link.payer_amount or amount,
        "display_currency": "RUB", "markup_percent": markup_pct,
        "provider_amount": amount, "provider_shop_id": link.shop_id,
        "provider_order_id": order_id, "expires_at": link.expires_at,
    }


async def get_payment_status(credentials: MoxinCredentials, expected: ExpectedPayment) -> str:
    try:
        external_id = str(UUID(expected.external_id))
    except ValueError as exc:
        raise MoxinError("moxin_invalid_payment_id") from exc
    link = await _request("GET", credentials.link_path(external_id), credentials)
    if str(link.id) != external_id or link.shop_id != expected.shop_id or link.order_id != expected.order_id:
        raise MoxinError("moxin_payment_identity_mismatch")
    if link.currency != "RUB" or link.amount != expected.amount:
        raise MoxinError("moxin_payment_amount_mismatch")
    if link.status not in {"pending", SUCCESS_STATUS, *FAIL_STATUSES}:
        raise MoxinError("moxin_unknown_payment_status")
    return link.status
