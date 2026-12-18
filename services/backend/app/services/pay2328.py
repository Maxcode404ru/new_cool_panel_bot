import asyncio
import base64
import hashlib
import hmac
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from app.services.provider_minimum_error import is_explicit_minimum_rejection
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PaymentProviderSettings
from app.services.qr import generate_qr_png_b64
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

BASE_URL = "https://api.2328.io/api"
USER_AGENT = "ttxvpn-backend/1.0"
DEFAULT_PAYMENT_TIMEOUT_MINUTES = 60
MIN_PAYMENT_TIMEOUT_MINUTES = 5
MAX_PAYMENT_TIMEOUT_MINUTES = 1440

PAYMENT_STATUSES = frozenset(
    {
        "pending",
        "check",
        "awaiting_confirmation",
        "paid",
        "underpaid_check",
        "underpaid",
        "overpaid",
        "cancel",
        "aml_lock",
        "refund_process",
        "refund_fail",
        "refund_paid",
    }
)
SUCCESS_STATUSES = frozenset({"paid", "overpaid"})
CHECKOUT_HOSTS = frozenset({"2328.io", "go.2328.io", "pay.2328.io"})
ERROR_DETAIL_LIMIT = 200
RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
RETRYABLE_TRANSPORT_ERRORS = (httpx.NetworkError, httpx.RemoteProtocolError)
RETRY_DELAYS_SECONDS = (0.5, 1.0)
MAX_RETRY_AFTER_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 20.0
REQUEST_DEADLINE_SECONDS = 20.0


class Pay2328Error(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.detail = detail[:ERROR_DETAIL_LIMIT] if detail else None


@dataclass(frozen=True)
class Pay2328Credentials:
    project_uuid: str
    api_key: str
    payment_timeout_minutes: int = DEFAULT_PAYMENT_TIMEOUT_MINUTES

    @property
    def configured(self) -> bool:
        if not isinstance(self.project_uuid, str) or not isinstance(self.api_key, str) or not self.api_key:
            return False
        try:
            UUID(self.project_uuid)
        except (AttributeError, TypeError, ValueError):
            return False
        return _valid_payment_timeout(self.payment_timeout_minutes)


@dataclass(frozen=True)
class ExpectedPayment:
    external_id: str
    order_id: str
    amount: Decimal


def expected_payment(payment) -> ExpectedPayment:
    return ExpectedPayment(
        external_id=payment.external_id or "",
        order_id=payment.provider_order_id or "",
        amount=payment.provider_amount if payment.provider_amount is not None else Decimal(-1),
    )


def _valid_payment_timeout(value: object) -> bool:
    return (
        type(value) is int
        and MIN_PAYMENT_TIMEOUT_MINUTES <= value <= MAX_PAYMENT_TIMEOUT_MINUTES
    )


def payment_timeout_minutes(row: PaymentProviderSettings | None) -> int:
    value = row.payment_timeout_minutes if row is not None else None
    if value is None:
        return DEFAULT_PAYMENT_TIMEOUT_MINUTES
    if not _valid_payment_timeout(value):
        raise Pay2328Error("2328pay_configuration_error")
    return value


async def get_credentials(db: AsyncSession) -> Pay2328Credentials:
    row = await db.get(PaymentProviderSettings, "2328pay")
    try:
        return Pay2328Credentials(
            project_uuid=await get_secret(db, "2328pay_merchant_id", SecretCategory.PAYMENTS) or "",
            api_key=await get_secret(db, "2328pay_api_key", SecretCategory.PAYMENTS) or "",
            payment_timeout_minutes=payment_timeout_minutes(row),
        )
    except ValueError as exc:
        raise Pay2328Error("2328pay_configuration_error") from exc


def _compact_json_bytes(data: dict) -> bytes:
    def encode(value: object) -> str:
        if value is None:
            return "null"
        if value is True:
            return "true"
        if value is False:
            return "false"
        if isinstance(value, str):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if isinstance(value, Decimal):
            if not value.is_finite():
                raise ValueError("non-finite Decimal")
            decimal_tuple = value.as_tuple()
            if (
                not isinstance(decimal_tuple.exponent, int)
                or abs(decimal_tuple.exponent) > 128
                or abs(value.adjusted()) > 128
            ):
                raise ValueError("Decimal exponent is outside the supported range")
            number = format(value, "f")
            if not re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", number):
                raise ValueError("invalid Decimal")
            return number
        if type(value) is int:
            return str(value)
        if isinstance(value, float):
            raise TypeError("binary floating point is not accepted in signed JSON")
        if isinstance(value, (list, tuple)):
            return "[" + ",".join(encode(item) for item in value) + "]"
        if isinstance(value, dict):
            if any(not isinstance(key, str) for key in value):
                raise TypeError("signed JSON object keys must be strings")
            return "{" + ",".join(
                json.dumps(key, ensure_ascii=False) + ":" + encode(item)
                for key, item in value.items()
            ) + "}"
        raise TypeError("unsupported value in signed JSON")

    encoded = encode(data)
    if not isinstance(data, dict):
        raise TypeError("signed JSON root must be an object")
    return encoded.encode("utf-8")


def _signature(body: bytes, api_key: str) -> str:
    encoded_body = base64.b64encode(body)
    return hmac.new(api_key.encode("utf-8"), encoded_body, hashlib.sha256).hexdigest()


def verify_webhook_signature(payload: dict, api_key: str) -> bool:
    if not isinstance(payload, dict) or not isinstance(api_key, str) or not api_key:
        return False
    received = payload.get("sign")
    if not isinstance(received, str) or len(received) != 64:
        return False
    unsigned = {key: value for key, value in payload.items() if key != "sign"}
    try:
        expected = _signature(_compact_json_bytes(unsigned), api_key)
        return hmac.compare_digest(expected, received.lower())
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError):
        return False


