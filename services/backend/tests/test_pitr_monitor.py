from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.models import PitrStatus
from app.services import notify
from app.tasks import pitr_monitor
from app.tasks.pitr_monitor import ArchiverState, evaluate_pitr, plan_alerts

NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)


def _row(kind, ok=True, age=timedelta(minutes=1), message=None):
    moment = NOW - age
    return PitrStatus(
        kind=kind, ok=ok, started_at=moment, finished_at=moment,
        message=message, details={}, updated_at=moment,
    )


def _healthy_rows():
    return {
        "heartbeat": _row("heartbeat"),
        "stanza": _row("stanza", age=timedelta(days=3)),
        "backup": _row("backup", age=timedelta(hours=10)),
        "check": _row("check", age=timedelta(hours=10)),
        "verify": _row("verify", age=timedelta(hours=10)),
    }


def _archiver(**overrides):
    values = {
        "archive_mode": "on",
        "last_archived_time": NOW - timedelta(minutes=1),
        "last_failed_time": None,
        "last_failed_wal": None,
    }
    values.update(overrides)
    return ArchiverState(**values)


# ─── Rules ──────────────────────────────────────────────────────────────────


def test_a_healthy_setup_reports_no_problems():
    assert evaluate_pitr(NOW, _archiver(), _healthy_rows(), 60) == {}


def test_a_silent_scheduler_is_reported():
    rows = _healthy_rows()
    rows["heartbeat"] = _row("heartbeat", age=timedelta(minutes=31))
    assert set(evaluate_pitr(NOW, _archiver(), rows, 60)) == {"scheduler"}
    del rows["heartbeat"]
    assert "scheduler" in evaluate_pitr(NOW, _archiver(), rows, 60)


def test_archiving_turned_off_is_reported_instead_of_archive_timing():
    problems = evaluate_pitr(NOW, _archiver(archive_mode="off", last_failed_time=NOW), _healthy_rows(), 60)
    assert set(problems) == {"archive_mode"}


def test_a_failure_newer_than_the_last_success_is_reported():
    archiver = _archiver(last_failed_time=NOW, last_failed_wal="00000001000000010000005C")
    problems = evaluate_pitr(NOW, archiver, _healthy_rows(), 60)
    assert "00000001000000010000005C" in problems["archive_failing"]


def test_an_old_failure_followed_by_success_is_not_reported():
    archiver = _archiver(last_failed_time=NOW - timedelta(hours=1))
    assert evaluate_pitr(NOW, archiver, _healthy_rows(), 60) == {}


@pytest.mark.parametrize(
    ("age", "timeout", "stale"),
    [
        (timedelta(minutes=9), 60, False),
        (timedelta(minutes=11), 60, True),
        (timedelta(minutes=20), 300, False),
        (timedelta(minutes=26), 300, True),
    ],
)
def test_archiving_is_stale_after_the_larger_of_ten_minutes_and_five_timeouts(age, timeout, stale):
    problems = evaluate_pitr(NOW, _archiver(last_archived_time=NOW - age), _healthy_rows(), timeout)
    assert ("archive_stale" in problems) is stale


def test_a_missing_first_backup_waits_for_the_grace_period():
    rows = _healthy_rows()
    del rows["backup"]
    rows["stanza"] = _row("stanza", age=timedelta(hours=1))
    assert "backup_missing" not in evaluate_pitr(NOW, _archiver(), rows, 60)
    rows["stanza"] = _row("stanza", age=timedelta(hours=3))
    assert "backup_missing" in evaluate_pitr(NOW, _archiver(), rows, 60)


def test_an_old_successful_backup_is_reported():
    rows = _healthy_rows()
    rows["backup"] = _row("backup", age=timedelta(hours=27))
    assert set(evaluate_pitr(NOW, _archiver(), rows, 60)) == {"backup_stale"}


@pytest.mark.parametrize("kind", ["stanza", "backup", "check", "verify"])
def test_a_failed_scheduler_step_is_reported_with_its_last_lines(kind):
    rows = _healthy_rows()
    rows[kind] = _row(kind, ok=False, message="line 1\nline 2\nline 3\nERROR: [104]: repository unreachable")
    problems = evaluate_pitr(NOW, _archiver(), rows, 60)
    assert "repository unreachable" in problems[f"{kind}_failed"]
    assert "line 1" not in problems[f"{kind}_failed"]


def test_dropped_wal_is_reported_until_a_full_backup_starts_after_it():
    rows = _healthy_rows()
    rows["queue_drop"] = _row(
        "queue_drop", ok=False, age=timedelta(hours=1), message="dropped WAL file '0000000100000001000000A0'"
    )
    assert "0000000100000001000000A0" in evaluate_pitr(NOW, _archiver(), rows, 60)["wal_dropped"]
    rows["backup"] = _row("backup", age=timedelta(minutes=30))
    assert "wal_dropped" not in evaluate_pitr(NOW, _archiver(), rows, 60)


