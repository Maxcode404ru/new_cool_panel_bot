"""Tests for scripts/preflight_migration_124.py on a disposable PostgreSQL."""

import os
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import settings
from scripts.preflight_migration_124 import BLOCKING_STATUSES, read_only_connection

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_SERVER = settings.database_url.rsplit("/", 1)[0]
_ADMIN_URL = f"{_SERVER}/postgres"
_CLI = [sys.executable, "-m", "scripts.preflight_migration_124"]
_TEMPLATE_033 = f"{_SERVER}/ttxvpn_preflight_template_033"
_TEMPLATE_123 = f"{_SERVER}/ttxvpn_preflight_template_123"


def _dsn(async_url: str) -> str:
    return async_url.replace("postgresql+asyncpg://", "postgresql://")


async def _drop(url: str) -> None:
    name = urlsplit(url).path.lstrip("/")
    conn = await asyncpg.connect(_dsn(_ADMIN_URL))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await conn.close()


async def _clone(url: str, template: str) -> None:
    name = urlsplit(url).path.lstrip("/")
    template_name = urlsplit(template).path.lstrip("/")
    conn = await asyncpg.connect(_dsn(_ADMIN_URL))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template_name}"')
    finally:
        await conn.close()


def _alembic(command: str, url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["alembic", *command.split()],
        capture_output=True,
        text=True,
        env={**os.environ, "DATABASE_URL": url},
        cwd=_BACKEND_ROOT,
        timeout=600,
    )


def _preflight(url: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        _CLI,
        capture_output=True,
        text=True,
        env={**os.environ, "DATABASE_URL": url},
        cwd=_BACKEND_ROOT,
        timeout=120,
    )


async def _execute(url: str, statement: str) -> None:
    conn = await asyncpg.connect(_dsn(url))
    try:
        await conn.execute(statement)
    finally:
        await conn.close()


async def _insert_attempt(
    url: str,
    status: str,
    *,
    attempt_no: int = 1,
    user_id: int | None = None,
    attempt_id: int | None = None,
) -> tuple[int, int]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        if user_id is None:
            user_id = await conn.fetchval(
                "INSERT INTO users (referral_code) VALUES ($1) RETURNING id",
                f"PRE{status[:8].upper()}{attempt_no}",
            )
        else:
            await conn.execute(
                "INSERT INTO users (id, referral_code) VALUES ($1, $2)",
                user_id,
                f"PRE{user_id}",
            )
        if attempt_id is None:
            attempt_id = await conn.fetchval(
                "INSERT INTO autopay_attempts "
                "(user_id, cycle_expires_at, attempt_no, scheduled_for, status) "
                "VALUES ($1, now(), $2, now(), $3) RETURNING id",
                user_id,
                attempt_no,
                status,
            )
        else:
            await conn.execute(
                "INSERT INTO autopay_attempts "
                "(id, user_id, cycle_expires_at, attempt_no, scheduled_for, status) "
                "VALUES ($1, $2, now(), $3, now(), $4)",
                attempt_id,
                user_id,
                attempt_no,
                status,
            )
    finally:
        await conn.close()
    return user_id, attempt_id


async def _attempt_versions(url: str) -> list[tuple]:
    conn = await asyncpg.connect(_dsn(url))
    try:
        rows = await conn.fetch(
            "SELECT id, status, updated_at, xmin::text AS xmin "
            "FROM autopay_attempts ORDER BY id"
        )
    finally:
        await conn.close()
    return [tuple(row) for row in rows]


async def _schema_revision(url: str) -> str:
    conn = await asyncpg.connect(_dsn(url))
    try:
        return await conn.fetchval("SELECT version_num FROM alembic_version")
    finally:
        await conn.close()


@pytest_asyncio.fixture(scope="module")
async def templates():
    created = []
    try:
        for url, command in ((_TEMPLATE_033, "upgrade 033"), (_TEMPLATE_123, "upgrade 123")):
            await _clone(url, _ADMIN_URL)
            created.append(url)
            result = _alembic(command, url)
            assert result.returncode == 0, result.stderr[-2000:]
        yield {33: _TEMPLATE_033, 123: _TEMPLATE_123}
    finally:
        for url in created:
            await _drop(url)