def _parse_response_json(content: bytes) -> object:
    def reject_constant(value: str):
        raise ValueError(f"invalid JSON constant: {value}")

    return json.loads(
        content,
        parse_float=Decimal,
        parse_int=int,
        parse_constant=reject_constant,
    )


def _provider_error_detail(status_code: int, data: object) -> str:
    parts = [f"http={status_code}"]
    if isinstance(data, dict):
        if data.get("error_code") is not None:
            parts.append(f"error_code={data.get('error_code')}")
        errors = data.get("errors")
        if isinstance(errors, dict):
            parts.append("errors=" + "; ".join(f"{key}: {value}" for key, value in errors.items()))
        elif errors is not None:
            parts.append(f"errors={errors}")
        elif data.get("message") is not None:
            parts.append(f"message={data.get('message')}")
    return " ".join(parts)


def _retry_delay(attempt: int, retry_after: str | None = None) -> float:
    if retry_after:
        try:
            seconds = float(retry_after)
        except (TypeError, ValueError):
            seconds = 0.0
        if math.isfinite(seconds) and seconds > 0:
            return min(seconds, MAX_RETRY_AFTER_SECONDS)
    return RETRY_DELAYS_SECONDS[min(attempt, len(RETRY_DELAYS_SECONDS) - 1)]


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _monotonic() -> float:
    return time.monotonic()


async def _request(path: str, credentials: Pay2328Credentials, body: dict) -> dict:
    if not credentials.configured:
        raise Pay2328Error("2328pay_not_configured")
    try:
        body_bytes = _compact_json_bytes(body)
        headers = {
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "project": credentials.project_uuid,
            "sign": _signature(body_bytes, credentials.api_key),
        }
    except (ValueError, TypeError) as exc:
        raise Pay2328Error("2328pay_provider_error", f"request={type(exc).__name__}") from exc

    attempts = len(RETRY_DELAYS_SECONDS) + 1
    deadline = _monotonic() + REQUEST_DEADLINE_SECONDS
    response: httpx.Response | None = None
    for attempt in range(attempts):
        remaining = deadline - _monotonic()
        if remaining <= 0:
            break
        try:
            async with asyncio.timeout(remaining):
                async with httpx.AsyncClient(timeout=min(REQUEST_TIMEOUT_SECONDS, remaining)) as client:
                    mark_dispatched()
                    response = await client.post(BASE_URL + path, content=body_bytes, headers=headers)
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise Pay2328Error(
                "2328pay_provider_error", f"transport={type(exc).__name__}"
            ) from exc
        except RETRYABLE_TRANSPORT_ERRORS as exc:
            if attempt + 1 < attempts:
                delay = _retry_delay(attempt)
                if _monotonic() + delay < deadline:
                    await _sleep(delay)
                    continue
            raise Pay2328Error(
                "2328pay_provider_error", f"transport={type(exc).__name__}"
            ) from exc
        except httpx.HTTPError as exc:
            raise Pay2328Error(
                "2328pay_provider_error", f"transport={type(exc).__name__}"
            ) from exc

        if response.status_code in RETRYABLE_STATUSES and attempt + 1 < attempts:
            delay = _retry_delay(attempt, response.headers.get("Retry-After"))
            if _monotonic() + delay < deadline:
                await _sleep(delay)
                continue
        break

    if response is None:
        raise Pay2328Error("2328pay_provider_error", "timeout=deadline")

    try:
        data = _parse_response_json(response.content)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError):
        data = None

    if (
        not response.is_success or not isinstance(data, dict)
        or type(data.get("state")) is not int or data["state"] != 0
    ):
        if path == "/v1/payment":
            provider_rejected = (
                isinstance(data, dict) and type(data.get("state")) is int and data["state"] != 0
            )
            if response.is_success and provider_rejected:
                mark_definitive_rejection()
            elif (400 <= response.status_code < 500
                  and response.status_code not in (408, 425, 429)):
                mark_definitive_rejection()
            if is_explicit_minimum_rejection(
                response.status_code, data, provider_rejected=provider_rejected,
            ):
                mark_minimum_rejection()
                mark_definitive_rejection()
                raise Pay2328Error("payment_amount_below_minimum")
        raise Pay2328Error("2328pay_provider_error", _provider_error_detail(response.status_code, data))
    result = data.get("result")
    if not isinstance(result, dict):
        raise Pay2328Error("2328pay_provider_error", f"http={response.status_code} invalid_result")
    return result


