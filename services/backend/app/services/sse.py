import asyncio
import itertools
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable

import asyncpg

from app.config import settings

logger = logging.getLogger(__name__)

_QUEUE_MAXSIZE = 100
USER_STREAM_LIMIT = 10
KEEPALIVE_SECONDS = 15
_NOTIFY_CHANNEL = "ttxvpn_sse"
_PROCESS_ID = uuid.uuid4().hex

_user_subscribers: dict[int, list[asyncio.Queue]] = {}
_admin_subscribers: list[asyncio.Queue] = []

_listener_task: asyncio.Task | None = None
_listener_connection: asyncpg.Connection | None = None
_listener_lock = asyncio.Lock()
_listener_stop: asyncio.Event | None = None

_CLOSE_STREAM = object()
_closing = False


def _dsn() -> str:
    prefix = "postgresql+asyncpg://"
    if settings.database_url.startswith(prefix):
        return "postgresql://" + settings.database_url[len(prefix):]
    return settings.database_url


def format_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def subscribe_user(user_id: int) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
    queues = _user_subscribers.setdefault(user_id, [])
    while len(queues) >= USER_STREAM_LIMIT:
        _push_close(queues.pop(0))
    queues.append(queue)
    return queue


def unsubscribe_user(user_id: int, queue: asyncio.Queue) -> None:
    queues = _user_subscribers.get(user_id)
    if not queues:
        return
    try:
        queues.remove(queue)
    except ValueError:
        pass
    if not queues:
        _user_subscribers.pop(user_id, None)


def subscribe_admin() -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
    _admin_subscribers.append(queue)
    return queue


def unsubscribe_admin(queue: asyncio.Queue) -> None:
    try:
        _admin_subscribers.remove(queue)
    except ValueError:
        pass


def _publish(queue: asyncio.Queue, event: str, data: dict) -> None:
    try:
        queue.put_nowait(format_event(event, data))
    except asyncio.QueueFull:
        logger.warning("SSE queue full, dropping %s event", event)


def _route_local(scope: str, key: int | None, event: str, data: dict) -> None:
    if scope == "user" and key is not None:
        for queue in _user_subscribers.get(key, []):
            _publish(queue, event, data)
    elif scope == "admin":
        for queue in _admin_subscribers:
            _publish(queue, event, data)
    elif scope == "migration" and key is not None:
        for queue in _migration_subscribers.get(key, []):
            _publish(queue, event, data)


def _notify_payload(scope: str, key: int | None, event: str, data: dict) -> str:
    return json.dumps(
        {"origin": _PROCESS_ID, "scope": scope, "key": key, "event": event, "data": data},
        separators=(",", ":"),
    )


NOTIFY_PAYLOAD_LIMIT_BYTES = 8000


def payload_too_large(payload: str) -> bool:
    return len(payload.encode("utf-8")) >= NOTIFY_PAYLOAD_LIMIT_BYTES


async def _publish_remote(payload: str) -> None:
    if payload_too_large(payload):
        logger.error(
            "Cross-worker SSE event dropped: payload is %d bytes, above PostgreSQL's "
            "NOTIFY limit of %d. Subscribers on other workers will not receive it; "
            "send an identifier and let the client refetch the REST resource instead "
            "of putting the whole object on the channel.",
            len(payload.encode("utf-8")), NOTIFY_PAYLOAD_LIMIT_BYTES,
        )
        return
    async with _listener_lock:
        connection = _listener_connection
        if connection is None or connection.is_closed():
            return
        try:
            await connection.execute("SELECT pg_notify($1, $2)", _NOTIFY_CHANNEL, payload)
        except Exception:
            logger.warning("Failed to publish cross-worker SSE event", exc_info=True)


def _publish_cross_worker(scope: str, key: int | None, event: str, data: dict) -> None:
    if _listener_connection is None or _listener_connection.is_closed():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.create_task(_publish_remote(_notify_payload(scope, key, event, data)))


