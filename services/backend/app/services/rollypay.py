import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.invoice_dispatch import (
    mark_definitive_rejection,
    mark_dispatched,
    mark_minimum_rejection,
)
from app.services.payment_method_labels import canonical_payment_method_key
from app.services.provider_minimum_error import response_has_minimum_rejection
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

BASE_URL = "https://rollypay.io"
API_PREFIX = "/api/v1"
PAYMENT_METHODS = {
    "sbp": "sbp",
    "card_mir": "card",
    "crypto": "crypto",
}
PUBLIC_STATUSES = frozenset(
    {"created", "processing", "paid", "expired", "canceled", "chargeback", "refunded"}
)
SUCCESS_STATUS = "paid"
FAIL_STATUSES = frozenset({"expired", "canceled"})
REFUND_STATUSES = frozenset({"refunded", "chargeback"})
WEBHOOK_EVENT_STATUSES = {
    "payment.created": "created",
    "payment.paid": "paid",
    "payment.underpaid": "processing",
    "payment.canceled": "canceled",
    "payment.expired": "expired",
    "payment.chargeback": "chargeback",
    "payment.refunded": "refunded",
    "refund_request.completed": "refunded",
}
CHECKOUT_HOST = "rollypay.io"
AMOUNT_TOLERANCE = Decimal("0.01")


