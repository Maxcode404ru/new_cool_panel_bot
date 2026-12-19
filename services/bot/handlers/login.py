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

# Login codes use the backend's uppercase 8-character base36 alphabet. Login
# payloads are parsed before referral links; see parse_start_login_payload.
_LOGIN_CODE_RE = re.compile(r"^[0-9A-Z]{8}$")
_LOGIN_START_PREFIX = "login"
_LOGIN_START_PAYLOAD_RE = re.compile(r"^login([0-9A-Za-z]{8})$")

_ERROR_KEYS = {
    "code_not_found": "login_invalid",
    "code_already_used": "login_invalid",
    "code_expired": "login_expired",
    "unknown_user": "login_unknown_user",
    "no_username": "login_unknown_user",
    # The website creates codes with consent; a code without it cannot confirm
    # a website login and must not open the bot terms gate from this path.
    "terms_required": "login_invalid",
}


def normalize_login_code(value: str | None) -> str | None:
    code = (value or "").strip().upper()
    return code if _LOGIN_CODE_RE.fullmatch(code) else None


def parse_start_login_payload(args: str | None) -> tuple[bool, str | None]:
    """Return (is_login_payload, normalized_code) for a /start argument.

    A login payload is exactly ``login`` plus the 8-character base36 code.
    Anything else beginning with ``login`` is still a login payload, but its
    code is None so the start handler can reject it locally without falling
    through to referral, campaign, topup or pay.
    """
    if not args or not args.lower().startswith(_LOGIN_START_PREFIX):
        return False, None
    match = _LOGIN_START_PAYLOAD_RE.fullmatch(args)
    if match is None:
        return True, None
    return True, normalize_login_code(match.group(1))


async def answer_invalid_login_code(message: Message, t: dict) -> None:
    await message.answer(t["login_invalid"].format(e_no=e("error")), parse_mode="HTML")


async def confirm_login_code(message: Message, t: dict, code: str) -> None:
    try:
        result = await api.confirm_telegram_login_code(message.from_user.id, code)
    except Exception as exc:
        # Exception text is not guaranteed to be code-free; log only its type.
        if api.is_backend_unavailable(exc):
            if not api.was_backend_failure_logged(exc):
                logger.warning(
                    "confirm_telegram_login_code failed (%s)",
                    type(exc).__name__,
                )
        else:
            logger.error("confirm_telegram_login_code failed: %s", type(exc).__name__)
        await message.answer(error_text(t, exc=exc), parse_mode="HTML")
        return

    if not isinstance(result, dict):
        logger.error("confirm_telegram_login_code returned an unexpected payload")
        await answer_invalid_login_code(message, t)
        return

    status = result.get("status")
    reason = result.get("reason")
    # The raw code is never logged; the stable status/reason is enough to
    # diagnose a failed confirmation without exposing a login credential.
    logger.info(
        "Telegram login code confirmation: status=%s reason=%s",
        status or "unknown",
        reason or "none",
    )

    if status == "confirmed":
        await message.answer(t["login_success"].format(e_ok=e("success")), parse_mode="HTML")
        return

    if reason == "banned":
        await message.answer(format_ban_message(t, result))
        return

    key = _ERROR_KEYS.get(reason)
    if not key:
        logger.error("confirm_telegram_login_code: unknown reason: %r", reason)
        key = "login_invalid"
    await message.answer(t[key].format(e_no=e("error")), parse_mode="HTML")


# No state filter on purpose — a user may paste this mid-support-ticket or
# mid-topup flow, and it must still fire. Registered early in main.py so it
# wins over other routers' FSM catch-all text handlers.
@router.message(Command("login"))
async def cmd_login(message: Message, t: dict, command: CommandObject) -> None:
    code = normalize_login_code(command.args)
    if code is None:
        await message.answer(t["login_usage"].format(e_info=e("info")), parse_mode="HTML")
        return
    await confirm_login_code(message, t, code)
