import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.deps import pitr_config_key_is_valid
from app.api.exceptions import ExpectedHTTPException, ProviderHTTPException
from app.api.v1.router import api_router
from app.api.v1.webhooks import router as webhooks_router
from app.config import is_placeholder, settings
from app.logging_setup import (
    LOG_DATE_FORMAT,
    LOG_FORMAT,
    configure_access_log_redaction,
    configure_httpx_redaction,
    install_log_context,
    setup_file_logging,
)
from app.database import AsyncSessionFactory, engine
from app.middleware.error_numbers import ERROR_NUMBER_HEADER, ErrorNumberMiddleware
from app.services import error_codes
from app.services import http_clients, notify, sse, telegram_auth, telegram_bots, telegram_notify
from app.services import branding
from app.services import payment_methods as payment_methods_svc
from app.services.error_log import error_reporter
from app.services.health import health
from app.services.notification_settings import (
    NotificationSettingsSnapshot,
    get_effective_notification_settings,
)
from app.services.connection_budget import check_connection_budget
from app.services.payment_checker import payment_checker
from app.services.pool_metrics import pool_metrics
from app.services import redis_client
from app.services.readiness import install_drain_signal_handlers, readiness
from app.services.runtime_settings import refresh_runtime_settings
from app.services.update_tracking import normalize_update_settings
from app.services.secret_encryption import EncryptionKeyMissing, validate_encryption_keys
from app.services.stats import get_user_stats
from app.services.worker_lock import close_pool, run_singleton
from app.middleware.forwarded_headers import ForwardedHeadersMiddleware
from app.middleware.maintenance import MaintenanceMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.models import BackupSettings

logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
logger = logging.getLogger(__name__)
configure_httpx_redaction()
configure_access_log_redaction()
setup_file_logging(settings)
install_log_context()

