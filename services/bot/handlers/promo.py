import html
import logging
import re

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from handlers.start import build_profile_text
from keyboards.inline import (
    back_keyboard,
    profile_keyboard,
    promo_confirm_keyboard,
    promo_retry_keyboard,
)
from keyboards.reply import ALL_BUTTONS
from services import api
from services.api import ApiHttpError
from utils.emoji import e
from utils.helpers import (
    answer_error,
    error_text,
    format_date,
    get_user_or_error,
    get_user_or_error_message,
    maintenance_guard,
)

logger = logging.getLogger(__name__)
router = Router()

# Non-referral `ineligible` reasons (see `POST /api/promo/apply` contract
# in docs/backend/promo-codes.md).
_INELIGIBLE_KEYS = {
    "already_used": "promo_ineligible_already_used",
    "requires_active_subscription": "promo_ineligible_requires_active_subscription",
    "requires_no_active_subscription": "promo_ineligible_requires_no_active_subscription",
}

# Gift activation uses the same status field but a different meaning: the
# code belongs to another user, is still being applied, or was revoked.
_GIFT_INELIGIBLE_KEYS = {
    "already_used": "promo_gift_ineligible_already_used",
    "activation_in_progress": "promo_gift_ineligible_activation_in_progress",
    "revoked": "promo_gift_ineligible_revoked",
}

# Referral-code-fallback `ineligible` reasons — bot-only, no cabinet equivalent.
_REFERRAL_INELIGIBLE_KEYS = {
    "already_bound": "promo_referral_already_bound",
    "topup_locked": "promo_referral_topup_locked",
    "self_referral": "promo_referral_self",
}

# Gift codes are exactly `GIFT-` plus 14 uppercase letters/digits; the same
# value stays below Telegram's 64-byte callback_data limit on confirmation.
_GIFT_CODE_RE = re.compile(r"^GIFT-[A-Z0-9]{14}$")

_PROMO_ERROR_KEYS = {
    "gift_plan_missing": "promo_gift_plan_missing",
    "gift_activation_failed": "promo_gift_activation_failed",
    "plan_unavailable": "promo_gift_plan_unavailable",
    "gift_review_required": "promo_gift_review_required",
    "account_changed_retry": "promo_gift_account_changed",
}


def _gift_plan_name(gift: dict, lang: str) -> str:
    value = gift.get("plan_name_ru" if lang == "ru" else "plan_name_en")
    return str(value or gift.get("plan_name") or "").strip()


def _gift_success_text(result: dict, t: dict, lang: str) -> str:
    gift = result.get("gift") or {}
    change = result.get("change") or {}
    plan_name = _gift_plan_name(gift, lang) or str(change.get("new_plan_name") or "")
    expires = change.get("new_expires_at") or change.get("current_plan_expires_at")
    key = (
        "promo_gift_success_already"
        if change.get("mode") == "already_activated"
        else "promo_gift_success"
    )
    text = t[key].format(
        e_ok=e("success"),
        plan_name=html.escape(plan_name or "—"),
        date=format_date(expires),
    )
    devices = int(change.get("device_addon_quantity") or gift.get("device_addon_quantity") or 0)
    if devices > 0:
        text += "\n" + t["promo_gift_success_devices"].format(count=devices)
    return text


