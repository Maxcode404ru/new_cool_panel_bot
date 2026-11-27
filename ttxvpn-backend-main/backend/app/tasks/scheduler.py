import logging
from datetime import datetime
from functools import partial

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import settings
from app.services.worker_lock import run_singleton

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(
    job_defaults={
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": 30,
    }
)


def _daily_time(raw: str, setting: str, default: str) -> tuple[int, int]:
    try:
        parsed = datetime.strptime(raw, "%H:%M")
    except (TypeError, ValueError):
        logger.warning("Invalid %s format; using %s", setting, default)
        parsed = datetime.strptime(default, "%H:%M")
    return parsed.hour, parsed.minute


def job_lock_name(name: str) -> str:
    return f"scheduler:{name}"


def _singleton_job(name: str, callback):
    return partial(run_singleton, job_lock_name(name), callback)


def _add_job(name: str, callback, trigger: str, **kwargs) -> None:
    scheduler.add_job(
        _singleton_job(name, callback),
        trigger,
        id=name,
        name=name,
        **kwargs,
    )


def setup_scheduler() -> None:
    from app.tasks import remnawave_sync

    if scheduler.running:
        logger.warning("Scheduler setup requested while scheduler is already running")
        return

    interval = settings.stats_sync_interval_minutes
    _add_job("remnawave_sync", remnawave_sync.run_remnawave_sync, "interval", minutes=interval)

    from app.tasks.plan_config_sync import run_plan_config_sync
    _add_job(
        "plan_config_sync", run_plan_config_sync, "interval",
        seconds=settings.plan_sync_interval_seconds,
    )
    from app.tasks.plan_icon_sync import run_plan_icon_sync
    _add_job("plan_icon_sync", run_plan_icon_sync, "interval", hours=6)
    logger.info(
        "Plan configuration sync enabled: every %d s, batch %d",
        settings.plan_sync_interval_seconds, settings.plan_sync_batch_size,
    )

    if settings.pitr_enabled:
        from app.tasks.pitr_monitor import run_pitr_monitor
        _add_job("pitr_monitor", run_pitr_monitor, "interval", minutes=5)
        logger.info("PITR monitor enabled: every 5 min")

    from app.tasks.expired_plan_removal import run_expired_plan_removal
    _add_job("expired_plan_removal", run_expired_plan_removal, "interval", hours=1)
    logger.info("Expired plan removal after 30 days without a subscription enabled: every hour")

    from app.tasks.anchored_traffic_reset import run_anchored_traffic_reset
    _add_job("anchored_traffic_reset", run_anchored_traffic_reset, "interval", hours=1)
    logger.info("Anchored billing-cycle traffic reset enabled: every hour")

    if settings.abuse_check_enabled:
        from app.tasks.subscription_abuse import run_subscription_abuse_check
        _add_job("subscription_abuse", run_subscription_abuse_check, "interval", hours=1)
        logger.info(
            "Subscription abuse check enabled: every hour, IP window %d min, refresh=%s",
            settings.abuse_ip_window_minutes, settings.abuse_refresh_ip_cache,
        )

    from app.tasks.inactive_device_cleanup import run_inactive_device_cleanup
    _add_job("inactive_device_cleanup", run_inactive_device_cleanup, "interval", hours=1)
    logger.info("Inactive device cleanup after more than 30 days enabled: every hour, active subscriptions only")

    from app.tasks.balance_hold_sweep import run_balance_hold_sweep
    _add_job("balance_hold_sweep", run_balance_hold_sweep, "interval", minutes=1)
    logger.info("Balance hold sweep enabled: every minute, freezes subscriptions of negative balances")

    from app.tasks.autopay import run_autopay_tick
    _add_job(
        "autopay_tick", run_autopay_tick, "interval",
        minutes=settings.autopay_check_interval_minutes,
    )
    logger.info("Subscription autopay enabled: every %d min", settings.autopay_check_interval_minutes)

    if settings.remnawave_node_sync_enabled:
        _add_job(
            "remnawave_node_sync", remnawave_sync.run_remnawave_node_sync, "interval",
            seconds=settings.remnawave_node_sync_interval_seconds,
        )
        logger.info(
            "Remnawave node sync enabled: every %d s",
            settings.remnawave_node_sync_interval_seconds,
        )

    if settings.database_backup_enabled:
        hour, minute = _daily_time(settings.database_backup_time, "DATABASE_BACKUP_TIME", "03:00")
        from app.tasks.database_backup import run_database_backup
        _add_job(
            "database_backup", run_database_backup, "cron",
            hour=hour,
            minute=minute,
        )
        logger.info("Database backup enabled: daily at %02d:%02d", hour, minute)

    if settings.bot_blocked_check_enabled:
        hour, minute = _daily_time(settings.bot_blocked_check_time, "BOT_BLOCKED_CHECK_TIME", "04:00")
        from app.tasks.bot_blocked_checker import run_bot_blocked_check
        _add_job(
            "bot_blocked_check", run_bot_blocked_check, "cron",
            hour=hour,
            minute=minute,
        )
        logger.info("Bot-blocked check enabled: daily at %02d:%02d", hour, minute)

    if settings.exchange_rate_sync_enabled:
        hour, minute = _daily_time(settings.exchange_rate_sync_time, "EXCHANGE_RATE_SYNC_TIME", "23:00")
        from app.tasks.exchange_rate_sync import run_exchange_rate_sync
        _add_job(
            "exchange_rate_sync", run_exchange_rate_sync, "cron",
            hour=hour,
            minute=minute,
        )
        logger.info("USD/RUB rate sync enabled: daily at %02d:%02d", hour, minute)

    if settings.archived_plan_downgrade_check_enabled:
        hour, minute = _daily_time(settings.archived_plan_downgrade_check_time, "ARCHIVED_PLAN_DOWNGRADE_CHECK_TIME", "05:00")
        from app.tasks.archived_plan_downgrade import run_archived_plan_downgrade_check
        _add_job(
            "archived_plan_downgrade_check", run_archived_plan_downgrade_check, "cron",
            hour=hour,
            minute=minute,
        )
        logger.info(
            "Archived plan downgrade check enabled: daily at %02d:%02d", hour, minute
        )

    from app.tasks.broadcast_scheduler import run_broadcast_telegram_sync, run_due_broadcasts
    _add_job("due_broadcasts", run_due_broadcasts, "interval", seconds=60)
    logger.info("Scheduled broadcast check enabled: every 60 s")
    _add_job("broadcast_telegram_sync", run_broadcast_telegram_sync, "interval", seconds=60)
    logger.info("Broadcast Telegram sync enabled: every 60 s")

    from app.tasks.ticket_notifications import run_ticket_notification_worker
    _add_job("ticket_notifications", run_ticket_notification_worker, "interval", seconds=60)
    logger.info("Support ticket notifications enabled: every 60 s")

    from app.tasks.update_tracking import run_update_tracking
    _add_job("update_tracking", run_update_tracking, "interval", minutes=10)
    logger.info("Service update tracking enabled: every 10 min")

    from app.tasks.rate_limit_cleanup import run_rate_limit_cleanup
    _add_job("rate_limit_cleanup", run_rate_limit_cleanup, "interval", minutes=15)
    logger.info("Rate-limit counter cleanup enabled: every 15 min")

    from app.tasks.ephemeral_cleanup import run_ephemeral_cleanup
    _add_job("ephemeral_cleanup", run_ephemeral_cleanup, "interval", hours=1)
    logger.info(
        "Ephemeral data cleanup enabled: every hour (expired auth state after 24 h, "
        "login rate limits and ticket deliveries after 30 days, notifications and "
        "resolved abuse alerts after 90 days)"
    )

    if settings.log_rotation_enabled:
        from app.logging_setup import parse_rotation_time
        from app.tasks.log_rotation import run_log_rotation
        rotation_at = parse_rotation_time(settings.log_rotation_time)
        _add_job(
            "log_rotation", run_log_rotation, "cron",
            hour=rotation_at.hour,
            minute=rotation_at.minute,
            timezone="UTC",
            misfire_grace_time=3600,
        )
        logger.info(
            "Log rotation enabled: daily at %02d:%02d UTC, Telegram archive delivery: %s",
            rotation_at.hour, rotation_at.minute,
            "yes" if settings.log_rotation_send_telegram and settings.log_rotation_chat_id else "no",
        )

    scheduler.start()
    logger.info("Scheduler started: Remnawave sync every %d minutes", interval)


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown()
