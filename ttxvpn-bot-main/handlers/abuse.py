"""Owner actions on backend subscription-abuse alert cards."""

import html
import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery

from services import api
from utils.emoji import e
from utils.helpers import error_text

logger = logging.getLogger(__name__)
router = Router()

_CALLBACK_ACTIONS = {
    "block": ("ban", None),
    "block7": ("ban_period", 7),
    "block30": ("ban_period", 30),
    "reissue": ("reissue", None),
    "dismiss": ("dismiss", None),
}

_STATUS_KEYS = {
    "blocked": "abuse_status_blocked",
    "blocked_until": "abuse_status_blocked_until",
    "reissued": "abuse_status_reissued",
    "dismissed": "abuse_status_dismissed",
    "resolved": "abuse_status_resolved",
}

_ACTION_KEYS = {
    "ban": "abuse_action_ban",
    "ban_7d": "abuse_action_ban_7d",
    "ban_30d": "abuse_action_ban_30d",
    "reissue": "abuse_action_reissue",
    "dismiss": "abuse_action_dismiss",
}

_ERROR_KEYS = {
    "admin_access_required": "abuse_error_forbidden",
    "abuse_alert_not_found": "abuse_error_not_found",
    "abuse_alert_not_open": "abuse_error_not_open",
    "invalid_ban_duration": "abuse_error_invalid",
    "unsupported_abuse_action": "abuse_error_invalid",
    "cannot_ban_owner": "abuse_error_owner",
    "remnawave_profile_missing": "abuse_error_profile_missing",
    "target_user_not_found": "abuse_error_target_missing",
}


def _result_text(alert: dict, t: dict) -> str:
    status_key = _STATUS_KEYS.get(alert.get("status"), "abuse_status_unknown")
    action_key = _ACTION_KEYS.get(alert.get("action"), "abuse_action_unknown")
    return t["abuse_result"].format(
        e_ok=e("success"),
        action=t[action_key],
        status=t[status_key],
    )


def _error_text(exc: Exception, t: dict) -> str:
    if isinstance(exc, api.ApiHttpError):
        key = _ERROR_KEYS.get(exc.detail)
        if key:
            return t[key].format(e_no=e("error"), e_warn=e("warning"))
    return error_text(t, exc=exc)


def _original_card_text(call: CallbackQuery) -> str:
    html_text = getattr(call.message, "html_text", None)
    if html_text:
        return html_text
    return html.escape(getattr(call.message, "text", None) or "")


@router.callback_query(F.data.startswith("abuse:"))
async def cb_abuse_action(call: CallbackQuery, t: dict) -> None:
    parts = call.data.split(":")
    if (
        len(parts) != 3
        or parts[1] not in _CALLBACK_ACTIONS
        or not parts[2].isascii()
        or not parts[2].isdigit()
        or len(parts[2]) > 10
        or int(parts[2]) <= 0
    ):
        await call.answer(t["abuse_error_invalid"].format(e_no=e("error")), show_alert=True)
        return

    action, duration_days = _CALLBACK_ACTIONS[parts[1]]
    alert_id = int(parts[2])

    # A slow Remnawave operation must not leave the callback loading, while the
    # backend still owns the actor and permission check.
    await call.answer()
    try:
        alert = await api.act_on_abuse_alert(
            alert_id,
            call.from_user.id,
            action,
            duration_days=duration_days,
        )
    except Exception as exc:
        logger.error("Subscription abuse action failed: %s", exc)
        await call.message.answer(_error_text(exc, t), parse_mode="HTML")
        return

    result = _result_text(alert or {}, t)
    original = _original_card_text(call)
    text = f"{original}\n\n{result}" if original else result
    try:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=None)
    except Exception as exc:
        if "message is not modified" in str(exc):
            return
        logger.warning("Subscription abuse card update failed: %s", exc)
        await call.message.answer(result, parse_mode="HTML")