def _gift_confirmation_text(result: dict, t: dict, lang: str) -> str:
    gift = result.get("gift") or {}
    change = result.get("change") or {}
    plan_name = _gift_plan_name(gift, lang) or str(change.get("new_plan_name") or "")
    current_name = str(change.get("current_plan_name") or t["plan_none"])
    lines = [
        t["promo_gift_confirm_header"].format(e_gift=e("promo")),
        "",
        t["promo_gift_confirm_current"].format(
            plan_name=html.escape(current_name),
            date=format_date(change.get("current_plan_expires_at")),
        ),
        t["promo_gift_confirm_new"].format(
            plan_name=html.escape(plan_name or "—"),
            date=format_date(change.get("new_expires_at")),
        ),
        t["promo_gift_confirm_duration"].format(
            days=change.get("duration_days") or gift.get("duration_days") or 0,
        ),
    ]
    converted = int(change.get("converted_days") or 0)
    if converted > 0:
        lines.append(t["promo_gift_confirm_converted"].format(days=converted))
    devices = int(change.get("device_addon_quantity") or gift.get("device_addon_quantity") or 0)
    if devices > 0:
        lines.append(t["promo_gift_confirm_devices"].format(
            count=devices,
            total=int(change.get("resulting_device_addon_count") or devices),
        ))
    lines.extend(["", t["promo_gift_confirm_notice"]])
    return "\n".join(lines)


def _promo_result(result: dict, t: dict, lang: str) -> tuple[str, object]:
    """Render the backend's `POST /api/promo/apply` response (always HTTP 200)
    and choose the follow-up keyboard."""
    status = result.get("status")
    promo_type = result.get("promo_type")
    is_referral = bool(result.get("is_referral"))

    if status == "success":
        if is_referral:
            return t["referral_bind_success"].format(e_ok=e("success")), None
        if promo_type == "gift":
            return _gift_success_text(result, t, lang), None
        if promo_type == "balance_topup":
            amount = int(float(result["amount"]))
            return t["promo_success_balance"].format(e_ok=e("success"), amount=amount), None
        if promo_type == "subscription_days":
            return t["promo_success_days"].format(e_ok=e("success"), days=result["days"]), None
        if promo_type == "full_plan":
            plan_name = html.escape(result.get("plan_name_ru" if lang == "ru" else "plan_name_en") or "")
            return t["promo_success_plan"].format(
                e_ok=e("success"), plan_name=plan_name, days=result["days"],
            ), None
        if promo_type == "discount":
            percent = result.get("discount_percent")
            plan_name = result.get("plan_name_ru" if lang == "ru" else "plan_name_en")
            if plan_name:
                text = t["promo_success_discount_plan"].format(
                    e_ok=e("success"), percent=percent, plan_name=html.escape(plan_name)
                )
            else:
                text = t["promo_success_discount_all"].format(e_ok=e("success"), percent=percent)
            expires = result.get("discount_expires_at")
            if expires:
                text += t["promo_discount_expires"].format(date=format_date(expires))
            return text, None

        logger.error("apply_promo: unknown promo_type in success response: %r", promo_type)
        return t["promo_invalid"].format(e_no=e("error")), promo_retry_keyboard(t)

    if status == "confirmation_required":
        if promo_type == "gift":
            gift = result.get("gift") or {}
            code = str(gift.get("code") or "").strip().upper()
            if _GIFT_CODE_RE.fullmatch(code):
                return (
                    _gift_confirmation_text(result, t, lang),
                    promo_confirm_keyboard(t, code),
                )
        logger.error("apply_promo: unexpected confirmation_required response: %r", promo_type)
        return t["promo_invalid"].format(e_no=e("error")), promo_retry_keyboard(t)

    if status == "ineligible":
        reason = result.get("reason")
        if promo_type == "gift":
            key = _GIFT_INELIGIBLE_KEYS.get(reason)
            if key:
                return t[key].format(
                    e_no=e("error"), e_warn=e("error"),
                ), promo_retry_keyboard(t)
            logger.error("apply_promo: unknown gift ineligible reason: %r", reason)
            return t["promo_invalid"].format(e_no=e("error")), promo_retry_keyboard(t)
        key = (_REFERRAL_INELIGIBLE_KEYS if is_referral else _INELIGIBLE_KEYS).get(reason)
        if key:
            return t[key].format(e_no=e("error")), promo_retry_keyboard(t)
        logger.error("apply_promo: unknown ineligible reason: %r (is_referral=%s)", reason, is_referral)
        return t["promo_invalid"].format(e_no=e("error")), promo_retry_keyboard(t)

    # status == "invalid" covers not_found/disabled/expired/exhausted (and the
    # referral fallback's own not_found) — the cabinet shows one generic
    # message for all of them, so the bot mirrors that.
    return t["promo_invalid"].format(e_no=e("error")), promo_retry_keyboard(t)


