"""Paying for a subscription: balance debit, Heleket, Platega, Moxin
and 2328 Pay invoices, and the manual payment-status check."""

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from handlers.payment.common import (
    _cispay_amount_line,
    _cispay_method_label,
    _moxin_amount_line,
    _moxin_method_label,
    _heleket_amount_line,
    _invoice_error_text,
    _pay2328_amount_line,
    _pay2328_method_label,
    _platega_amount_line,
    _resolve_selected_period,
    _send_payment_message,
)
from keyboards.inline import (
    back_keyboard,
    payment_after_subscription_keyboard,
    payment_after_topup_keyboard,
)
from services import api, payment_methods as pm
from services.api import ApiCooldownError, ApiInsufficientBalanceError
from utils.emoji import e, e_plain
from utils.helpers import (
    answer_error,
    error_text,
    get_cached_plan,
    get_user_or_error,
    maintenance_guard,
    subscription_success_text,
    topup_success_text,
)

logger = logging.getLogger(__name__)
router = Router()


# ─── Balance ─────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("pay:balance:"))
async def cb_pay_balance(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    if not await get_user_or_error(call, t):
        return
    plan_id = int(call.data.split(":")[2])
    data = await state.get_data()
    period_id = data.get("period_id")
    if not await maintenance_guard(
        call, t, lang, data.get("payment_back_callback", f"plan:{plan_id}")
    ):
        return

    try:
        result = await api.purchase_balance(
            telegram_id=call.from_user.id, plan_id=plan_id, period_id=period_id,
        )
    except ApiInsufficientBalanceError:
        # Balance dropped below the price between the screen render and the
        # click (e.g. spent elsewhere in another chat) — the button is only
        # ever shown when the balance was enough, so this is a race, not the
        # normal path.
        await call.answer(
            t["payment_balance_insufficient"].format(e_warn=e_plain("error")), show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("purchase_balance failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    await call.message.edit_text(
        subscription_success_text(result, t),
        parse_mode="HTML",
        reply_markup=payment_after_subscription_keyboard(t),
    )
    await call.answer()


# ─── Heleket ─────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("pay:heleket:m:"))
async def cb_pay_heleket_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    # pay:heleket:m:{currency}:{plan_id}; network is intentionally never
    # asked because Heleket's hosted checkout owns that choice.
    if not await get_user_or_error(call, t):
        return
    parts = call.data.split(":")
    currency = parts[3].upper()
    plan_id = int(parts[4])
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    await call.answer()
    await _create_heleket_invoice(call, state, t, plan_id, currency)


async def _create_heleket_invoice(
    call: CallbackQuery, state: FSMContext, t: dict, plan_id: int, currency: str
) -> None:
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for Heleket failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if not plan:
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    period = await _resolve_selected_period(state, plan)

    try:
        result = await api.create_heleket_invoice(
            telegram_id=call.from_user.id,
            plan_id=plan_id,
            currency=currency,
            network=None,
            period_id=period["id"] if period else None,
        )
    except ApiCooldownError as exc:
        await call.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("create_heleket_invoice failed: %s", exc)
        await call.message.edit_text(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    method_label = f"Heleket ({currency})"
    amount_line = _heleket_amount_line(result, t)

    await _send_payment_message(
        call=call,
        t=t,
        plan=plan,
        plan_id=plan_id,
        provider="heleket",
        payment_url=result["payment_url"],
        payment_id=result["payment_id"],
        amount_line=amount_line,
        qr_data=result.get("qr_data"),
        method_label=method_label,
        back_callback=payment_back_callback,
    )


# ─── Platega ─────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("pay:platega:m:"))
async def cb_pay_platega_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    # pay:platega:m:{method_id}:{plan_id}
    if not await get_user_or_error(call, t):
        return
    parts = call.data.split(":")
    try:
        method_id = int(parts[3])
        plan_id = int(parts[4])
    except (IndexError, ValueError):
        await answer_error(call, t)
        return
    if method_id not in pm.PLATEGA_METHOD_IDS.values():
        await answer_error(call, t, "error_payment_method_removed")
        return
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    await call.answer()
    await _create_platega_invoice(call, state, t, plan_id, method_id)


async def _create_platega_invoice(
    call: CallbackQuery, state: FSMContext, t: dict, plan_id: int, method_id: int
) -> None:
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for Platega failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if not plan:
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    period = await _resolve_selected_period(state, plan)

    try:
        result = await api.create_platega_invoice(
            telegram_id=call.from_user.id,
            plan_id=plan_id,
            method_id=method_id,
            period_id=period["id"] if period else None,
        )
    except ApiCooldownError as exc:
        await call.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("create_platega_invoice failed: %s", exc)
        await call.message.edit_text(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    method_label = f"Platega ({result['method_name']})"
    amount_line = _platega_amount_line(result, t)

    await _send_payment_message(
        call=call,
        t=t,
        plan=plan,
        plan_id=plan_id,
        provider="platega",
        payment_url=result["payment_url"],
        payment_id=result["payment_id"],
        amount_line=amount_line,
        qr_data=result.get("qr_data"),
        method_label=method_label,
        back_callback=payment_back_callback,
    )


# ─── Moxin ───────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith(("pay:moxin:m:", "pay:datagio:m:")))
async def cb_pay_moxin_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    # pay:moxin:m:{method_key}:{plan_id}. Buttons sent before the backend's
    # schema-101 rename still carry the `datagio` id and stay usable.
    if not await get_user_or_error(call, t):
        return
    parts = call.data.split(":")
    method_key = parts[3]
    plan_id = int(parts[4])
    if method_key not in pm.MOXIN_METHOD_KEYS:
        await answer_error(call, t)
        return
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    await call.answer()
    await _create_moxin_invoice(call, state, t, plan_id, method_key)


async def _create_moxin_invoice(
    call: CallbackQuery, state: FSMContext, t: dict, plan_id: int, method_key: str
) -> None:
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for Moxin failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if not plan:
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    period = await _resolve_selected_period(state, plan)

    try:
        result = await api.create_moxin_invoice(
            telegram_id=call.from_user.id,
            plan_id=plan_id,
            method_key=method_key,
            period_id=period["id"] if period else None,
        )
    except ApiCooldownError as exc:
        await call.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("create_moxin_invoice failed: %s", exc)
        await call.message.edit_text(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    await _send_payment_message(
        call=call,
        t=t,
        plan=plan,
        plan_id=plan_id,
        provider=pm.MOXIN_PROVIDER,
        payment_url=result["payment_url"],
        payment_id=result["payment_id"],
        amount_line=_moxin_amount_line(result, t),
        qr_data=result.get("qr_data"),
        method_label=_moxin_method_label(method_key),
        back_callback=payment_back_callback,
    )


# ─── 2328 Pay ────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith(("pay:2328pay:m:", "pay:pay2328:m:")))
async def cb_pay_pay2328_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    # pay:2328pay:m:{method_key}:{plan_id}; coin and network are chosen on
    # the 2328 Pay hosted checkout.
    if not await get_user_or_error(call, t):
        return
    parts = call.data.split(":")
    method_key = parts[3]
    plan_id = int(parts[4])
    if method_key not in pm.PAY2328_METHOD_KEYS:
        await answer_error(call, t)
        return
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    await call.answer()
    await _create_pay2328_invoice(call, state, t, plan_id)


async def _create_pay2328_invoice(call: CallbackQuery, state: FSMContext, t: dict, plan_id: int) -> None:
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for 2328 Pay failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if not plan:
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    period = await _resolve_selected_period(state, plan)

    try:
        result = await api.create_pay2328_invoice(
            telegram_id=call.from_user.id,
            plan_id=plan_id,
            period_id=period["id"] if period else None,
        )
    except ApiCooldownError as exc:
        await call.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("create_pay2328_invoice failed: %s", exc)
        await call.message.edit_text(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    await _send_payment_message(
        call=call,
        t=t,
        plan=plan,
        plan_id=plan_id,
        provider=pm.PAY2328_PROVIDER,
        payment_url=result["payment_url"],
        payment_id=result["payment_id"],
        amount_line=_pay2328_amount_line(result, t),
        qr_data=result.get("qr_data"),
        method_label=_pay2328_method_label(),
        back_callback=payment_back_callback,
    )


# ─── cisPay ──────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith(("pay:cispay:m:", "pay:rollypay:m:")))
async def cb_pay_cispay_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    if not await get_user_or_error(call, t):
        return
    parts = call.data.split(":")
    provider = parts[1]
    method_key = pm.canonical_cispay_method_key(parts[3]) if provider == pm.CISPAY_PROVIDER else parts[3]
    method_keys = pm.CISPAY_METHOD_KEYS if provider == pm.CISPAY_PROVIDER else pm.ROLLYPAY_METHOD_KEYS
    plan_id = int(parts[4])
    if method_key not in method_keys:
        await answer_error(call, t)
        return
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    if not await maintenance_guard(call, t, lang, payment_back_callback):
        return
    await call.answer()
    await _create_keyed_rub_invoice(call, state, t, plan_id, method_key, provider)


async def _create_keyed_rub_invoice(
    call: CallbackQuery, state: FSMContext, t: dict, plan_id: int, method_key: str, provider: str
) -> None:
    payment_back_callback = (await state.get_data()).get("payment_back_callback", f"plan:{plan_id}")
    try:
        plan = await get_cached_plan(state, plan_id)
    except Exception as exc:
        logger.error("get_plans for cisPay failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return
    if not plan:
        await call.message.edit_text(
            error_text(t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    period = await _resolve_selected_period(state, plan)

    try:
        create_invoice = api.create_cispay_invoice if provider == pm.CISPAY_PROVIDER else api.create_rollypay_invoice
        result = await create_invoice(
            telegram_id=call.from_user.id,
            plan_id=plan_id,
            period_id=period["id"] if period else None,
            method_key=method_key,
        )
    except ApiCooldownError as exc:
        await call.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            show_alert=True,
        )
        return
    except Exception as exc:
        logger.error("create_cispay_invoice failed: %s", exc)
        await call.message.edit_text(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        return

    await _send_payment_message(
        call=call,
        t=t,
        plan=plan,
        plan_id=plan_id,
        provider=provider,
        payment_url=result["payment_url"],
        payment_id=result["payment_id"],
        amount_line=_cispay_amount_line(result, t),
        qr_data=result.get("qr_data"),
        method_label="RollyPay (SBP)" if provider == pm.ROLLYPAY_PROVIDER else _cispay_method_label(method_key),
        back_callback=payment_back_callback,
    )


# ─── Check payment (hang-checker fallback button) ──────────────────────────

@router.callback_query(F.data.startswith("pay:check:"))
async def cb_check_payment(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    parts = call.data.split(":")
    if len(parts) != 5:
        await answer_error(call, t)
        return

    _, _, provider, payment_id_str = parts[:4]
    provider = pm.canonical_provider(provider)
    try:
        payment_id = int(payment_id_str)
        owner_telegram_id = int(parts[4])
    except ValueError:
        await answer_error(call, t)
        return

    if payment_id <= 0 or provider not in api.PAYMENT_CHECK_PROVIDERS:
        await answer_error(call, t)
        return

    if owner_telegram_id != call.from_user.id:
        await call.answer(t["payment_check_other_user"], show_alert=True)
        return

    if not await get_user_or_error(call, t):
        return

    payment_back_callback = (await state.get_data()).get("payment_back_callback", "menu:subscribe")

    try:
        result = await api.check_payment(provider, payment_id, telegram_id=call.from_user.id)
    except Exception as exc:
        logger.error("check_payment failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    check_status = result.get("status")

    if check_status == "completed":
        payment_type = result.get("payment_type", "subscription")
        try:
            user = await api.get_user(call.from_user.id)
        except Exception as exc:
            logger.error("get_user after payment check failed: %s", exc)
            await answer_error(call, t, exc=exc)
            return
        if payment_type == "balance":
            balance = user.get("balance", 0) if user else 0
            has_sub = bool(user and user.get("subscription_expires_at"))
            await call.message.edit_text(
                topup_success_text(balance, user, t),
                parse_mode="HTML",
                reply_markup=payment_after_topup_keyboard(t, has_sub),
            )
        else:
            await call.message.edit_text(
                subscription_success_text(user, t),
                parse_mode="HTML",
                reply_markup=payment_after_subscription_keyboard(t),
            )
        await call.answer()
    elif check_status == "wrong_amount":
        await call.message.edit_text(
            t["payment_wrong_amount"].format(e_warn=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
    elif check_status == "failed":
        await call.message.edit_text(
            t["payment_check_failed"].format(e_no=e("error")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
    elif check_status == "refunded" and provider == pm.CISPAY_PROVIDER:
        await call.message.edit_text(
            t["payment_check_refunded"].format(e_warn=e("warning")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, payment_back_callback),
        )
        await call.answer()
    elif check_status == "cooldown":
        seconds = result.get("retry_after") or 60
        await call.answer(t["payment_check_cooldown"].format(seconds=seconds), show_alert=True)
    elif check_status == "processing":
        await call.answer(t["payment_check_processing"], show_alert=True)
    else:
        await call.answer(t["payment_check_pending"], show_alert=True)
