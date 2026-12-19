"""Balance top-up: method choice, amount entry and invoice creation."""

import logging
from decimal import Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from handlers.payment.common import (
    TopupState,
    _anore_amount_line,
    _anore_method_label,
    _cispay_amount_line,
    _cispay_method_label,
    _moxin_amount_line,
    _moxin_method_label,
    _heleket_amount_line,
    _invoice_error_text,
    _load_payment_methods,
    _log_invoice_failure,
    _pay2328_amount_line,
    _pay2328_method_label,
    _platega_amount_line,
    _rollypay_amount_line,
    _rollypay_method_label,
    _send_topup_payment_message,
)
from handlers.stars_flow import send_topup_stars_invoice
from keyboards.inline import back_keyboard, topup_methods_keyboard
from keyboards.reply import ALL_BUTTONS
from services import api, payment_methods as pm
from services.api import ApiCooldownError
from utils.emoji import e
from utils.helpers import (
    answer_error,
    error_text,
    get_user_or_error,
    get_user_or_error_message,
    maintenance_guard,
)

logger = logging.getLogger(__name__)
router = Router()


# ─── Balance Top-Up ──────────────────────────────────────────────────────────

def _flat_item_provider(item: dict) -> tuple[str, object]:
    """Translates a services.payment_methods.flat_methods() entry into the
    (provider, method) pair _enter_topup_amount/_create_topup_invoice take.
    Heleket resolves to the exact enabled currency selected by the backend
    catalog; network selection remains on Heleket's hosted page."""
    if item["kind"] == "platega":
        return "platega", item["method_id"]
    if item["kind"] == "heleket":
        return "heleket", item["currency"]
    if item["kind"] in (
        pm.MOXIN_PROVIDER, pm.PAY2328_PROVIDER, pm.CISPAY_PROVIDER, pm.ANORE_PROVIDER,
        pm.ROLLYPAY_PROVIDER,
    ):
        return item["kind"], item["method_key"]
    return "stars", "stars"


