import hashlib
import hmac
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.payment_method_labels import canonical_payment_method_key
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import get_secret

BASE_URL = "https://api.cispay.app"
PAYMENT_METHODS = {"sbp": "SBP", "card_mir": "CARD", "crypto": "CRYPTO"}
PUBLIC_STATUSES = frozenset({"PENDING", "PAID", "FAILED", "EXPIRED", "REFUNDED"})
SUCCESS_STATUS = "PAID"
FAIL_STATUSES = frozenset({"FAILED", "EXPIRED", "REFUNDED"})
CRYPTO_METHOD = "CRYPTO"


def canonical_method_key(method_key: str) -> str:
    """Map legacy cisPay card keys to the canonical ``card_mir`` key."""
    return canonical_payment_method_key("cispay", method_key) or method_key


class CisPayError(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.detail = detail[:200] if detail else None


@dataclass(frozen=True)
class CisPayCredentials:
    shop_id: str
    api_key: str

    @property
    def configured(self) -> bool:
        if not self.api_key.startswith("cis_sec_") or not self.api_key.isascii():
            return False
        try:
            UUID(self.shop_id)
        except (AttributeError, TypeError, ValueError):
            return False
        return not any(char.isspace() for char in self.api_key)

    def headers(self) -> dict[str, str]:
        if not self.configured:
            raise CisPayError("cispay_not_configured")
        return {"X-Shop-ID": self.shop_id, "X-Api-Key": self.api_key}


@dataclass(frozen=True)
class ExpectedPayment:
    external_id: str
    order_id: str
    amount: Decimal
    payment_method: str
    usd_amount: Decimal | None = None


def expected_payment(payment) -> ExpectedPayment:
    payment_method = PAYMENT_METHODS.get(
        canonical_method_key(payment.payment_method or ""), ""
    )
    return ExpectedPayment(
        external_id=payment.external_id or "",
        order_id=payment.provider_order_id or "",
        amount=payment.provider_amount if payment.provider_amount is not None else Decimal(-1),
        payment_method=payment_method,
        usd_amount=payment.usd_amount if payment_method == CRYPTO_METHOD else None,
    )


async def get_credentials(db: AsyncSession) -> CisPayCredentials:
    try:
        credentials = CisPayCredentials(
            shop_id=await get_secret(db, "cispay_merchant_id", SecretCategory.PAYMENTS) or "",
            api_key=await get_secret(db, "cispay_api_key", SecretCategory.PAYMENTS) or "",
        )
    except ValueError as exc:
        raise CisPayError("cispay_configuration_error") from exc
    if not credentials.configured:
        raise CisPayError("cispay_not_configured")
    return credentials


def verify_webhook_signature(raw_body: bytes, signature: str | None, api_key: str) -> bool:
    if not signature or len(signature) != 64 or not api_key:
        return False
    expected = hmac.new(api_key.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.lower().encode())


def _provider_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    if not isinstance(payload, dict):
        return str(payload)[:200]
    detail = payload.get("detail")
    if isinstance(detail, str):
        return detail[:200]
    if isinstance(detail, list):
        parts = []
        for item in detail[:3]:
            if not isinstance(item, dict):
                continue
            location = ".".join(
                str(part) for part in (item.get("loc") or []) if part not in ("body",)
            )
            message = str(item.get("msg") or "")
            if location or message:
                parts.append(f"{location}:{message}"[:160])
        if parts:
            return ";".join(parts)
    return response.text[:200]


def _is_provider_minimum_error(response: httpx.Response) -> bool:
    if response.status_code not in (400, 409, 422):
        return False
    try:
        payload = response.json()
    except ValueError:
        payload = None
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, list):
        for item in detail:
            if not isinstance(item, dict) or "amount" not in (item.get("loc") or []):
                continue
            ctx = item.get("ctx") if isinstance(item.get("ctx"), dict) else {}
            minimum = ctx.get("ge")
            if (
                isinstance(minimum, (int, float))
                and not isinstance(minimum, bool)
                and minimum > 0
            ):
                return True
            message = str(item.get("msg") or "").lower()
            if "greater than or equal" in message or "minimum" in message or "мин" in message:
                return True
    text = (
        json.dumps(detail, ensure_ascii=False).lower()
        if detail is not None
        else response.text[:2000].lower()
    )
    return "amount" in text and ("minimum" in text or "мин" in text)


