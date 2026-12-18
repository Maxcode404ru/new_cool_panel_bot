import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from app.services.provider_minimum_error import response_has_minimum_rejection
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PaymentProviderSettings
from app.services.payment_method_labels import canonical_payment_method_key
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

BASE_URL = "https://api.anore.cc/v1"
PAYMENT_METHODS = {
    "sbp": "sbp",
    "card_mir": "card",
    "yoomoney": "yoomoney",
    "crypto": "crypto",
}
PUBLIC_STATUSES = frozenset({"new", "paid", "refunded", "expired"})
SUCCESS_STATUS = "paid"
FAIL_STATUSES = frozenset({"refunded", "expired"})
API_KEY_PREFIX = "an_"
CHECKOUT_HOST = "anore.cc"
AMOUNT_TOLERANCE = Decimal("0.01")
IDENTITY_TYPES = frozenset({"telegram_id", "email", "external_id"})
TELEGRAM_USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_]{4,64}")


class AnoreError(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.detail = detail[:200] if detail else None


def canonical_method_key(method_key: str) -> str:
    """Map legacy card keys to the canonical ``card_mir`` key."""
    return canonical_payment_method_key("anore", method_key) or method_key


@dataclass(frozen=True)
class AnoreCredentials:
    api_key: str
    secret_key: str
    shop_id: int

    @property
    def configured(self) -> bool:
        return (
            isinstance(self.api_key, str)
            and self.api_key.startswith(API_KEY_PREFIX)
            and self.api_key.isascii()
            and not any(char.isspace() for char in self.api_key)
            and isinstance(self.secret_key, str)
            and bool(self.secret_key)
            and self.secret_key.isascii()
            and not any(char.isspace() for char in self.secret_key)
            and type(self.shop_id) is int
            and 0 < self.shop_id <= 2_147_483_647
        )

    def headers(self) -> dict[str, str]:
        if not self.configured:
            raise AnoreError("anore_not_configured")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }


@dataclass(frozen=True)
class ExpectedPayment:
    external_id: str
    order_id: str
    amount: Decimal


def expected_payment(payment) -> ExpectedPayment:
    return ExpectedPayment(
        external_id=payment.external_id or "",
        order_id=payment.provider_order_id or "",
        amount=(
            payment.provider_amount
            if payment.provider_amount is not None
            else Decimal(-1)
        ),
    )


@dataclass(frozen=True)
class AmountCheck:
    ok: bool
    invoice_amount: Decimal | None
    rub_amount: Decimal | None
    reason: str | None
    currency: str | None = None
    warning: str | None = None

    def detail(self, expected: Decimal) -> str:
        amount = self.invoice_amount if self.invoice_amount is not None else "unknown"
        rub_amount = self.rub_amount if self.rub_amount is not None else "unknown"
        return (
            f"expected={expected} amount={amount} "
            f"rubAmount={rub_amount} currency={self.currency or 'unknown'}"
        )


def evaluate_amounts(payload: dict, expected: ExpectedPayment) -> AmountCheck:
    if expected.amount is None or expected.amount <= 0:
        return AmountCheck(
            ok=False,
            invoice_amount=None,
            rub_amount=None,
            reason="anore_invalid_payment_identity",
        )
    try:
        invoice_amount = _amount(payload.get("amount"), "amount")
    except AnoreError:
        return AmountCheck(
            ok=False,
            invoice_amount=None,
            rub_amount=None,
            reason="anore_invalid_provider_response",
        )
    rub_amount: Decimal | None = None
    warning: str | None = None
    try:
        rub_amount = _amount(payload.get("rubAmount"), "rubAmount")
    except AnoreError:
        warning = "rubAmount_missing_or_invalid"
    currency = payload.get("currency")
    if not isinstance(currency, str) or currency.lower() != "rub":
        return AmountCheck(
            ok=False,
            invoice_amount=invoice_amount,
            rub_amount=rub_amount,
            reason="anore_invalid_provider_response",
            currency=currency if isinstance(currency, str) else None,
            warning=warning,
        )
    if abs(invoice_amount - expected.amount) > AMOUNT_TOLERANCE:
        return AmountCheck(
            ok=False,
            invoice_amount=invoice_amount,
            rub_amount=rub_amount,
            reason="anore_payment_amount_mismatch",
            currency=currency,
            warning=warning,
        )
    return AmountCheck(
        ok=True,
        invoice_amount=invoice_amount,
        rub_amount=rub_amount,
        reason=None,
        currency=currency,
        warning=warning,
    )


