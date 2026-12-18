from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.models import ServiceHeartbeat
from app.services import notify
from app.tasks import bot_heartbeat_monitor as monitor

NOW = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _reset_monitor(monkeypatch):
    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 30)
    monitor.reset_state()
    yield
    monitor.reset_state()


@pytest.fixture
def alerts(monkeypatch):
    sent = []
    result = {"ok": True}

    async def fake_alert(text: str, *, dedupe_key: str | None = None) -> bool:
        sent.append((text, dedupe_key))
        return result["ok"]

    monkeypatch.setattr(notify, "send_critical_alert", fake_alert)
    return sent, result


def _state(started_at: datetime = NOW) -> monitor.MonitorState:
    return monitor.MonitorState(started_at=started_at)


async def test_fresh_heartbeat_does_not_alert(alerts):
    sent, _ = alerts

    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW - timedelta(seconds=10),
        backend_ready=True,
        state=_state(),
    )

    assert sent == []


async def test_stale_threshold_is_three_intervals():
    assert not monitor._is_stale(NOW, NOW - timedelta(seconds=90))
    assert monitor._is_stale(NOW, NOW - timedelta(seconds=91))


async def test_stale_heartbeat_alerts_once_after_startup_grace(alerts):
    sent, _ = alerts
    state = _state()

    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=299),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert sent == []

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=301),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )

    assert len(sent) == 1
    assert "Бот не выходит на связь" in sent[0][0]
    assert sent[0][1] == monitor.ALERT_DEDUPE_KEY


async def test_missing_heartbeat_alerts_after_startup_grace(alerts):
    sent, _ = alerts

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=None,
        backend_ready=True,
        state=_state(NOW),
    )

    assert len(sent) == 1
    assert "ещё не получал heartbeat" in sent[0][0]


async def test_pending_readiness_alerts_when_the_bot_was_already_down_at_startup(alerts):
    sent, _ = alerts
    state = _state()

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=299),
        last_seen_at=None,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )
    assert sent == []

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=None,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )

    assert len(sent) == 1
    assert "Backend запущен, но ещё не получил первый heartbeat" in sent[0][0]


async def test_pending_grace_covers_the_maximum_heartbeat_interval(alerts, monkeypatch):
    sent, _ = alerts
    monkeypatch.setattr(settings, "bot_heartbeat_interval_seconds", 300)
    state = _state()

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=899),
        last_seen_at=None,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )
    assert sent == []

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=900),
        last_seen_at=None,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )

    assert len(sent) == 1


async def test_pending_readiness_gets_a_fresh_grace_after_a_backend_restart(alerts):
    sent, _ = alerts
    state = _state(NOW - timedelta(minutes=10))

    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW,
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=1),
        last_seen_at=NOW,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=299),
        last_seen_at=NOW,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )
    assert sent == []

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=301),
        last_seen_at=NOW,
        backend_ready=False,
        backend_pending=True,
        state=state,
    )

    assert len(sent) == 1


async def test_no_alert_while_backend_is_not_alive_and_after_its_recovery(alerts):
    sent, _ = alerts
    state = _state(NOW - timedelta(seconds=301))

    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=False,
        state=state,
    )
    assert sent == []

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=1),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert sent == []
    assert state.backend_up_since == NOW + timedelta(seconds=1)

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=301),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 1


async def test_recovery_notice_is_sent_once(alerts):
    sent, _ = alerts
    state = _state()

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 1

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=310),
        last_seen_at=NOW + timedelta(seconds=310),
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=311),
        last_seen_at=NOW + timedelta(seconds=310),
        backend_ready=True,
        state=state,
    )

    assert len(sent) == 2
    assert "Бот снова на связи" in sent[1][0]


async def test_failed_alert_is_retried_after_cooldown(alerts):
    sent, result = alerts
    state = _state(NOW - timedelta(seconds=301))

    result["ok"] = False
    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=299),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 1

    result["ok"] = True
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=301),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )

    assert len(sent) == 2
    assert "Бот не выходит на связь" in sent[1][0]


