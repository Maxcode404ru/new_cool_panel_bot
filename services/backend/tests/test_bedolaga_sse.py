import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.responses import StreamingResponse
from starlette.requests import Request

from app.api import deps
from app.api.v1 import me_notifications
from app.api.v1 import admin_migrations
from app.models import MigrationItem, MigrationSession
from app.services import sse
from tests.test_bedolaga_runner import _make_plan, _make_session, _patch_remnawave_create, _patch_remnawave_find_by_username, _subscription_snapshot


class _FakeSessionContext:
    def __init__(self):
        self.session = SimpleNamespace(rollback_called=False)
        self.exited = False

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, traceback):
        self.exited = True


class _FakeSessionFactory:
    def __init__(self):
        self.context = _FakeSessionContext()

    def __call__(self):
        return self.context


async def test_notification_stream_releases_db_before_opening_stream(monkeypatch):
    factory = _FakeSessionFactory()

    async def fake_get_session_user(session_db, session):
        assert session_db is factory.context.session
        assert session == {"user_id": 42}
        return SimpleNamespace(id=9001)

    async def fake_rollback():
        factory.context.session.rollback_called = True

    factory.context.session.rollback = fake_rollback
    monkeypatch.setattr(me_notifications, "AsyncSessionFactory", factory)
    monkeypatch.setattr(me_notifications, "_get_session_user", fake_get_session_user)
    queue = asyncio.Queue()
    monkeypatch.setattr(me_notifications.sse, "subscribe_user", lambda user_id: queue)

    response = await me_notifications.stream_me_notifications({"user_id": 42})

    assert isinstance(response, StreamingResponse)
    assert factory.context.session.rollback_called is True
    assert factory.context.exited is True


async def test_admin_sse_authorization_releases_db_before_opening_stream(monkeypatch):
    factory = _FakeSessionFactory()

    async def fake_resolve_session_user(db, session):
        assert db is factory.context.session
        assert session == {"user_id": 42}
        return SimpleNamespace(telegram_id=700000042)

    monkeypatch.setattr(deps, "AsyncSessionFactory", factory)
    monkeypatch.setattr(deps, "resolve_session_user", fake_resolve_session_user)
    monkeypatch.setattr(
        deps.telegram_auth,
        "is_admin_telegram_id",
        lambda telegram_id: telegram_id == 700000042,
    )

    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/admin/support/stream",
        "headers": [],
        "query_string": b"",
        "scheme": "http",
        "server": ("testserver", 80),
    })
    assert await deps.require_admin_sse(request, {"user_id": 42}) == {"user_id": 42}
    assert factory.context.exited is True


def test_connected_event_wire_shape():
    assert sse.format_event("connected", {}) == 'event: connected\ndata: {}\n\n'


def test_migration_session_isolation_events_do_not_cross():
    queue_a = sse.subscribe_migration(1001)
    queue_b = sse.subscribe_migration(1002)
    try:
        sse.publish_migration(1001, "progress", {"processed": 1})
        assert queue_a.qsize() == 1
        assert queue_b.qsize() == 0
    finally:
        sse.unsubscribe_migration(1001, queue_a)
        sse.unsubscribe_migration(1002, queue_b)


def test_reconnect_gets_no_replay_relies_on_rest_state():
    sse.publish_migration(2001, "progress", {"processed": 5})
    queue = sse.subscribe_migration(2001)
    try:
        assert queue.qsize() == 0
    finally:
        sse.unsubscribe_migration(2001, queue)


def test_unsubscribe_removes_the_queue_from_the_registry():
    queue = sse.subscribe_migration(3001)
    sse.unsubscribe_migration(3001, queue)
    sse.publish_migration(3001, "progress", {"processed": 1})
    assert queue.qsize() == 0


async def test_progress_event_shape_has_expected_keys_and_no_secrets(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    captured = []
    monkeypatch.setattr(
        "app.services.sse.publish_migration",
        lambda session_id, event, data: captured.append((session_id, event, data)),
    )

    plan = await _make_plan(db)
    session = await _make_session(db, config={"tariff_mapping": {"10": {"plan_id": plan.id}}})
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={
            "telegram_id": 900400001, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": _subscription_snapshot(tariff_id=10),
        },
    )
    db.add(item)
    await db.commit()

    from app.services.bedolaga_migration import runner
    await runner.run_users_pass(db, session)

    progress_events = [(sid, data) for sid, event, data in captured if event == "progress"]
    assert len(progress_events) == 1
    sid, data = progress_events[0]
    assert sid == session.id
    assert set(data.keys()) == {
        "processed", "successful", "merged", "skipped", "conflicts", "failed",
        "current_source_user_id", "stage",
    }
    assert data["stage"] == "execute_users"
    assert data["current_source_user_id"] == 1
    forbidden_substrings = ("short_uuid", "shortuuid", "subscription_url", "token", "secret", "password")
    serialized_keys = " ".join(data.keys()).lower()
    assert not any(bad in serialized_keys for bad in forbidden_substrings)


async def test_status_and_completed_event_shapes_on_run_completion(db, monkeypatch):
    _patch_remnawave_create(monkeypatch)
    _patch_remnawave_find_by_username(monkeypatch, None)

    captured = []
    monkeypatch.setattr(
        "app.services.sse.publish_migration",
        lambda session_id, event, data: captured.append((session_id, event, data)),
    )

    plan = await _make_plan(db)
    session = MigrationSession(
        file_sha256="d" * 64, status="running", stage="execute_users",
        migration_started_at=datetime.now(timezone.utc),
        config={"tariff_mapping": {"10": {"plan_id": plan.id}}},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    item = MigrationItem(
        session_id=session.id, source_user_id=1, status="pending",
        snapshot={
            "telegram_id": 900400002, "google_id": None, "yandex_id": None, "discord_id": None,
            "balance_kopeks": 0, "referred_by_id": None, "email_verified_provider": None,
            "source_subscription": _subscription_snapshot(tariff_id=10),
        },
    )
    db.add(item)
    await db.commit()

    await admin_migrations._run_in_background(session.id)

    status_events = [data for sid, event, data in captured if event == "status" and sid == session.id]
    completed_events = [data for sid, event, data in captured if event == "completed" and sid == session.id]
    assert len(status_events) == 1
    assert set(status_events[0].keys()) == {"status", "stage"}
    assert status_events[0]["stage"] == "done"
    assert status_events[0]["status"] in ("completed", "completed_with_errors")

    assert len(completed_events) == 1
    assert set(completed_events[0].keys()) == {"status", "successful", "merged", "skipped", "conflicts", "failed"}
    serialized = " ".join(str(k) for k in completed_events[0].keys()).lower()
    assert "short" not in serialized and "url" not in serialized and "token" not in serialized