def test_a_failed_backup_after_dropped_wal_keeps_the_alert():
    rows = _healthy_rows()
    rows["queue_drop"] = _row("queue_drop", ok=False, age=timedelta(hours=1), message="dropped")
    rows["backup"] = _row("backup", ok=False, age=timedelta(minutes=30), message="ERROR: unreachable")
    assert "wal_dropped" in evaluate_pitr(NOW, _archiver(), rows, 60)


# ─── Alert planning ─────────────────────────────────────────────────────────


def test_a_new_problem_is_due_immediately():
    due, resolved, active = plan_alerts(NOW, {"scheduler": "down"}, {})
    assert due == {"scheduler": "down"} and resolved == {}
    assert active["scheduler"]["since"] == NOW.isoformat()


def test_an_announced_problem_repeats_only_after_six_hours():
    previous = {"scheduler": {"since": "x", "last_sent": (NOW - timedelta(hours=5)).isoformat()}}
    assert plan_alerts(NOW, {"scheduler": "down"}, previous)[0] == {}
    previous["scheduler"]["last_sent"] = (NOW - timedelta(hours=6)).isoformat()
    assert plan_alerts(NOW, {"scheduler": "down"}, previous)[0] == {"scheduler": "down"}


def test_only_announced_problems_are_reported_as_resolved():
    previous = {
        "scheduler": {"message": "down", "last_sent": NOW.isoformat()},
        "backup_stale": {"message": "old"},
    }
    _, resolved, active = plan_alerts(NOW, {}, previous)
    assert resolved == {"scheduler": "down"} and active == {}


def test_alert_text_escapes_scheduler_output():
    text = pitr_monitor.format_problem_alert({"check_failed": "ERROR <b>bad</b>"})
    assert "&lt;b&gt;bad&lt;/b&gt;" in text


# ─── Monitor run ────────────────────────────────────────────────────────────


@pytest.fixture
def alerts(monkeypatch):
    sent = []
    result = {"ok": True}

    async def fake_alert(text):
        sent.append(text)
        return result["ok"]

    monkeypatch.setattr(notify, "send_critical_alert", fake_alert)
    return sent, result


def _patch_archiver(monkeypatch, state):
    async def fake_reader(db):
        return state

    monkeypatch.setattr(pitr_monitor, "read_archiver_state", fake_reader)


async def _seed(db, rows):
    for row in rows.values():
        db.add(row)
    await db.commit()


async def test_a_problem_is_announced_once_and_then_resolved(db, monkeypatch, alerts):
    sent, _ = alerts
    rows = _healthy_rows()
    rows["heartbeat"] = _row("heartbeat", age=timedelta(hours=1))
    await _seed(db, rows)
    _patch_archiver(monkeypatch, _archiver())

    await pitr_monitor.monitor_once(db, NOW)
    await pitr_monitor.monitor_once(db, NOW + timedelta(minutes=5))
    assert len(sent) == 1 and "Планировщик" in sent[0]

    heartbeat = await db.get(PitrStatus, "heartbeat")
    heartbeat.updated_at = NOW + timedelta(minutes=9)
    await db.commit()
    _patch_archiver(monkeypatch, _archiver(last_archived_time=NOW + timedelta(minutes=9)))
    await pitr_monitor.monitor_once(db, NOW + timedelta(minutes=10))
    assert len(sent) == 2 and "восстановлено" in sent[1]

    state = await db.get(PitrStatus, pitr_monitor.MONITOR_KIND)
    await db.refresh(state)
    assert state.ok is True and state.details == {"active": {}}


async def test_an_undelivered_alert_is_retried_on_the_next_run(db, monkeypatch, alerts):
    sent, result = alerts
    rows = _healthy_rows()
    del rows["heartbeat"]
    await _seed(db, rows)
    _patch_archiver(monkeypatch, _archiver())

    result["ok"] = False
    await pitr_monitor.monitor_once(db, NOW)
    result["ok"] = True
    await pitr_monitor.monitor_once(db, NOW + timedelta(minutes=5))
    assert len(sent) == 2


async def test_the_monitor_does_nothing_while_pitr_is_disabled(monkeypatch, alerts):
    sent, _ = alerts
    monkeypatch.setattr(settings, "pitr_enabled", False)

    async def forbidden(*args, **kwargs):
        raise AssertionError("the monitor must not run while PITR is disabled")

    monkeypatch.setattr(pitr_monitor, "monitor_once", forbidden)
    await pitr_monitor.run_pitr_monitor()
    assert sent == []


async def test_the_archiver_state_is_readable_from_postgres(db):
    state = await pitr_monitor.read_archiver_state(db)
    assert state.archive_mode in {"on", "off", "always"}
