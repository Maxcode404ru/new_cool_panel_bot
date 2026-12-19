import asyncio
import logging

import httpx
import uvicorn
from fastapi import Depends, FastAPI

from app.api.deps import get_current_session_sse
from app.logging_setup import _TokenRedactFilter
from app.services import telegram_auth


def _session_token() -> str:
    return telegram_auth.create_session_token(user_id=901, telegram_id=900901, permissions=[])


def _access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0,
        '%s - "%s %s HTTP/%s" %d', ("10.0.0.1:5000", "GET", path, "1.1", 200), None,
    )


async def _plain_app(scope, receive, send):
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


# ─── Uvicorn access log ──────────────────────────────────────────────────────


async def test_uvicorn_access_log_redacts_sse_query_token(caplog):
    import app.main  # noqa: F401

    assert any(
        isinstance(f, _TokenRedactFilter) for f in logging.getLogger("uvicorn.access").filters
    )

    token = _session_token()
    config = uvicorn.Config(
        _plain_app, host="127.0.0.1", port=0, lifespan="off", log_config=None, access_log=True
    )
    server = uvicorn.Server(config)
    caplog.set_level(logging.INFO, logger="uvicorn.access")
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(5):
            while not server.started:
                await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx.AsyncClient() as http:
            resp = await http.get(
                f"http://127.0.0.1:{port}/api/me/notifications/stream",
                params={"token": token, "last_event_id": "5"},
            )
        assert resp.status_code == 200
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=5)

    lines = [r.getMessage() for r in caplog.records if r.name == "uvicorn.access"]
    assert len(lines) == 1
    assert token not in lines[0]
    assert "/api/me/notifications/stream?token=<redacted>&last_event_id=5" in lines[0]
    assert lines[0].endswith(" 200")


def test_redaction_touches_only_the_token_parameter():
    record = _access_record("/api/admin/support/stream?page=2&token=eyJa.b-c_d&mytoken=keep")

    assert _TokenRedactFilter().filter(record)

    assert record.getMessage() == (
        '10.0.0.1:5000 - "GET /api/admin/support/stream'
        '?page=2&token=<redacted>&mytoken=keep HTTP/1.1" 200'
    )


def test_redaction_leaves_tokenless_request_lines_intact():
    record = _access_record("/api/admin/migrations/7/stream")

    assert _TokenRedactFilter().filter(record)

    assert record.getMessage() == '10.0.0.1:5000 - "GET /api/admin/migrations/7/stream HTTP/1.1" 200'


def test_redaction_hides_branded_qr_query():
    for path in (
        "/api/branding/qr?data=https%3A%2F%2Fexample.test%2Fsub%2Fsecret&theme=dark",
        "/api/branding/qr?data=https://example.test/sub/secret&theme=dark",
        "/api/branding/qr?theme=dark&data=https://example.test/sub/secret",
        "/api/branding/qr?data=first-secret&data=second-secret",
        "/api/branding/qr/?data=https://example.test/sub/secret",
        "/api/branding/qr?%64ata=secret&theme=dark",
    ):
        record = _access_record(path)

        assert _TokenRedactFilter().filter(record)

        message = record.getMessage()
        assert "secret" not in message
        assert "/api/branding/qr" in message
        assert "<redacted>" in message
        assert message.endswith(" 200")


def test_bot_token_redaction_is_kept():
    record = logging.LogRecord(
        "httpx", logging.INFO, __file__, 0, "HTTP Request: %s %s",
        ("POST", "https://api.telegram.org/bot123456:ABC-def/sendMessage"), None,
    )

    _TokenRedactFilter().filter(record)

    assert record.getMessage() == "HTTP Request: POST https://api.telegram.org/bot<redacted>/sendMessage"


# ─── SSE auth contract ───────────────────────────────────────────────────────


async def test_sse_query_token_still_authenticates():
    probe = FastAPI()

    @probe.get("/stream")
    async def _stream(session: dict = Depends(get_current_session_sse)):
        return {"user_id": session["user_id"]}

    token = _session_token()
    transport = httpx.ASGITransport(app=probe)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        by_query = await http.get("/stream", params={"token": token})
        by_header = await http.get("/stream", headers={"Authorization": f"Bearer {token}"})
        missing = await http.get("/stream")
        invalid = await http.get("/stream", params={"token": "not-a-jwt"})

    assert by_query.json() == {"user_id": 901}
    assert by_header.json() == {"user_id": 901}
    assert missing.json() == {"detail": "Not authenticated"}
    assert invalid.json() == {"detail": "Invalid or expired token"}


def test_scheduler_job_logging_hides_successful_runs_but_keeps_warnings():
    import logging

    from app.logging_setup import configure_scheduler_job_logging

    executor_logger = logging.getLogger("apscheduler.executors.default")
    previous = executor_logger.level
    try:
        configure_scheduler_job_logging()
        assert not executor_logger.isEnabledFor(logging.INFO)
        assert executor_logger.isEnabledFor(logging.WARNING)
    finally:
        executor_logger.setLevel(previous)
