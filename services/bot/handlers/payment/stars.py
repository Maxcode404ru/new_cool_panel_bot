"""Telegram Stars: reserved invoices, pre-checkout and durable settlement.

New invoices are bound to a backend reservation before Telegram shows them:
the backend owns the charged amount, the buyer and the purchased terms. The
bot still delivers already-charged legacy invoices (`s1`/`s2`/JSON payloads)
through the legacy backend routes, because the money was already taken.
"""

import html
import logging
import time

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, PreCheckoutQuery

from handlers.payment.common import (
    _resolve_selected_period,
)
from handlers.stars_flow import (
    _reservation_unavailable_text,
    answer_stars_invoice,
    claim_stars_invoice_slot,
    clear_stars_request,
    reserve_plan_stars,
    stars_reservation_error_text,
    stars_reservation_expired,
)
from keyboards.inline import (
    back_keyboard,
    close_keyboard,
    payment_after_gift_keyboard,
    payment_after_subscription_keyboard,
    payment_after_topup_keyboard,
)
from middlewares.i18n import get_translations
from services import api, payment_methods as pm, stars_receipts
from utils.emoji import e
from utils.helpers import (
    block_reason,
    error_text,
    get_cached_plan,
    get_user_or_error,
    maintenance_guard,
    maintenance_text,
    plan_display_name,
    plan_traffic_label,
    plain_error_text,
    stars_invoice_title,
    subscription_success_text,
    topup_success_text,
)
from utils.stars_payload import (
    build_reserved_stars_payload,
    is_reserved_stars_payload,
    parse_stars_invoice_payload,
)

logger = logging.getLogger(__name__)
router = Router()

# answerPreCheckoutQuery caps error_message at 255 characters.
PRE_CHECKOUT_ERROR_MAX_CHARS = 255