async def _request(
    method: str,
    path: str,
    credentials: CisPayCredentials,
    **kwargs,
) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if method == "POST":
                mark_dispatched()
            response = await client.request(
                method,
                f"{BASE_URL}{path}",
                headers=credentials.headers(),
                **kwargs,
            )
    except httpx.HTTPError as exc:
        raise CisPayError("cispay_provider_error", f"transport={type(exc).__name__}") from exc
    if not response.is_success:
        if method == "POST" and response.status_code in (400, 422):
            mark_definitive_rejection()
        if method == "POST" and response.status_code == 422:
            try:
                errors = response.json().get("detail")
            except (ValueError, AttributeError):
                errors = None
            if (isinstance(errors, list) and errors and all(
                isinstance(item, dict) and isinstance(item.get("loc"), list)
                and item["loc"] and item["loc"][0] == "body"
                and isinstance(item.get("msg"), str) and isinstance(item.get("type"), str)
                for item in errors
            )):
                # The documented 422 request-schema error is rejected before
                # the provider creates a payment, unlike ambiguous 5xx/409.
                mark_definitive_rejection()
        detail = _provider_error_detail(response)
        if _is_provider_minimum_error(response):
            mark_minimum_rejection()
            mark_definitive_rejection()
            raise CisPayError("payment_amount_below_minimum", detail)
        raise CisPayError("cispay_provider_error", f"http={response.status_code} {detail}".strip())
    try:
        data = response.json()
    except ValueError as exc:
        raise CisPayError("cispay_invalid_provider_response", "invalid_json") from exc
    if not isinstance(data, dict):
        raise CisPayError("cispay_invalid_provider_response", "response_not_object")
    return data


def amount_in_kopecks(value: Decimal) -> int:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise CisPayError("cispay_invalid_payment_amount") from exc
    if not amount.is_finite() or amount <= 0:
        raise CisPayError("cispay_invalid_payment_amount")
    return int(amount * 100)


