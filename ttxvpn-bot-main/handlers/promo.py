import html
import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from handlers.start import build_profile_text
from keyboards.inline import back_keyboard, profile_keyboard, promo_retry_keyboard
from keyboards.reply import ALL_BUTTONS
from services import api
from utils.emoji import e
from utils.helpers import answer_error, error_text, format_date, get_user_or_error_message, maintenance_guard

logger = logging.getLogger(__name__)
router = Router()

# Non-referral `ineligible` reasons (see `POST /api/promo/apply` contract
# in ttxvpn-backend/README.md, search "promo_codes").
_INELIGIBLE_KEYS = {
    "already_used": "promo_ineligible_already_used",
    "requires_active_subscription": "promo_ineligible_requires_active_subscription",
    "requires_no_active_subscription": "promo_ineligible_requires_no_active_subscription",
}

# Referral-code-fallback `ineligible` reasons — bot-only, no cabinet equivalent.
_REFERRAL_INELIGIBLE_KEYS = {
    "already_bound": "promo_referral_already_bound",
    "topup_locked": "promo_referral_topup_locked",
    "self_referral": "promo_referral_self",
}


def _promo_result_text(result: dict, t: dict, lang: str) -> str:
    """Renders the backend's `POST /api/promo/apply` response (new
    status/reason contract, always HTTP 200) into a user-facing message."""
    status = result.get("status")
    is_referral = bool(result.get("is_referral"))

    if status == "success":
        if is_referral:
            return t["referral_bind_success"].format(e_ok=e("success"))

        promo_type = result.get("promo_type")
        if promo_type == "balance_topup":
            amount = int(float(result["amount"]))
            return t["promo_success_balance"].format(e_ok=e("success"), amount=amount)
        if promo_type == "subscription_days":
            return t["promo_success_days"].format(e_ok=e("success"), days=result["days"])
        if promo_type == "full_plan":
            plan_name = html.escape(result.get("plan_name_ru" if lang == "ru" else "plan_name_en") or "")
            return t["promo_success_plan"].format(e_ok=e("success"), plan_name=plan_name, days=result["days"])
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
            return text

        logger.error("apply_promo: unknown promo_type in success response: %r", promo_type)
        return t["promo_invalid"].format(e_no=e("error"))

    if status == "ineligible":
        reason = result.get("reason")
        key = (_REFERRAL_INELIGIBLE_KEYS if is_referral else _INELIGIBLE_KEYS).get(reason)
        if key:
            return t[key].format(e_no=e("error"))
        logger.error("apply_promo: unknown ineligible reason: %r (is_referral=%s)", reason, is_referral)
        return t["promo_invalid"].format(e_no=e("error"))

    # status == "invalid" covers not_found/disabled/expired/exhausted (and the
    # referral fallback's own not_found) — the cabinet shows one generic
    # message for all of them, so the bot mirrors that.
    return t["promo_invalid"].format(e_no=e("error"))


class PromoStates(StatesGroup):
    waiting_code = State()


async def _activate_promo_code(message: Message, code: str, t: dict, lang: str) -> None:
    if not await get_user_or_error_message(message, t):
        return
    if not await maintenance_guard(message, t, lang):
        return
    try:
        result = await api.apply_promo(message.from_user.id, code)
    except Exception as exc:
        logger.error("apply_promo failed: %s", exc)
        await message.answer(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=promo_retry_keyboard(t),
        )
        return

    is_success = result.get("status") == "success"
    keyboard = None if is_success else promo_retry_keyboard(t)
    await message.answer(_promo_result_text(result, t, lang), parse_mode="HTML", reply_markup=keyboard)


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
