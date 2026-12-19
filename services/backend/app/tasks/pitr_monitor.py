import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionFactory
from app.models import PitrStatus
from app.services import notify

logger = logging.getLogger(__name__)

MONITOR_KIND = "monitor"
REPEAT_ALERT_AFTER = timedelta(hours=6)
BACKUP_MAX_AGE = timedelta(hours=26)
FIRST_BACKUP_GRACE = timedelta(hours=2)
HEARTBEAT_MAX_AGE = timedelta(minutes=30)
ARCHIVE_STALE_MINIMUM = timedelta(minutes=10)

_STEP_LABELS = (
    ("stanza", "Инициализация репозитория"),
    ("backup", "Полная копия"),
    ("check", "Проверка архивации"),
    ("verify", "Проверка целостности"),
)


@dataclass(frozen=True)
class ArchiverState:
    archive_mode: str
    last_archived_time: datetime | None
    last_failed_time: datetime | None
    last_failed_wal: str | None


# ─── Evaluation ─────────────────────────────────────────────────────────────


def _format_time(value: datetime) -> str:
    try:
        zone = ZoneInfo(settings.notify_timezone)
    except Exception:
        zone = timezone.utc
    return value.astimezone(zone).strftime("%H:%M:%S %d.%m.%Y")


def _excerpt(message: str | None) -> str:
    lines = [line for line in (message or "").strip().splitlines() if line.strip()]
    return "\n".join(lines[-3:])[:500] or "нет подробностей"


def evaluate_pitr(
    now: datetime,
    archiver: ArchiverState,
    rows: dict[str, PitrStatus],
    archive_timeout_seconds: int,
) -> dict[str, str]:
    problems: dict[str, str] = {}

    heartbeat = rows.get("heartbeat")
    if heartbeat is None or now - heartbeat.updated_at > HEARTBEAT_MAX_AGE:
        problems["scheduler"] = (
            "Планировщик pgbackrest не отвечает больше 30 минут: полные копии и проверки не выполняются"
        )

    if archiver.archive_mode != "on":
        problems["archive_mode"] = (
            "Архивация журнала в PostgreSQL выключена: проверьте переменные PITR и перезапустите postgres"
        )
    else:
        failed_after_success = archiver.last_failed_time is not None and (
            archiver.last_archived_time is None or archiver.last_failed_time > archiver.last_archived_time
        )
        if failed_after_success:
            problems["archive_failing"] = (
                f"Журнал не отправляется в хранилище, сегмент с ошибкой: {archiver.last_failed_wal or '—'}"
            )
        stale_after = max(ARCHIVE_STALE_MINIMUM, timedelta(seconds=5 * archive_timeout_seconds))
        if archiver.last_archived_time is not None and now - archiver.last_archived_time > stale_after:
            problems["archive_stale"] = (
                f"Журнал не архивировался с {_format_time(archiver.last_archived_time)}"
            )

    backup = rows.get("backup")
    stanza = rows.get("stanza")
    if backup is None:
        if stanza is not None and stanza.finished_at is not None and now - stanza.finished_at > FIRST_BACKUP_GRACE:
            problems["backup_missing"] = "Первая полная копия так и не была создана"
    elif backup.ok and backup.finished_at is not None and now - backup.finished_at > BACKUP_MAX_AGE:
        problems["backup_stale"] = f"Нет свежей полной копии: последняя завершилась {_format_time(backup.finished_at)}"

    dropped = rows.get("queue_drop")
    if dropped is not None and dropped.finished_at is not None:
        backup_started_after_drop = (
            backup is not None
            and backup.ok
            and backup.started_at is not None
            and backup.started_at > dropped.finished_at
        )
        if not backup_started_after_drop:
            problems["wal_dropped"] = (
                f"Часть журнала выброшена из-за переполнения локальной очереди ({_excerpt(dropped.message)}): "
                "восстановление на момент после этого возможно только из новой полной копии"
            )

    for kind, label in _STEP_LABELS:
        row = rows.get(kind)
        if row is not None and not row.ok:
            problems[f"{kind}_failed"] = f"{label} завершилась ошибкой: {_excerpt(row.message)}"
    return problems


def plan_alerts(
    now: datetime, problems: dict[str, str], previous: dict[str, dict]
) -> tuple[dict[str, str], dict[str, str], dict[str, dict]]:
    active: dict[str, dict] = {}
    due: dict[str, str] = {}
    for rule, message in problems.items():
        entry = dict(previous.get(rule) or {"since": now.isoformat()})
        entry["message"] = message
        last_sent = entry.get("last_sent")
        if last_sent is None or now - datetime.fromisoformat(last_sent) >= REPEAT_ALERT_AFTER:
            due[rule] = message
        active[rule] = entry
    resolved = {
        rule: entry.get("message", rule)
        for rule, entry in previous.items()
        if rule not in problems and entry.get("last_sent")
    }
    return due, resolved, active


def format_problem_alert(due: dict[str, str]) -> str:
    items = "\n".join(f"• {html.escape(message)}" for message in due.values())
    return f"🛑 <b>Бэкапы PITR: проблема</b>\n\n{items}\n\n🕐 {_format_time(datetime.now(timezone.utc))}"


def format_resolved_alert(resolved: dict[str, str]) -> str:
    items = "\n".join(f"• {html.escape(message)}" for message in resolved.values())
    return f"✅ <b>Бэкапы PITR: восстановлено</b>\n\n{items}\n\n🕐 {_format_time(datetime.now(timezone.utc))}"


# ─── Run ────────────────────────────────────────────────────────────────────


async def read_archiver_state(db: AsyncSession) -> ArchiverState:
    row = (
        await db.execute(
            text(
                "SELECT current_setting('archive_mode') AS archive_mode, last_archived_time, "
                "last_failed_time, last_failed_wal FROM pg_stat_archiver"
            )
        )
    ).one()
    return ArchiverState(
        archive_mode=row.archive_mode,
        last_archived_time=row.last_archived_time,
        last_failed_time=row.last_failed_time,
        last_failed_wal=row.last_failed_wal,
    )


async def monitor_once(db: AsyncSession, now: datetime) -> None:
    archiver = await read_archiver_state(db)
    rows = {row.kind: row for row in (await db.execute(select(PitrStatus))).scalars()}
    problems = evaluate_pitr(now, archiver, rows, settings.pitr_archive_timeout_seconds)
    state = rows.get(MONITOR_KIND)
    previous = dict((state.details or {}).get("active", {})) if state is not None else {}
    await db.commit()

    due, resolved, active = plan_alerts(now, problems, previous)
    if due and await notify.send_critical_alert(format_problem_alert(due)):
        for rule in due:
            active[rule]["last_sent"] = now.isoformat()
    if resolved:
        await notify.send_critical_alert(format_resolved_alert(resolved))

    statement = pg_insert(PitrStatus).values(
        kind=MONITOR_KIND,
        ok=not problems,
        finished_at=now,
        details={"active": active},
        updated_at=now,
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[PitrStatus.kind],
            set_={
                "ok": statement.excluded.ok,
                "finished_at": statement.excluded.finished_at,
                "details": statement.excluded.details,
                "updated_at": statement.excluded.updated_at,
            },
        )
    )
    await db.commit()
    if problems:
        logger.warning("PITR monitor: %d active problem(s): %s", len(problems), ", ".join(sorted(problems)))


async def run_pitr_monitor() -> None:
    if not settings.pitr_enabled:
        return
    async with AsyncSessionFactory() as db:
        try:
            await monitor_once(db, datetime.now(timezone.utc))
        except Exception:
            await db.rollback()
            logger.exception("PITR monitor tick failed")