async def _branding_cache_loop() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            async with AsyncSessionFactory() as db:
                await branding.refresh_qr_brand_assets(db)
        except Exception as exc:
            logger.warning("Branding QR cache refresh failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        async with AsyncSessionFactory() as db:
            await refresh_runtime_settings(db)
            await branding.refresh_qr_brand_assets(db)
    except EncryptionKeyMissing as exc:
        logger.error("CONFIGURATION ERROR: runtime secret encryption is unavailable (%s)", exc)
        raise SystemExit(1) from exc

    try:
        async with AsyncSessionFactory() as db:
            await normalize_update_settings(db)
    except Exception:
        logger.exception("Update tracking settings normalization failed")

    if (
        not settings.internal_api_key
        or settings.internal_api_key.startswith("change_me")
        or is_placeholder(settings.internal_api_key)
    ):
        logger.error(
            "SECURITY ERROR: INTERNAL_API_KEY is empty or a placeholder. "
            "Set a strong random key (min 32 chars) in .env and restart.",
        )
        raise SystemExit(1)
    if len(settings.internal_api_key) < 32:
        logger.warning("SECURITY WARNING: INTERNAL_API_KEY is shorter than 32 characters; rotate it.")

    if not telegram_bots.bot_token_is_valid(settings.bot_token):
        logger.error(
            "CONFIGURATION ERROR: BOT_TOKEN is missing or a placeholder. "
            "Set the main bot token in .env and restart."
        )
        raise SystemExit(1)
    if is_placeholder(settings.owner_id) or telegram_auth.parse_owner_id(settings.owner_id) is None:
        logger.error(
            "CONFIGURATION ERROR: OWNER_ID is missing or not a numeric Telegram ID. "
            "Set the owner Telegram ID in .env and restart."
        )
        raise SystemExit(1)

    _log_pitr_configuration()

    if not telegram_auth.jwt_secret_is_valid(settings.jwt_secret):
        logger.error(
            "SECURITY ERROR: JWT_SECRET is missing, a placeholder or shorter than 32 characters. "
            "Set the same value the frontend uses in .env and restart.",
        )
        raise SystemExit(1)

    try:
        bot_configuration_problems = telegram_bots.validate_bot_configuration()
    except telegram_bots.TelegramBotConfigurationError as exc:
        logger.error("CONFIGURATION ERROR: %s. Fix .env and restart.", exc)
        raise SystemExit(1)
    for level, problem in bot_configuration_problems:
        logger.log(level, "CONFIGURATION %s: %s", logging.getLevelName(level), problem)

    try:
        validate_encryption_keys()
    except EncryptionKeyMissing as exc:
        logger.error("CONFIGURATION ERROR: encryption key validation failed (%s)", exc)
        raise SystemExit(1) from exc

    async with AsyncSessionFactory() as db:
        await run_singleton("startup_bedolaga_sweep", _sweep_interrupted_bedolaga_sessions, db)
        payment_methods_at_startup = await payment_methods_svc.list_payment_methods(db)
        notification_settings_at_startup = await get_effective_notification_settings(db)

    await check_connection_budget()
    await http_clients.start()

    if redis_client.redis_enabled():
        try:
            client = await redis_client.get_redis()
            await client.ping()
            logger.info("Redis enabled: rate-limit counters and ephemeral auth state served from Redis")
        except Exception:
            logger.warning(
                "Redis is enabled but unreachable; requests fall back to PostgreSQL counters"
            )

    health.start()
    pool_metrics.start()
    await sse.start()
    error_reporter.start()
    payment_checker.start()
    startup_tasks = [
        asyncio.create_task(run_singleton("startup_notification", _send_startup_notification)),
        asyncio.create_task(run_singleton("startup_chat_check", _check_service_chats)),
        asyncio.create_task(run_singleton("startup_referral_reconciliation", _reconcile_referral_rewards)),
    ]
    heleket_enabled = any(m.enabled for m in payment_methods_at_startup if m.provider == "heleket")
    platega_enabled = any(m.enabled for m in payment_methods_at_startup if m.provider == "platega")
    logger.info(
        "Prisma VPN backend started | heleket=%s→%s | platega=%s→%s",
        heleket_enabled,
        settings.heleket_webhook_path,
        platega_enabled,
        settings.platega_webhook_path,
    )
    _log_notification_startup_status(notification_settings_at_startup)

    readiness.add_drain_callback(sse.close_streams)
    readiness.add_drain_callback(payment_checker.begin_drain)
    install_drain_signal_handlers()
    readiness.mark_started()
    branding_cache_task = asyncio.create_task(_branding_cache_loop())

    yield

    readiness.begin_drain()
    remaining = readiness.drain_remaining(settings.shutdown_drain_seconds)
    if remaining > 0:
        logger.info("Draining for a further %.1fs before shutting down", remaining)
        await asyncio.sleep(remaining)

    branding_cache_task.cancel()
    await asyncio.gather(branding_cache_task, return_exceptions=True)
    await health.stop()
    pool_metrics.stop()
    await sse.stop()
    error_reporter.stop()
    await payment_checker.stop()
    for task in startup_tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*startup_tasks, return_exceptions=True)
    await http_clients.close()
    await close_pool()
    await engine.dispose()
    await redis_client.close_redis()


app = FastAPI(
    title="Prisma VPN — Backend",
    version=settings.app_version,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError):
    # Write-only secret fields must not be reflected in validation errors.
    if not request.url.path.startswith(("/api/admin/backups", "/api/admin/settings/updates")):
        return await request_validation_exception_handler(request, exc)
    errors = [{key: value for key, value in item.items() if key != "input"} for item in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})

