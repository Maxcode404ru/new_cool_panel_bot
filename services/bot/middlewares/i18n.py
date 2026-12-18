import json
import logging
import os
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from cachetools import TTLCache

logger = logging.getLogger(__name__)

_LOCALES_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "locales")
_SUPPORTED = ["ru", "en"]
_DEFAULT = "ru"

_cache: dict[str, dict] = {}
# In-process cache of each user's stored language, so I18nMiddleware doesn't
# need a backend round-trip on every single update — only on the first one
# per user per bot process (populated eagerly by remember_language() right
# after register_user()/set_language() calls, and lazily here otherwise).
_lang_by_user: TTLCache = TTLCache(maxsize=50_000, ttl=86_400)


def load_locale(code: str) -> dict:
    if code not in _cache:
        path = os.path.join(_LOCALES_DIR, f"{code}.json")
        with open(path, encoding="utf-8") as f:
            _cache[code] = json.load(f)
    return _cache[code]


def get_translations(lang: str) -> dict:
    lang = lang if lang in _SUPPORTED else _DEFAULT
    return load_locale(lang)


def detect_language(telegram_language_code: str | None) -> str:
    """Map a raw Telegram client language_code (e.g. "ru", "en-US") to one of
    our supported locales: Russian stays Russian, everything else is English."""
    return "ru" if (telegram_language_code or "").lower().startswith("ru") else "en"


def remember_language(telegram_id: int, language_code: str) -> None:
    """Cache a user's stored language right after it's known (register_user/
    set_language response) so the very next update for them resolves it
    correctly without waiting on a lazy backend lookup."""
    _lang_by_user[telegram_id] = language_code if language_code in _SUPPORTED else _DEFAULT


def translations_for(from_user) -> dict:
    """Best-effort translations for middlewares that run before
    I18nMiddleware has resolved the stored language. Uses the in-process
    cache when the user is known and falls back to the Telegram client
    language, never a backend round trip — these paths are on the spam
    hot path and must not add HTTP calls."""
    if from_user is None:
        return get_translations(_DEFAULT)
    lang = _lang_by_user.get(from_user.id) or detect_language(from_user.language_code)
    return get_translations(lang)


class I18nMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        lang = _DEFAULT

        if from_user:
            telegram_id = from_user.id
            if telegram_id in _lang_by_user:
                lang = _lang_by_user[telegram_id]
            else:
                # Cold cache (first event for this user since the bot started) —
                # ask the backend for their stored preference. Falls back to a
                # client-side guess if the user isn't registered yet (their very
                # first /start) or the backend call fails.
                lang = detect_language(from_user.language_code)
                try:
                    from services import api

                    user_db = await api.get_user(telegram_id)
                except Exception as exc:
                    logger.warning("i18n: get_user failed (%s)", type(exc).__name__)
                    user_db = None
                if user_db and user_db.get("language_code"):
                    lang = user_db["language_code"]
                remember_language(telegram_id, lang)

        data["t"] = get_translations(lang)
        data["lang"] = lang
        return await handler(event, data)