def _decimal_value(value: object, *, field: str, positive: bool = False) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise Pay2328Error("2328pay_invalid_provider_response")
    try:
        if isinstance(value, Decimal):
            amount = value
        elif isinstance(value, int):
            amount = Decimal(value)
        elif isinstance(value, str) and value.strip():
            amount = Decimal(value)
        else:
            raise InvalidOperation
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise Pay2328Error(f"2328pay_invalid_{field}") from exc
    if not amount.is_finite() or (positive and amount <= 0):
        raise Pay2328Error(f"2328pay_invalid_{field}")
    return amount


def _invoice_amount(amount_rub: Decimal, markup_pct: Decimal) -> tuple[Decimal, Decimal]:
    if not isinstance(amount_rub, Decimal) or not isinstance(markup_pct, Decimal):
        raise Pay2328Error("invalid_payment_amount")
    try:
        if not amount_rub.is_finite() or not markup_pct.is_finite() or amount_rub <= 0:
            raise Pay2328Error("invalid_payment_amount")
        rub_amount = amount_rub.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        provider_amount = (rub_amount * (Decimal(1) + markup_pct / Decimal(100))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ArithmeticError) as exc:
        raise Pay2328Error("invalid_payment_amount") from exc
    if rub_amount <= 0 or not provider_amount.is_finite() or provider_amount <= 0:
        raise Pay2328Error("invalid_payment_amount")
    return rub_amount, provider_amount


