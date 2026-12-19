"""Telegram Stars invoice payloads.

New invoices carry a backend reservation id: the backend owns the charged
amount, the buyer and the purchased terms, so the payload only needs to name
the reservation and enough display context to settle it. Legacy `s1`/`s2` and
JSON payloads are still parsed because invoices created by older bot versions
can already have been charged; their delivery keeps using the legacy backend
routes.
"""

import json
import re
from decimal import Decimal

# Legacy private-flow version and its predecessor. Kept for already-created
# invoices; no new invoice is built with them.
STARS_PAYLOAD_VERSION = "s2"
_LEGACY_PAYLOAD_PREFIX = "s1"
# Reserve -> pre-checkout -> settle payload. It carries no price or plan terms:
# the backend reservation is the single source of truth for the charge.
STARS_RESERVED_PAYLOAD_VERSION = "s3"

_RESERVED_KINDS = {"t": "topup", "s": "subscription", "g": "gift"}
_KIND_CODES = {value: key for key, value in _RESERVED_KINDS.items()}
_BASE36_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MAX_STARS_AMOUNT = 9_999_999_999


def _to_base36(value: int) -> str:
    if value < 0:
        raise ValueError("Stars payload values must be non-negative")
    if value == 0:
        return "0"
    digits = []
    while value:
        value, remainder = divmod(value, 36)
        digits.append(_BASE36_DIGITS[remainder])
    return "".join(reversed(digits))


def _from_base36(value: str) -> int:
    if not value or any(char not in _BASE36_DIGITS for char in value):
        raise ValueError("Invalid Stars payload number")
    return int(value, 36)


def _price_minor(value: object, label: str) -> int:
    price = Decimal(str(value))
    price_minor = price * 100
    if not price.is_finite() or price_minor != price_minor.to_integral_value():
        raise ValueError(f"{label} must be a finite RUB amount with two decimal places")
    return int(price_minor)


def build_reserved_stars_payload(
    reservation_id: str,
    telegram_id: int,
    stars_amount: int,
    kind: str,
) -> str:
    """Payload for an invoice backed by a backend Stars reservation."""
    reservation = str(reservation_id or "").strip().lower()
    if not _UUID_RE.fullmatch(reservation):
        raise ValueError("Reservation id must be a UUID")
    kind_code = _KIND_CODES.get(kind)
    if kind_code is None:
        raise ValueError("Unsupported Stars payment kind")
    stars = int(stars_amount)
    if stars <= 0 or stars > _MAX_STARS_AMOUNT:
        raise ValueError("Stars amount must be positive")
    if int(telegram_id) <= 0:
        raise ValueError("Telegram id must be positive")
    payload = ":".join((
        STARS_RESERVED_PAYLOAD_VERSION,
        kind_code,
        reservation,
        _to_base36(stars),
        _to_base36(int(telegram_id)),
    ))
    if len(payload.encode("utf-8")) > 128:
        raise ValueError("Stars invoice payload exceeds Telegram's 128-byte limit")
    return payload


def _parse_reserved_payload(raw_payload: str) -> dict:
    parts = raw_payload.split(":")
    if len(parts) != 5:
        raise ValueError("Invalid reserved Stars payload")
    _, kind_code, reservation, stars_amount, telegram_id = parts
    kind = _RESERVED_KINDS.get(kind_code)
    if kind is None:
        raise ValueError("Invalid reserved Stars payload kind")
    if not _UUID_RE.fullmatch(reservation):
        raise ValueError("Invalid reserved Stars reservation id")
    stars = _from_base36(stars_amount)
    if stars <= 0 or stars > _MAX_STARS_AMOUNT:
        raise ValueError("Invalid reserved Stars amount")
    user_id = _from_base36(telegram_id)
    if user_id <= 0:
        raise ValueError("Invalid reserved Stars user id")
    return {
        "reservation_id": reservation,
        "user_id": user_id,
        "stars_amount": stars,
        "kind": kind,
        "payload_version": STARS_RESERVED_PAYLOAD_VERSION,
    }