def _on_notification(_connection, _pid: int, _channel: str, payload: str) -> None:
    try:
        message = json.loads(payload)
        if message.get("origin") == _PROCESS_ID:
            return
        scope = message["scope"]
        key = message.get("key")
        event = message["event"]
        data = message["data"]
        if scope not in {"user", "admin", "migration"} or not isinstance(data, dict):
            raise ValueError("invalid SSE notification envelope")
        _route_local(scope, key, event, data)
    except Exception:
        logger.warning("Ignored malformed cross-worker SSE notification", exc_info=True)


async def _listen_loop(stop: asyncio.Event) -> None:
    global _listener_connection
    while not stop.is_set():
        connection: asyncpg.Connection | None = None
        try:
            disconnected = asyncio.Event()
            connection = await asyncpg.connect(_dsn())
            connection.add_termination_listener(lambda _, event=disconnected: event.set())
            await connection.add_listener(_NOTIFY_CHANNEL, _on_notification)
            async with _listener_lock:
                _listener_connection = connection
            logger.info("Cross-worker SSE listener connected")
            await disconnected.wait()
            if not stop.is_set():
                logger.warning("Cross-worker SSE connection closed; retrying")
        except asyncio.CancelledError:
            raise
        except Exception:
            if not stop.is_set():
                logger.warning("Cross-worker SSE listener disconnected; retrying", exc_info=True)
        finally:
            async with _listener_lock:
                if _listener_connection is connection:
                    _listener_connection = None
            if connection is not None and not connection.is_closed():
                try:
                    await connection.close()
                except Exception:
                    logger.debug("Failed to close SSE listener connection", exc_info=True)
        if not stop.is_set():
            await asyncio.sleep(1)


async def start() -> None:
    global _listener_task, _listener_stop, _closing
    _closing = False
    if _listener_task is not None and not _listener_task.done():
        return
    _listener_stop = asyncio.Event()
    _listener_task = asyncio.create_task(_listen_loop(_listener_stop))


async def stop() -> None:
    global _listener_task, _listener_stop, _listener_connection
    if _listener_stop is not None:
        _listener_stop.set()
    if _listener_task is not None:
        _listener_task.cancel()
        await asyncio.gather(_listener_task, return_exceptions=True)
    async with _listener_lock:
        connection = _listener_connection
        _listener_connection = None
    if connection is not None:
        await connection.close()
    _listener_task = None
    _listener_stop = None


def publish_to_user(user_id: int, event: str, data: dict) -> None:
    _route_local("user", user_id, event, data)
    _publish_cross_worker("user", user_id, event, data)


def publish_to_admins(event: str, data: dict) -> None:
    _route_local("admin", None, event, data)
    _publish_cross_worker("admin", None, event, data)


_migration_subscribers: dict[int, list[asyncio.Queue]] = {}


def subscribe_migration(session_id: int) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
    _migration_subscribers.setdefault(session_id, []).append(queue)
    return queue


def unsubscribe_migration(session_id: int, queue: asyncio.Queue) -> None:
    queues = _migration_subscribers.get(session_id)
    if not queues:
        return
    try:
        queues.remove(queue)
    except ValueError:
        pass
    if not queues:
        _migration_subscribers.pop(session_id, None)


def publish_migration(session_id: int, event: str, data: dict) -> None:
    _route_local("migration", session_id, event, data)
    _publish_cross_worker("migration", session_id, event, data)


# ─── Stream lifecycle ────────────────────────────────────────────────────────


async def event_stream(queue: asyncio.Queue, on_close: Callable[[], None]) -> AsyncIterator[str]:
    try:
        yield format_event("connected", {})
        while not _closing:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if item is _CLOSE_STREAM:
                return
            yield item
    finally:
        on_close()


def _push_close(queue: asyncio.Queue) -> None:
    while True:
        try:
            queue.put_nowait(_CLOSE_STREAM)
            return
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass


def close_streams() -> None:
    global _closing
    _closing = True
    queues = list(itertools.chain(
        _admin_subscribers,
        itertools.chain.from_iterable(_user_subscribers.values()),
        itertools.chain.from_iterable(_migration_subscribers.values()),
    ))
    for queue in queues:
        _push_close(queue)
    logger.info("Shutdown started: closing %d open SSE stream(s)", len(queues))
