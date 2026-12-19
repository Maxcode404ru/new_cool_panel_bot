import base64
import hashlib
import hmac
import json
import logging
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from app.services.invoice_dispatch import mark_definitive_rejection, mark_dispatched, mark_minimum_rejection
from app.services.provider_minimum_error import is_explicit_minimum_rejection

from app.config import settings
from app.services.qr import generate_qr_png_b64

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.heleket.com/v1"

_EXCHANGE_RATE_CACHE_TTL_SECONDS = 300
_exchange_rate_cache: dict[str, tuple[float, float]] = {}

FINAL_SUCCESS_STATUSES: set[str] = {"paid", "paid_over"}
FINAL_FAIL_STATUSES: set[str] = {"fail", "cancel", "system_fail", "wrong_amount", "locked"}

STATUS_CANCEL = "cancel"
STATUS_WRONG_AMOUNT = "wrong_amount"


class HeleketError(Exception):
    pass


def verified_status(info: dict, external_id: str, order_id: str | None, amount: Decimal | None) -> str:
    """Check identity and every amount snapshot available on the local row."""
    if not external_id or info.get("order_id") != external_id or info.get("currency") != "RUB":
        raise HeleketError("heleket_invoice_identity_or_amount_mismatch")
    if order_id is not None and order_id != external_id:
        raise HeleketError("heleket_invoice_identity_or_amount_mismatch")
    if amount is not None or order_id is not None:
        try:
            matches = (amount is not None and Decimal(str(info.get("amount"))) == amount
                       and info.get("currency") == "RUB")
        except (InvalidOperation, ValueError):
            matches = False
        if not matches:
            raise HeleketError("heleket_invoice_identity_or_amount_mismatch")
    return info.get("payment_status") or info.get("status") or ""


_NETWORK_ALIASES = {
    "TRC20": "tron",
    "TRON": "tron",
    "ERC20": "eth",
    "ETH": "eth",
    "BEP20": "bsc",
    "BSC": "bsc",
    "POLYGON": "polygon",
    "MATIC": "polygon",
    "ARBITRUM": "arbitrum",
    "AVALANCHE": "avalanche",
    "SOLANA": "sol",
    "SOL": "sol",
    "TON": "ton",
}


def _sign(body: dict) -> str:
    json_str = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    encoded = base64.b64encode(json_str.encode()).decode()
    return hashlib.md5(f"{encoded}{settings.heleket_api_key}".encode()).hexdigest()


def verify_webhook_signature(payload: dict) -> bool:
    received_sign = payload.get("sign")
    if not isinstance(received_sign, str) or re.fullmatch(r"[0-9a-f]{32}", received_sign) is None:
        return False
    data = {k: v for k, v in payload.items() if k != "sign"}
    expected = _sign(data)
    return hmac.compare_digest(expected, received_sign)


def _headers() -> dict[str, str]:
    return {
        "merchant": settings.heleket_merchant_id,
        "Content-Type": "application/json",
    }


def split_currency_network(value: str) -> tuple[str, str | None]:
    normalized = value.strip().upper()
    currency, separator, network = normalized.partition(":")
    if not currency:
        raise HeleketError("Heleket currency is empty")
    if not separator or not network:
        return currency, None
    return currency, _NETWORK_ALIASES.get(network, network.lower())


async def get_exchange_rate_to_rub(currency: str) -> float | None:
    currency = currency.upper()
    cached = _exchange_rate_cache.get(currency)
    if cached and (time.monotonic() - cached[1]) < _EXCHANGE_RATE_CACHE_TTL_SECONDS:
        return cached[0]

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{_BASE_URL}/exchange-rate/{currency}/list")
            data = resp.json()
    except Exception as exc:
        logger.warning("Failed to fetch Heleket exchange rate for %s: %s", currency, exc)
        return None
    if data.get("state") != 0:
        logger.warning("Heleket exchange-rate error for %s: %s", currency, data)
        return None
    for entry in data.get("result") or []:
        if str(entry.get("to", "")).upper() == "RUB":
            try:
                rate = float(entry["course"])
            except (KeyError, TypeError, ValueError):
                return None
            if rate <= 0:
                return None
            _exchange_rate_cache[currency] = (rate, time.monotonic())
            return rate
    return None


async def _estimate_payer_amount(amount_rub: float, currency: str) -> float | None:
    rate = await get_exchange_rate_to_rub(currency)
    if not rate:
        return None
    return round(amount_rub / rate, 6 if currency == "USDT" else 8)


async def create_invoice(
    *,
    amount_rub: float,
    currency: str,
    order_id: str,
    url_callback: str,
    markup_pct: float = 0.0,
    networks: list[str] | None = None,
    url_success: str | None = None,
    lifetime: int = 3600,
) -> dict[str, Any]:
    to_currency, _ = split_currency_network(currency)
    amount_with_markup = round(amount_rub * (1 + markup_pct / 100), 2) if markup_pct > 0 else amount_rub

    body: dict[str, Any] = {
        "amount": str(amount_with_markup),
        "currency": "RUB",
        "order_id": order_id,
        "to_currency": to_currency,
        "url_callback": url_callback,
        "lifetime": lifetime,
        "is_payment_multiple": False,
    }
    if networks:
        body["currencies"] = [{"currency": to_currency, "network": network} for network in networks]
    if url_success:
        body["url_success"] = url_success

    headers = _headers()
    headers["sign"] = _sign(body)

    async with httpx.AsyncClient(timeout=15) as client:
        mark_dispatched()
        resp = await client.post(f"{_BASE_URL}/payment", json=body, headers=headers)
        if 400 <= resp.status_code < 500 and resp.status_code not in (408, 425, 429):
            mark_definitive_rejection()
        data = resp.json()
        if data.get("state") != 0:
            if not (resp.status_code in (408, 429) or resp.status_code >= 500):
                mark_definitive_rejection()
            if is_explicit_minimum_rejection(resp.status_code, data, provider_rejected=True):
                mark_minimum_rejection()
                raise HeleketError("payment_amount_below_minimum")
            raise HeleketError(f"Heleket error: {data}")

    result = data.get("result")
    if not isinstance(result, dict):
        raise HeleketError(f"Heleket response has no invoice result: {data}")
    url = result.get("url", "")
    if not url:
        raise HeleketError("Heleket response did not contain a payment URL")

    payer_amount = result.get("payer_amount")
    if payer_amount is not None:
        display_amount: float | None = float(payer_amount)
    else:
        display_amount = await _estimate_payer_amount(amount_with_markup, to_currency)

    qr_data: str | None = None
    try:
        qr_data = generate_qr_png_b64(url)
    except Exception as exc:
        logger.warning("QR generation failed for Heleket order %s: %s", order_id, exc)

    return {
        **result,
        "qr_data": qr_data,
        "display_amount": display_amount,
        "display_currency": result.get("payer_currency") or to_currency,
        "markup_percent": markup_pct,
    }


async def get_payment_info(order_id: str) -> dict:
    body = {"order_id": order_id}
    headers = _headers()
    headers["sign"] = _sign(body)

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(f"{_BASE_URL}/payment/info", json=body, headers=headers)
        data = resp.json()
        if data.get("state") != 0:
            raise HeleketError(f"Heleket error: {data}")
        return data["result"]
