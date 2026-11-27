"""Telegram Stars: invoice, pre-checkout and successful-payment handling."""

import html
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from config import settings
from handlers.payment.common import _resolve_selected_period
from keyboards.inline import (
    back_keyboard,
    payment_after_subscription_keyboard,
    payment_after_topup_keyboard,
)
from services import api, payment_methods as pm
from utils.emoji import e
from utils.helpers import (
    answer_error,
    block_reason,
    calc_stars,
    error_text,
    get_cached_plan,
    get_user_or_error,
    maintenance_guard,
    maintenance_text,
    plain_error_text,
    plan_display_name,
    plan_traffic_label,
    stars_invoice_title,
    subscription_success_text,
    topup_success_text,
)
from utils.stars_payload import (
    STARS_PAYLOAD_VERSION,
    build_subscription_stars_payload,
    parse_stars_invoice_payload,
)

logger = logging.getLogger(__name__)
router = Router()

# answerPreCheckoutQuery caps error_message at 255 characters.
PRE_CHECKOUT_ERROR_MAX_CHARS = 255
_QUOTE_ERROR_KEYS = {
    "device_addon_unavailable": "device_addon_unavailable",
    "device_limit_max_exceeded": "device_addon_limit_reached",
}


# ─── Telegram Stars ───────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("pay:stars:"))
async def cb_pay_stars(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    if not await get_user_or_error(call, t):
        return
    data = await state.get_data()
    plan_id = int(call.data.split(":")[2])
    if not await maintenance_guard(
        call, t, lang, data.get("payment_back_callback", f"plan:{plan_id}")
    ):
        return
    try:
        methods = await api.get_payment_methods()
    except Exception as exc:
        logger.error("get_payment_methods for Stars failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    if not pm.stars_enabled(methods):
        await call.answer(t["toast_stars_unavailable"], show_alert=True)
        return

    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for Stars failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    if not plan:
        await answer_error(call, t)
        return

    data = await state.get_data()
    payment_back_callback = data.get("payment_back_callback", f"plan:{plan_id}")
    period = await _resolve_selected_period(state, plan)
    days = period["duration_days"] if period else plan["duration_days"]

    period_id = period["id"] if period else None
    try:
        quote = await api.quote_subscription(call.from_user.id, plan_id, period_id)
    except Exception as exc:
        logger.error("quote_subscription for Stars failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    error_code = quote.get("error_code")
    if error_code:
        key = _QUOTE_ERROR_KEYS.get(error_code, "error_generic")
        await call.message.edit_text(
            t[key].format(e_warn=e("error"), e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    try:
        payload = build_subscription_stars_payload(
            plan_id=plan_id,
            period_id=period_id,
            telegram_id=call.from_user.id,
            quoted_plan_price_rub=quote["plan_price"],
            promo_code=quote.get("promo_code"),
        )
    except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
        logger.error("Stars invoice payload creation failed: %s", exc)
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
        return

    price = quote["total"]
    stars = calc_stars(float(price), pm.stars_rate_to_rub(methods), settings.stars_min_amount)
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

    await call.message.edit_text(
        t["payment_stars_info"].format(
            e_stars=e("stars"),
            plan_name=html.escape(plan_display_name(plan)),
            stars=stars,
        ),
        parse_mode="HTML",
        reply_markup=back_keyboard(t, payment_back_callback),
    )
    await call.answer()

    await call.message.answer_invoice(
        title=stars_invoice_title(
            t["payment_stars_title"], brand_name, plan_display_name(plan),
        ),
        description=t["payment_stars_description"].format(
            days=days,
            traffic=traffic_label,
        ),
        payload=payload,
        currency="XTR",
        prices=[LabeledPrice(label=plan_display_name(plan), amount=stars)],
    )


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, t: dict, lang: str = "ru") -> None:
    """Last point where a refusal is still free. Telegram charges only after
    ok=True, and the backend refuses banned users on the Stars endpoints the
    bot calls from successful_payment — by then the money is gone with no
    Payment row to reconcile from, so the ban is re-checked here rather than
    only on the screen that produced the invoice."""
    try:
        payload = parse_stars_invoice_payload(query.invoice_payload)
        if (
            payload.get("payload_version") != STARS_PAYLOAD_VERSION
            or payload.get("user_id") != query.from_user.id
        ):
            await query.answer(ok=False, error_message=t["payment_precheckout_invalid"])
            return
    except Exception as exc:
        logger.error("pre_checkout_query error: %s", exc)
        await query.answer(ok=False, error_message=t["payment_precheckout_error"])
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

    await query.answer(ok=True)


@router.message(F.successful_payment)
async def successful_payment(message: Message, t: dict) -> None:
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

    if payload.get("topup"):
        try:
            result = await api.activate_balance_stars(
                telegram_id=message.from_user.id,
                telegram_charge_id=payment.telegram_payment_charge_id,
                stars_amount=payment.total_amount,
            )
            balance = int(float(result.get("balance", 0)))
            user = await api.get_user(message.from_user.id)
            has_sub = bool(user and user.get("subscription_expires_at"))
            if private_chat:
                await message.answer(
                    topup_success_text(balance, user, t),
                    parse_mode="HTML",
                    reply_markup=payment_after_topup_keyboard(t, has_sub),
                )
        except Exception as exc:
            logger.error("activate_balance_stars failed: %s", exc)
            if private_chat:
                await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return

    plan_id = payload.get("plan_id")
    if not plan_id:
        logger.error("successful_payment: subscription payload has no plan_id")
        return

    try:
        result = await api.activate_subscription_stars(
            telegram_id=message.from_user.id,
            plan_id=plan_id,
            telegram_charge_id=payment.telegram_payment_charge_id,
            stars_amount=payment.total_amount,
            period_id=payload.get("period_id"),
            quoted_plan_price_rub=payload.get("quoted_plan_price_rub"),
            promo_code=payload.get("promo_code"),
        )
        if private_chat:
            await message.answer(
                subscription_success_text(result, t),
                parse_mode="HTML",
                reply_markup=payment_after_subscription_keyboard(t),
            )
    except Exception as exc:
        logger.error("activate_subscription_stars failed: %s", exc)
        if private_chat:
            await message.answer(error_text(t, exc=exc), parse_mode="HTML")