async def get_credentials(db: AsyncSession) -> AnoreCredentials:
    row = await db.get(PaymentProviderSettings, "anore")
    try:
        credentials = AnoreCredentials(
            api_key=await get_secret(db, "anore_api_key", SecretCategory.PAYMENTS) or "",
            secret_key=await get_secret(
                db, "anore_webhook_secret", SecretCategory.PAYMENTS
            ) or "",
            shop_id=row.shop_id if row is not None and row.shop_id is not None else 0,
        )
    except ValueError as exc:
        raise AnoreError("anore_configuration_error") from exc
    if not credentials.configured:
        raise AnoreError("anore_not_configured")
    return credentials


def verify_webhook_signature(
    raw_body: bytes, signature: str | None, secret_key: str
) -> bool:
    if not signature or len(signature) != 64 or not secret_key:
        return False
    expected = hmac.new(secret_key.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.lower().encode())


def _provider_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    if not isinstance(payload, dict):
        return str(payload)[:200]
    for key in ("detail", "message", "error"):
        detail = payload.get(key)
        if isinstance(detail, str) and detail:
            return detail[:200]
    return response.text[:200]


def _provider_error_code(status_code: int, detail: str) -> str:
    if status_code == 400 and any(
        marker in detail.lower() for marker in ("user_identity", "franchise")
    ):
        return "anore_configuration_error"
    return "anore_provider_error"


