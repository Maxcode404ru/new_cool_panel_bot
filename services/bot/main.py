import asyncio
import logging
import time
from collections.abc import AsyncGenerator

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramConflictError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.filters import ExceptionTypeFilter
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import GetUpdates
from aiogram.types import ErrorEvent, Update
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
)
from handlers.payment import stars as stars_payment
from middlewares.bot_unblock import BotUnblockMiddleware
from middlewares.i18n import I18nMiddleware
from middlewares.private_chat import PrivateChatMiddleware
from middlewares.throttling import ThrottlingMiddleware
from services import api, backend_health, runtime_config, stars_receipts
from services.telegram_session import ResilientTelegramSession, already_logged
from utils.error_log import error_reporter
from utils.logging_format import (
    BackendFailureDedupeFilter,
    SafeExceptionFilter,
    UtcFormatter,
)
from version import __version__

_stream_handler = logging.StreamHandler()
_stream_handler.setFormatter(
    UtcFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
)
_stream_handler.addFilter(BackendFailureDedupeFilter())
_stream_handler.addFilter(SafeExceptionFilter())
logger = logging.getLogger(__name__)
_polling_logger = logging.getLogger("bot.polling")

_VERSION_REPORT_INTERVAL_SECONDS = 60 * 60
_PUBLIC_BRANDING_REFRESH_INTERVAL_SECONDS = 60
_PUBLIC_BRANDING_REFRESH_TIMEOUT_SECONDS = 5
_RUNTIME_SETTINGS_REFRESH_INTERVAL_SECONDS = 60
_STARTUP_RETRY_WINDOW_SECONDS = 60.0
_STARTUP_RETRY_INTERVAL_SECONDS = 5.0
_STARTUP_FAILURE_BACKOFF_SECONDS = 30.0
_POLLING_MIN_DELAY_SECONDS = 1.0
_POLLING_ALERT_AFTER_SECONDS = 5 * 60.0
_POLLING_ALERT_COOLDOWN_SECONDS = 15 * 60.0
_POLLING_BACKOFF_CONFIG = BackoffConfig(
    min_delay=_POLLING_MIN_DELAY_SECONDS,
    max_delay=60.0,
    factor=2.0,
    jitter=0.0,
)


def _polling_error_label(exc: BaseException) -> str:
    """Return bounded, secret-free context for a polling exception."""
    name = type(exc).__name__
    if isinstance(exc, TelegramRetryAfter):
        delay = max(_POLLING_MIN_DELAY_SECONDS, float(exc.retry_after))
        return f"{name}(retry_after={delay:.0f}s)"
    if isinstance(exc, TelegramServerError):
        detail = str(getattr(exc, "message", "") or "").strip().replace("\n", " ")[:80]
        return f"{name}({detail})" if detail else name
    return name


async def _handle_telegram_network_error(event: ErrorEvent) -> None:
    """Keep a final delivery failure as one bounded diagnostic, not an ERROR."""
    exc = event.exception
    if already_logged(exc):
        return
    method = getattr(exc, "method", None)
    method_name = type(method).__name__ if method is not None else "unknown"
    cause = type(exc.__cause__).__name__ if exc.__cause__ is not None else "unknown"
    logger.warning(
        "Telegram delivery failed: method=%s error=%s cause=%s",
        method_name,
        type(exc).__name__,
        cause,
    )


class StartupContractError(Exception):
    """Backend contracts were unavailable or incomplete during startup."""


def _log_backend_loop_failure(operation: str, exc: BaseException) -> None:
    if api.was_backend_failure_logged(exc):
        return
    if api.is_backend_unavailable(exc):
        level = backend_health.monitor.note_failure(operation, exc)
        logger.log(level, "%s (%s)", operation, type(exc).__name__)
        return
    logger.warning("%s (%s)", operation, type(exc).__name__)


