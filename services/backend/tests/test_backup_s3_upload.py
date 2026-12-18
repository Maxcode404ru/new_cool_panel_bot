import asyncio as real_asyncio
import hashlib
import http.server
import logging
import sys
import threading
import time as real_time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest


class _S3State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.objects: dict[str, bytes] = {}
        self.uploads: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.error: tuple[int, str] | None = None
        self.fail_once: tuple[int, str] | None = None
        self.delay_once: dict | None = None
        self._delayed = False
        self._upload_counter = 0

    def next_upload_id(self) -> str:
        with self.lock:
            self._upload_counter += 1
            return f"upload-{self._upload_counter}"

    def maybe_error(self, method: str, query: dict) -> tuple[int, str] | None:
        with self.lock:
            if self.fail_once is not None and method in {"PUT", "POST", "DELETE"}:
                error = self.fail_once
                self.fail_once = None
                return error
        if self.error is not None and method in {"PUT", "POST", "DELETE"}:
            return self.error
        return None

    def delay_for(self, method: str, query: dict) -> float:
        with self.lock:
            rule = self.delay_once
            if rule is None or self._delayed:
                return 0.0
            if rule.get("method") != method:
                return 0.0
            if "part_number" in rule:
                if query.get("partNumber") != [str(rule["part_number"])]:
                    return 0.0
            if "upload_id" in rule and rule["upload_id"] and "uploadId" not in query:
                return 0.0
            self._delayed = True
            return float(rule["seconds"])


class _S3Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SyntheticS3/1.0"

    def log_message(self, *_args) -> None:
        return

    @property
    def state(self) -> _S3State:
        return self.server.state

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, body: bytes = b"", headers: dict | None = None) -> None:
        try:
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _record(self, method: str, query: dict) -> dict:
        request = {
            "method": method,
            "path": urlsplit(self.path).path,
            "query": query,
        }
        with self.state.lock:
            self.state.requests.append(request)
        return request

    def _maybe_delay(self, method: str, query: dict) -> None:
        delay = self.state.delay_for(method, query)
        if delay:
            real_time.sleep(delay)

    def _error(self, error: tuple[int, str]) -> None:
        status, code = error
        body = (
            f"<Error><Code>{code}</Code><Message>synthetic</Message></Error>"
        ).encode()
        self._send(status, body, {"Content-Type": "application/xml"})

    def do_PUT(self) -> None:
        url_parts = urlsplit(self.path)
        query = parse_qs(url_parts.query, keep_blank_values=True)
        self._record("PUT", query)
        body = self._read_body()
        error = self.state.maybe_error("PUT", query)
        if error:
            self._error(error)
            return
        if "uploadId" in query:
            upload_id = query["uploadId"][0]
            part_number = int(query["partNumber"][0])
            with self.state.lock:
                upload = self.state.uploads.get(upload_id)
                if upload is None:
                    self._send(404, b"<Error><Code>NoSuchUpload</Code></Error>")
                    return
                upload["parts"][part_number] = body
            self._maybe_delay("PUT", query)
            etag = '"' + hashlib.md5(body).hexdigest() + '"'
            self._send(200, b"", {"ETag": etag})
            return
        with self.state.lock:
            self.state.objects[unquote(url_parts.path)] = body
        self._maybe_delay("PUT", query)
        etag = '"' + hashlib.md5(body).hexdigest() + '"'
        self._send(200, b"", {"ETag": etag})

    def do_POST(self) -> None:
        url_parts = urlsplit(self.path)
        query = parse_qs(url_parts.query, keep_blank_values=True)
        self._record("POST", query)
        body = self._read_body()
        error = self.state.maybe_error("POST", query)
        if error:
            self._error(error)
            return
        if "uploads" in query or "uploads" in url_parts.query:
            upload_id = self.state.next_upload_id()
            with self.state.lock:
                self.state.uploads[upload_id] = {"parts": {}}
            payload = (
                "<InitiateMultipartUploadResult>"
                "<Bucket>synthetic</Bucket><Key>synthetic</Key>"
                f"<UploadId>{upload_id}</UploadId>"
                "</InitiateMultipartUploadResult>"
            ).encode()
            self._send(200, payload, {"Content-Type": "application/xml"})
            return
        if "uploadId" in query:
            upload_id = query["uploadId"][0]
            with self.state.lock:
                upload = self.state.uploads.pop(upload_id, None)
            if upload is None:
                self._send(404, b"<Error><Code>NoSuchUpload</Code></Error>")
                return
            part_data = upload["parts"]
            combined = b"".join(part_data[number] for number in sorted(part_data))
            with self.state.lock:
                self.state.objects[unquote(url_parts.path)] = combined
            etag = '"' + hashlib.md5(combined).hexdigest() + '-' + str(len(part_data)) + '"'
            payload = (
                "<CompleteMultipartUploadResult>"
                "<Bucket>synthetic</Bucket><Key>synthetic</Key>"
                f"<ETag>{etag}</ETag>"
                "</CompleteMultipartUploadResult>"
            ).encode()
            self._send(200, payload, {"Content-Type": "application/xml"})
            return
        self._send(400, b"<Error><Code>InvalidRequest</Code></Error>")

    def do_DELETE(self) -> None:
        parts = urlsplit(self.path)
        query = parse_qs(parts.query, keep_blank_values=True)
        self._record("DELETE", query)
        self._read_body()
        error = self.state.maybe_error("DELETE", query)
        if error:
            self._error(error)
            return
        if "uploadId" in query:
            with self.state.lock:
                self.state.uploads.pop(query["uploadId"][0], None)
        else:
            with self.state.lock:
                self.state.objects.pop(unquote(parts.path), None)
        self._send(204, b"")

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        query = parse_qs(parts.query, keep_blank_values=True)
        self._record("GET", query)
        self._read_body()
        key = unquote(parts.path)
        with self.state.lock:
            data = self.state.objects.get(key)
        if data is None:
            self._send(404, b"<Error><Code>NoSuchKey</Code></Error>")
            return
        self._send(200, data, {"Content-Type": "application/octet-stream"})

    def do_HEAD(self) -> None:
        parts = urlsplit(self.path)
        query = parse_qs(parts.query, keep_blank_values=True)
        self._record("HEAD", query)
        key = unquote(parts.path)
        with self.state.lock:
            data = self.state.objects.get(key)
        if data is None:
            self._send(404, b"")
            return
        self._send(200, b"", {"Content-Length": str(len(data))})