@router.callback_query(F.data == "menu:topup")
async def cb_topup_start(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    await state.clear()
    if not await get_user_or_error(call, t):
        return
    if not await maintenance_guard(call, t, lang):
        return
    try:
        methods = await _load_payment_methods(state)
    except Exception as exc:
        logger.error("get_payment_methods for top-up failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    flat = pm.flat_methods(methods, lang)
    if not flat:
        await answer_error(call, t)
        return

    await call.answer()
    await call.message.edit_text(
        t["topup_select_method"].format(e_topup=e("topup")),
        parse_mode="HTML",
        reply_markup=topup_methods_keyboard(t, flat, "ui:close"),
    )


@router.callback_query(F.data.startswith("topup:method:"))
async def cb_topup_method(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    # topup:method:{kind}[:{method_id_or_currency}]
    # Gated as well as process_topup_amount below: with prefill_amount set (the
    # device-addon shortfall path) this handler creates the invoice itself and
    # never reaches the amount-entry step.
    if not await get_user_or_error(call, t):
        return
    if not await maintenance_guard(call, t, lang, "menu:topup"):
        return
    parts = call.data.split(":")
    kind = pm.canonical_provider(parts[2])
    prefill_amount = (await state.get_data()).get("prefill_amount")
    await call.answer()

    try:
        methods = await _load_payment_methods(state)
    except Exception as exc:
        logger.error("get_payment_methods for top-up method failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "menu:topup"),
        )
        return
    flat = pm.flat_methods(methods, lang)
    if kind == "platega":
        method_id = int(parts[3])
        item = next((m for m in flat if m["kind"] == "platega" and m["method_id"] == method_id), None)
        if item is None and method_id not in pm.PLATEGA_METHOD_IDS.values():
            await answer_error(call, t, "error_payment_method_removed")
            return
    elif kind in (
        pm.MOXIN_PROVIDER, pm.PAY2328_PROVIDER, pm.CISPAY_PROVIDER, pm.ANORE_PROVIDER,
        pm.ROLLYPAY_PROVIDER,
    ):
        method_key = parts[3] if len(parts) > 3 else None
        if kind == pm.CISPAY_PROVIDER and method_key:
            method_key = pm.canonical_cispay_method_key(method_key)
        elif kind == pm.ANORE_PROVIDER and method_key:
            method_key = pm.canonical_anore_method_key(method_key)
        elif kind == pm.ROLLYPAY_PROVIDER and method_key:
            method_key = pm.canonical_rollypay_method_key(method_key)
        item = next((m for m in flat if m["kind"] == kind and m["method_key"] == method_key), None)
    else:
        selected_currency = parts[3].upper() if kind == "heleket" and len(parts) > 3 else None
        item = next(
            (
                m for m in flat
                if m["kind"] == kind
                and (selected_currency is None or m.get("currency") == selected_currency)
            ),
            None,
        )
    if not item:
        await answer_error(call, t)
        return

    provider, method = _flat_item_provider(item)
    await _enter_topup_amount(
        call.message, state, t, methods, provider, method, "menu:topup",
        prefill_amount=prefill_amount, telegram_id=call.from_user.id,
    )


async def _create_topup_invoice(
    message: Message,
    t: dict,
    telegram_id: int,
    provider: str,
    method,
    method_label: str,
    amount: int,
    methods: list[dict],
    state: FSMContext | None = None,
) -> None:
    """Shared by manual amount entry (process_topup_amount) and any flow
    that already knows the exact amount to charge (e.g. device-addon
    insufficient-balance auto-prefill via _enter_topup_amount)."""
    if provider == "stars":
        await send_topup_stars_invoice(
            message, t, telegram_id, amount, state=state,
        )
        return

    try:
        if provider == "platega":
            result = await api.create_platega_topup(
                telegram_id=telegram_id,
                amount_rub=float(amount),
                method_id=int(method),
            )
            amount_line = _platega_amount_line(result, t)
            provider_label = f"Platega ({result['method_name']})"
        elif provider == pm.MOXIN_PROVIDER:
            result = await api.create_moxin_topup(
                telegram_id=telegram_id,
                amount_rub=Decimal(amount),
                method_key=str(method),
            )
            amount_line = _moxin_amount_line(result, t)
            provider_label = _moxin_method_label(str(method))
        elif provider == pm.PAY2328_PROVIDER:
            result = await api.create_pay2328_topup(
                telegram_id=telegram_id,
                amount_rub=Decimal(amount),
            )
            amount_line = _pay2328_amount_line(result, t)
            provider_label = _pay2328_method_label()
        elif provider == pm.CISPAY_PROVIDER:
            method_key = pm.canonical_cispay_method_key(str(method))
            result = await api.create_cispay_topup(
                telegram_id=telegram_id,
                amount_rub=Decimal(amount),
                method_key=method_key,
            )
            amount_line = _cispay_amount_line(result, t)
            provider_label = _cispay_method_label(method_key)
        elif provider == pm.ANORE_PROVIDER:
            method_key = pm.canonical_anore_method_key(str(method))
            result = await api.create_anore_topup(
                telegram_id=telegram_id,
                amount_rub=Decimal(amount),
                method_key=method_key,
            )
            amount_line = _anore_amount_line(result, t)
            provider_label = _anore_method_label(method_key)
        elif provider == pm.ROLLYPAY_PROVIDER:
            method_key = pm.canonical_rollypay_method_key(str(method))
            result = await api.create_rollypay_topup(
                telegram_id=telegram_id,
                amount_rub=Decimal(amount),
                method_key=method_key,
            )
            amount_line = _rollypay_amount_line(result, t)
            provider_label = _rollypay_method_label(method_key)
        else:
            result = await api.create_heleket_topup(
                telegram_id=telegram_id,
                amount_rub=float(amount),
                currency=str(method),
                network=None,
            )
            amount_line = _heleket_amount_line(result, t)
            provider_label = f"Heleket ({method_label})"
    except ApiCooldownError as exc:
        await message.answer(
            t["payment_recreate_cooldown"].format(seconds=exc.seconds),
            parse_mode="HTML",
        )
        return
    except Exception as exc:
        _log_invoice_failure("create_topup_invoice", provider, exc)
        await message.answer(
            _invoice_error_text(exc, t),
            parse_mode="HTML",
        )
        return

    await _send_topup_payment_message(
        message=message,
        t=t,
        provider_label=provider_label,
        amount_line=amount_line,
        payment_url=result["payment_url"],
        provider=provider,
        payment_id=result["payment_id"],
        qr_data=result.get("qr_data"),
        owner_telegram_id=telegram_id,
    )


async def _finish_topup_state(state: FSMContext, provider: str) -> None:
    """Leave the amount-entry state after the invoice attempt.

    Telegram Stars keeps its reservation request id and invoice-attempt marker:
    a hidden transport error can hide an already delivered invoice, so the same
    intent must reuse the reservation instead of creating a second payable one.
    The next flow entry clears the data. Other providers have nothing to reuse.
    """
    if provider == "stars":
        await state.set_state(None)
    else:
        await state.clear()


async def _enter_topup_amount(
    message: Message,
    state: FSMContext,
    t: dict,
    methods: list[dict],
    provider: str,
    method,
    back_cb: str,
    prefill_amount: int | None = None,
    telegram_id: int | None = None,
) -> None:
    if provider == "platega":
        min_amount = pm.platega_min_amount(methods, int(method))
        method_label = str(method)
    elif provider == "stars":
        min_amount = pm.stars_topup_min_amount(methods)
        method_label = "Stars"
    elif provider == pm.MOXIN_PROVIDER:
        min_amount = pm.moxin_min_amount(methods, str(method))
        method_label = str(method)
    elif provider == pm.PAY2328_PROVIDER:
        min_amount = pm.pay2328_min_amount(methods, str(method))
        method_label = str(method)
    elif provider == pm.CISPAY_PROVIDER:
        method = pm.canonical_cispay_method_key(str(method))
        min_amount = pm.cispay_min_amount(methods, method)
        method_label = method
    elif provider == pm.ANORE_PROVIDER:
        method = pm.canonical_anore_method_key(str(method))
        min_amount = pm.anore_min_amount(methods, method)
        method_label = method
    elif provider == pm.ROLLYPAY_PROVIDER:
        method = pm.canonical_rollypay_method_key(str(method))
        min_amount = pm.rollypay_min_amount(methods, method)
        method_label = method
    else:
        min_amount = pm.heleket_min_amount(methods)
        method_label = str(method)

    min_amount = max(0, int(min_amount or 0))

    if prefill_amount is not None:
        # Skip the manual "type an amount" prompt entirely — used when the
        # exact required sum is already known (e.g. a device-addon purchase
        # short on balance by a known amount).
        final_amount = max(prefill_amount, min_amount)
        if min_amount > prefill_amount:
            await message.answer(
                t["topup_shortfall_min_applied"].format(
                    e_warn=e("warning"), shortfall=prefill_amount, amount=final_amount,
                ),
                parse_mode="HTML",
            )
        await _create_topup_invoice(
            message, t, telegram_id, provider, method, method_label, final_amount, methods,
            state=state,
        )
        await _finish_topup_state(state, provider)
        return

    await state.set_state(TopupState.enter_amount)
    await state.update_data(
        provider=provider,
        method=method,
        min_amount=min_amount,
        method_label=method_label,
    )
    header_key = "topup_header" if min_amount > 0 else "topup_header_any"
    await message.edit_text(
        t[header_key].format(e_topup=e("topup"), min_amount=min_amount),
        parse_mode="HTML",
        reply_markup=back_keyboard(t, back_cb),
    )


@router.message(TopupState.enter_amount, F.text.func(lambda text: text not in ALL_BUTTONS))
async def process_topup_amount(message: Message, state: FSMContext, t: dict, lang: str) -> None:
    if not await get_user_or_error_message(message, t):
        data = await state.get_data()
        await _finish_topup_state(state, str(data.get("provider") or ""))
        return
    if not await maintenance_guard(message, t, lang, "menu:topup"):
        data = await state.get_data()
        await _finish_topup_state(state, str(data.get("provider") or ""))
        return
    data = await state.get_data()
    min_amount = max(0, int(data.get("min_amount") or 0))
    text = (message.text or "").strip()

    try:
        amount = int(text)
        if amount <= 0:
            raise ValueError("amount must be positive")
        if min_amount > 0 and amount < min_amount:
            raise ValueError("below minimum")
    except ValueError:
        key = "topup_invalid_amount" if min_amount > 0 else "topup_invalid_amount_any"
        await message.answer(
            t[key].format(e_warn=e("error"), min_amount=min_amount),
            parse_mode="HTML",
        )
        return

    provider: str = data["provider"]
    method = data["method"]
    method_label: str = data["method_label"]
    try:
        methods = await _load_payment_methods(state)
    except Exception as exc:
        logger.error("get_payment_methods for entered top-up failed: %s", exc)
        await _finish_topup_state(state, provider)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    await _create_topup_invoice(
        message, t, message.from_user.id, provider, method, method_label, amount, methods,
        state=state,
    )
    await _finish_topup_state(state, provider)
