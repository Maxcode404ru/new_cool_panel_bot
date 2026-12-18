import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import ServiceHeartbeat
from app.services import notify

logger = logging.getLogger(__name__)

SERVICE = "bot"
ALERT_DEDUPE_KEY = "bot_heartbeat"
BACKEND_READINESS_URL = "http://backend:8080/api/health/ready"
BACKEND_PROBE_TIMEOUT_SECONDS = 3.0
STARTUP_GRACE_SECONDS = 300
BACKEND_RECOVERY_GRACE_SECONDS = 300
ALERT_RETRY_SECONDS = 300


@dataclass
class MonitorState:
    started_at: datetime | None = None
    backend_down_at: datetime | None = None
    backend_unready_since: datetime | None = None
    backend_up_since: datetime | None = None
    backend_was_ready: bool = False
    alerted_at: datetime | None = None
    recovery_pending: bool = False
    last_attempt_at: datetime | None = None


_state = MonitorState()


def reset_state() -> None:
    _state.started_at = None
    _state.backend_down_at = None
    _state.backend_unready_since = None
    _state.backend_up_since = None
    _state.backend_was_ready = False
    _state.alerted_at = None
    _state.recovery_pending = False
    _state.last_attempt_at = None


def _threshold_seconds() -> int:
    return max(1, settings.bot_heartbeat_interval_seconds) * 3


def _startup_grace_seconds() -> int:
    return max(STARTUP_GRACE_SECONDS, _threshold_seconds())


def _format_time(value: datetime | None) -> str:
    if value is None:
        return "нет данных"
    try:
        zone = ZoneInfo(settings.notify_timezone)
    except Exception:
        zone = timezone.utc
    return value.astimezone(zone).strftime("%H:%M:%S %d.%m.%Y")


def _age_seconds(now: datetime, last_seen_at: datetime | None) -> float | None:
    if last_seen_at is None:
        return None
    return max(0.0, (now - last_seen_at).total_seconds())


def _is_stale(now: datetime, last_seen_at: datetime | None) -> bool:
    age = _age_seconds(now, last_seen_at)
    return age is None or age > _threshold_seconds()


def _alert_text(
    now: datetime, last_seen_at: datetime | None, *, backend_pending: bool = False
) -> str:
    age = _age_seconds(now, last_seen_at)
    if age is None:
        detail = "Backend ещё не получал heartbeat от бота."
    else:
        detail = f"Последний heartbeat: {_format_time(last_seen_at)} ({int(age)} с назад)."
    status = (
        "Backend запущен, но ещё не получил первый heartbeat от бота."
        if backend_pending
        else "Backend работает, но heartbeat от бота не обновляется."
    )
    return (
        "🛑 <b>Бот не выходит на связь</b>\n\n"
        f"{status}\n"
        f"{detail}\n"
        f"Интервал heartbeat: {settings.bot_heartbeat_interval_seconds} с; "
        f"порог: {_threshold_seconds()} с.\n\n"
        "Проверьте контейнер бота, DNS/сеть и логи.\n\n"
        f"🕐 {_format_time(now)}"
    )


def _recovery_text(now: datetime, last_seen_at: datetime | None) -> str:
    return (
        "✅ <b>Бот снова на связи</b>\n\n"
        f"Последний heartbeat: {_format_time(last_seen_at)}\n"
        f"Интервал heartbeat: {settings.bot_heartbeat_interval_seconds} с.\n\n"
        f"🕐 {_format_time(now)}"
    )


async def read_last_seen_at() -> datetime | None:
    async with AsyncSessionFactory() as db:
        return await db.scalar(
            select(ServiceHeartbeat.last_seen_at).where(ServiceHeartbeat.service == SERVICE)
        )


async def backend_readiness() -> tuple[bool, str | None]:
    try:
        async with httpx.AsyncClient(timeout=BACKEND_PROBE_TIMEOUT_SECONDS) as client:
            response = await client.get(BACKEND_READINESS_URL)
            payload = response.json()
            if not isinstance(payload, dict):
                return False, None
            reason = payload.get("reason")
            ready = response.status_code == 200 and payload.get("status") == "ready"
            return ready, reason if isinstance(reason, str) else None
    except Exception:
        return False, None


async def backend_is_ready() -> bool:
    ready, _ = await backend_readiness()
    return ready


async def monitor_once(
    *,
    now: datetime,
    last_seen_at: datetime | None,
    backend_ready: bool,
    backend_pending: bool = False,
    state: MonitorState = _state,
) -> None:
    if state.started_at is None:
        state.started_at = now
    if backend_ready:
        if state.backend_down_at is not None:
            state.backend_up_since = now
            state.backend_down_at = None
        state.backend_unready_since = None
        state.backend_was_ready = True
    else:
        state.backend_down_at = now
        state.backend_up_since = None
        if state.backend_unready_since is None:
            state.backend_unready_since = (
                now if state.backend_was_ready else state.started_at
            )

    if _is_stale(now, last_seen_at):
        if not backend_ready and not backend_pending:
            return
        if state.backend_up_since is not None and (
            now - state.backend_up_since < timedelta(seconds=BACKEND_RECOVERY_GRACE_SECONDS)
        ):
            return
        if backend_pending and state.backend_unready_since is not None and (
            now - state.backend_unready_since < timedelta(seconds=_startup_grace_seconds())
        ):
            return
        if state.recovery_pending:
            state.alerted_at = None
            state.recovery_pending = False
            state.last_attempt_at = None
        if state.alerted_at is not None:
            return
        if now - state.started_at < timedelta(seconds=_startup_grace_seconds()):
            return
        if state.last_attempt_at is not None and (
            now - state.last_attempt_at < timedelta(seconds=ALERT_RETRY_SECONDS)
        ):
            return
        state.last_attempt_at = now
        if not await notify.send_critical_alert(
            _alert_text(now, last_seen_at, backend_pending=backend_pending),
            dedupe_key=ALERT_DEDUPE_KEY,
        ):
            logger.warning("Bot heartbeat alert delivery failed; retrying later")
            return
        state.alerted_at = now
        state.last_attempt_at = None
        logger.warning(
            "Bot heartbeat monitor: bot is offline; last_seen_at=%s",
            last_seen_at.isoformat() if last_seen_at else "never",
        )
        return

    if state.alerted_at is None:
        if state.last_attempt_at is not None:
            await notify.discard_critical_alert(ALERT_DEDUPE_KEY)
            state.last_attempt_at = None
        return
    if not state.recovery_pending:
        state.recovery_pending = True
        state.last_attempt_at = None
    if state.last_attempt_at is not None and (
        now - state.last_attempt_at < timedelta(seconds=ALERT_RETRY_SECONDS)
    ):
        return
    state.last_attempt_at = now
    if not await notify.send_critical_alert(
        _recovery_text(now, last_seen_at),
        dedupe_key=ALERT_DEDUPE_KEY,
    ):
        logger.warning("Bot heartbeat recovery delivery failed; retrying later")
        return
    logger.info(
        "Bot heartbeat monitor: bot is back; last_seen_at=%s",
        last_seen_at.isoformat() if last_seen_at else "never",
    )
    state.alerted_at = None
    state.recovery_pending = False
    state.last_attempt_at = None


async def run_bot_heartbeat_monitor() -> None:
    now = datetime.now(timezone.utc)
    last_seen_at = await read_last_seen_at()
    backend_ready, backend_reason = await backend_readiness()
    await monitor_once(
        now=now,
        last_seen_at=last_seen_at,
        backend_ready=backend_ready,
        backend_pending=backend_reason == "bot_heartbeat_pending",
    )