# ─── Telegram Stars ───────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("pay:stars:"))
async def cb_pay_stars(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    try:
        plan_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer(t["error_generic"].format(e_error=e("error")), show_alert=True)
        return
    await _create_stars_invoice(call, state, t, lang, plan_id, gift=False)


async def _create_stars_invoice(
    call: CallbackQuery,
    state: FSMContext,
    t: dict,
    lang: str,
    plan_id: int,
    *,
    gift: bool = False,
) -> None:
    if not await get_user_or_error(call, t):
        return
    data = await state.get_data()
    payment_back_callback = data.get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    try:
        methods = await api.get_payment_methods()
    except Exception as exc:
        logger.error("get_payment_methods for Stars failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return
    if not pm.stars_enabled(methods):
        await call.answer(t["toast_stars_unavailable"], show_alert=True)
        return

    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for Stars failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return
    if not plan:
        await call.answer(t["error_generic"].format(e_error=e("error")), show_alert=True)
        return

    period = await _resolve_selected_period(state, plan)
    period_id = period["id"] if period else None
    if gift and period_id is None:
        await call.message.edit_text(
            t["gift_unavailable"].format(e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    try:
        reservation = await reserve_plan_stars(
            state, call.from_user.id, plan_id, period_id, gift=gift,
        )
    except Exception as exc:
        logger.error("Stars reservation failed: %s", exc)
        await call.message.edit_text(
            stars_reservation_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    if reservation.get("status") != "stars_reserved":
        await call.message.edit_text(
            _reservation_unavailable_text(reservation, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return
    if stars_reservation_expired(reservation):
        await clear_stars_request(state)
        await call.message.edit_text(
            t["payment_stars_reservation_expired"].format(e_warn=e("warning")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    stars_amount = int(reservation["stars_amount"])
    try:
        payload = build_reserved_stars_payload(
            reservation["reservation_id"],
            call.from_user.id,
            stars_amount,
            "gift" if gift else "subscription",
        )
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("Stars invoice payload creation failed: %s", exc)
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    days = period["duration_days"] if period else plan["duration_days"]
    traffic_label = plan_traffic_label(plan, t)

    try:
        brand_name = await api.get_branding_name()
    except Exception as exc:
        logger.error("get_branding_name for Stars invoice failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    info_key = "gift_stars_info" if gift else "payment_stars_info"
    await call.message.edit_text(
        t[info_key].format(
            e_stars=e("stars"),
            e_gift=e("promo"),
            plan_name=html.escape(plan_display_name(plan)),
            stars=stars_amount,
        ),
        parse_mode="HTML",
        reply_markup=back_keyboard(t, payment_back_callback),
    )
    await call.answer()

    if not await claim_stars_invoice_slot(state, reservation["reservation_id"]):
        await call.message.edit_text(
            t["payment_stars_reservation_pending"].format(e_info=e("info")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return
    await answer_stars_invoice(
        call.message,
        t,
        title=stars_invoice_title(
            t["gift_stars_title" if gift else "payment_stars_title"],
            brand_name,
            plan_display_name(plan),
        ),
        description=t["gift_stars_description" if gift else "payment_stars_description"].format(
            days=days,
            traffic=traffic_label,
        ),
        payload=payload,
        stars_amount=stars_amount,
        label=plan_display_name(plan),
    )


# ─── Pre-checkout ────────────────────────────────────────────────────────────

def _pre_checkout_error_text(exc: Exception, t: dict) -> str:
    if isinstance(exc, api.ApiHttpError):
        if exc.detail == "stars_reservation_expired":
            return t["payment_precheckout_expired"]
        if exc.detail == "stars_reservation_mismatch":
            return t["payment_precheckout_invalid"]
        if exc.detail == "account_changed_retry":
            return t["payment_retry_later"]
        if exc.detail == "user_banned" or exc.status == 403:
            return t["error_banned"]
    return plain_error_text(t, exc=exc)


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, t: dict, lang: str = "ru") -> None:
    """Last point where a refusal is still free: Telegram charges only after
    ok=True. New invoices must be approved by the backend reservation; legacy
    invoices have no reservation and are refused before the charge."""
    try:
        payload = parse_stars_invoice_payload(query.invoice_payload)
    except Exception:
        await query.answer(ok=False, error_message=t["payment_precheckout_error"])
        return

    if payload.get("user_id") != query.from_user.id:
        await query.answer(ok=False, error_message=t["payment_precheckout_invalid"])
        return

    if not is_reserved_stars_payload(payload):
        await query.answer(ok=False, error_message=t["payment_precheckout_legacy"])
        return

    if query.currency != "XTR" or int(query.total_amount) != int(payload["stars_amount"]):
        # The invoice must be charged in Stars for exactly the reserved amount.
        await query.answer(ok=False, error_message=t["payment_precheckout_invalid"])
        return

    try:
        maintenance = await api.get_maintenance(lang)
    except api.ApiRateLimitError as exc:
        await query.answer(
            ok=False,
            error_message=plain_error_text(t, exc=exc)[:PRE_CHECKOUT_ERROR_MAX_CHARS],
        )
        return
    except Exception as exc:
        logger.warning("maintenance status check before Stars pre-checkout failed: %s", exc)
        await query.answer(
            ok=False,
            error_message=plain_error_text(t)[:PRE_CHECKOUT_ERROR_MAX_CHARS],
        )
        return
    if maintenance.get("active"):
        await query.answer(
            ok=False,
            error_message=maintenance_text(maintenance, t, plain=True)[:PRE_CHECKOUT_ERROR_MAX_CHARS],
        )
        return

    reason = await block_reason(query.from_user.id, t)
    if reason:
        await query.answer(ok=False, error_message=reason[:PRE_CHECKOUT_ERROR_MAX_CHARS])
        return

    try:
        result = await api.stars_pre_checkout(
            reservation_id=payload["reservation_id"],
            telegram_id=query.from_user.id,
            stars_amount=int(payload["stars_amount"]),
            pre_checkout_id=str(query.id),
        )
    except Exception as exc:
        logger.warning("Stars pre-checkout backend check failed: %s", exc)
        await query.answer(
            ok=False,
            error_message=_pre_checkout_error_text(exc, t)[:PRE_CHECKOUT_ERROR_MAX_CHARS],
        )
        return

    if result.get("status") != "approved":
        await query.answer(ok=False, error_message=t["payment_precheckout_error"])
        return
    await query.answer(ok=True)


# ─── Successful payment and durable delivery ─────────────────────────────────

def _receipt_from_payload(
    payload: dict,
    telegram_id: int,
    stars_amount: int,
    charge_id: str,
    language_code: str,
) -> dict:
    receipt = {
        "telegram_id": telegram_id,
        "stars_amount": stars_amount,
        "telegram_charge_id": charge_id,
        "language_code": language_code if language_code in {"ru", "en"} else "ru",
        "created_at": time.time(),
        "attempts": 0,
        "next_attempt_at": 0,
    }
    if is_reserved_stars_payload(payload):
        receipt.update({
            "kind": "reservation",
            "reservation_id": payload["reservation_id"],
            "payment_kind": payload.get("kind"),
        })
        return receipt
    if payload.get("topup"):
        receipt["kind"] = "legacy_topup"
        return receipt
    receipt.update({
        "kind": "legacy_subscription",
        "plan_id": payload.get("plan_id"),
        "period_id": payload.get("period_id"),
        "quoted_plan_price_rub": payload.get("quoted_plan_price_rub"),
        "promo_code": payload.get("promo_code"),
        "is_gift": bool(payload.get("is_gift")),
        "device_addon_quantity": payload.get("device_addon_quantity", 0),
        "quoted_total_rub": payload.get("quoted_total_rub"),
    })
    return receipt


def _payment_kind(receipt: dict) -> str:
    if receipt.get("kind") == "legacy_topup":
        return "topup"
    if receipt.get("kind") == "reservation":
        return receipt.get("payment_kind") or "subscription"
    return "gift" if receipt.get("is_gift") else "subscription"


async def _render_receipt_outcome(send, t: dict, receipt: dict, outcome: dict) -> None:
    status = outcome.get("status")
    user = outcome.get("user") or {}
    if status == "completed":
        kind = _payment_kind(receipt)
        if kind == "topup":
            balance = user.get("balance", 0)
            try:
                balance = int(float(balance))
            except (TypeError, ValueError):
                balance = 0
            await send(
                topup_success_text(balance, user, t),
                parse_mode="HTML",
                reply_markup=payment_after_topup_keyboard(
                    t, bool(user.get("subscription_expires_at")),
                ),
            )
        elif kind == "gift":
            await send(
                t["gift_payment_success"].format(e_ok=e("success")),
                parse_mode="HTML",
                reply_markup=payment_after_gift_keyboard(t),
            )
        else:
            await send(
                subscription_success_text(user, t),
                parse_mode="HTML",
                reply_markup=payment_after_subscription_keyboard(t),
            )
    elif status in {"balance_refunded", "refunded"}:
        await send(
            t["payment_stars_refunded"].format(e_warn=e("warning")),
            parse_mode="HTML",
            reply_markup=close_keyboard(t),
        )
    elif status == "support":
        detail = outcome.get("detail")
        if detail in {"gift_plan_not_public", "gift_period_required"}:
            text = t["gift_unavailable"].format(e_error=e("error"))
        else:
            text = t["payment_stars_support"].format(e_warn=e("warning"))
        await send(
            text,
            parse_mode="HTML",
            reply_markup=close_keyboard(t),
        )
    else:
        await send(t["payment_stars_pending"].format(e_info=e("info")), parse_mode="HTML")


async def notify_receipt_outcome(bot, receipt: dict, outcome: dict) -> None:
    """Report a delayed settlement result to the user from the retry loop."""
    t = get_translations(receipt.get("language_code") or "ru")

    async def send(text: str, **kwargs) -> None:
        await bot.send_message(receipt["telegram_id"], text, **kwargs)

    await _render_receipt_outcome(send, t, receipt, outcome)


@router.message(F.successful_payment)
async def successful_payment(message: Message, t: dict, lang: str = "ru") -> None:
    payment = message.successful_payment
    private_chat = (
        message.chat.type == ChatType.PRIVATE
        and message.chat.id == message.from_user.id
    )
    try:
        payload = parse_stars_invoice_payload(payment.invoice_payload)
    except Exception as exc:
        logger.error("successful_payment payload parse error: %s", exc)
        return

    if payload.get("user_id") != message.from_user.id:
        logger.error("successful_payment payload owner mismatch")
        return

    charge_id = str(getattr(payment, "telegram_payment_charge_id", "") or "")
    stars_amount = int(getattr(payment, "total_amount", 0) or 0)
    if not charge_id or stars_amount <= 0:
        logger.error("successful_payment receipt is incomplete")
        return
    payload_amount = payload.get("stars_amount")
    if payload_amount is not None and int(payload_amount) != stars_amount:
        logger.error("successful_payment amount does not match the invoice payload")

    receipt = _receipt_from_payload(
        payload, message.from_user.id, stars_amount, charge_id, lang,
    )
    # The charge already happened: record it before any backend call so a
    # crash or outage cannot lose it. If the spool is unavailable, still try
    # the authoritative backend settlement; an ambiguous retry must not be
    # reported as durably pending without a stored receipt.
    spooled = stars_receipts.persist(receipt)
    outcome = await stars_receipts.attempt(receipt)
    if not spooled and outcome["status"] == "retry":
        outcome = {"status": "support", "user": None, "detail": "spool_unavailable"}

    if private_chat:
        await _render_receipt_outcome(message.answer, t, receipt, outcome)