async def _load_startup_contracts() -> None:
    """Wait boundedly for branding and runtime settings, then fail closed."""
    deadline = time.monotonic() + _STARTUP_RETRY_WINDOW_SECONDS
    while True:
        branding_ready = False
        try:
            await api.get_branding_name()
        except Exception as exc:
            if not api.is_backend_unavailable(exc):
                raise
            _log_backend_loop_failure("Backend branding refresh failed", exc)
        else:
            branding_ready = True

        if branding_ready and api.get_cached_public_origin() is None:
            raise StartupContractError(
                "Backend branding did not provide a valid public_origin"
            )

        if branding_ready:
            try:
                await runtime_config.load()
            except Exception as exc:
                if not api.is_backend_unavailable(exc):
                    raise
                _log_backend_loop_failure("Backend runtime settings refresh failed", exc)
            else:
                return

        if time.monotonic() >= deadline:
            raise StartupContractError(
                "Backend did not provide required startup contracts"
            )
        await asyncio.sleep(_STARTUP_RETRY_INTERVAL_SECONDS)


async def _flush_error_reports_before_stop() -> None:
    """Best-effort delivery before a terminal polling failure exits the process."""
    try:
        delivered = await asyncio.wait_for(error_reporter.flush_once(), timeout=5)
    except Exception as exc:
        logger.info("Error report flush before polling stop failed (%s)", type(exc).__name__)
        return
    if not delivered:
        logger.info("Error report flush before polling stop was not completed")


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

        outage_started_at: float | None = None
        attempts = 0
        last_alert_at: float | None = None
        last_unexpected_alert_at: float | None = None

        def cooldown_elapsed(now: float, last_alert: float | None) -> bool:
            return (
                last_alert is None
                or now - last_alert >= _POLLING_ALERT_COOLDOWN_SECONDS
            )

        def note_transient(exc: BaseException, retry_in: float) -> None:
            nonlocal outage_started_at, attempts, last_alert_at
            now = time.monotonic()
            if outage_started_at is None:
                outage_started_at = now
            attempts += 1
            label = _polling_error_label(exc)
            _polling_logger.info(
                "Telegram polling transient failure: type=%s attempt=%d retry_in=%.1fs",
                label,
                attempts,
                retry_in,
            )
            elapsed = now - outage_started_at
            if (
                elapsed >= _POLLING_ALERT_AFTER_SECONDS
                or retry_in >= _POLLING_ALERT_AFTER_SECONDS
            ) and cooldown_elapsed(now, last_alert_at):
                _polling_logger.error(
                    "Telegram polling unavailable: elapsed=%.0fs attempts=%d last=%s "
                    "next_retry=%.1fs bot=@%s",
                    elapsed,
                    attempts,
                    label,
                    retry_in,
                    settings.bot_username,
                )
                last_alert_at = now

        def note_unexpected(exc: BaseException, retry_in: float) -> None:
            nonlocal outage_started_at, attempts, last_unexpected_alert_at
            now = time.monotonic()
            if outage_started_at is None:
                outage_started_at = now
            attempts += 1
            label = _polling_error_label(exc)
            if cooldown_elapsed(now, last_unexpected_alert_at):
                _polling_logger.error(
                    "Unexpected Telegram polling error: type=%s attempt=%d retry_in=%.1fs "
                    "bot=@%s",
                    label,
                    attempts,
                    retry_in,
                    settings.bot_username,
                    exc_info=True,
                )
                last_unexpected_alert_at = now
            else:
                _polling_logger.info(
                    "Unexpected Telegram polling error: type=%s attempt=%d retry_in=%.1fs",
                    label,
                    attempts,
                    retry_in,
                )

        def note_restored() -> None:
            nonlocal outage_started_at, attempts
            if outage_started_at is None:
                return
            _polling_logger.info(
                "Telegram polling restored after %.0fs (attempts=%d)",
                time.monotonic() - outage_started_at,
                attempts,
            )
            outage_started_at = None
            attempts = 0

        while True:
            try:
                updates = await bot(get_updates, **request_kwargs)
            except TelegramRetryAfter as exc:
                retry_in = max(_POLLING_MIN_DELAY_SECONDS, float(exc.retry_after))
                note_transient(exc, retry_in)
                await asyncio.sleep(retry_in)
                continue
            except TelegramConflictError:
                _polling_logger.critical(
                    "Another process is already polling this bot token; Telegram returned "
                    "409 Conflict, stopping this poller"
                )
                await _flush_error_reports_before_stop()
                raise
            except (TelegramNetworkError, TelegramServerError) as exc:
                retry_in = backoff.next_delay
                note_transient(exc, retry_in)
                await backoff.asleep()
                continue
            except TelegramAPIError as exc:
                _polling_logger.critical(
                    "Telegram polling stopped by a non-retryable API error (%s) bot=@%s",
                    _polling_error_label(exc),
                    settings.bot_username,
                )
                await _flush_error_reports_before_stop()
                raise
            except Exception as exc:
                retry_in = backoff.next_delay
                note_unexpected(exc, retry_in)
                await backoff.asleep()
                continue

            note_restored()
            backoff.reset()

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
            _log_backend_loop_failure("Heartbeat to backend failed", exc)
        await asyncio.sleep(runtime_config.get().heartbeat_interval_seconds)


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
            _log_backend_loop_failure("Bot version report to backend failed", exc)
        await asyncio.sleep(_VERSION_REPORT_INTERVAL_SECONDS)


