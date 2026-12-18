"""Shared building blocks for the payment flows: the top-up FSM state, the
admin catalog loader, provider amount formatting and the invoice messages."""

import base64
import html
import logging
from decimal import Decimal

from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from keyboards.inline import pay_link_keyboard
from services import api
from services.api import ApiHttpError
from services.telegram_session import already_logged
from utils.emoji import e
from utils.helpers import error_text, plan_display_name

logger = logging.getLogger(__name__)


# ─── FSM States ──────────────────────────────────────────────────────────────

class TopupState(StatesGroup):
    enter_amount = State()


# ─── Helpers ─────────────────────────────────────────────────────────────────

async def _load_payment_methods(state: FSMContext) -> list[dict]:
    """Admin-managed catalog, cached for the duration of one top-up flow. The
    flow is entered from a cleared state, so a catalog change still lands on
    the next entry without a bot restart."""
    cached = (await state.get_data()).get("payment_methods")
    if cached:
        return cached
    methods = await api.get_payment_methods()
    await state.update_data(payment_methods=methods)
    return methods


_INVOICE_DETAIL_KEYS = {
    "payment_method_disabled": "error_payment_method_unavailable",
    "payment_provider_disabled": "error_payment_method_unavailable",
    # Backend v2.5.1+ rejects removed methods before the provider with
    # 400/E2037: the method no longer exists, retrying will not help.
    "payment_method_unavailable": "error_payment_method_removed",
    "moxin_not_configured": "error_payment_provider",
    "moxin_configuration_error": "error_payment_provider",
    "2328pay_not_configured": "error_payment_provider",
    "2328pay_configuration_error": "error_payment_provider",
    "cispay_not_configured": "error_payment_provider",
    "cispay_configuration_error": "error_payment_provider",
    "anore_not_configured": "error_payment_provider",
    "anore_configuration_error": "error_payment_provider",
    "rollypay_not_configured": "error_payment_provider",
    "rollypay_configuration_error": "error_payment_provider",
    "payment_provider_error": "error_payment_provider",
    "payment_amount_below_minimum": "error_payment_amount_below_minimum",
    "payment_amount_above_maximum": "error_payment_amount_above_maximum",
    "gift_plan_not_public": "gift_unavailable",
}


def _invoice_error_key(exc: Exception) -> str:
    """Locale key for a failed invoice creation. Backend answers 502 with a
    fixed provider-failure envelope (the provider's own text stays in the
    backend log), so that case gets its own message instead of the generic one."""
    if isinstance(exc, ApiHttpError) and exc.detail in _INVOICE_DETAIL_KEYS:
        return _INVOICE_DETAIL_KEYS[exc.detail]
    if isinstance(exc, ApiHttpError) and exc.status == 502:
        return "error_payment_provider"
    return "error_generic"


def _invoice_error_text(exc: Exception, t: dict) -> str:
    if isinstance(exc, ApiHttpError) and exc.detail in _INVOICE_DETAIL_KEYS:
        return t[_invoice_error_key(exc)].format(e_error=e("error"))
    if isinstance(exc, api.ApiRateLimitError) or api.is_backend_unavailable(exc) or (
        isinstance(exc, api.ApiHttpError)
        and exc.status == 503
        and exc.detail == "maintenance_active"
    ):
        return error_text(t, exc=exc)
    return t[_invoice_error_key(exc)].format(e_error=e("error"))


def _log_invoice_failure(operation: str, provider: str, exc: Exception) -> None:
    """Provider outages are warnings; backend failures are already logged."""
    if api.is_payment_provider_error(exc):
        logger.warning(
            "%s: payment provider failure provider=%s error=%s",
            operation,
            provider,
            exc.error_number or "unknown",
        )
        return
    if api.is_backend_unavailable(exc):
        if not api.was_backend_failure_logged(exc):
            logger.warning("%s: backend unavailable (%s)", operation, type(exc).__name__)
        return
    logger.error("%s failed: %s", operation, exc)


def _with_markup(line: str, markup, t: dict) -> str:
    percent = Decimal(str(markup))
    if percent <= 0:
        return line
    return f"{line} ({t['payment_markup'].format(markup=f'{percent.normalize():f}')})"


def _platega_amount_line(result: dict, t: dict) -> str:
    if result["display_currency"] == "RUB":
        line = f"{result['display_amount']} ₽"
    else:
        line = f"{result['rub_amount']} ₽ → {result['display_amount']} {result['display_currency']}"
    return _with_markup(line, result["markup_percent"], t)


def _heleket_amount_line(result: dict, t: dict) -> str:
    rub = result["rub_amount"]
    amount = result["crypto_amount"]
    line = f"{rub} ₽" if amount is None else f"{rub} ₽ → {amount} {result['currency']}"
    return _with_markup(line, result["markup_percent"], t)


def _moxin_amount_line(result: dict, t: dict) -> str:
    return _with_markup(f"{result['display_amount']} ₽", result["markup_percent"], t)