def _promo_error_text(exc: Exception, t: dict) -> str:
    if isinstance(exc, ApiHttpError) and exc.detail in _PROMO_ERROR_KEYS:
        return t[_PROMO_ERROR_KEYS[exc.detail]].format(
            e_error=e("error"), e_warn=e("error"),
        )
    return error_text(t, exc=exc)


class PromoStates(StatesGroup):
    waiting_code = State()


async def _activate_promo_code(
    message: Message,
    code: str,
    t: dict,
    lang: str,
    *,
    confirm: bool = False,
) -> None:
    if not await get_user_or_error_message(message, t):
        return
    if not await maintenance_guard(message, t, lang):
        return
    try:
        result = await api.apply_promo(message.from_user.id, code, confirm=confirm)
    except Exception as exc:
        logger.error("apply_promo failed: %s", exc)
        await message.answer(
            _promo_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=promo_retry_keyboard(t),
        )
        return

    text, keyboard = _promo_result(result, t, lang)
    await message.answer(text, parse_mode="HTML", reply_markup=keyboard)


# Registered before handle_promo_code so a "/promo ..." message always wins
# over the plain-text FSM catch-all, even if the user is mid-waiting_code.
@router.message(Command("promo"))
async def cmd_promo(message: Message, state: FSMContext, t: dict, lang: str, command: CommandObject) -> None:
    code = (command.args or "").strip().upper()
    if not code:
        await state.set_state(PromoStates.waiting_code)
        await message.answer(
            t["promo_enter"].format(e_promo=e("promo")),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, callback="promo:cancel"),
        )
        return

    await state.clear()
    await _activate_promo_code(message, code, t, lang)


@router.callback_query(F.data == "menu:promo")
async def cb_promo_start(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.set_state(PromoStates.waiting_code)
    await call.message.edit_text(
        t["promo_enter"].format(e_promo=e("promo")),
        parse_mode="HTML",
        reply_markup=back_keyboard(t, callback="promo:cancel"),
    )
    await call.answer()


@router.callback_query(F.data.startswith("promo:confirm:"))
async def cb_promo_confirm(
    call: CallbackQuery, state: FSMContext, t: dict, lang: str,
) -> None:
    code = call.data.split(":", 2)[2].strip().upper()
    if not _GIFT_CODE_RE.fullmatch(code):
        await answer_error(call, t)
        return
    await state.clear()
    if not await get_user_or_error(call, t):
        return
    if not await maintenance_guard(call, t, lang):
        return
    try:
        result = await api.apply_promo(call.from_user.id, code, confirm=True)
    except Exception as exc:
        logger.error("apply_promo confirmation failed: %s", exc)
        await call.message.edit_text(
            _promo_error_text(exc, t),
            parse_mode="HTML",
            reply_markup=promo_retry_keyboard(t),
        )
        await call.answer()
        return

    text, keyboard = _promo_result(result, t, lang)
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
    await call.answer()


@router.callback_query(F.data == "promo:cancel")
async def cb_promo_cancel(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.clear()
    try:
        user = await api.get_user(call.from_user.id)
    except Exception as exc:
        logger.error("get_user on promo cancel failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    if not user:
        await answer_error(call, t)
        return
    text = build_profile_text(user, t)
    has_sub = user.get("subscription_status") == "active"
    kb = profile_keyboard(t, has_subscription=has_sub)
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await call.answer(t["toast_promo_cancelled"])


@router.message(PromoStates.waiting_code, F.text.func(lambda text: text not in ALL_BUTTONS))
async def handle_promo_code(message: Message, state: FSMContext, t: dict, lang: str) -> None:
    await state.clear()
    code = message.text.strip().upper()
    await _activate_promo_code(message, code, t, lang)
