"""Telegram transport with one bounded retry for duplicate-safe calls."""

import asyncio
import logging

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError

logger = logging.getLogger("bot.telegram")

RETRY_DELAY_SECONDS = 0.5

# Only create/send notifications are retried. A duplicated reminder or screen
# is harmless, while repeating GetUpdates, an edit, a deletion, a callback
# answer, invoice creation or a one-shot Telegram action is not.
DUPLICATE_SAFE_METHODS = frozenset({
    "sendMessage",
    "sendPhoto",
    "sendDocument",
    "sendVideo",
    "sendAnimation",
    "sendAudio",
    "sendVoice",
    "sendVideoNote",
    "sendSticker",
    "sendLocation",
    "sendVenue",
    "sendContact",
    "sendPoll",
    "sendDice",
    "sendChatAction",
})


def _error_kind(exc: BaseException) -> str:
    cause = exc.__cause__
    return type(cause).__name__ if cause is not None else type(exc).__name__


def mark_logged(exc: BaseException) -> None:
    try:
        setattr(exc, "_ttxvpn_telegram_logged", True)
    except Exception:
        pass


def already_logged(exc: BaseException) -> bool:
    return bool(getattr(exc, "_ttxvpn_telegram_logged", False))


class ResilientTelegramSession(AiohttpSession):
    """Retry one transport failure before giving up on a safe notification."""

    async def make_request(self, bot, method, timeout: int | None = None):
        api_method = method.__api_method__
        if api_method == "getUpdates":
            # Polling owns its retry, backoff and throttled diagnostics.
            return await super().make_request(bot, method, timeout)
        if api_method not in DUPLICATE_SAFE_METHODS:
            try:
                return await super().make_request(bot, method, timeout)
            except TelegramNetworkError as exc:
                logger.warning(
                    "Telegram delivery failed: method=%s error=%s",
                    api_method,
                    _error_kind(exc),
                )
                mark_logged(exc)
                raise

        try:
            return await super().make_request(bot, method, timeout)
        except TelegramNetworkError as exc:
            logger.info(
                "Telegram transport retry: method=%s error=%s",
                api_method,
                _error_kind(exc),
            )
            await asyncio.sleep(RETRY_DELAY_SECONDS)
            try:
                return await super().make_request(bot, method, timeout)
            except TelegramNetworkError as final:
                logger.warning(
                    "Telegram delivery failed after retry: method=%s error=%s",
                    api_method,
                    _error_kind(final),
                )
                mark_logged(final)
                raise
