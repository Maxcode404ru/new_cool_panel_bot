import html
import logging
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import settings
from handlers.start import build_profile_text, show_profile
from keyboards.inline import back_keyboard, close_keyboard, information_keyboard, profile_keyboard, settings_keyboard
from keyboards.reply import BTN_INFO, BTN_PROFILE, BTN_REFERRAL, BTN_SETTINGS
from services import api
from utils.emoji import e
from utils.helpers import answer_error, error_text

logger = logging.getLogger(__name__)
router = Router()


def _backend_document_url(document: dict) -> str | None:
    raw_url = document.get("url")
    if not isinstance(raw_url, str):
        return None
    url = raw_url.strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return url


@router.message(F.text.in_(BTN_PROFILE))
async def kb_profile(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    error: Exception | None = None
    try:
        user = await api.get_user(message.from_user.id)
    except api.ApiRateLimitError as exc:
        logger.warning("get_user rate limited: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    except Exception as exc:
        logger.error("get_user failed: %s", exc)
        error = exc
        user = None
    if not user:
        await message.answer(error_text(t, exc=error), parse_mode="HTML")
        return
    await show_profile(message, user, t)


@router.message(F.text.in_(BTN_INFO))
async def kb_info(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    try:
        visibility = await api.get_information_visibility()
    except api.ApiRateLimitError as exc:
        logger.warning("get_information_visibility rate limited: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    except Exception as exc:
        logger.warning("get_information_visibility failed: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    await message.answer(
        t["info_header"].format(e_info=e("info")),
        parse_mode="HTML",
        reply_markup=information_keyboard(t, visibility),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "info:home")
async def cb_info_home(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.clear()
    try:
        visibility = await api.get_information_visibility()
    except api.ApiRateLimitError as exc:
        logger.warning("get_information_visibility rate limited: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    except Exception as exc:
        logger.warning("get_information_visibility failed: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    await call.message.edit_text(
        t["info_header"].format(e_info=e("info")),
        parse_mode="HTML",
        reply_markup=information_keyboard(t, visibility),
        disable_web_page_preview=True,
    )
    await call.answer()


@router.callback_query(F.data == "info:documents")
async def cb_info_documents(call: CallbackQuery, state: FSMContext, t: dict, lang: str) -> None:
    await state.clear()
    await call.answer()
    try:
        documents = await api.get_documents(lang)
    except api.ApiRateLimitError as exc:
        logger.warning("get_documents rate limited: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc),
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "info:home"),
        )
        return
    except Exception as exc:
        logger.error("get_documents failed: %s", exc)
        await call.message.edit_text(
            error_text(t, exc=exc) if api.is_backend_unavailable(exc) else t["documents_unavailable"],
            parse_mode="HTML",
            reply_markup=back_keyboard(t, "info:home"),
        )
        return

    items = []
    for document in documents:
        if not isinstance(document, dict):
            continue
        name = str(document.get("name") or "").strip()
        url = _backend_document_url(document)
        if not name or not url:
            logger.warning("Skipping information document without a valid backend URL")
            continue
        items.append(t["document_item"].format(
            url=html.escape(url, quote=True),
            name=html.escape(name),
        ))

    text = t["documents_header"].format(e_info=e("info"))
    text += "\n\n" + ("\n".join(items) if items else t["documents_empty"])
    await call.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=back_keyboard(t, "info:home"),
        disable_web_page_preview=True,
    )


@router.message(F.text.in_(BTN_REFERRAL))
async def kb_referral(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    try:
        info = await api.get_referral_info(message.from_user.id)
    except Exception as exc:
        logger.error("get_referral_info failed: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return
    cashback = info.get("cashback_percent", 0)
    cashback_str = str(int(cashback)) if cashback == int(cashback) else str(cashback)
    text = t["referral_info"].format(
        e_referral=e("referral"),
        e_referral_link=e("referral_link"),
        e_referral_conditions=e("referral_conditions"),
        code=info.get("referral_code", ""),
        count=info.get("referral_count", 0),
        bot_username=settings.bot_username,
        cashback_percent=cashback_str,
        bonus_min_topup=info.get("bonus_min_topup", 0),
        referrer_bonus=info.get("referrer_bonus", 0),
        referred_bonus=info.get("referred_bonus", 0),
    )
    await message.answer(text, parse_mode="HTML", reply_markup=close_keyboard(t))


@router.message(F.text.in_(BTN_SETTINGS))
async def kb_settings(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    await message.answer(
        t["settings_header"].format(e_settings=e("settings")),
        parse_mode="HTML",
        reply_markup=settings_keyboard(t),
    )


@router.callback_query(F.data == "ui:close")
async def cb_close(call: CallbackQuery, state: FSMContext, t: dict) -> None:
    await state.clear()
    error: Exception | None = None
    try:
        user = await api.get_user(call.from_user.id)
    except api.ApiRateLimitError as exc:
        logger.warning("get_user rate limited in ui:close: %s", exc)
        await answer_error(call, t, exc=exc)
        return
    except Exception as exc:
        logger.error("get_user failed in ui:close: %s", exc)
        error = exc
        user = None

    if error and not user:
        await answer_error(call, t, exc=error)
        return

    if user:
        text = build_profile_text(user, t)
        has_sub = user.get("subscription_status") == "active"
        try:
            await call.message.edit_text(
                text,
                reply_markup=profile_keyboard(t, has_subscription=has_sub),
                parse_mode="HTML",
            )
            await call.answer()
            return
        except Exception:
            pass

    try:
        await call.message.delete()
    except Exception:
        pass
    await call.answer()