class RollyPayError(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.detail = detail[:200] if detail else None


def valid_api_key(value: str) -> bool:
    """Accept opaque cash desk keys exactly as issued, with or without rpk_."""
    return (
        isinstance(value, str)
        and 5 <= len(value) <= 4096
        and all("!" <= char <= "~" for char in value)
    )


def canonical_method_key(method_key: str) -> str:
    """Map legacy card keys to the canonical ``card_mir`` key."""
    return canonical_payment_method_key("rollypay", method_key) or method_key


@dataclass(frozen=True)
class RollyPayCredentials:
    api_key: str
    signing_secret: str

    @property
    def configured(self) -> bool:
        return (
            valid_api_key(self.api_key)
            and isinstance(self.signing_secret, str)
            and bool(self.signing_secret)
            and self.signing_secret.isascii()
            and not any(char.isspace() for char in self.signing_secret)
        )

    def headers(self, nonce: str) -> dict[str, str]:
        if not self.configured:
            raise RollyPayError("rollypay_not_configured")
        return {
            "X-API-Key": self.api_key,
            "X-Nonce": nonce,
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


async def get_credentials(db: AsyncSession) -> RollyPayCredentials:
    try:
        credentials = RollyPayCredentials(
            api_key=await get_secret(db, "rollypay_api_key", SecretCategory.PAYMENTS) or "",
            signing_secret=await get_secret(
                db, "rollypay_webhook_secret", SecretCategory.PAYMENTS
            ) or "",
        )
    except ValueError as exc:
        raise RollyPayError("rollypay_configuration_error") from exc
    if not credentials.configured:
        raise RollyPayError("rollypay_not_configured")
    return credentials


def verify_webhook_signature(
    raw_body: bytes,
    timestamp: str | None,
    signature: str | None,
    signing_secret: str,
) -> bool:
    if (
        not isinstance(timestamp, str)
        or not timestamp
        or len(timestamp) > 64
        or not timestamp.isascii()
        or not isinstance(signature, str)
        or len(signature) != 64
        or not isinstance(signing_secret, str)
        or not signing_secret
    ):
        return False
    signed = timestamp.encode() + b"." + raw_body
    expected = hmac.new(signing_secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.lower().encode())


def _provider_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    if not isinstance(payload, dict):
        return str(payload)[:200]
    for key in ("error", "detail", "message"):
        detail = payload.get(key)
        if isinstance(detail, str) and detail:
            return detail[:200]
    return response.text[:200]


async def _request(
    method: str,
    path: str,
    credentials: RollyPayCredentials,
    **kwargs,
) -> dict:
    headers = credentials.headers(str(uuid4()))
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if method == "POST":
                mark_dispatched()
            response = await client.request(
                method,
                f"{BASE_URL}{API_PREFIX}{path}",
                headers=headers,
                **kwargs,
            )
    except httpx.HTTPError as exc:
        raise RollyPayError(
            "rollypay_provider_error", f"transport={type(exc).__name__}"
        ) from exc
    if not response.is_success:
        if (
            method == "POST"
            and path == "/payments"
            and 400 <= response.status_code < 500
            and response.status_code not in (408, 425, 429)
        ):
            mark_definitive_rejection()
        if (
            method == "POST"
            and path == "/payments"
            and response_has_minimum_rejection(response)
        ):
            mark_minimum_rejection()
            mark_definitive_rejection()
            raise RollyPayError("payment_amount_below_minimum")
        detail = _provider_error_detail(response)
        raise RollyPayError(
            "rollypay_provider_error",
            f"http={response.status_code} {detail}".strip(),
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise RollyPayError("rollypay_invalid_provider_response", "invalid_json") from exc
    if not isinstance(data, dict):
        raise RollyPayError(
            "rollypay_invalid_provider_response", "response_not_object"
        )
    return data


def _amount(value: object, field: str = "amount") -> Decimal:
    if isinstance(value, bool) or value is None:
        raise RollyPayError("rollypay_invalid_provider_response", f"field={field}")
    try:
        raw = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise RollyPayError(
            "rollypay_invalid_provider_response", f"field={field}"
        ) from exc
    if not raw.is_finite():
        raise RollyPayError("rollypay_invalid_provider_response", f"field={field}")
    try:
        amount = raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise RollyPayError(
            "rollypay_invalid_provider_response", f"field={field}"
        ) from exc
    if amount <= 0:
        raise RollyPayError("rollypay_invalid_provider_response", f"field={field}")
    return amount


def amount_in_rubles(value: Decimal | int | float | str) -> Decimal:
    return _amount(value, "amount")


def provider_amount(amount_rub: Decimal, markup_pct: Decimal) -> Decimal:
    try:
        base = Decimal(str(amount_rub))
        markup = Decimal(str(markup_pct))
    except (InvalidOperation, ValueError) as exc:
        raise RollyPayError("rollypay_invalid_payment_amount") from exc
    if not base.is_finite() or not markup.is_finite() or markup < 0:
        raise RollyPayError("rollypay_invalid_payment_amount")
    base = base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if base <= 0:
        raise RollyPayError("rollypay_invalid_payment_amount")
    charged = (base * (Decimal(1) + markup / Decimal(100))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if not charged.is_finite() or charged <= 0:
        raise RollyPayError("rollypay_invalid_payment_amount")
    return charged


def _provider_payment_id(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 256
        or not value.isascii()
        or any(char.isspace() for char in value)
    ):
        raise RollyPayError("rollypay_invalid_provider_response", "field=payment_id")
    return value


def _checkout_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise RollyPayError("rollypay_invalid_provider_response", "field=pay_url")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise RollyPayError(
            "rollypay_invalid_provider_response", "field=pay_url"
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
        raise RollyPayError("rollypay_invalid_provider_response", "field=pay_url")
    return value


def _provider_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise RollyPayError("rollypay_invalid_provider_response", "field=expires_at")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RollyPayError(
            "rollypay_invalid_provider_response", "field=expires_at"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RollyPayError("rollypay_invalid_provider_response", "field=expires_at")
    return parsed.astimezone(timezone.utc)


@dataclass(frozen=True)
class AmountCheck:
    ok: bool
    amount: Decimal | None
    currency: str | None
    reason: str | None

    def detail(self, expected: Decimal) -> str:
        amount = self.amount if self.amount is not None else "unknown"
        return (
            f"expected={expected} amount={amount} "
            f"currency={self.currency or 'unknown'}"
        )


def evaluate_amounts(payload: dict, expected: ExpectedPayment) -> AmountCheck:
    if expected.amount is None or expected.amount <= 0:
        return AmountCheck(
            ok=False,
            amount=None,
            currency=None,
            reason="rollypay_invalid_payment_identity",
        )
    try:
        amount = _amount(payload.get("amount"))
    except RollyPayError:
        return AmountCheck(
            ok=False,
            amount=None,
            currency=None,
            reason="rollypay_invalid_provider_response",
        )
    currencies: list[str] = []
    for key in ("currency", "payment_currency"):
        if key not in payload:
            continue
        value = payload.get(key)
        if not isinstance(value, str) or not value:
            return AmountCheck(
                ok=False,
                amount=amount,
                currency=None,
                reason="rollypay_invalid_provider_response",
            )
        currencies.append(value)
    if not currencies:
        return AmountCheck(
            ok=False,
            amount=amount,
            currency=None,
            reason="rollypay_invalid_provider_response",
        )
    currency = currencies[0].upper()
    if any(value.upper() != "RUB" for value in currencies):
        return AmountCheck(
            ok=False,
            amount=amount,
            currency=currency,
            reason="rollypay_payment_currency_mismatch",
        )
    if abs(amount - expected.amount) > AMOUNT_TOLERANCE:
        return AmountCheck(
            ok=False,
            amount=amount,
            currency=currency,
            reason="rollypay_payment_amount_mismatch",
        )
    return AmountCheck(
        ok=True,
        amount=amount,
        currency=currency,
        reason=None,
    )


async def create_invoice(
    *,
    credentials: RollyPayCredentials,
    amount_rub: Decimal,
    markup_pct: Decimal,
    order_id: str,
    method_key: str,
    description: str | None,
) -> dict:
    method_key = canonical_method_key(method_key)
    provider_method = PAYMENT_METHODS.get(method_key)
    if provider_method is None:
        raise RollyPayError("rollypay_invalid_payment_method")
    if not isinstance(order_id, str) or not order_id or len(order_id) > 128:
        raise RollyPayError("rollypay_invalid_order_id")
    if description is not None:
        if not isinstance(description, str):
            raise RollyPayError("rollypay_invalid_payment_description")
        description = description.strip() or None
        if description is not None and len(description) > 1000:
            raise RollyPayError("rollypay_invalid_payment_description")
    base_amount = amount_in_rubles(amount_rub)
    charged_amount = provider_amount(base_amount, Decimal(str(markup_pct)))

    request_body = {
        "amount": f"{charged_amount:.2f}",
        "payment_currency": "RUB",
        "payment_method": provider_method,
        "order_id": order_id,
    }
    if description is not None:
        request_body["description"] = description
    result = await _request(
        "POST",
        "/payments",
        credentials,
        json=request_body,
    )

    external_id = _provider_payment_id(result.get("payment_id"))
    if result.get("order_id") != order_id:
        raise RollyPayError("rollypay_invalid_invoice", "field=order_id")
    amount_check = evaluate_amounts(
        result, ExpectedPayment(external_id, order_id, charged_amount)
    )
    if not amount_check.ok:
        raise RollyPayError(
            "rollypay_invalid_invoice", amount_check.detail(charged_amount)
        )
    if result.get("status") != "created":
        raise RollyPayError("rollypay_invalid_invoice", "field=status")
    checkout_url = _checkout_url(result.get("pay_url"))
    expires_at = _provider_datetime(result.get("expires_at"))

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
        "expires_at": expires_at,
    }


@dataclass(frozen=True)
class PaymentStatus:
    status: str
    amount: Decimal | None
    currency: str | None


async def fetch_payment_status(
    credentials: RollyPayCredentials, expected: ExpectedPayment
) -> PaymentStatus:
    external_id = _provider_payment_id(expected.external_id)
    if not expected.order_id or expected.amount <= 0:
        raise RollyPayError("rollypay_invalid_payment_identity")
    result = await _request(
        "GET",
        f"/payments/{quote(external_id, safe='')}",
        credentials,
    )
    # Live responses may omit the test flag. Never credit sandbox payments.
    if result.get("test", False) is not False or result.get("environment") == "sandbox":
        raise RollyPayError("rollypay_invalid_provider_response", "field=test")
    if _provider_payment_id(result.get("payment_id")) != external_id:
        raise RollyPayError("rollypay_payment_identity_mismatch")
    if result.get("order_id") != expected.order_id:
        raise RollyPayError("rollypay_payment_identity_mismatch")
    amount_check = evaluate_amounts(result, expected)
    if not amount_check.ok:
        raise RollyPayError(
            amount_check.reason or "rollypay_invalid_provider_response",
            amount_check.detail(expected.amount),
        )
    status = result.get("status")
    if not isinstance(status, str) or status not in PUBLIC_STATUSES:
        raise RollyPayError("rollypay_unknown_payment_status")
    return PaymentStatus(
        status=status,
        amount=amount_check.amount,
        currency=amount_check.currency,
    )


async def get_payment_status(
    credentials: RollyPayCredentials, expected: ExpectedPayment
) -> str:
    return (await fetch_payment_status(credentials, expected)).status
