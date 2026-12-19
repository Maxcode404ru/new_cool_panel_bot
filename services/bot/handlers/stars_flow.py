"""Telegram Stars reservation and invoice helpers shared by the payment
handlers and the /start deep links.

Kept outside the `handlers.payment` package so `handlers.start` can use it
without triggering that package's router imports (which import `start`).
Every new Stars invoice is backed by a backend reservation: the backend owns
the charged amount, the buyer and the purchased terms. The request id is kept
in FSM state for the same intent so a timeout followed by a user retry reuses
it instead of creating a second reservation.
"""

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from aiogram.exceptions import TelegramNetworkError
from aiogram.fsm.context import FSMContext
from aiogram.types import LabeledPrice, Message

from services import api
from services.api import ApiHttpError
from utils.emoji import e
from utils.helpers import (
    answer_telegram_unavailable,
    error_text,
    plan_display_name,
    plan_traffic_label,
    stars_invoice_title,
)
from utils.stars_payload import build_reserved_stars_payload

logger = logging.getLogger(__name__)


# ─── Telegram Stars reservations ─────────────────────────────────────────────
#
# Every new Stars invoice is backed by a backend reservation before Telegram
# shows it. The request id is kept in FSM state for the same intent so a
# timeout followed by a user retry reuses it (the backend answers idempotently)
# instead of creating a second reservation; a changed intent gets a new id.

_STARS_REQUEST_STATE_KEY = "stars_request"
_STARS_INVOICE_ATTEMPTED_KEY = "stars_invoice_attempted"

_STARS_RESERVE_DETAIL_KEYS = {
    "gift_period_required": "gift_unavailable",
    "gift_plan_missing": "gift_unavailable",
    "gift_plan_not_public": "gift_unavailable",
    "device_addon_unavailable": "device_addon_unavailable",
    "device_limit_max_exceeded": "device_addon_limit_reached",
    "stars_addon_unavailable": "device_addon_unavailable",
    "payment_amount_below_minimum": "error_payment_amount_below_minimum",
    "payment_amount_above_maximum": "error_payment_amount_above_maximum",
    "payment_method_disabled": "error_payment_method_unavailable",
    "payment_provider_disabled": "error_payment_method_unavailable",
    "payment_method_unavailable": "error_payment_method_removed",
    "stars_unavailable": "error_stars_unavailable",
    "stars_request_conflict": "error_stars_request_conflict",
}


def _intent_fingerprint(intent: dict) -> str:
    return json.dumps(intent, sort_keys=True, separators=(",", ":"))


async def _stars_request_id(state: FSMContext | None, intent: dict) -> str:
    fingerprint = _intent_fingerprint(intent)
    stored = (await state.get_data()).get(_STARS_REQUEST_STATE_KEY) if state is not None else None
    if (
        isinstance(stored, dict)
        and stored.get("fingerprint") == fingerprint
        and isinstance(stored.get("request_id"), str)
    ):
        return stored["request_id"]
    request_id = str(uuid4())
    if state is not None:
        await state.update_data({
            _STARS_REQUEST_STATE_KEY: {"fingerprint": fingerprint, "request_id": request_id},
        })
    return request_id


async def clear_stars_request(state: FSMContext | None) -> None:
    if state is not None:
        await state.update_data({_STARS_REQUEST_STATE_KEY: None})


async def claim_stars_invoice_slot(state: FSMContext | None, reservation_id: str) -> bool:
    """Allow at most one invoice send per reservation in this flow.

    A Telegram transport error can hide a delivered invoice, and a second
    invoice for the same reservation could be charged twice. A repeated click
    therefore reports the pending payment instead of sending another one.
    """
    if state is None:
        return True
    attempted = (await state.get_data()).get(_STARS_INVOICE_ATTEMPTED_KEY)
    if isinstance(attempted, dict) and attempted.get(str(reservation_id)):
        return False
    await state.update_data({_STARS_INVOICE_ATTEMPTED_KEY: {str(reservation_id): True}})
    return True


def _amount_text(value: object) -> str:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Stars amount must be positive")
    return str(amount.quantize(Decimal("0.01")))


async def reserve_plan_stars(
    state: FSMContext | None,
    telegram_id: int,
    plan_id: int,
    period_id: int | None,
    *,
    gift: bool = False,
    device_addon_quantity: int = 0,
) -> dict:
    payment_type = "gift" if gift else "subscription"
    intent = {
        "payment_type": payment_type,
        "telegram_id": int(telegram_id),
        "plan_id": int(plan_id),
        "period_id": int(period_id) if period_id is not None else None,
        "device_addon_quantity": max(0, int(device_addon_quantity)),
    }
    request_id = await _stars_request_id(state, intent)
    try:
        return await api.reserve_stars(
            request_id,
            telegram_id,
            payment_type,
            plan_id=plan_id,
            period_id=period_id,
            device_addon_quantity=device_addon_quantity,
        )
    except ApiHttpError as exc:
        if exc.detail == "stars_request_conflict":
            # The stored id belongs to different terms; a retry must start over.
            await clear_stars_request(state)
        raise