async def test_failed_alert_is_discarded_when_bot_recovers(alerts, monkeypatch):
    sent, result = alerts
    discarded = []

    async def fake_discard(dedupe_key: str) -> None:
        discarded.append(dedupe_key)

    monkeypatch.setattr(notify, "discard_critical_alert", fake_discard)
    state = _state(NOW - timedelta(seconds=301))

    result["ok"] = False
    await monitor.monitor_once(
        now=NOW,
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 1
    assert state.last_attempt_at == NOW

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=10),
        last_seen_at=NOW + timedelta(seconds=10),
        backend_ready=True,
        state=state,
    )

    assert discarded == [monitor.ALERT_DEDUPE_KEY]
    assert state.last_attempt_at is None


async def test_run_probes_backend_every_time(monkeypatch):
    calls = []

    async def fake_read():
        return NOW - timedelta(minutes=5)

    async def fake_probe():
        calls.append("probe")
        return False, "draining"

    async def fake_monitor_once(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(monitor, "read_last_seen_at", fake_read)
    monkeypatch.setattr(monitor, "backend_readiness", fake_probe)
    monkeypatch.setattr(monitor, "monitor_once", fake_monitor_once)

    await monitor.run_bot_heartbeat_monitor()

    assert calls[0] == "probe"
    assert calls[1]["backend_ready"] is False
    assert calls[1]["backend_pending"] is False


async def test_run_probes_backend_when_heartbeat_is_fresh(monkeypatch):
    calls = []

    async def fake_read():
        return datetime.now(timezone.utc) - timedelta(seconds=1)

    async def fake_probe():
        calls.append("probe")
        return True, "ready"

    async def fake_monitor_once(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(monitor, "read_last_seen_at", fake_read)
    monkeypatch.setattr(monitor, "backend_readiness", fake_probe)
    monkeypatch.setattr(monitor, "monitor_once", fake_monitor_once)

    await monitor.run_bot_heartbeat_monitor()

    assert calls[0] == "probe"
    assert calls[1]["backend_ready"] is True
    assert calls[1]["backend_pending"] is False


async def test_recovery_failure_then_new_outage_alerts_again(alerts):
    sent, result = alerts
    state = _state()

    await monitor.monitor_once(
        now=NOW + timedelta(seconds=300),
        last_seen_at=NOW - timedelta(minutes=5),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 1

    result["ok"] = False
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=310),
        last_seen_at=NOW + timedelta(seconds=310),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 2
    assert state.recovery_pending is True

    result["ok"] = True
    await monitor.monitor_once(
        now=NOW + timedelta(seconds=500),
        last_seen_at=NOW + timedelta(seconds=310),
        backend_ready=True,
        state=state,
    )
    assert len(sent) == 3
    assert "Бот не выходит на связь" in sent[2][0]
    assert state.recovery_pending is False


async def test_backend_readiness_requires_ready_status(monkeypatch):
    class _Response:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    async def fake_get(_self, _url):
        return _Response(200, {"status": "ready"})

    monkeypatch.setattr(monitor.httpx.AsyncClient, "get", fake_get)
    assert await monitor.backend_is_ready() is True

    async def fake_unhealthy(_self, _url):
        return _Response(503, {"status": "unready"})

    monkeypatch.setattr(monitor.httpx.AsyncClient, "get", fake_unhealthy)
    assert await monitor.backend_is_ready() is False

    async def fake_pending(_self, _url):
        return _Response(503, {"status": "unready", "reason": "bot_heartbeat_pending"})

    monkeypatch.setattr(monitor.httpx.AsyncClient, "get", fake_pending)
    assert await monitor.backend_readiness() == (False, "bot_heartbeat_pending")


async def test_read_last_seen_at_reads_the_bot_row(db, monkeypatch):
    db.add(ServiceHeartbeat(service="bot", last_seen_at=NOW))
    await db.commit()
    monkeypatch.setattr(monitor, "AsyncSessionFactory", _session_factory_for(db))

    assert await monitor.read_last_seen_at() == NOW


def _session_factory_for(db):
    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *exc):
            return False

    def _factory():
        return _Ctx()

    return _factory
