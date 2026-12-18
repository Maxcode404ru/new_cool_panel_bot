import json
import os

_EMOJI_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "locales", "emoji.json")
_emoji_data: dict | None = None


def _load() -> dict:
    global _emoji_data
    if _emoji_data is None:
        with open(_EMOJI_PATH, encoding="utf-8") as f:
            _emoji_data = json.load(f)
    return _emoji_data


def e(key: str) -> str:
    """Return a custom Telegram emoji if custom_id is set, otherwise the fallback emoji.

    Only usable in text rendered with parse_mode="HTML" (message bodies). Telegram
    does not parse any markup in button labels — use e_plain() there instead.
    """
    data = _load()
    entry = data.get(key, {})
    custom_id = entry.get("custom_id")
    fallback = entry.get("fallback", "")
    if custom_id:
        return f'<tg-emoji emoji-id="{custom_id}">{fallback}</tg-emoji>'
    return fallback


def e_plain(key: str) -> str:
    """Plain fallback emoji, no <tg-emoji> wrapper.

    Use this for anything Telegram renders as plain text with no markup support:
    alert popups (call.answer), toasts, etc.
    """
    data = _load()
    return data.get(key, {}).get("fallback", "")


def e_icon(key: str) -> str | None:
    """Return the custom_id for use with the icon_custom_emoji_id field on
    InlineKeyboardButton/KeyboardButton (Bot API 9.4+, requires the bot owner
    to have Telegram Premium). None if no custom_id is configured for this key —
    pass it straight through, aiogram drops it from the request when it's None.
    """
    data = _load()
    return data.get(key, {}).get("custom_id") or None