def _pay2328_amount_line(result: dict, t: dict) -> str:
    rub = result["rub_amount"]
    amount = result.get("display_amount")
    currency = result.get("display_currency")
    line = f"{rub} ₽ → {amount} {currency}" if amount is not None and currency else f"{rub} ₽"
    return _with_markup(line, result["markup_percent"], t)


def _display_amount_line(result: dict, t: dict) -> str:
    amount = result.get("display_amount")
    currency = str(result.get("display_currency") or "RUB").upper()
    if amount is None:
        amount = result["rub_amount"]
        currency = "RUB"
    unit = "₽" if currency == "RUB" else currency
    return _with_markup(f"{amount} {unit}", result["markup_percent"], t)


def _cispay_amount_line(result: dict, t: dict) -> str:
    return _display_amount_line(result, t)


def _anore_amount_line(result: dict, t: dict) -> str:
    return _display_amount_line(result, t)


def _rollypay_amount_line(result: dict, t: dict) -> str:
    return _display_amount_line(result, t)


# Canonical English labels shared with the backend payment_method_labels
# module. Method names are English in every UI language, so invoice headers
# must not pick a localized variant.
_CANONICAL_METHOD_LABELS = {
    "sbp": "SBP",
    "crypto": "CRYPTO",
    "card_mir": "CARD MIR",
    "yoomoney": "YOOMONEY",
}


def _provider_method_label(provider_name: str, method_key: str) -> str:
    label = _CANONICAL_METHOD_LABELS.get(method_key)
    return f"{provider_name} ({label})" if label else provider_name


def _moxin_method_label(method_key: str) -> str:
    return _provider_method_label("Moxin", method_key)


def _pay2328_method_label() -> str:
    return _provider_method_label("2328 Pay", "crypto")


def _cispay_method_label(method_key: str) -> str:
    return _provider_method_label("cisPay", method_key)


def _anore_method_label(method_key: str) -> str:
    return _provider_method_label("Anore", method_key)


def _rollypay_method_label(method_key: str) -> str:
    return _provider_method_label("RollyPay", method_key)


async def _send_qr(target, t: dict, qr_data: str | None) -> None:
    """Best-effort QR photo — a malformed payload must never block the invoice
    message that carries the payment link."""
    if not qr_data:
        return
    try:
        photo = BufferedInputFile(base64.b64decode(qr_data), filename="qr.png")
        await target.answer_photo(photo=photo, caption=t["payment_qr_caption"], parse_mode="HTML")
    except Exception as exc:
        if not already_logged(exc):
            logger.warning("Failed to send QR photo: %s", exc)


async def _send_payment_message(
    call: CallbackQuery,
    t: dict,
    plan: dict,
    plan_id: int,
    provider: str,
    payment_url: str,
    payment_id: int,
    amount_line: str,
    qr_data: str | None,
    method_label: str,
    back_callback: str | None = None,
    *,
    is_gift: bool = False,
) -> None:
    """Send QR photo (if provided) + payment info message with action buttons."""
    text = t["payment_invoice_info"].format(
        e_topup=e("topup"),
        provider=method_label,
        plan_name=html.escape(plan_display_name(plan)),
        amount=amount_line,
    )
    if is_gift:
        text = t["gift_marker"].format(e_gift=e("promo")) + "\n\n" + text
    keyboard = pay_link_keyboard(
        t,
        payment_url,
        plan_id,
        provider,
        payment_id,
        owner_telegram_id=call.from_user.id,
        back_callback=back_callback,
    )

    await _send_qr(call.message, t, qr_data)
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)


async def _send_topup_payment_message(
    message: Message,
    t: dict,
    provider_label: str,
    amount_line: str,
    payment_url: str,
    provider: str,
    payment_id: int,
    qr_data: str | None,
    owner_telegram_id: int,
) -> None:
    """Send QR photo (if provided) + balance top-up invoice message."""
    text = t["topup_invoice_info"].format(
        e_topup=e("topup"),
        provider=provider_label,
        amount=amount_line,
    )
    keyboard = pay_link_keyboard(
        t,
        payment_url,
        0,
        provider,
        payment_id,
        owner_telegram_id=owner_telegram_id,
        back_callback="ui:close",
    )

    await _send_qr(message, t, qr_data)
    await message.answer(text, parse_mode="HTML", reply_markup=keyboard)


# ─── Period selection (FSM state) ─────────────────────────────────────────────

async def _resolve_selected_period(state: FSMContext, plan: dict) -> dict | None:
    """Reads the period chosen on the period-selection screen (menu.py) back
    out of FSM state. None means "use the plan's legacy price/duration_days"
    — either that screen was skipped (single/no period) or nothing was ever
    stored (shouldn't normally happen once a plan has been opened first)."""
    data = await state.get_data()
    period_id = data.get("period_id")
    if period_id is None:
        return None
    return next((p for p in plan.get("periods", []) if p["id"] == period_id), None)
