import logging
import re

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from services import api
from utils.emoji import e
from utils.helpers import error_text, format_ban_message

logger = logging.getLogger(__name__)
router = Router()

# Same alphabet/length as backend's telegram_login_code._CODE_ALPHABET (full
# base36 uppercase, 8 chars) — deliberately not the referral-code alphabet.
_LOGIN_CODE_RE = re.compile(r"^[0-9A-Z]{8}$")

_ERROR_KEYS = {
    "code_not_found": "login_invalid",
    "code_already_used": "login_invalid",
    "code_expired": "login_expired",
    "unknown_user": "login_unknown_user",
    "no_username": "login_unknown_user",
}


# No state filter on purpose — a user may paste this mid-support-ticket or
# mid-topup flow, and it must still fire. Registered early in main.py so it
# wins over other routers' FSM catch-all text handlers.
@router.message(Command("login"))
async def cmd_login(message: Message, t: dict, command: CommandObject) -> None:
    code = (command.args or "").strip().upper()
    if not _LOGIN_CODE_RE.match(code):
        await message.answer(t["login_usage"].format(e_info=e("info")), parse_mode="HTML")
        return

    try:
        result = await api.confirm_telegram_login_code(message.from_user.id, code)
    except Exception as exc:
        logger.error("confirm_telegram_login_code failed: %s", exc)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return

    if result.get("status") == "confirmed":
        await message.answer(t["login_success"].format(e_ok=e("success")), parse_mode="HTML")
        return

    reason = result.get("reason")
    if reason == "banned":
        await message.answer(format_ban_message(t, result))
        return

    key = _ERROR_KEYS.get(reason)
    if not key:
        logger.error("confirm_telegram_login_code: unknown reason: %r", reason)
        key = "login_invalid"
    await message.answer(t[key].format(e_no=e("error")), parse_mode="HTML")