async def reserve_topup_stars(
    state: FSMContext | None,
    telegram_id: int,
    amount_rub: object,
) -> dict:
    intent = {
        "payment_type": "balance",
        "telegram_id": int(telegram_id),
        "amount_rub": _amount_text(amount_rub),
    }
    request_id = await _stars_request_id(state, intent)
    try:
        return await api.reserve_stars(
            request_id,
            telegram_id,
            "balance",
            amount_rub=intent["amount_rub"],
        )
    except ApiHttpError as exc:
        if exc.detail == "stars_request_conflict":
            await clear_stars_request(state)
        raise


def _parse_iso_datetime(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def stars_reservation_expired(reservation: dict) -> bool:
    expires = _parse_iso_datetime(reservation.get("expires_at"))
    return expires is not None and expires <= datetime.now(timezone.utc)


def stars_reservation_error_text(exc: Exception, t: dict) -> str:
    """Localized text for a failed reserve call; never a success claim."""
    if isinstance(exc, ApiHttpError) and exc.detail in _STARS_RESERVE_DETAIL_KEYS:
        key = _STARS_RESERVE_DETAIL_KEYS[exc.detail]
        return t[key].format(e_error=e("error"), e_warn=e("error"))
    return error_text(t, exc=exc)


async def answer_stars_invoice(
    message: Message,
    t: dict,
    *,
    title: str,
    description: str,
    payload: str,
    stars_amount: int,
    label: str,
) -> None:
    """Send the Stars invoice; a Telegram transport failure keeps its notice."""
    try:
        await message.answer_invoice(
            title=title,
            description=description,
            payload=payload,
            currency="XTR",
            prices=[LabeledPrice(label=label, amount=int(stars_amount))],
        )
    except TelegramNetworkError:
        await answer_telegram_unavailable(message, t)


def _reservation_unavailable_text(reservation: dict, t: dict) -> str:
    if stars_reservation_expired(reservation):
        return t["payment_stars_reservation_expired"].format(e_warn=e("warning"))
    return t["payment_stars_reservation_pending"].format(e_info=e("info"))


async def send_topup_stars_invoice(
    message: Message,
    t: dict,
    telegram_id: int,
    amount: int,
    *,
    state: FSMContext | None = None,
    brand_name: str | None = None,
) -> None:
    """Reserve and send a balance top-up Stars invoice."""
    if amount <= 0:
        return
    if brand_name is None:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for Stars top-up failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return
    try:
        reservation = await reserve_topup_stars(state, telegram_id, amount)
    except Exception as exc:
        logger.error("Stars top-up reservation failed: %s", exc)
        await message.answer(stars_reservation_error_text(exc, t), parse_mode="HTML")
        return
    if reservation.get("status") != "stars_reserved":
        await message.answer(_reservation_unavailable_text(reservation, t), parse_mode="HTML")
        return
    if stars_reservation_expired(reservation):
        await clear_stars_request(state)
        await message.answer(
            t["payment_stars_reservation_expired"].format(e_warn=e("warning")),
            parse_mode="HTML",
        )
        return
    stars_amount = int(reservation["stars_amount"])
    credited = reservation.get("amount_rub") or amount
    try:
        payload = build_reserved_stars_payload(
            reservation["reservation_id"], telegram_id, stars_amount, "topup",
        )
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("Stars top-up payload creation failed: %s", exc)
        await message.answer(error_text(t), parse_mode="HTML")
        return
    title = stars_invoice_title(t["topup_stars_title"], brand_name)
    if not await claim_stars_invoice_slot(state, reservation["reservation_id"]):
        await message.answer(
            t["payment_stars_reservation_pending"].format(e_info=e("info")), parse_mode="HTML",
        )
        return
    await answer_stars_invoice(
        message,
        t,
        title=title,
        description=t["topup_stars_description"].format(amount=credited),
        payload=payload,
        stars_amount=stars_amount,
        label=title,
    )


async def send_subscription_stars_invoice(
    message: Message,
    t: dict,
    telegram_id: int,
    plan: dict,
    period: dict | None,
    *,
    brand_name: str | None = None,
) -> None:
    """Reserve and send a subscription Stars invoice for a deep link."""
    try:
        reservation = await reserve_plan_stars(
            None, telegram_id, int(plan["id"]), period["id"] if period else None,
        )
    except Exception as exc:
        logger.error("Stars deep-link reservation failed: %s", exc)
        await message.answer(stars_reservation_error_text(exc, t), parse_mode="HTML")
        return
    if reservation.get("status") != "stars_reserved" or stars_reservation_expired(reservation):
        await message.answer(_reservation_unavailable_text(reservation, t), parse_mode="HTML")
        return
    stars_amount = int(reservation["stars_amount"])
    try:
        payload = build_reserved_stars_payload(
            reservation["reservation_id"], telegram_id, stars_amount, "subscription",
        )
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("Stars deep-link payload creation failed: %s", exc)
        await message.answer(error_text(t), parse_mode="HTML")
        return
    if brand_name is None:
        try:
            brand_name = await api.get_branding_name()
        except Exception as exc:
            logger.error("get_branding_name for Stars subscription failed: %s", exc)
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
            return
    days = period["duration_days"] if period else plan["duration_days"]
    await answer_stars_invoice(
        message,
        t,
        title=stars_invoice_title(
            t["payment_stars_title"], brand_name, plan_display_name(plan),
        ),
        description=t["payment_stars_description"].format(
            days=days,
            traffic=plan_traffic_label(plan, t),
        ),
        payload=payload,
        stars_amount=stars_amount,
        label=plan_display_name(plan),
    )
