"""Gift subscription checkout: plan/period selection, confirmation and the
gift-only payment callbacks. Gift callbacks are separate from normal `pay:*`
ones so an expired menu can never turn into a self-purchase."""

import html
import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from handlers.menu import (
    _plan_description_block,
    _show_payment_options,
    show_plan_catalog,
)
from handlers.payment import providers, stars
from keyboards.inline import back_keyboard, gift_confirm_keyboard, periods_keyboard
from services import api, payment_methods as pm
from utils.emoji import e
from utils.helpers import (
    answer_error,
    error_text,
    get_user_or_error,
    gift_quote_error_text,
    is_giftable_plan,
    maintenance_guard,
    plan_display_name,
)

logger = logging.getLogger(__name__)
router = Router()

_GIFT_QUOTE_ERROR_KEYS = {
    "gift_period_required": "gift_unavailable",
    "gift_plan_missing": "gift_unavailable",
    "gift_plan_not_public": "gift_unavailable",
}


def _gift_back_callback(plan: dict) -> str:
    return f"gift:plan:{plan['id']}" if len(plan.get("periods") or []) > 1 else "menu:gift"


async def _gift_state(
    call: CallbackQuery, state: FSMContext, t: dict, plan_id: int | None = None,
) -> dict | None:
    if not await get_user_or_error(call, t):
        return None
    data = await state.get_data()
    plan = data.get("plan") or {}
    if (
        not data.get("gift_flow")
        or data.get("period_id") is None
        or not is_giftable_plan(plan)
        or (plan_id is not None and int(plan["id"]) != plan_id)
    ):
        if plan.get("is_public") is False:
            await answer_error(call, t, "gift_unavailable")
        else:
            await call.answer(t["gift_expired"], show_alert=True)
        return None
    return data


def _gift_discount_line(quote: dict, t: dict) -> str:
    try:
        percent = int(quote.get("discount_percent") or 0)
        amount = float(quote.get("discount_amount") or 0)
    except (TypeError, ValueError):
        return ""
    if percent <= 0 or amount <= 0:
        return ""
    return t["gift_discount_line"].format(percent=percent, amount=f"{amount:.2f}")