class _S3Server:
    def __init__(self) -> None:
        self.state = _S3State()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _S3Handler)
        self.server.daemon_threads = True
        self.server.state = self.state
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@pytest.fixture
def s3_server():
    server = _S3Server()
    try:
        yield server
    finally:
        server.close()


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _settings(endpoint: str) -> SimpleNamespace:
    return SimpleNamespace(
        s3_backup_url=endpoint,
        s3_backup_bucket="synthetic-bucket",
        s3_backup_bucket_dir="ttxvpn-backup",
        s3_backup_access="synthetic-access-key",
        s3_backup_secret="synthetic-secret-key",
        s3_backup_region="ru-1",
    )


def _object_key(path: Path) -> str:
    return f"/synthetic-bucket/ttxvpn-backup/{path.name}"


def _download_object(endpoint: str, path: Path) -> bytes:
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3", endpoint_url=endpoint, region_name="ru-1",
        aws_access_key_id="synthetic-access-key",
        aws_secret_access_key="synthetic-secret-key",
        config=Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 1}),
    )
    return client.get_object(
        Bucket="synthetic-bucket", Key=f"ttxvpn-backup/{path.name}"
    )["Body"].read()


def _assert_no_identifiers(text: str, endpoint: str, path: Path) -> None:
    for value in (
        endpoint,
        "synthetic-bucket",
        "ttxvpn-backup",
        "synthetic-access-key",
        "synthetic-secret-key",
        "upload-1",
        "uploadId=",
        str(path),
    ):
        assert value not in text


