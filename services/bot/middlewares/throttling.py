from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject
from cachetools import TTLCache

# ─── Message: 1 per second per user (silent drop) ────────────────────────────
_msg_cache: TTLCache = TTLCache(maxsize=10_000, ttl=1)

# ─── Callback: 1 per second per (user, button) — same button spam only ───────
_cb_cache: TTLCache = TTLCache(maxsize=50_000, ttl=1)


class ThrottlingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.successful_payment:
            return await handler(event, data)

        if isinstance(event, Message) and event.from_user:
            uid = event.from_user.id
            if uid in _msg_cache:
                return
            _msg_cache[uid] = True

        elif isinstance(event, CallbackQuery) and event.from_user:
            key = (event.from_user.id, event.data or "")
            if key in _cb_cache:
                await event.answer()
                return
            _cb_cache[key] = True

        return await handler(event, data)