async def _show_gift_confirmation(
    call: CallbackQuery,
    state: FSMContext,
    t: dict,
    plan: dict,
    period: dict,
    user: dict,
) -> None:
    plan_id = int(plan["id"])
    back_callback = _gift_back_callback(plan)
    try:
        quote = await api.quote_subscription(
            call.from_user.id,
            plan_id,
            period["id"],
            is_gift=True,
            device_addon_quantity=0,
        )
    except Exception as exc:
        logger.error("gift quote_subscription failed: %s", exc)
        await call.message.edit_text(
            gift_quote_error_text(exc, t) or error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        return

    error_code = quote.get("error_code")
    if error_code or quote.get("mode") != "gift":
        key = _GIFT_QUOTE_ERROR_KEYS.get(error_code, "gift_unavailable")
        await call.message.edit_text(
            t[key].format(e_warn=e("error"), e_error=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, back_callback),
        )
        return

    price = float(quote["total"])
    await state.update_data(
        plan=plan,
        period_id=period["id"],
        gift_flow=True,
        quote_total=price,
        payment_back_callback=f"gift:plan:{plan_id}",
    )
    await call.message.edit_text(
        t["gift_confirm_header"].format(
            e_gift=e("promo"),
            plan_name=html.escape(plan_display_name(plan)),
            days=period["duration_days"],
            price=f"{price:.2f}",
            discount=_gift_discount_line(quote, t),
        ),
        parse_mode="HTML",
        reply_markup=gift_confirm_keyboard(
            t,
            f"{price:.2f}",
            back_callback=back_callback,
            plan_id=plan_id,
            period_id=period["id"],
        ),
    )


@router.callback_query(F.data == "menu:gift")
async def cb_gift_catalog(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    await show_plan_catalog(call, state, t, lang, "gift")


@router.callback_query(F.data.startswith("gift:catalog:"))
async def cb_gift_catalog_page(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    page = call.data.rsplit(":", 1)[1]
    if not page.isascii() or not page.isdigit() or len(page) > 8:
        await answer_error(call, t)
        return
    await show_plan_catalog(call, state, t, lang, "gift", int(page), reset=False)


@router.callback_query(F.data.startswith("gift:plan:"))
async def cb_gift_plan(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return
    try:
        plan_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if not await maintenance_guard(call, t, lang, "menu:gift"):
        return
    try:
        plans = await api.get_plans(lang, call.from_user.id)
    except Exception as exc:
        logger.error("get_plans for gift failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    plan = next((item for item in plans if item.get("id") == plan_id), None)
    if not is_giftable_plan(plan):
        await answer_error(call, t, "gift_unavailable")
        return
    periods = [p for p in plan.get("periods") or [] if isinstance(p, dict)]

    await state.clear()
    await state.update_data(
        plan=plan,
        plan_back_callback="menu:back",
        plan_language=lang,
        plan_telegram_id=call.from_user.id,
        gift_flow=True,
    )
    if len(periods) > 1:
        await call.message.edit_text(
            t["gift_period_header"].format(
                e_gift=e("promo"),
                plan_name=html.escape(plan_display_name(plan)),
                description=_plan_description_block(plan, t),
            ),
            parse_mode="HTML",
            reply_markup=periods_keyboard(
                plan_id, periods, t, back_callback="menu:gift", gift=True,
            ),
        )
        await call.answer()
        return

    await _show_gift_confirmation(call, state, t, plan, periods[0], user)
    await call.answer()


@router.callback_query(F.data.startswith("gift:period:"))
async def cb_gift_period(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return
    parts = call.data.split(":")
    if len(parts) != 4:
        await answer_error(call, t)
        return
    try:
        plan_id, period_id = int(parts[2]), int(parts[3])
    except ValueError:
        await answer_error(call, t)
        return
    if not await maintenance_guard(call, t, lang, "menu:gift"):
        return
    data = await state.get_data()
    if not data.get("gift_flow"):
        await call.answer(t["gift_expired"], show_alert=True)
        return
    try:
        plans = await api.get_plans(lang, call.from_user.id)
        plan = next((item for item in plans if item.get("id") == plan_id), None)
    except Exception as exc:
        logger.error("get_plans for gift period failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    period = next(
        (item for item in (plan.get("periods") if plan else []) or [] if item.get("id") == period_id),
        None,
    )
    if not is_giftable_plan(plan) or not period:
        await answer_error(call, t, "gift_unavailable")
        return
    await state.update_data(gift_flow=True, plan=plan)
    await _show_gift_confirmation(call, state, t, plan, period, user)
    await call.answer()


@router.callback_query(F.data.startswith("gift:confirm"))
async def cb_gift_confirm(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) == 2:
        expected_plan_id = expected_period_id = None
    elif len(parts) == 4:
        try:
            expected_plan_id, expected_period_id = int(parts[2]), int(parts[3])
        except ValueError:
            await answer_error(call, t)
            return
    else:
        await answer_error(call, t)
        return
    user = await get_user_or_error(call, t)
    if not user:
        return
    data = await state.get_data()
    plan = data.get("plan") or {}
    period_id = data.get("period_id")
    if not data.get("gift_flow") or not plan.get("id") or period_id is None:
        await call.answer(t["gift_expired"], show_alert=True)
        return
    plan_id = int(plan["id"])
    if expected_plan_id is not None and (
        plan_id != expected_plan_id or period_id != expected_period_id
    ):
        await call.answer(t["gift_expired"], show_alert=True)
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    try:
        plans = await api.get_plans(lang, call.from_user.id)
        current_plan = next((item for item in plans if item.get("id") == plan_id), None)
    except Exception as exc:
        logger.error("get_plans for gift confirmation failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    period = next(
        (item for item in (current_plan.get("periods") if current_plan else []) or []
         if item.get("id") == period_id),
        None,
    )
    if not is_giftable_plan(current_plan) or not period:
        if current_plan and current_plan.get("is_public") is False:
            await answer_error(call, t, "gift_unavailable")
        else:
            await call.answer(t["gift_expired"], show_alert=True)
        return
    await _show_payment_options(
        call, state, t, lang, current_plan, period, user, gift=True,
    )
    await call.answer()


@router.callback_query(F.data.startswith("gift:balance:"))
async def cb_gift_balance(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    try:
        plan_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    await providers._purchase_balance(call, state, t, lang, plan_id, gift=True)


@router.callback_query(F.data.startswith("gift:pay:heleket:m:"))
async def cb_gift_heleket(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6:
        await answer_error(call, t)
        return
    try:
        currency = parts[4].upper()
        plan_id = int(parts[5])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if not currency.isalnum():
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_heleket_invoice(
        call, state, t, plan_id, currency, gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:platega:m:"))
async def cb_gift_platega(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6:
        await answer_error(call, t)
        return
    try:
        method_id, plan_id = int(parts[4]), int(parts[5])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if method_id not in pm.PLATEGA_METHOD_IDS.values():
        await answer_error(call, t, "error_payment_method_removed")
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_platega_invoice(
        call, state, t, plan_id, method_id, gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:moxin:m:"))
async def cb_gift_moxin(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6 or parts[4] not in pm.MOXIN_METHOD_KEYS:
        await answer_error(call, t)
        return
    try:
        plan_id = int(parts[5])
    except ValueError:
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_moxin_invoice(
        call, state, t, plan_id, parts[4], gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:2328pay:m:"))
async def cb_gift_pay2328(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6 or parts[4] not in pm.PAY2328_METHOD_KEYS:
        await answer_error(call, t)
        return
    try:
        plan_id = int(parts[5])
    except ValueError:
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_pay2328_invoice(call, state, t, plan_id, gift=True)


@router.callback_query(F.data.startswith("gift:pay:cispay:m:"))
async def cb_gift_cispay(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6:
        await answer_error(call, t)
        return
    method_key = pm.canonical_cispay_method_key(parts[4])
    if method_key not in pm.CISPAY_METHOD_KEYS:
        await answer_error(call, t)
        return
    try:
        plan_id = int(parts[5])
    except ValueError:
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_cispay_invoice(
        call, state, t, plan_id, method_key, gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:anore:m:"))
async def cb_gift_anore(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6:
        await answer_error(call, t)
        return
    method_key = pm.canonical_anore_method_key(parts[4])
    if method_key not in pm.ANORE_METHOD_KEYS:
        await answer_error(call, t)
        return
    try:
        plan_id = int(parts[5])
    except ValueError:
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_anore_invoice(
        call, state, t, plan_id, method_key, gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:rollypay:m:"))
async def cb_gift_rollypay(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    parts = call.data.split(":")
    if len(parts) != 6:
        await answer_error(call, t)
        return
    method_key = pm.canonical_rollypay_method_key(parts[4])
    if method_key not in pm.ROLLYPAY_METHOD_KEYS:
        await answer_error(call, t)
        return
    try:
        plan_id = int(parts[5])
    except ValueError:
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await call.answer()
    await providers._create_rollypay_invoice(
        call, state, t, plan_id, method_key, gift=True,
    )


@router.callback_query(F.data.startswith("gift:pay:stars:"))
async def cb_gift_stars(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    try:
        plan_id = int(call.data.split(":")[3])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if not await _gift_state(call, state, t, plan_id):
        return
    if not await maintenance_guard(call, t, lang, f"gift:plan:{plan_id}"):
        return
    await stars._create_stars_invoice(call, state, t, lang, plan_id, gift=True)
