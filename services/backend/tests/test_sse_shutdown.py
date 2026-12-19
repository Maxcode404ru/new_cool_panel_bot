import asyncio
import signal

import asyncpg
import pytest

from app.services import sse
from app.services.readiness import ReadinessState, install_drain_signal_handlers, readiness


@pytest.fixture(autouse=True)
def _reset_stream_state():
    sse._closing = False
    yield
    sse._closing = False
    readiness._draining = False
    readiness._drain_started_at = None


def _collect(stream):
    async def _run():
        return [frame async for frame in stream]

    return asyncio.wait_for(_run(), timeout=5)


# ─── Stream generator ────────────────────────────────────────────────────────


async def test_open_stream_ends_when_shutdown_starts():
    queue = sse.subscribe_user(501)
    stream = sse.event_stream(queue, lambda: sse.unsubscribe_user(501, queue))

    assert await anext(stream) == sse.format_event("connected", {})
    sse.publish_to_user(501, "notification", {"id": 1})
    assert await anext(stream) == sse.format_event("notification", {"id": 1})

    sse.close_streams()

    assert await _collect(stream) == []
    assert 501 not in sse._user_subscribers


async def test_every_stream_scope_is_closed():
    user_queue = sse.subscribe_user(502)
    admin_queue = sse.subscribe_admin()
    migration_queue = sse.subscribe_migration(77)
    streams = [
        sse.event_stream(user_queue, lambda: sse.unsubscribe_user(502, user_queue)),
        sse.event_stream(admin_queue, lambda: sse.unsubscribe_admin(admin_queue)),
        sse.event_stream(migration_queue, lambda: sse.unsubscribe_migration(77, migration_queue)),
    ]
    for stream in streams:
        await anext(stream)

    sse.close_streams()

    for stream in streams:
        assert await _collect(stream) == []
    assert admin_queue not in sse._admin_subscribers
    assert 502 not in sse._user_subscribers
    assert 77 not in sse._migration_subscribers


async def test_stream_with_a_full_queue_still_closes():
    queue = sse.subscribe_admin()
    stream = sse.event_stream(queue, lambda: sse.unsubscribe_admin(queue))
    await anext(stream)
    for index in range(queue.maxsize):
        sse.publish_to_admins("ticket_message", {"id": index})
    assert queue.full()

    sse.close_streams()

    assert await _collect(stream) == []
    assert queue not in sse._admin_subscribers


async def test_stream_opened_during_shutdown_ends_after_the_connected_frame():
    sse.close_streams()
    queue = sse.subscribe_admin()

    frames = await _collect(sse.event_stream(queue, lambda: sse.unsubscribe_admin(queue)))

    assert frames == [sse.format_event("connected", {})]
    assert queue not in sse._admin_subscribers


async def test_idle_stream_sends_keep_alive(monkeypatch):
    monkeypatch.setattr(sse, "KEEPALIVE_SECONDS", 0.01)
    queue = sse.subscribe_admin()
    stream = sse.event_stream(queue, lambda: sse.unsubscribe_admin(queue))
    await anext(stream)

    assert await asyncio.wait_for(anext(stream), timeout=5) == ": keep-alive\n\n"
    await stream.aclose()
    assert queue not in sse._admin_subscribers


async def test_start_accepts_streams_again_after_a_shutdown(monkeypatch):
    async def _idle_listener(stop):
        await stop.wait()

    monkeypatch.setattr(sse, "_listen_loop", _idle_listener)
    sse.close_streams()
    await sse.start()
    try:
        assert sse._closing is False
    finally:
        await sse.stop()


async def test_postgres_sse_resubscribes_after_connection_loss():
    async def wait_for_connection(previous=None):
        while True:
            connection = sse._listener_connection
            if connection is not None and connection is not previous:
                return connection
            await asyncio.sleep(0.01)

    queue = sse.subscribe_user(505)
    publisher = await asyncpg.connect(sse._dsn())
    await sse.start()
    try:
        first = await asyncio.wait_for(wait_for_connection(), timeout=5)
        first.terminate()
        await asyncio.wait_for(wait_for_connection(first), timeout=5)

        await publisher.execute(
            "SELECT pg_notify($1, $2)", sse._NOTIFY_CHANNEL,
            '{"origin":"other-worker","scope":"user","key":505,"event":"notification","data":{"id":9}}',
        )
        assert await asyncio.wait_for(queue.get(), timeout=5) == sse.format_event("notification", {"id": 9})
    finally:
        await sse.stop()
        await publisher.close()
        sse.unsubscribe_user(505, queue)


# ─── HTTP response ───────────────────────────────────────────────────────────


async def test_http_stream_completes_normally_when_shutdown_starts(client):
    from app.api import deps
    from app.main import app

    app.dependency_overrides[deps.require_admin_sse] = lambda: {"user_id": 1}
    try:
        request = asyncio.create_task(client.get("/api/admin/support/stream"))
        for _ in range(500):
            if sse._admin_subscribers:
                break
            await asyncio.sleep(0.01)
        assert sse._admin_subscribers, "the stream did not subscribe"

        sse.close_streams()
        response = await asyncio.wait_for(request, timeout=5)
    finally:
        app.dependency_overrides.pop(deps.require_admin_sse, None)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == sse.format_event("connected", {})
    assert sse._admin_subscribers == []


# ─── Drain trigger ───────────────────────────────────────────────────────────


def test_drain_callbacks_run_once_and_a_failure_does_not_stop_the_rest():
    state = ReadinessState()
    calls = []

    def _failing():
        calls.append("failing")
        raise RuntimeError("boom")

    state.add_drain_callback(_failing)
    state.add_drain_callback(lambda: calls.append("next"))
    state.add_drain_callback(_failing)

    state.begin_drain()
    state.begin_drain()

    assert calls == ["failing", "next"]


async def test_signal_handler_closes_streams_on_the_event_loop():
    original = signal.getsignal(signal.SIGTERM)
    previous_calls = []
    readiness.add_drain_callback(sse.close_streams)
    signal.signal(signal.SIGTERM, lambda signum, frame: previous_calls.append(signum))
    queue = sse.subscribe_admin()
    stream = sse.event_stream(queue, lambda: sse.unsubscribe_admin(queue))
    await anext(stream)
    try:
        install_drain_signal_handlers()
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

        assert previous_calls == [signal.SIGTERM]
        assert await _collect(stream) == []
        assert readiness.draining is True
    finally:
        signal.signal(signal.SIGTERM, original)
        readiness._drain_callbacks.remove(sse.close_streams)


# ─── Per-user stream limit ───────────────────────────────────────────────────


async def test_user_stream_limit_closes_the_oldest_stream():
    queues = [sse.subscribe_user(503) for _ in range(sse.USER_STREAM_LIMIT)]
    streams = [
        sse.event_stream(queue, lambda queue=queue: sse.unsubscribe_user(503, queue))
        for queue in queues
    ]
    for stream in streams:
        await anext(stream)

    newest = sse.subscribe_user(503)

    assert await _collect(streams[0]) == []
    assert sse._user_subscribers[503] == [*queues[1:], newest]
    sse.publish_to_user(503, "notification", {"id": 2})
    for queue in [*queues[1:], newest]:
        assert queue.get_nowait() == sse.format_event("notification", {"id": 2})
    other = sse.subscribe_user(504)
    assert sse._user_subscribers[504] == [other]

    for stream in streams[1:]:
        await stream.aclose()
    sse.unsubscribe_user(503, newest)
    sse.unsubscribe_user(504, other)
    assert 503 not in sse._user_subscribers