def _strict_int(value: object, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise CisPayError("cispay_invalid_provider_response", f"field={field}")
    return value


def _provider_uuid(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise CisPayError("cispay_invalid_provider_response", f"field={field}")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise CisPayError("cispay_invalid_provider_response", f"field={field}") from exc


def _positive_decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CisPayError("cispay_invalid_provider_response", f"field={field}") from exc
    if not result.is_finite() or result <= 0:
        raise CisPayError("cispay_invalid_provider_response", f"field={field}")
    return result


def _expected_rub_cents(expected: ExpectedPayment) -> int | None:
    try:
        return amount_in_kopecks(expected.amount)
    except CisPayError:
        return None


def _expected_usd_cents(expected: ExpectedPayment) -> int | None:
    if expected.usd_amount is None:
        return None
    try:
        return amount_in_kopecks(expected.usd_amount)
    except CisPayError:
        return None


def _crypto_status_amount_matches(result: dict, expected: ExpectedPayment) -> bool:
    amount = result.get("amount")
    if type(amount) is not int or amount <= 0:
        return False
    expected_rub = _expected_rub_cents(expected)
    expected_usd = _expected_usd_cents(expected)
    if expected_rub is None or expected_usd is None:
        return False
    if result.get("source_currency") != "RUB":
        return False
    if type(result.get("source_amount")) is not int or result["source_amount"] != expected_rub:
        return False
    currency = result.get("currency")
    if currency is not None and currency not in ("USD", "RUB"):
        return False
    try:
        _positive_decimal(result.get("fx_rate"), "fx_rate")
    except CisPayError:
        return False
    return amount == expected_usd


def status_amount_matches(result: dict, expected: ExpectedPayment) -> bool:
    amount = result.get("amount")
    if type(amount) is not int or amount <= 0:
        return False
    if expected.payment_method == CRYPTO_METHOD:
        return _crypto_status_amount_matches(result, expected)
    expected_rub = _expected_rub_cents(expected)
    return (
        expected_rub is not None
        and result.get("currency", "RUB") == "RUB"
        and amount == expected_rub
    )


def webhook_amount_matches(payload: dict, expected: ExpectedPayment) -> bool:
    amount = payload.get("amount")
    if type(amount) is not int or amount <= 0:
        return False
    expected_rub = _expected_rub_cents(expected)
    if expected_rub is None:
        return False
    if expected.payment_method != CRYPTO_METHOD:
        return payload.get("currency") == "RUB" and amount == expected_rub

    currency = payload.get("currency")
    source_currency = payload.get("source_currency")
    source_amount = payload.get("source_amount")
    if source_currency is not None or source_amount is not None:
        if source_currency != "RUB" or type(source_amount) is not int or source_amount != expected_rub:
            return False
        if currency not in (None, "USD", "RUB"):
            return False
        if currency == "USD":
            expected_usd = _expected_usd_cents(expected)
            return expected_usd is not None and amount == expected_usd
        if currency == "RUB":
            return amount == expected_rub
        return True
    if currency == "USD":
        expected_usd = _expected_usd_cents(expected)
        return expected_usd is not None and amount == expected_usd
    if currency == "RUB":
        return amount == expected_rub
    return False


def _checkout_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise CisPayError("cispay_invalid_provider_response", "field=payment_url")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise CisPayError("cispay_invalid_provider_response", "field=payment_url") from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        raise CisPayError("cispay_invalid_provider_response", "field=payment_url")
    return value


async def create_invoice(
    *,
    credentials: CisPayCredentials,
    amount_rub: Decimal,
    markup_pct: Decimal,
    order_id: str,
    method_key: str,
    customer_id: str | None,
    description: str,
    payload: str,
) -> dict:
    method_key = canonical_method_key(method_key)
    provider_method = PAYMENT_METHODS.get(method_key)
    if provider_method is None:
        raise CisPayError("cispay_invalid_payment_method")
    if provider_method == "SBP" and (
        not isinstance(customer_id, str) or not customer_id or len(customer_id) > 40
    ):
        raise CisPayError("cispay_invalid_customer_id")
    try:
        amount_rub = Decimal(str(amount_rub)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        markup_pct = Decimal(str(markup_pct))
        provider_amount = (amount_rub * (Decimal(1) + markup_pct / Decimal(100))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ValueError) as exc:
        raise CisPayError("cispay_invalid_payment_amount") from exc
    if not amount_rub.is_finite() or not markup_pct.is_finite() or markup_pct < 0:
        raise CisPayError("cispay_invalid_payment_amount")
    amount_kopecks = amount_in_kopecks(provider_amount)
    if not isinstance(order_id, str) or not order_id or len(order_id) > 255:
        raise CisPayError("cispay_invalid_order_id")
    if not isinstance(description, str) or not description or len(description) > 512:
        raise CisPayError("cispay_invalid_payment_description")

    request_body = {
        "amount": amount_kopecks,
        "currency": "RUB",
        "order_id": order_id,
        "payment_method": provider_method,
        "description": description,
        "payload": payload,
    }
    if provider_method == "SBP":
        request_body["customer_id"] = customer_id
    result = await _request(
        "POST",
        "/payments",
        credentials,
        json=request_body,
    )

    external_id = _provider_uuid(result.get("id"), "id")
    if result.get("order_id") != order_id or result.get("status") != "PENDING":
        raise CisPayError("cispay_invalid_invoice", "identity_or_status_mismatch")
    charged_amount = _strict_int(result.get("charged_amount"), "charged_amount")

    if provider_method == CRYPTO_METHOD:
        provider_currency = result.get("currency")
        if provider_currency is not None and provider_currency not in ("USD", "RUB"):
            raise CisPayError("cispay_invalid_invoice", "currency_mismatch")
        if (
            result.get("source_currency") != "RUB"
            or type(result.get("source_amount")) is not int
            or result["source_amount"] != amount_kopecks
        ):
            raise CisPayError("cispay_invalid_invoice", "crypto_source_amount_mismatch")
        try:
            fx_rate = _positive_decimal(result.get("fx_rate"), "fx_rate")
        except CisPayError as exc:
            raise CisPayError("cispay_invalid_invoice", "invalid_fx_rate") from exc
        provider_usd_cents = _strict_int(result.get("amount"), "amount")
        if charged_amount < provider_usd_cents:
            raise CisPayError("cispay_invalid_invoice", "charged_amount_below_amount")
        display_amount = Decimal(provider_usd_cents) / Decimal(100)
        display_currency = "USD"
        usd_amount = display_amount
    else:
        if (
            type(result.get("amount")) is not int
            or result["amount"] != amount_kopecks
            or result.get("currency", "RUB") != "RUB"
        ):
            raise CisPayError("cispay_invalid_invoice", "identity_amount_currency_or_status_mismatch")
        if charged_amount < amount_kopecks:
            raise CisPayError("cispay_invalid_invoice", "charged_amount_below_amount")
        display_amount = Decimal(charged_amount) / Decimal(100)
        display_currency = "RUB"
        fx_rate = None
        usd_amount = None

    payment_url = _checkout_url(result.get("payment_url"))

    return {
        "transaction_id": external_id,
        "order_id": order_id,
        "url": payment_url,
        "method_key": method_key,
        "rub_amount": amount_rub,
        "provider_amount": provider_amount,
        "display_amount": display_amount,
        "display_currency": display_currency,
        "markup_percent": markup_pct,
        "usd_amount": usd_amount,
        "fx_rate": fx_rate,
    }


async def lookup_payment_id_by_order(credentials: CisPayCredentials, order_id: str) -> str:
    if not order_id:
        raise CisPayError("cispay_invalid_payment_identity")
    result = await _request("GET", "/payments/status", credentials, params={"order_id": order_id})
    if result.get("order_id") != order_id:
        raise CisPayError("cispay_payment_identity_mismatch")
    return _provider_uuid(result.get("id"), "id")


async def fetch_payment_status(
    credentials: CisPayCredentials, expected: ExpectedPayment, *, recover_crypto: bool = False,
) -> tuple[str, Decimal | None, Decimal | None]:
    external_id = _provider_uuid(expected.external_id, "id")
    if not expected.order_id or expected.payment_method not in PAYMENT_METHODS.values():
        raise CisPayError("cispay_invalid_payment_identity")
    result = await _request(
        "GET",
        "/payments/status",
        credentials,
        params={"id": external_id},
    )
    result_id = _provider_uuid(result.get("id"), "id")
    if result_id != external_id or result.get("order_id") != expected.order_id:
        raise CisPayError("cispay_payment_identity_mismatch")
    recovered_usd = recovered_rate = None
    if recover_crypto and expected.payment_method == CRYPTO_METHOD and expected.usd_amount is None:
        provider_cents = result.get("amount")
        if type(provider_cents) is not int or provider_cents <= 0:
            raise CisPayError("cispay_payment_amount_mismatch")
        recovered_usd = Decimal(provider_cents) / Decimal(100)
        recovered_rate = _positive_decimal(result.get("fx_rate"), "fx_rate")
        expected = ExpectedPayment(expected.external_id, expected.order_id, expected.amount,
                                   expected.payment_method, recovered_usd)
    if not status_amount_matches(result, expected):
        raise CisPayError("cispay_payment_amount_mismatch")
    if result.get("payment_method") != expected.payment_method:
        raise CisPayError("cispay_payment_method_mismatch")
    if result.get("method_selection_required", False) is not False:
        raise CisPayError("cispay_method_selection_required")
    provider_status = result.get("status")
    if not isinstance(provider_status, str) or provider_status not in PUBLIC_STATUSES:
        raise CisPayError("cispay_unknown_payment_status")
    is_sandbox = result.get("is_sandbox")
    if type(is_sandbox) is not bool:
        raise CisPayError("cispay_invalid_provider_response", "field=is_sandbox")
    if is_sandbox or result.get("block_reason"):
        return "FAILED", recovered_usd, recovered_rate
    return provider_status, recovered_usd, recovered_rate


async def get_payment_status(credentials: CisPayCredentials, expected: ExpectedPayment) -> str:
    result, _, _ = await fetch_payment_status(credentials, expected)
    return result
