import asyncio
import logging
import signal
from contextlib import suppress

from app.config import settings
from app.database import AsyncSessionFactory, engine
from app.logging_setup import (
    LOG_DATE_FORMAT,
    LOG_FORMAT,
    configure_httpx_redaction,
    configure_scheduler_job_logging,
    install_log_context,
    setup_file_logging,
)
from app.services import http_clients, sse
from app.services.connection_budget import check_connection_budget
from app.services.error_log import error_reporter
from app.services.runtime_settings import refresh_runtime_settings
from app.services.worker_lock import close_pool, run_singleton
from app.tasks import remnawave_sync
from app.tasks.scheduler import setup_scheduler, shutdown_scheduler


logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
logger = logging.getLogger(__name__)
configure_httpx_redaction()
configure_scheduler_job_logging()
setup_file_logging(settings)
install_log_context()

RUNTIME_SETTINGS_REFRESH_SECONDS = 60


async def _startup_profile_restore() -> None:
    from app.tasks.scheduler import job_lock_name

    await run_singleton(
        job_lock_name("remnawave_startup_profile_restore"),
        remnawave_sync.run_startup_profile_restore,
    )


async def _load_runtime_settings() -> None:
    async with AsyncSessionFactory() as db:
        await refresh_runtime_settings(db)


async def _keep_runtime_settings_fresh(interval_seconds: float = RUNTIME_SETTINGS_REFRESH_SECONDS) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            async with AsyncSessionFactory() as db:
                await refresh_runtime_settings(db, import_legacy=False)
        except Exception:
            logger.exception("Scheduler could not refresh runtime settings from the database")


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            logger.debug("Could not install scheduler signal handler for %s", sig)


async def run() -> None:
    await _load_runtime_settings()
    await check_connection_budget()
    await http_clients.start()
    await sse.start()

    error_reporter.start("Scheduler")
    settings_refresh = asyncio.create_task(_keep_runtime_settings_fresh())
    profile_restore = asyncio.create_task(_startup_profile_restore())
    setup_scheduler()
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)
    logger.info("Dedicated scheduler process started")

    try:
        await stop_event.wait()
    finally:
        shutdown_scheduler()
        settings_refresh.cancel()
        profile_restore.cancel()
        with suppress(asyncio.CancelledError):
            await settings_refresh
        with suppress(asyncio.CancelledError):
            await profile_restore
        error_reporter.stop()
        await remnawave_sync.stop_recovery_probe()
        await sse.stop()
        await http_clients.close()
        await close_pool()
        await engine.dispose()
        logger.info("Dedicated scheduler process stopped")


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