def is_reserved_stars_payload(parsed: object) -> bool:
    return isinstance(parsed, dict) and bool(parsed.get("reservation_id"))


def build_subscription_stars_payload(
    plan_id: int,
    period_id: int | None,
    telegram_id: int,
    quoted_plan_price_rub: object,
    promo_code: str | None,
    *,
    is_gift: bool = False,
    device_addon_quantity: int = 0,
    quoted_total_rub: object | None = None,
) -> str:
    """Legacy `s2` payload, kept for tests and old-invoice compatibility."""
    price_minor = _price_minor(quoted_plan_price_rub, "Quoted plan price")
    parts = [
        STARS_PAYLOAD_VERSION,
        _to_base36(int(plan_id)),
        _to_base36(int(period_id or 0)),
        _to_base36(int(telegram_id)),
        _to_base36(price_minor),
        promo_code or "",
    ]
    if is_gift:
        # Gift fields are optional trailing segments, so already-created s2
        # invoices keep parsing and remain pre-checkout compatible.
        quantity = max(0, int(device_addon_quantity))
        total_minor = _price_minor(
            quoted_total_rub if quoted_total_rub is not None else quoted_plan_price_rub,
            "Quoted total price",
        )
        parts.extend((
            _to_base36(quantity * 2 + 1),
            _to_base36(total_minor),
        ))
    payload = ":".join(parts)
    if len(payload.encode("utf-8")) > 128:
        raise ValueError("Stars invoice payload exceeds Telegram's 128-byte limit")
    return payload


def build_topup_stars_payload(telegram_id: int, stars_amount: int) -> str:
    """Legacy `s2` top-up payload, kept for tests and old-invoice compatibility."""
    if stars_amount <= 0:
        raise ValueError("Stars top-up amount must be positive")
    payload = ":".join((
        STARS_PAYLOAD_VERSION,
        "t",
        _to_base36(int(telegram_id)),
        _to_base36(int(stars_amount)),
    ))
    if len(payload.encode("utf-8")) > 128:
        raise ValueError("Stars invoice payload exceeds Telegram's 128-byte limit")
    return payload


def parse_stars_invoice_payload(raw_payload: str) -> dict:
    prefix = raw_payload.split(":", maxsplit=1)[0]
    if prefix == STARS_RESERVED_PAYLOAD_VERSION:
        return _parse_reserved_payload(raw_payload)
    if prefix in {STARS_PAYLOAD_VERSION, _LEGACY_PAYLOAD_PREFIX}:
        if prefix == STARS_PAYLOAD_VERSION and raw_payload.startswith(f"{STARS_PAYLOAD_VERSION}:t:"):
            parts = raw_payload.split(":")
            if len(parts) != 4:
                raise ValueError("Invalid Stars top-up payload")
            _, _, telegram_id, stars_amount = parts
            return {
                "topup": True,
                "user_id": _from_base36(telegram_id),
                "stars_amount": _from_base36(stars_amount),
                "payload_version": prefix,
            }

        parts = raw_payload.split(":", maxsplit=7)
        if len(parts) not in (6, 8):
            raise ValueError("Invalid Stars subscription payload")
        _, plan_id, period_id, telegram_id, price_minor, promo_code = parts[:6]
        price = Decimal(_from_base36(price_minor)) / 100
        parsed = {
            "plan_id": _from_base36(plan_id),
            "period_id": _from_base36(period_id) or None,
            "user_id": _from_base36(telegram_id),
            "quoted_plan_price_rub": format(price, ".2f"),
            "promo_code": promo_code or None,
            "payload_version": prefix,
        }
        if len(parts) == 8:
            gift_bits = _from_base36(parts[6])
            total = Decimal(_from_base36(parts[7])) / 100
            parsed.update({
                "is_gift": bool(gift_bits & 1),
                "device_addon_quantity": gift_bits >> 1,
                "quoted_total_rub": format(total, ".2f"),
            })
        return parsed

    payload = json.loads(raw_payload)
    if not isinstance(payload, dict):
        raise ValueError("Invalid Stars invoice payload")
    return {**payload, "payload_version": None}