def _checkout_url(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 512:
        raise Pay2328Error("2328pay_invalid_invoice")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise Pay2328Error("2328pay_invalid_invoice") from exc
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or host not in CHECKOUT_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise Pay2328Error("2328pay_invalid_invoice")
    return value


def _provider_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Pay2328Error("2328pay_invalid_provider_response")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Pay2328Error("2328pay_invalid_provider_response") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise Pay2328Error("2328pay_invalid_provider_response")
    return result


def _provider_uuid(value: object) -> str:
    if not isinstance(value, str):
        raise Pay2328Error("2328pay_invalid_provider_response")
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise Pay2328Error("2328pay_invalid_provider_response") from exc


def _url_host(value: object) -> str:
    if not isinstance(value, str):
        return type(value).__name__
    try:
        return urlsplit(value).hostname or "-"
    except ValueError:
        return "-"


def _mismatch_detail(mismatched: list[tuple[str, str | None]]) -> str:
    detail = "fields=" + ",".join(field for field, _ in mismatched)
    values = " ".join(f"{field}={value}" for field, value in mismatched if value is not None)
    return f"{detail} {values}" if values else detail


def _payer_display(payer_amount: object, payer_currency: object) -> tuple[Decimal | None, str | None]:
    if not isinstance(payer_currency, str) or not payer_currency or payer_amount is None:
        return None, None
    try:
        return _decimal_value(payer_amount, field="payer_amount", positive=True), payer_currency
    except Pay2328Error:
        return None, None


async def create_invoice(
    *,
    credentials: Pay2328Credentials,
    amount_rub: Decimal,
    markup_pct: Decimal,
    order_id: str,
    description: str,
    url_callback: str,
) -> dict:
    rub_amount, provider_amount = _invoice_amount(amount_rub, markup_pct)
    if not isinstance(order_id, str) or not order_id or len(order_id) > 128:
        raise Pay2328Error("invalid_payment_order_id")
    if not isinstance(url_callback, str) or not url_callback:
        raise Pay2328Error("invalid_payment_callback_url")
    if description is not None:
        if not isinstance(description, str):
            raise Pay2328Error("invalid_payment_description")
        description = description.strip() or None

    body = {
        "amount": str(provider_amount),
        "currency": "RUB",
        "to_currency": "USDT",
        "order_id": order_id,
        "description": description,
        "url_callback": url_callback,
        "price_markup": "0",
        "ttl_seconds": credentials.payment_timeout_minutes * 60,
    }
    result = await _request("/v1/payment", credentials, body)

    try:
        external_id = _provider_uuid(result.get("uuid"))
    except Pay2328Error as exc:
        raise Pay2328Error("2328pay_invalid_invoice", "fields=uuid") from exc
    try:
        result_amount = _decimal_value(result.get("amount"), field="amount", positive=True)
    except Pay2328Error:
        result_amount = None
    payment_status = result.get("payment_status")
    mismatched = [
        (field, value) for field, value, valid in (
            ("order_id", None, result.get("order_id") == order_id),
            ("amount", f"{result.get('amount')!r} expected={provider_amount}", result_amount == provider_amount),
            ("currency", repr(result.get("currency")), result.get("currency") == "RUB"),
            (
                "payment_status", repr(payment_status),
                isinstance(payment_status, str) and payment_status in {"pending", "check"},
            ),
        ) if not valid
    ]
    if mismatched:
        raise Pay2328Error("2328pay_invalid_invoice", _mismatch_detail(mismatched))
    try:
        url = _checkout_url(result.get("url"))
    except Pay2328Error as exc:
        raise Pay2328Error(
            "2328pay_invalid_invoice", _mismatch_detail([("url", f"host:{_url_host(result.get('url'))}")])
        ) from exc
    display_amount, payer_currency = _payer_display(result.get("payer_amount"), result.get("payer_currency"))
    try:
        expires_at = _provider_datetime(result.get("expires_at"))
    except Pay2328Error as exc:
        raise Pay2328Error("2328pay_invalid_invoice", "fields=expires_at") from exc

    try:
        qr_data = generate_qr_png_b64(url)
    except Exception:
        qr_data = None

    return {
        "payment_uuid": external_id,
        "url": url,
        "qr_data": qr_data,
        "method_key": "crypto",
        "rub_amount": rub_amount,
        "display_amount": display_amount,
        "display_currency": payer_currency,
        "markup_percent": markup_pct,
        "provider_amount": provider_amount,
        "provider_order_id": order_id,
        "expires_at": expires_at,
    }


async def lookup_payment_by_order(credentials: Pay2328Credentials, order_id: str, amount: Decimal) -> tuple[str, str]:
    """Recover a positively identified invoice without guessing about an absent one."""
    if not isinstance(order_id, str) or not order_id:
        raise Pay2328Error("2328pay_invalid_payment_id")
    expected_amount = _decimal_value(amount, field="amount", positive=True)
    result = await _request("/v1/payment/info", credentials, {"order_id": order_id})
    external_id = _provider_uuid(result.get("uuid"))
    if result.get("order_id") != order_id:
        raise Pay2328Error("2328pay_payment_identity_mismatch")
    if result.get("currency") != "RUB" or _decimal_value(result.get("amount"), field="amount", positive=True) != expected_amount:
        raise Pay2328Error("2328pay_payment_amount_mismatch")
    status = result.get("payment_status")
    if not isinstance(status, str) or status not in PAYMENT_STATUSES:
        raise Pay2328Error("2328pay_unknown_payment_status")
    return external_id, status


async def get_payment_status(credentials: Pay2328Credentials, expected: ExpectedPayment) -> str:
    try:
        external_id = _provider_uuid(expected.external_id)
    except Pay2328Error as exc:
        raise Pay2328Error("2328pay_invalid_payment_id") from exc
    if not isinstance(expected.order_id, str) or not expected.order_id:
        raise Pay2328Error("2328pay_invalid_payment_id")
    expected_amount = _decimal_value(expected.amount, field="amount", positive=True)
    result = await _request(
        "/v1/payment/info",
        credentials,
        {"uuid": external_id, "order_id": expected.order_id},
    )

    if (
        _provider_uuid(result.get("uuid")) != external_id
        or result.get("order_id") != expected.order_id
    ):
        raise Pay2328Error("2328pay_payment_identity_mismatch")
    result_amount = _decimal_value(result.get("amount"), field="amount", positive=True)
    if result.get("currency") != "RUB" or result_amount != expected_amount:
        raise Pay2328Error("2328pay_payment_amount_mismatch")
    payment_status = result.get("payment_status")
    if not isinstance(payment_status, str) or payment_status not in PAYMENT_STATUSES:
        raise Pay2328Error("2328pay_unknown_payment_status")
    if payment_status in SUCCESS_STATUSES:
        _decimal_value(result.get("payment_amount"), field="payment_amount", positive=True)
    return payment_status