@pytest_asyncio.fixture
async def preflight_db(templates):
    created = []

    async def _make(name: str, revision: int = 123) -> str:
        url = f"{_SERVER}/ttxvpn_preflight_{name}"
        await _clone(url, templates[revision])
        created.append(url)
        return url

    yield _make
    for url in created:
        await _drop(url)


async def test_passes_with_no_unfinished_attempts(preflight_db):
    url = await preflight_db("clean")

    completed = _preflight(url)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "RESULT: PASS" in completed.stdout
    assert "transaction: read-only" in completed.stdout
    assert "blocking attempts: total=0" in completed.stdout


async def test_non_blocking_attempts_pass(preflight_db):
    url = await preflight_db("non_blocking")
    for attempt_no, status in enumerate(("pending", "succeeded", "cancelled", "failed_error"), start=1):
        await _insert_attempt(url, status, attempt_no=attempt_no)

    completed = _preflight(url)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "RESULT: PASS" in completed.stdout


@pytest.mark.parametrize("status", BLOCKING_STATUSES)
async def test_each_blocking_status_fails(preflight_db, status):
    url = await preflight_db(f"blocking_{status}")
    await _insert_attempt(url, status)

    completed = _preflight(url)

    assert completed.returncode == 1
    assert "RESULT: BLOCKED" in completed.stdout
    assert f"  {status}: 1" in completed.stdout
    assert "blocking attempts: total=1" in completed.stdout


async def test_mixed_statuses_report_aggregate_counts(preflight_db):
    url = await preflight_db("mixed")
    for attempt_no, status in enumerate(
        (
            "charging",
            "charging",
            "charged_pending_provision",
            "autopay_reconciliation_required",
            "pending",
            "succeeded",
        ),
        start=1,
    ):
        await _insert_attempt(url, status, attempt_no=attempt_no)

    completed = _preflight(url)

    assert completed.returncode == 1
    assert "  charging: 2" in completed.stdout
    assert "  charged_pending_provision: 1" in completed.stdout
    assert "  autopay_reconciliation_required: 1" in completed.stdout
    assert "blocking attempts: total=4" in completed.stdout


async def test_output_contains_no_identifiers(preflight_db):
    url = await preflight_db("identifiers")
    await _insert_attempt(url, "charging", user_id=987654, attempt_id=987655)

    completed = _preflight(url)

    assert completed.returncode == 1
    assert "987654" not in completed.stdout
    assert "987655" not in completed.stdout


async def test_connection_failure_fails_closed():
    url = "postgresql+asyncpg://preflight:disposable-secret@127.0.0.1:1/ttxvpn_preflight"

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "RESULT: ERROR" in completed.stdout
    assert "disposable-secret" not in completed.stdout + completed.stderr


async def test_older_schema_without_autopay_attempts_is_not_applicable(preflight_db):
    url = await preflight_db("old_schema", revision=33)

    completed = _preflight(url)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "schema revision: 033" in completed.stdout
    assert "RESULT: NOT APPLICABLE" in completed.stdout


async def test_missing_required_table_fails_closed(preflight_db):
    url = await preflight_db("missing_table")
    await _execute(url, "DROP TABLE autopay_attempts CASCADE")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "autopay_attempts is missing" in completed.stdout


async def test_table_before_it_is_created_fails_closed(preflight_db):
    url = await preflight_db("early_table", revision=33)
    await _execute(url, "CREATE TABLE autopay_attempts (id integer)")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "autopay_attempts exists" in completed.stdout


async def test_unreadable_autopay_table_fails_closed(preflight_db):
    url = await preflight_db("unreadable_table")
    await _execute(url, "ALTER TABLE autopay_attempts DROP COLUMN status")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "RESULT: ERROR" in completed.stdout


async def test_unexpected_revision_fails_closed(preflight_db):
    url = await preflight_db("unexpected_revision")
    await _execute(url, "UPDATE alembic_version SET version_num = '999'")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "unexpected schema revision" in completed.stdout


async def test_missing_revision_row_fails_closed(preflight_db):
    url = await preflight_db("missing_revision_row")
    await _execute(url, "DELETE FROM alembic_version")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "exactly one revision, found 0" in completed.stdout


async def test_multiple_revision_rows_fail_closed(preflight_db):
    url = await preflight_db("multiple_revision_rows")
    await _execute(url, "INSERT INTO alembic_version (version_num) VALUES ('122')")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "exactly one revision, found 2" in completed.stdout


