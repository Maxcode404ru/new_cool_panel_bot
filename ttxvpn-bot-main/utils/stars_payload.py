import json
from decimal import Decimal

STARS_PAYLOAD_VERSION = "s2"
_LEGACY_PAYLOAD_PREFIX = "s1"
_BASE36_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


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


def build_subscription_stars_payload(
    plan_id: int,
    period_id: int | None,
    telegram_id: int,
    quoted_plan_price_rub: object,
    promo_code: str | None,
) -> str:
    price = Decimal(str(quoted_plan_price_rub))
    price_minor = price * 100
    if not price.is_finite() or price_minor != price_minor.to_integral_value():
        raise ValueError("Quoted plan price must be a finite RUB amount with two decimal places")

    payload = ":".join((
        STARS_PAYLOAD_VERSION,
        _to_base36(int(plan_id)),
        _to_base36(int(period_id or 0)),
        _to_base36(int(telegram_id)),
        _to_base36(int(price_minor)),
        promo_code or "",
    ))
    if len(payload.encode("utf-8")) > 128:
        raise ValueError("Stars invoice payload exceeds Telegram's 128-byte limit")
    return payload


def build_topup_stars_payload(telegram_id: int, stars_amount: int) -> str:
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

        parts = raw_payload.split(":", maxsplit=5)
        if len(parts) != 6:
            raise ValueError("Invalid Stars subscription payload")
        _, plan_id, period_id, telegram_id, price_minor, promo_code = parts
        price = Decimal(_from_base36(price_minor)) / 100
        return {
            "plan_id": _from_base36(plan_id),
            "period_id": _from_base36(period_id) or None,
            "user_id": _from_base36(telegram_id),
            "quoted_plan_price_rub": format(price, ".2f"),
            "promo_code": promo_code or None,
            "payload_version": prefix,
        }

    payload = json.loads(raw_payload)
    if not isinstance(payload, dict):
        raise ValueError("Invalid Stars invoice payload")
    return {**payload, "payload_version": None}