@app.exception_handler(SQLAlchemyTimeoutError)
async def _pool_timeout_handler(request, exc):
    pool_metrics.record_checkout_timeout()
    logger.error(
        "Database connection pool exhausted while serving %s %s",
        request.method, request.url.path,
    )
    return JSONResponse(
        status_code=503,
        content={"detail": "service_busy"},
        headers={"Retry-After": "1", ERROR_NUMBER_HEADER: error_codes.number_for("service_busy") or "E5004"},
    )


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
    number = error_codes.number_from_detail(exc.detail)
    headers = dict(exc.headers or {})
    if number:
        headers[ERROR_NUMBER_HEADER] = number
    if exc.status_code >= 500:
        code = error_codes.code_from_detail(exc.detail)
        level = exc.log_level if isinstance(exc, ExpectedHTTPException) else logging.ERROR
        provider_detail = (
            exc.provider_detail if isinstance(exc, ProviderHTTPException) else None
        )
        message = "HTTP error response: status=%d code=%s error_number=%s path=%s"
        args: list[object] = [
            exc.status_code,
            code or "-",
            number or error_codes.number_for_status(exc.status_code),
            request.url.path,
        ]
        if provider_detail:
            message += " provider_detail=%s"
            args.append(provider_detail)
        logger.log(level, message, *args)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=headers or None,
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["*"],
    expose_headers=[ERROR_NUMBER_HEADER],
)
app.add_middleware(MaintenanceMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(ForwardedHeadersMiddleware)
app.add_middleware(ErrorNumberMiddleware)

app.include_router(api_router)

app.include_router(webhooks_router)


async def _sweep_interrupted_bedolaga_sessions(db) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models import MigrationItem, MigrationSession
    from app.models.migration import ACTIVE_LOCK_STATUSES

    result = await db.execute(select(MigrationSession).where(MigrationSession.status.in_(ACTIVE_LOCK_STATUSES)))
    sessions = result.scalars().all()
    for session in sessions:
        session.status = "stopped"
        session.stopped_at = datetime.now(timezone.utc)
        logger.warning("Bedolaga migration session %s interrupted by backend restart (was %s)", session.id, session.stage)

        items_result = await db.execute(
            select(MigrationItem).where(MigrationItem.session_id == session.id, MigrationItem.status == "running")
        )
        for item in items_result.scalars().all():
            item.status = "pending"
    if sessions:
        await db.commit()


async def _reconcile_referral_rewards() -> None:
    from app.services.user.referrals import reconcile_referral_rewards

    try:
        async with AsyncSessionFactory() as db:
            summary = await reconcile_referral_rewards(db)
        if summary["repaired"]:
            logger.info(
                "Referral reconciliation repaired %s missing rewards across %s eligible payments",
                summary["repaired"],
                summary["scanned"],
            )
    except Exception:
        logger.exception("Referral reconciliation failed during startup")


async def _send_startup_notification() -> None:
    try:
        async with AsyncSessionFactory() as db:
            stats = await get_user_stats(db)
        await notify.notify_startup(
            version=settings.app_version,
            total_users=stats["total"],
            trial_users=stats["trial"],
            active_users=stats["active"],
            banned_users=stats["banned"],
            total_balance=stats["total_balance"],
        )
    except Exception as exc:
        logger.error("Failed to send startup notification: %s", exc)


async def _check_service_chats() -> None:
    bot = telegram_bots.technical_bot()
    if bot is None:
        return
    async with AsyncSessionFactory() as db:
        snapshot = await get_effective_notification_settings(db)
        backup_policy = await db.get(BackupSettings, 1)
    targets = {
        "notification chat": snapshot.notification_chat,
        "error chat": snapshot.error_chat,
        "ticket main chat": snapshot.ticket_main_chat,
        **{f"ticket chat for {category}": chat for category, chat in snapshot.ticket_category_chats.items()},
    }
    if backup_policy and (backup_policy.telegram_notify or backup_policy.telegram_send_file):
        targets["backup target"] = backup_policy.telegram_target or settings.owner_id
    configured = {label: raw for label, raw in targets.items() if raw}
    for label in await telegram_notify.find_inaccessible_chats(bot, configured):
        logger.warning(
            "The %s bot cannot access the %s: add it to that chat with permission to post",
            bot.role,
            label,
        )


def _describe_chat(raw: str) -> str:
    if not raw:
        return "не задан"
    target = telegram_notify.parse_chat_target(raw)
    if not target:
        return f"НЕВЕРНЫЙ ФОРМАТ ({raw!r})"
    chat_id, thread_id = target
    return f"chat_id={chat_id}" + (f", topic={thread_id}" if thread_id else "")


def _log_pitr_configuration() -> None:
    if settings.pitr_enabled and not pitr_config_key_is_valid(settings.pitr_config_api_key):
        logger.warning(
            "CONFIGURATION WARNING: PITR_CONFIG_API_KEY is missing, a placeholder or shorter than 32 characters; "
            "/api/system/pitr-config is disabled and pgbackrest keeps its cached S3 settings."
        )


def _log_notification_startup_status(snapshot: NotificationSettingsSnapshot) -> None:
    logger.info(
        "Telegram service notifications | technical_bot_configured=%s | NOTIFICATION_CHAT: %s | "
        "ERROR_CHAT: %s | error_report_enabled=%s",
        telegram_bots.technical_bot() is not None,
        _describe_chat(snapshot.notification_chat),
        _describe_chat(snapshot.error_chat),
        snapshot.events["error_report"],
    )
