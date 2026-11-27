from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import TelegramObject


class PrivateChatMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        chat = getattr(event, "chat", None)
        if chat is None:
            message = getattr(event, "message", None)
            chat = getattr(message, "chat", None)

        user = getattr(event, "from_user", None)
        if (
            chat is not None
            and user is not None
            and chat.type == ChatType.PRIVATE
            and chat.id == user.id
        ):
            return await handler(event, data)

        # A successful Stars charge must reach its settlement handler even if
        # Telegram delivers a receipt for an invoice created before group use
        # was disabled. The handler activates it without replying in that chat.
        if getattr(event, "successful_payment", None) is not None:
            return await handler(event, data)

        if hasattr(event, "message"):
            await event.answer()
        return None
