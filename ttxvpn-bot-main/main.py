import asyncio
import logging
from collections.abc import AsyncGenerator

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError, TelegramRetryAfter
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import GetUpdates
from aiogram.types import Update
from aiogram.utils.backoff import Backoff, BackoffConfig

from config import settings
from handlers import (
    abuse,
    community_offer,
    login,
    menu,
    payment,
    promo,
    reply_menu,
    settings as settings_handlers,
    start,
    support,
    test_panel,
)
from middlewares.bot_unblock import BotUnblockMiddleware
from middlewares.i18n import I18nMiddleware
from middlewares.private_chat import PrivateChatMiddleware
from middlewares.spam_guard import SpamGuardMiddleware
from middlewares.throttling import ThrottlingMiddleware
from services import api
from utils.error_log import error_reporter
from utils.logging_format import SafeExceptionFilter, UtcFormatter
from version import __version__

_stream_handler = logging.StreamHandler()
_stream_handler.setFormatter(
    UtcFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
)
_stream_handler.addFilter(SafeExceptionFilter())
logger = logging.getLogger(__name__)

_VERSION_REPORT_INTERVAL_SECONDS = 60 * 60
_PUBLIC_BRANDING_REFRESH_INTERVAL_SECONDS = 60
_PUBLIC_BRANDING_REFRESH_TIMEOUT_SECONDS = 5
_POLLING_MIN_DELAY_SECONDS = 1.0
_POLLING_BACKOFF_CONFIG = BackoffConfig(
    min_delay=_POLLING_MIN_DELAY_SECONDS,
    max_delay=60.0,
    factor=2.0,
    jitter=0.0,
)


class ResilientDispatcher(Dispatcher):
    @classmethod
    async def _listen_updates(
        cls,
        bot: Bot,
        polling_timeout: int = 30,
        backoff_config: BackoffConfig = _POLLING_BACKOFF_CONFIG,
        allowed_updates: list[str] | None = None,
    ) -> AsyncGenerator[Update, None]:
        backoff = Backoff(config=backoff_config)
        get_updates = GetUpdates(timeout=polling_timeout, allowed_updates=allowed_updates)
        request_kwargs = {}
        if bot.session.timeout:
            request_kwargs["request_timeout"] = int(bot.session.timeout + polling_timeout)

        failed = False
        while True:
            try:
                updates = await bot(get_updates, **request_kwargs)
            except TelegramRetryAfter as exc:
                failed = True
                delay = max(_POLLING_MIN_DELAY_SECONDS, float(exc.retry_after))
                logger.warning(
                    "Telegram GetUpdates rate limit; waiting %.1f seconds before retry",
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            except TelegramConflictError:
                logger.critical(
                    "Another process is already polling this bot token; Telegram returned "
                    "409 Conflict, stopping this poller"
                )
                raise
            except Exception as exc:
                failed = True
                logger.error("Telegram polling failed (%s)", type(exc).__name__)
                logger.warning(
                    "Retrying Telegram polling in %.1f seconds (attempt=%d)",
                    backoff.next_delay,
                    backoff.counter,
                )
                await backoff.asleep()
                continue

            if failed:
                logger.info(
                    "Telegram polling connection restored (attempts=%d)",
                    backoff.counter,
                )
                backoff.reset()
                failed = False

            for update in updates:
                yield update
                get_updates.offset = update.update_id + 1


async def _heartbeat_loop() -> None:
    """Lets backend's GET /admin/health know the bot process is alive
    (health.HealthState.bot_alive on the backend side)."""
    while True:
        try:
            await api.send_heartbeat()
        except Exception as exc:
            logger.warning("Heartbeat to backend failed (%s)", type(exc).__name__)
        await asyncio.sleep(settings.bot_heartbeat_interval_seconds)


async def _version_report_loop() -> None:
    """Report the fixed release version without making polling depend on it."""
    while True:
        try:
            result = await api.report_service_version(__version__)
            logger.info(
                "Bot version reported to backend: %s",
                result.get("current_version") or __version__,
            )
            if result.get("update_available"):
                logger.info(
                    "Backend reports a newer bot release: %s",
                    result.get("latest_release_tag") or "unknown",
                )
        except Exception as exc:
            logger.warning("Bot version report to backend failed (%s)", type(exc).__name__)
        await asyncio.sleep(_VERSION_REPORT_INTERVAL_SECONDS)


async def _refresh_public_branding() -> None:
    try:
        await asyncio.wait_for(
            api.get_branding_name(),
            timeout=_PUBLIC_BRANDING_REFRESH_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        logger.warning("Backend branding refresh failed (%s)", type(exc).__name__)


async def _public_branding_refresh_loop() -> None:
    while True:
        await asyncio.sleep(_PUBLIC_BRANDING_REFRESH_INTERVAL_SECONDS)
        await _refresh_public_branding()


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        handlers=[_stream_handler],
        force=True,
    )
    await _refresh_public_branding()
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = ResilientDispatcher(storage=MemoryStorage())

    error_reporter.start()

    dp.message.outer_middleware(PrivateChatMiddleware())
    dp.callback_query.outer_middleware(PrivateChatMiddleware())
    dp.message.middleware(BotUnblockMiddleware())
    dp.callback_query.middleware(BotUnblockMiddleware())
    dp.message.middleware(SpamGuardMiddleware())
    dp.callback_query.middleware(SpamGuardMiddleware())
    dp.message.middleware(ThrottlingMiddleware())
    dp.callback_query.middleware(ThrottlingMiddleware())
    dp.message.middleware(I18nMiddleware())
    dp.callback_query.middleware(I18nMiddleware())
    dp.pre_checkout_query.middleware(I18nMiddleware())

    dp.include_router(start.router)
    dp.include_router(community_offer.router)
    dp.include_router(abuse.router)
    # Registered before any FSM-gated routers (payment/promo have state
    # catch-alls on plain text) so /login always wins regardless of state.
    dp.include_router(login.router)
    dp.include_router(test_panel.router)
    dp.include_router(reply_menu.router)
    dp.include_router(settings_handlers.router)
    dp.include_router(payment.router)
    dp.include_router(promo.router)
    dp.include_router(support.router)
    dp.include_router(menu.router)

    asyncio.create_task(_heartbeat_loop())
    asyncio.create_task(_version_report_loop())
    branding_refresh_task = asyncio.create_task(_public_branding_refresh_loop())
    dp.shutdown.register(error_reporter.stop)
    dp.shutdown.register(branding_refresh_task.cancel)
    dp.shutdown.register(api.close_session)

    logger.info("Prisma VPN Bot started (username: @%s)", settings.bot_username)
    logger.info(
        "Telegram polling guard enabled: one active poller is required; duplicate token "
        "usage is stopped on Telegram 409 Conflict"
    )
    await dp.start_polling(
        bot,
        backoff_config=_POLLING_BACKOFF_CONFIG,
        allowed_updates=["message", "callback_query", "pre_checkout_query", "chat_member"],
    )


if __name__ == "__main__":
    asyncio.run(main())