async def _request(
    method: str,
    path: str,
    credentials: AnoreCredentials,
    extra_headers: dict[str, str] | None = None,
    **kwargs,
) -> dict:
    headers = credentials.headers()
    if extra_headers:
        headers.update(extra_headers)
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if method == "POST":
                mark_dispatched()
            response = await client.request(
                method,
                f"{BASE_URL}{path}",
                headers=headers,
                **kwargs,
            )
    except httpx.HTTPError as exc:
        raise AnoreError(
            "anore_provider_error", f"transport={type(exc).__name__}"
        ) from exc
    if not response.is_success:
        if (method == "POST" and path == "/payments"
                and 400 <= response.status_code < 500
                and response.status_code not in (408, 425, 429)):
            mark_definitive_rejection()
        if method == "POST" and path == "/payments" and response_has_minimum_rejection(response):
            mark_minimum_rejection()
            mark_definitive_rejection()
            raise AnoreError("payment_amount_below_minimum")
        detail = _provider_error_detail(response)
        raise AnoreError(
            _provider_error_code(response.status_code, detail),
            f"http={response.status_code} {detail}".strip(),
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise AnoreError("anore_invalid_provider_response", "invalid_json") from exc
    if not isinstance(data, dict):
        raise AnoreError(
            "anore_invalid_provider_response", "response_not_object"
        )
    return data


def _amount(value: object, field: str) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AnoreError("anore_invalid_provider_response", f"field={field}") from exc
    if not amount.is_finite() or amount <= 0:
        raise AnoreError("anore_invalid_provider_response", f"field={field}")
    return amount


def amount_in_rubles(value: Decimal | int | float | str) -> Decimal:
    amount = _amount(value, "amount")
    return amount


def _provider_payment_id(value: object) -> str:
    if not isinstance(value, str):
        raise AnoreError("anore_invalid_provider_response", "field=id")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise AnoreError("anore_invalid_provider_response", "field=id") from exc


def _strict_int(value: object, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise AnoreError("anore_invalid_provider_response", f"field={field}")
    return value


def _checkout_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise AnoreError("anore_invalid_provider_response", "field=paymentUrl")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise AnoreError(
            "anore_invalid_provider_response", "field=paymentUrl"
        ) from exc
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not hostname
        or (hostname != CHECKOUT_HOST and not hostname.endswith(f".{CHECKOUT_HOST}"))
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or not parsed.path
    ):
        raise AnoreError("anore_invalid_provider_response", "field=paymentUrl")
    return value


def _callback_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise AnoreError("anore_invalid_callback_url")
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError as exc:
        raise AnoreError("anore_invalid_callback_url") from exc
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise AnoreError("anore_invalid_callback_url")
    return value


def provider_amount(amount_rub: Decimal, markup_pct: Decimal) -> Decimal:
    try:
        amount = Decimal(str(amount_rub)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        markup = Decimal(str(markup_pct))
    except (InvalidOperation, ValueError) as exc:
        raise AnoreError("anore_invalid_payment_amount") from exc
    if not amount.is_finite() or amount <= 0 or not markup.is_finite() or markup < 0:
        raise AnoreError("anore_invalid_payment_amount")
    return (amount * (Decimal(1) + markup / Decimal(100))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _telegram_username(username: str | None) -> str | None:
    if not isinstance(username, str):
        return None
    cleaned = username.strip()
    if cleaned.startswith("@"):
        cleaned = cleaned[1:]
    if not TELEGRAM_USERNAME_PATTERN.fullmatch(cleaned):
        return None
    return cleaned


def _identity_email(email: str | None) -> str | None:
    if not isinstance(email, str):
        return None
    cleaned = email.strip()
    if (
        not cleaned
        or len(cleaned) > 254
        or cleaned.count("@") != 1
        or any(char.isspace() for char in cleaned)
    ):
        return None
    return cleaned


def build_user_identity(
    *,
    telegram_id: int | None,
    telegram_username: str | None,
    email: str | None,
    user_id: int | None,
) -> dict:
    if type(telegram_id) is int and telegram_id > 0:
        identity = {"type": "telegram_id", "value": str(telegram_id)}
        username = _telegram_username(telegram_username)
        if username is not None:
            identity["telegram_username"] = username
        return identity
    valid_email = _identity_email(email)
    if valid_email is not None:
        return {"type": "email", "value": valid_email}
    if type(user_id) is int and user_id > 0:
        return {"type": "external_id", "value": str(user_id)}
    raise AnoreError("anore_configuration_error", "user_identity_unavailable")


def _validated_user_identity(identity: object) -> dict:
    if not isinstance(identity, dict) or identity.get("type") not in IDENTITY_TYPES:
        raise AnoreError("anore_configuration_error", "user_identity_required")
    value = identity.get("value")
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 256
        or any(char.isspace() for char in value)
    ):
        raise AnoreError("anore_configuration_error", "user_identity_invalid")
    username = identity.get("telegram_username")
    if username is not None and (
        not isinstance(username, str)
        or not username
        or len(username) > 64
        or any(char.isspace() for char in username)
    ):
        raise AnoreError("anore_configuration_error", "user_identity_invalid")
    return {
        key: identity[key]
        for key in ("type", "value", "telegram_username")
        if key in identity
    }


async def create_invoice(
    *,
    credentials: AnoreCredentials,
    amount_rub: Decimal,
    markup_pct: Decimal,
    order_id: str,
    method_key: str,
    description: str,
    callback_url: str,
    user_identity: dict | None = None,
) -> dict:
    method_key = canonical_method_key(method_key)
    provider_method = PAYMENT_METHODS.get(method_key)
    if provider_method is None:
        raise AnoreError("anore_invalid_payment_method")
    if not isinstance(order_id, str) or not order_id or len(order_id) > 255:
        raise AnoreError("anore_invalid_order_id")
    if not isinstance(description, str) or not description or len(description) > 1000:
        raise AnoreError("anore_invalid_payment_description")
    callback_url = _callback_url(callback_url)
    base_amount = amount_in_rubles(amount_rub)
    charged_amount = provider_amount(base_amount, Decimal(str(markup_pct)))

    request_body = {
        "amount": float(charged_amount),
        "currency": "RUB",
        "description": description,
        "orderId": order_id,
        "shopId": credentials.shop_id,
        "methods": provider_method,
        "callbackUrl": callback_url,
        "user_identity": _validated_user_identity(user_identity),
    }
    result = await _request(
        "POST",
        "/payments",
        credentials,
        json=request_body,
        extra_headers={"Idempotency-Key": order_id},
    )

    if result.get("success") is not True:
        raise AnoreError("anore_invalid_invoice", "field=success")
    external_id = _provider_payment_id(result.get("id"))
    if result.get("orderId") != order_id:
        raise AnoreError("anore_invalid_invoice", "field=orderId")
    amount_check = evaluate_amounts(
        result, ExpectedPayment(external_id, order_id, charged_amount)
    )
    if not amount_check.ok:
        raise AnoreError("anore_invalid_invoice", amount_check.detail(charged_amount))
    if result.get("status") != "new":
        raise AnoreError("anore_invalid_invoice", "field=status")
    checkout_url = _checkout_url(result.get("paymentUrl"))
    expires_in = _strict_int(result.get("expiresIn"), "expiresIn")

    return {
        "transaction_id": external_id,
        "order_id": order_id,
        "url": checkout_url,
        "method_key": method_key,
        "rub_amount": base_amount,
        "provider_amount": charged_amount,
        "display_amount": charged_amount,
        "display_currency": "RUB",
        "markup_percent": Decimal(str(markup_pct)),
        "expires_at": datetime.now(timezone.utc) + timedelta(seconds=expires_in),
    }


def webhook_amount_matches(payload: dict, expected: ExpectedPayment) -> bool:
    return evaluate_amounts(payload, expected).ok


@dataclass(frozen=True)
class PaymentStatus:
    status: str
    invoice_amount: Decimal | None
    rub_amount: Decimal | None
    rub_warning: str | None = None


async def fetch_payment_status(
    credentials: AnoreCredentials, expected: ExpectedPayment
) -> PaymentStatus:
    external_id = _provider_payment_id(expected.external_id)
    if not expected.order_id or expected.amount <= 0:
        raise AnoreError("anore_invalid_payment_identity")
    result = await _request(
        "GET",
        f"/payments/{external_id}",
        credentials,
    )
    if result.get("success") is not True:
        raise AnoreError("anore_invalid_provider_response", "field=success")
    if _provider_payment_id(result.get("id")) != external_id:
        raise AnoreError("anore_payment_identity_mismatch")
    amount_check = evaluate_amounts(result, expected)
    if not amount_check.ok:
        raise AnoreError(
            amount_check.reason or "anore_invalid_provider_response",
            amount_check.detail(expected.amount),
        )
    status = result.get("status")
    if not isinstance(status, str) or status not in PUBLIC_STATUSES:
        raise AnoreError("anore_unknown_payment_status")
    if "paid" in result:
        paid = result["paid"]
        if type(paid) is not bool or paid != (status == SUCCESS_STATUS):
            raise AnoreError("anore_invalid_provider_response", "field=paid")
    return PaymentStatus(
        status=status,
        invoice_amount=amount_check.invoice_amount,
        rub_amount=amount_check.rub_amount,
        rub_warning=amount_check.warning,
    )


async def get_payment_status(
    credentials: AnoreCredentials, expected: ExpectedPayment
) -> str:
    return (await fetch_payment_status(credentials, expected)).status
