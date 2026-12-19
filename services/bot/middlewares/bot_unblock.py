import asyncio
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from cachetools import TTLCache

from services import api

logger = logging.getLogger(__name__)

# The backend endpoint is already a no-op write when bot_blocked_at is already
# None (the common case, checked there before touching the DB), but every
# single Telegram update still triggered a full HTTP round trip + user SELECT
# regardless. Debouncing per telegram_id avoids that for active users sending
# many updates in a row, at the cost of the admin dashboard's "bot_blocked"
# count taking up to this long to clear after a real unblock.
_DEBOUNCE_SECONDS = 600
_reported: TTLCache = TTLCache(maxsize=50_000, ttl=_DEBOUNCE_SECONDS)


class BotUnblockMiddleware(BaseMiddleware):
    """Any incoming update from a user proves the bot isn't blocked for them —
    fire-and-forget reset of bot_blocked_at on the backend so the admin
    dashboard's "bot_blocked" count updates instantly instead of waiting for
    the next daily probe (see TTXVPN_SYNC.md, "Детект блокировки бота").

    Placed first in the middleware chain so it fires even if SpamGuard/
    Throttling later decide to drop the update.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user and user.id not in _reported:
            _reported[user.id] = True
            asyncio.create_task(self._report(user.id))
        return await handler(event, data)

    @staticmethod
    async def _report(telegram_id: int) -> None:
        try:
            await api.mark_bot_unblocked(telegram_id)
        except Exception as exc:
            logger.debug("mark_bot_unblocked failed (%s)", type(exc).__name__)
