import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery

from keyboards.inline import language_keyboard, notifications_keyboard, settings_keyboard
from keyboards.reply import main_reply_keyboard
from middlewares.i18n import get_translations, remember_language
from services import api
from utils.emoji import e
from utils.helpers import answer_error, get_user_or_error

logger = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data == "settings:home")
async def cb_settings_home(call: CallbackQuery, t: dict) -> None:
    await call.message.edit_text(
        t["settings_header"].format(e_settings=e("settings")),
        parse_mode="HTML",
        reply_markup=settings_keyboard(t),
    )
    await call.answer()


@router.callback_query(F.data == "settings:notifications")
async def cb_settings_notifications(call: CallbackQuery, t: dict) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return

    muted = user.get("notifications_muted", False)
    await call.message.edit_text(
        t["notifications_header"].format(e_notifications=e("notifications")),
        parse_mode="HTML",
        reply_markup=notifications_keyboard(t, muted=muted),
    )
    await call.answer()


@router.callback_query(F.data == "settings:toggle_dnd")
async def cb_settings_toggle_dnd(call: CallbackQuery, t: dict) -> None:
    user = await get_user_or_error(call, t)
    if not user:
        return

    new_state = not user.get("notifications_muted", False)
    try:
        await api.update_notifications(call.from_user.id, new_state)
    except Exception as exc:
        logger.error("update_notifications failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    await call.message.edit_text(
        t["notifications_header"].format(e_notifications=e("notifications")),
        parse_mode="HTML",
        reply_markup=notifications_keyboard(t, muted=new_state),
    )
    await call.answer()


@router.callback_query(F.data == "settings:language")
async def cb_settings_language(call: CallbackQuery, t: dict) -> None:
    await call.message.edit_text(
        t["language_header"],
        parse_mode="HTML",
        reply_markup=language_keyboard(t),
    )
    await call.answer()


@router.callback_query(F.data.startswith("settings:lang:"))
async def cb_settings_set_language(call: CallbackQuery, t: dict) -> None:
    lang = call.data.split(":")[2]
    try:
        user = await api.set_language(call.from_user.id, lang)
    except Exception as exc:
        logger.error("set_language failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return

    remember_language(call.from_user.id, user.get("language_code") or lang)
    new_t = get_translations(lang)
    await call.message.edit_text(
        new_t["settings_header"].format(e_settings=e("settings")),
        parse_mode="HTML",
        reply_markup=settings_keyboard(new_t),
    )
    await call.message.answer(new_t["language_set"], reply_markup=main_reply_keyboard(new_t))
    await call.answer()