async def test_upload_to_s3_ordinary_put_has_no_pre_delay_and_safe_logs(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    path = tmp_path / "database_030000_17122026.sql.gz"
    payload = b"synthetic backup bytes" * 100
    path.write_bytes(payload)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    with caplog.at_level(logging.INFO, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(_settings(s3_server.endpoint), path, True)

    assert ok is True
    assert clock.sleeps == []
    assert path.read_bytes() == payload
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    stored = s3_server.state.objects[_object_key(path)]
    assert hashlib.sha256(stored).hexdigest() == before
    downloaded = _download_object(s3_server.endpoint, path)
    assert downloaded == payload and hashlib.sha256(downloaded).hexdigest() == before
    assert [request["method"] for request in s3_server.state.requests][0] == "PUT"
    assert s3_server.state.requests[0]["path"] == _object_key(path)
    assert "phase=upload" in caplog.text and "attempts=1" in caplog.text
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)


async def test_upload_to_s3_ordinary_put_retries_after_delayed_response(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    monkeypatch.setattr(database_backup, "_S3_READ_TIMEOUT_SECONDS", 0.3)
    s3_server.state.delay_once = {"method": "PUT", "seconds": 0.8}
    path = tmp_path / "database_030000_18122026.sql.gz"
    payload = b"synthetic delayed put" * 100
    path.write_bytes(payload)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    with caplog.at_level(logging.WARNING, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(_settings(s3_server.endpoint), path, False)

    assert ok is True
    assert clock.sleeps == [database_backup._S3_UPLOAD_RETRY_DELAYS_SECONDS[0]]
    put_requests = [r for r in s3_server.state.requests if r["method"] == "PUT"]
    assert len(put_requests) == 2
    assert put_requests[0]["path"] == put_requests[1]["path"] == _object_key(path)
    assert hashlib.sha256(s3_server.state.objects[_object_key(path)]).hexdigest() == before
    assert path.read_bytes() == payload
    assert "ReadTimeoutError" in caplog.text
    assert "retryable=True" in caplog.text
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)


async def test_upload_to_s3_multipart_retries_after_delayed_first_part_and_aborts_upload(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    monkeypatch.setattr(database_backup, "_S3_READ_TIMEOUT_SECONDS", 0.3)
    s3_server.state.delay_once = {"method": "PUT", "part_number": 1, "upload_id": True, "seconds": 0.8}
    path = tmp_path / "logs_backend_2026-12-17.tar.gz"
    payload = bytes(range(256)) * (9 * 1024 * 1024 // 256)
    path.write_bytes(payload)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    with caplog.at_level(logging.WARNING, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(_settings(s3_server.endpoint), path, True)

    assert ok is True
    assert len(payload) > 8 * 1024 * 1024
    assert clock.sleeps == [database_backup._S3_UPLOAD_RETRY_DELAYS_SECONDS[0]]
    requests = s3_server.state.requests
    creates = [r for r in requests if r["method"] == "POST" and "uploads" in r["query"]]
    assert len(creates) >= 2
    parts = [r for r in requests if r["method"] == "PUT" and "uploadId" in r["query"]]
    assert len(parts) >= 3
    aborts = [r for r in requests if r["method"] == "DELETE" and "uploadId" in r["query"]]
    assert len(aborts) >= 1
    assert any(r["query"].get("uploadId") == ["upload-1"] for r in aborts)
    assert s3_server.state.uploads == {}
    stored = s3_server.state.objects[_object_key(path)]
    assert hashlib.sha256(stored).hexdigest() == before
    downloaded = _download_object(s3_server.endpoint, path)
    assert len(downloaded) == len(payload)
    assert hashlib.sha256(downloaded).hexdigest() == before
    assert path.read_bytes() == payload
    assert "ReadTimeoutError" in caplog.text
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)


@pytest.mark.parametrize("telegram_sent", [True, False])
async def test_upload_to_s3_retry_exhaustion_keeps_file_and_telegram_note(
    tmp_path, s3_server, monkeypatch, caplog, telegram_sent,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    s3_server.state.error = (503, "ServiceUnavailable")
    path = tmp_path / "database_030000_19122026.sql.gz"
    payload = b"synthetic retry exhaustion"
    path.write_bytes(payload)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    with caplog.at_level(logging.INFO, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(
            _settings(s3_server.endpoint), path, telegram_sent
        )

    assert ok is False
    assert clock.sleeps == list(database_backup._S3_UPLOAD_RETRY_DELAYS_SECONDS)
    assert len([r for r in s3_server.state.requests if r["method"] == "PUT"]) == 3
    assert path.read_bytes() == payload
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert "phase=upload" in caplog.text
    assert "attempt(s)" in caplog.text or "attempts" in caplog.text
    assert "ServiceUnavailable" in caplog.text
    expected_note = "was sent to Telegram" if telegram_sent else "was NOT sent to Telegram"
    assert expected_note in caplog.text
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)


async def test_upload_to_s3_permanent_error_stops_without_retry(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    s3_server.state.error = (403, "AccessDenied")
    path = tmp_path / "database_030000_20122026.zip"
    path.write_bytes(b"synthetic permanent failure")

    with caplog.at_level(logging.WARNING, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(_settings(s3_server.endpoint), path, True)

    assert ok is False
    assert clock.sleeps == []
    assert len(s3_server.state.requests) == 1
    assert "AccessDenied" in caplog.text
    assert "retryable=False" in caplog.text
    assert path.read_bytes() == b"synthetic permanent failure"
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)


def test_s3_error_classification_covers_throttling_server_and_permanent_codes():
    from botocore.exceptions import ClientError
    from app.tasks import database_backup

    def client_error(status: int, code: str) -> ClientError:
        return ClientError(
            {"Error": {"Code": code, "Message": "synthetic"},
             "ResponseMetadata": {"HTTPStatusCode": status}},
            "Op",
        )

    for status, code in (
        (429, "SlowDown"), (500, "InternalError"), (503, "ServiceUnavailable"),
        (408, ""), (400, "RequestTimeout"), (400, "SlowDown"), (400, "Throttling"),
    ):
        assert database_backup._is_retryable_s3_error(client_error(status, code)) is True
    for status, code in (
        (400, "InvalidArgument"), (403, "AccessDenied"), (403, "SignatureDoesNotMatch"),
        (404, "NoSuchBucket"), (400, "RequestTimeTooSkewed"),
    ):
        assert database_backup._is_retryable_s3_error(client_error(status, code)) is False
    assert database_backup._is_retryable_s3_error(TimeoutError("synthetic")) is True
    assert database_backup._is_retryable_s3_error(FileNotFoundError("synthetic")) is False
    assert database_backup._is_retryable_s3_error(ValueError("synthetic")) is False
    class ProxyConnectionError(Exception):
        pass
    assert database_backup._is_retryable_s3_error(ProxyConnectionError("synthetic")) is True
    from boto3.exceptions import S3UploadFailedError
    wrapped = S3UploadFailedError("synthetic outer")
    wrapped.__cause__ = ConnectionRefusedError("synthetic inner")
    assert database_backup._is_retryable_s3_error(wrapped) is True
    error = client_error(503, "ServiceUnavailable")
    assert database_backup._s3_error_identity(error)[1] == "ServiceUnavailable"
    assert "synthetic" not in repr(database_backup._s3_error_identity(error))
    unsafe = client_error(403, "synthetic-bucket-key")
    assert database_backup._s3_error_identity(unsafe)[1] == "403"
    assert "synthetic-bucket-key" not in repr(database_backup._s3_error_identity(unsafe))
    assert database_backup._is_retryable_s3_error(unsafe) is False

    class MalformedClientError(Exception):
        response = {"Error": "synthetic-secret", "ResponseMetadata": {"HTTPStatusCode": 503}}

    malformed = MalformedClientError()
    assert database_backup._s3_error_identity(malformed)[1] == "503"
    assert database_backup._is_retryable_s3_error(malformed) is True


async def test_upload_to_s3_client_creation_failure_and_missing_file_are_safe(
    tmp_path, monkeypatch, caplog,
):
    from app.tasks import database_backup

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    path = tmp_path / "database_030000_21122026.sql.gz"
    path.write_bytes(b"synthetic local file")
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    def failing_client(*_args, **_kwargs):
        raise RuntimeError(
            "https://synthetic.invalid/synthetic-bucket/key?uploadId=upload-1 secret"
        )

    import boto3
    monkeypatch.setattr(boto3, "client", failing_client)
    with caplog.at_level(logging.INFO, logger="app.tasks.database_backup"):
        ok = database_backup._upload_to_s3_sync(_settings("https://synthetic.invalid"), path, True)

    assert ok is False
    assert clock.sleeps == []
    assert "phase=client" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "synthetic.invalid" not in caplog.text
    assert "uploadId" not in caplog.text
    assert "secret" not in caplog.text
    assert path.read_bytes() == b"synthetic local file"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before

    caplog.clear()
    missing = tmp_path / "missing.sql.gz"
    ok = database_backup._upload_to_s3_sync(_settings("https://synthetic.invalid"), missing, False)
    assert ok is False
    assert "phase=local_file" in caplog.text
    assert "FileNotFoundError" in caplog.text
    assert clock.sleeps == []

    caplog.clear()
    monkeypatch.setitem(sys.modules, "boto3", None)
    ok = database_backup._upload_to_s3_sync(_settings("https://synthetic.invalid"), path, False)
    assert ok is False
    assert "boto3 is not installed" in caplog.text
    assert clock.sleeps == []


@pytest.mark.parametrize("password,suffix", [("", ".sql.gz"), ("synthetic-password", ".zip")])
async def test_database_backup_caller_uploads_archive_and_keeps_local_copy(
    tmp_path, s3_server, monkeypatch, password, suffix,
):
    import pyzipper
    from app.tasks import database_backup
    from app.services import telegram_notify
    from app.config import settings

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    monkeypatch.setattr(settings, "database_backup_enabled", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_backup_compress", True)
    monkeypatch.setattr(settings, "database_backup_password", password)
    monkeypatch.setattr(settings, "database_backup_send_telegram", True)
    monkeypatch.setattr(settings, "database_backup_chat_id", "-1001")
    monkeypatch.setattr(settings, "database_backup_keep_days", 7)
    monkeypatch.setattr(settings, "s3_backup_enabled", True)
    monkeypatch.setattr(settings, "s3_backup_url", s3_server.endpoint)
    monkeypatch.setattr(settings, "s3_backup_bucket", "synthetic-bucket")
    monkeypatch.setattr(settings, "s3_backup_bucket_dir", "ttxvpn-backup")
    monkeypatch.setattr(settings, "s3_backup_access", "synthetic-access-key")
    monkeypatch.setattr(settings, "s3_backup_secret", "synthetic-secret-key")
    monkeypatch.setattr(settings, "s3_backup_region", "ru-1")

    def fake_dump(args, **kwargs):
        Path(args[args.index("-f") + 1]).write_text("-- synthetic dump")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append(path)
        return True

    monkeypatch.setattr(database_backup.subprocess, "run", fake_dump)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)

    await database_backup.run_database_backup()

    assert len(sent) == 1
    local = sent[0]
    assert local.name.endswith(suffix) and local.is_file()
    assert local.read_bytes()
    stored = s3_server.state.objects[_object_key(local)]
    assert stored == local.read_bytes()
    if password:
        with pyzipper.AESZipFile(local) as archive:
            archive.setpassword(password.encode())
            assert archive.read(archive.namelist()[0]).startswith(b"-- synthetic dump")


@pytest.mark.parametrize("telegram_result", [True, False])
async def test_database_backup_caller_keeps_local_copy_on_s3_failure(
    tmp_path, s3_server, monkeypatch, caplog, telegram_result,
):
    from app.tasks import database_backup
    from app.services import telegram_notify
    from app.config import settings

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    s3_server.state.error = (403, "AccessDenied")
    monkeypatch.setattr(settings, "database_backup_enabled", True)
    monkeypatch.setattr(settings, "database_backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_backup_compress", True)
    monkeypatch.setattr(settings, "database_backup_password", "")
    monkeypatch.setattr(settings, "database_backup_send_telegram", True)
    monkeypatch.setattr(settings, "database_backup_chat_id", "-1001")
    monkeypatch.setattr(settings, "database_backup_keep_days", 7)
    monkeypatch.setattr(settings, "s3_backup_enabled", True)
    monkeypatch.setattr(settings, "s3_backup_url", s3_server.endpoint)
    monkeypatch.setattr(settings, "s3_backup_bucket", "synthetic-bucket")
    monkeypatch.setattr(settings, "s3_backup_bucket_dir", "ttxvpn-backup")
    monkeypatch.setattr(settings, "s3_backup_access", "synthetic-access-key")
    monkeypatch.setattr(settings, "s3_backup_secret", "synthetic-secret-key")
    monkeypatch.setattr(settings, "s3_backup_region", "ru-1")

    def fake_dump(args, **kwargs):
        Path(args[args.index("-f") + 1]).write_text("-- synthetic dump")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    async def fake_send(raw_target, caption, path):
        return telegram_result

    monkeypatch.setattr(database_backup.subprocess, "run", fake_dump)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)
    with caplog.at_level(logging.INFO, logger="app.tasks.database_backup"):
        await database_backup.run_database_backup()

    files = list((tmp_path / "scheduled").iterdir())
    assert len(files) == 1
    assert files[0].read_bytes()
    assert "AccessDenied" in caplog.text
    expected_note = "was sent to Telegram" if telegram_result else "was NOT sent to Telegram"
    assert expected_note in caplog.text
    assert s3_server.state.objects == {}


async def test_log_rotation_caller_continues_other_bundles_after_s3_failure(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from types import SimpleNamespace
    from app.tasks import database_backup, log_rotation
    from app.services import telegram_notify

    clock = _FakeClock()
    monkeypatch.setattr(database_backup, "time", clock)
    monkeypatch.setattr(log_rotation, "ROTATION_GRACE_SECONDS", 0)
    s3_server.state.error = (403, "AccessDenied")
    log_dir = tmp_path / "logs"
    archive_dir = tmp_path / "archive"
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "info.log").write_text("backend line\n")
    (logs / "frontend.log").write_text("frontend line\n")
    config = SimpleNamespace(
        log_info_file="info.log",
        log_warning_file="warning.log",
        log_error_file="error.log",
        log_payment_file="payment.log",
        log_frontend_file="frontend.log",
        log_bot_file="bot.log",
        log_dir=str(log_dir),
        log_backup_dir=str(archive_dir),
        log_rotation_compress=True,
        log_rotation_keep_days=7,
        log_rotation_send_telegram=True,
        log_rotation_chat_id="-1001",
        s3_backup_enabled=True,
        s3_backup_url=s3_server.endpoint,
        s3_backup_bucket="synthetic-bucket",
        s3_backup_bucket_dir="ttxvpn-backup",
        s3_backup_access="synthetic-access-key",
        s3_backup_secret="synthetic-secret-key",
        s3_backup_region="ru-1",
    )

    class _FrozenClock:
        @staticmethod
        def now(tz=None):
            from datetime import datetime, timezone
            return datetime(2026, 12, 18, 0, 0, 5, tzinfo=timezone.utc)

    sent = []

    async def fake_send(raw_target, caption, path):
        sent.append(path.name)
        return len(sent) == 1

    monkeypatch.setattr(log_rotation, "datetime", _FrozenClock)
    monkeypatch.setattr(telegram_notify, "send_file_to_chat", fake_send)
    with caplog.at_level(logging.INFO, logger="app.tasks.database_backup"):
        await log_rotation.run_log_rotation(config)

    assert sorted(sent) == sorted([
        "logs_backend_2026-12-17.tar.gz",
        "logs_frontend_2026-12-17.tar.gz",
    ])
    assert len([r for r in s3_server.state.requests if r["method"] == "PUT"]) == 2
    assert "was sent to Telegram" in caplog.text
    assert "was NOT sent to Telegram" in caplog.text
    assert "AccessDenied" in caplog.text
    assert all((archive_dir / name).exists() for name in sent)
    _assert_no_identifiers(caplog.text, s3_server.endpoint, tmp_path / "logs_backend_2026-12-17.tar.gz")


def _worker_destination(endpoint: str):
    from app.tasks import backup_worker

    target = backup_worker.StorageTarget(
        endpoint, "synthetic-bucket", "ttxvpn-backup", "ru-1",
        "synthetic-access-key", "synthetic-secret-key", "a" * 32,
    )
    return backup_worker.Destination(1, "synthetic", 0, target), target


def _worker_path(tmp_path: Path) -> Path:
    path = tmp_path / ("recovery_20261218T000000Z_" + "a" * 32 + ".7z")
    path.write_bytes(b"synthetic worker archive")
    return path


async def test_backup_worker_upload_success_and_safe_errors(
    tmp_path, s3_server, monkeypatch, caplog,
):
    from app.tasks import backup_worker
    from app.services import backup_storage

    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(
        backup_worker, "asyncio",
        SimpleNamespace(sleep=fake_sleep, to_thread=real_asyncio.to_thread),
    )
    client_retries: list[int] = []
    real_make_client = backup_worker.make_client

    def recording_make_client(target, **kwargs):
        client_retries.append(kwargs.get("total_max_attempts"))
        return real_make_client(target, **kwargs)

    monkeypatch.setattr(backup_worker, "make_client", recording_make_client)
    destination, target = _worker_destination(s3_server.endpoint)
    path = _worker_path(tmp_path)
    assert await backup_worker._upload(destination, path) is True
    assert sleeps == []
    assert client_retries == [1, 3]
    key = backup_storage.object_key(target, path.name)
    stored = s3_server.state.objects["/synthetic-bucket/" + key]
    assert hashlib.sha256(stored).hexdigest() == hashlib.sha256(path.read_bytes()).hexdigest()

    sleeps.clear()
    s3_server.state.requests.clear()
    s3_server.state.error = (403, "AccessDenied")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.tasks.backup_worker"):
        assert await backup_worker._upload(destination, path) is False
    assert sleeps == []
    assert len(s3_server.state.requests) == 1
    assert "AccessDenied" in caplog.text and "retryable=False" in caplog.text
    assert "phase=upload" in caplog.text
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)

    sleeps.clear()
    s3_server.state.requests.clear()
    s3_server.state.error = (503, "ServiceUnavailable")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.tasks.backup_worker"):
        assert await backup_worker._upload(destination, path) is False
    assert sleeps == [5, 30]
    assert len(s3_server.state.requests) == 3
    assert "ServiceUnavailable" in caplog.text and "retryable=True" in caplog.text
    assert path.read_bytes() == b"synthetic worker archive"
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)

    sleeps.clear()
    s3_server.state.requests.clear()
    s3_server.state.error = None
    s3_server.state.fail_once = (503, "ServiceUnavailable")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.tasks.backup_worker"):
        assert await backup_worker._upload(destination, path) is True
    assert sleeps == [5]
    assert len(s3_server.state.requests) == 2
    assert hashlib.sha256(s3_server.state.objects["/synthetic-bucket/" + key]).hexdigest() == (
        hashlib.sha256(path.read_bytes()).hexdigest()
    )
    _assert_no_identifiers(caplog.text, s3_server.endpoint, path)

    sleeps.clear()
    s3_server.state.requests.clear()
    missing = tmp_path / ("recovery_20261218T000001Z_" + "b" * 32 + ".7z")
    with caplog.at_level(logging.WARNING, logger="app.tasks.backup_worker"):
        assert await backup_worker._upload(destination, missing) is False
    assert sleeps == []
    assert s3_server.state.requests == []
    assert "FileNotFoundError" in caplog.text

    def failing_make_client(*_args, **_kwargs):
        raise RuntimeError("https://synthetic.invalid/secret?uploadId=upload-1")

    monkeypatch.setattr(backup_worker, "make_client", failing_make_client)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.tasks.backup_worker"):
        assert await backup_worker._upload(destination, path) is False
    assert "RuntimeError" in caplog.text
    assert "synthetic.invalid" not in caplog.text and "uploadId" not in caplog.text


async def test_backup_worker_upload_uses_multipart_above_threshold(
    tmp_path, s3_server, monkeypatch,
):
    from app.tasks import backup_worker
    from app.services import backup_storage

    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(
        backup_worker, "asyncio",
        SimpleNamespace(sleep=fake_sleep, to_thread=real_asyncio.to_thread),
    )
    destination, target = _worker_destination(s3_server.endpoint)
    path = _worker_path(tmp_path)
    payload = bytes(range(256)) * (9 * 1024 * 1024 // 256)
    path.write_bytes(payload)
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    assert await backup_worker._upload(destination, path) is True

    requests = s3_server.state.requests
    creates = [r for r in requests if r["method"] == "POST" and "uploads" in r["query"]]
    parts = [r for r in requests if r["method"] == "PUT" and "uploadId" in r["query"]]
    assert len(creates) == 1
    assert len(parts) >= 2
    key = backup_storage.object_key(target, path.name)
    stored = s3_server.state.objects["/synthetic-bucket/" + key]
    assert len(stored) == len(payload)
    assert hashlib.sha256(stored).hexdigest() == before
    assert path.read_bytes() == payload