async def test_already_applied_revision_is_not_applicable(preflight_db):
    url = await preflight_db("applied")
    upgraded = _alembic("upgrade 124", url)
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]

    completed = _preflight(url)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "schema revision: 124" in completed.stdout
    assert "RESULT: NOT APPLICABLE" in completed.stdout
    assert "already applied" in completed.stdout


async def test_preflight_transaction_is_read_only(preflight_db):
    url = await preflight_db("read_only")

    async with read_only_connection(url) as connection:
        assert await connection.scalar(text("SHOW transaction_read_only")) == "on"
        with pytest.raises(DBAPIError):
            await connection.execute(
                text("UPDATE autopay_attempts SET status = 'charging'")
            )


async def test_preflight_does_not_change_autopay_rows_or_revision(preflight_db):
    url = await preflight_db("no_writes")
    await _insert_attempt(url, "charging")
    before_rows = await _attempt_versions(url)
    before_revision = await _schema_revision(url)

    completed = _preflight(url)

    assert completed.returncode == 1
    assert await _attempt_versions(url) == before_rows
    assert await _schema_revision(url) == before_revision


async def test_failed_gate_prevents_backend_start(preflight_db, tmp_path):
    blocked_url = await preflight_db("gate_blocked")
    await _insert_attempt(blocked_url, "charging")
    clean_url = await preflight_db("gate_clean")

    for url, expected_start in ((blocked_url, False), (clean_url, True)):
        marker = tmp_path / f"backend-started-{expected_start}"
        command = (
            "set -eu\n"
            f"{shlex.join(_CLI)} || exit 1\n"
            f"touch {shlex.quote(str(marker))}\n"
        )
        completed = subprocess.run(
            ["bash", "-c", command],
            capture_output=True,
            text=True,
            env={**os.environ, "DATABASE_URL": url},
            cwd=_BACKEND_ROOT,
            timeout=120,
        )
        assert marker.exists() is expected_start
        assert (completed.returncode == 0) is expected_start


async def test_missing_alembic_version_fails_closed(preflight_db):
    url = await preflight_db("missing_version_table")
    await _execute(url, "DROP TABLE alembic_version")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "RESULT: ERROR" in completed.stdout
    assert "alembic_version is missing" in completed.stdout


async def test_empty_database_without_alembic_version_fails_closed():
    url = f"{_SERVER}/ttxvpn_preflight_empty"
    await _drop(url)
    try:
        conn = await asyncpg.connect(_dsn(_ADMIN_URL))
        try:
            await conn.execute(
                'CREATE DATABASE "ttxvpn_preflight_empty"'
            )
        finally:
            await conn.close()
        completed = _preflight(url)
        assert completed.returncode == 2
        assert "RESULT: ERROR" in completed.stdout
        assert "alembic_version is missing" in completed.stdout
    finally:
        await _drop(url)


async def test_missing_required_table_after_124_fails_closed(preflight_db):
    url = await preflight_db("missing_table_after_124")
    upgraded = _alembic("upgrade 124", url)
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]
    await _execute(url, "DROP TABLE autopay_attempts CASCADE")

    completed = _preflight(url)

    assert completed.returncode == 2
    assert "RESULT: ERROR" in completed.stdout
    assert "autopay_attempts is missing at revision 124" in completed.stdout


async def test_permission_denied_connection_fails_closed(preflight_db):
    url = await preflight_db("permission_denied")
    role = "ttxvpn_preflight_limited"
    password = "disposable-readonly-check"
    admin = await asyncpg.connect(_dsn(_ADMIN_URL))
    try:
        await admin.execute(
            f'DROP ROLE IF EXISTS "{role}"'
        )
        await admin.execute(
            f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}'"
        )
        db_name = urlsplit(url).path.lstrip("/")
        await admin.execute(f'REVOKE CONNECT ON DATABASE "{db_name}" FROM PUBLIC')
        limited_url = (
            f"postgresql+asyncpg://{role}:{password}@"
            f"{urlsplit(url).hostname}:{urlsplit(url).port or 5432}/{db_name}"
        )
        completed = _preflight(limited_url)
        assert completed.returncode == 2
        assert "RESULT: ERROR" in completed.stdout
        assert password not in completed.stdout + completed.stderr
    finally:
        await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
        await admin.close()