async def _refresh_public_branding() -> None:
    try:
        await asyncio.wait_for(
            api.get_branding_name(),
            timeout=_PUBLIC_BRANDING_REFRESH_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        _log_backend_loop_failure("Backend branding refresh failed", exc)


async def _public_branding_refresh_loop() -> None:
    while True:
        await asyncio.sleep(_PUBLIC_BRANDING_REFRESH_INTERVAL_SECONDS)
        await _refresh_public_branding()


async def _runtime_settings_refresh_loop() -> None:
    while True:
        await asyncio.sleep(_RUNTIME_SETTINGS_REFRESH_INTERVAL_SECONDS)
        await runtime_config.refresh()


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        handlers=[_stream_handler],
        force=True,
    )
    try:
        await _load_startup_contracts()
    except StartupContractError as exc:
        logger.critical("%s; stopping before polling", str(exc))
        await api.close_session()
        await asyncio.sleep(_STARTUP_FAILURE_BACKOFF_SECONDS)
        raise SystemExit(2) from None
    except Exception as exc:
        logger.critical(
            "Backend startup contract failed (%s); stopping before polling",
            type(exc).__name__,
        )
        await api.close_session()
        await asyncio.sleep(_STARTUP_FAILURE_BACKOFF_SECONDS)
        raise SystemExit(2) from None
    bot = Bot(
        token=settings.bot_token,
        session=ResilientTelegramSession(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = ResilientDispatcher(storage=MemoryStorage())
    dp.errors.register(
        _handle_telegram_network_error,
        ExceptionTypeFilter(TelegramNetworkError),
    )

    error_reporter.start()

    dp.message.outer_middleware(PrivateChatMiddleware())
    dp.callback_query.outer_middleware(PrivateChatMiddleware())
    dp.message.middleware(BotUnblockMiddleware())
    dp.callback_query.middleware(BotUnblockMiddleware())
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
    dp.include_router(reply_menu.router)
    dp.include_router(settings_handlers.router)
    dp.include_router(payment.router)
    dp.include_router(promo.router)
    dp.include_router(support.router)
    dp.include_router(menu.router)

    asyncio.create_task(_heartbeat_loop())
    asyncio.create_task(_version_report_loop())
    branding_refresh_task = asyncio.create_task(_public_branding_refresh_loop())
    settings_refresh_task = asyncio.create_task(_runtime_settings_refresh_loop())
    stars_receipt_task = asyncio.create_task(
        stars_receipts.retry_loop(bot, stars_payment.notify_receipt_outcome)
    )
    dp.shutdown.register(error_reporter.stop)
    dp.shutdown.register(branding_refresh_task.cancel)
    dp.shutdown.register(settings_refresh_task.cancel)
    dp.shutdown.register(stars_receipt_task.cancel)
    dp.shutdown.register(bot.session.close)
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
