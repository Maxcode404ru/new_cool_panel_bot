"""Read-only preflight for migration 124 (autopay addon snapshot).

Migration 124 takes ``autopay_attempts`` in ACCESS EXCLUSIVE mode and refuses to
run while an attempt is in one of the blocking statuses.  This check mirrors
that guard with a plain read-only SELECT so an operator can run it before the
maintenance window and repeat it after all writers are stopped.

Usage::

    DATABASE_URL=postgresql+asyncpg://... python -m scripts.preflight_migration_124

Exit codes:

* ``0`` -- PASS (no blocking attempt) or NOT APPLICABLE (the 124 guard cannot
  apply: the schema predates ``autopay_attempts`` or 124 is already applied);
* ``1`` -- BLOCKED: at least one attempt is in a blocking status;
* ``2`` -- ERROR: connection, query, table or revision problem (fail closed).

The output is aggregate only: the schema revision and counts by blocking
status.  No user, attempt or payment identifiers and no secrets are selected
or printed.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

TARGET_REVISION = "124"
# 034_autopay.py creates autopay_attempts; every later revision has the table.
AUTOPAY_TABLE_REVISION = "034"
BLOCKING_STATUSES = (
    "charging",
    "charged_pending_provision",
    "autopay_reconciliation_required",
)
EXIT_PASS = 0
EXIT_BLOCKED = 1
EXIT_ERROR = 2
STATEMENT_TIMEOUT_MS = 15_000
LOCK_TIMEOUT_MS = 5_000

_REVISION_RE = re.compile(r'^revision\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
_DOWN_REVISION_RE = re.compile(
    r'^down_revision\s*=\s*(?:["\']([^"\']+)["\']|None)', re.MULTILINE
)

_OUTCOMES = {
    "pass": EXIT_PASS,
    "not_applicable": EXIT_PASS,
    "blocked": EXIT_BLOCKED,
    "error": EXIT_ERROR,
}


class SchemaError(Exception):
    """The schema or the local migration chain cannot be interpreted."""


@dataclass
class CheckResult:
    outcome: str
    revision: str | None = None
    counts: dict[str, int] = field(default_factory=dict)
    detail: str = ""

    @property
    def exit_code(self) -> int:
        return _OUTCOMES[self.outcome]


def _migration_positions() -> dict[str, int]:
    """Return revision -> position in the local (linear) migration chain.

    The chain is read from ``alembic/versions/*.py`` instead of importing
    Alembic: the migrations directory is itself a package named ``alembic``
    and shadows the installed library when running with the backend as cwd.
    Any file that cannot be parsed fails closed.
    """
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    try:
        files = sorted(versions.glob("*.py"))
    except OSError as exc:
        raise SchemaError(f"cannot read migration files ({type(exc).__name__})") from exc
    if not files:
        raise SchemaError("no migration files found")
    revisions: dict[str, str | None] = {}
    for path in files:
        if path.name == "__init__.py":
            continue
        content = path.read_text(encoding="utf-8")
        revision_match = _REVISION_RE.search(content)
        down_match = _DOWN_REVISION_RE.search(content)
        if revision_match is None or down_match is None:
            raise SchemaError(f"cannot parse the revision chain in {path.name}")
        revision = revision_match.group(1)
        if revision in revisions:
            raise SchemaError(f"duplicate migration revision {revision!r}")
        revisions[revision] = down_match.group(1)

    children: dict[str, list[str]] = {revision: [] for revision in revisions}
    for revision, down_revision in revisions.items():
        if down_revision is not None:
            if down_revision not in revisions:
                raise SchemaError(
                    f"migration {revision} points at unknown down_revision {down_revision}"
                )
            children[down_revision].append(revision)
    bases = [revision for revision, down in revisions.items() if down is None]
    heads = [revision for revision, kids in children.items() if not kids]
    if len(bases) != 1 or len(heads) != 1:
        raise SchemaError(
            f"expected one migration base and one head, found {len(bases)} and {len(heads)}"
        )
    if any(len(kids) > 1 for kids in children.values()):
        raise SchemaError("the migration chain contains a merge revision")

    ordered: list[str] = []
    current: str | None = bases[0]
    while current is not None:
        if current in ordered:
            raise SchemaError("the migration chain contains a cycle")
        ordered.append(current)
        current = children[current][0] if children[current] else None
    if len(ordered) != len(revisions):
        raise SchemaError("the migration chain is not connected")

    positions = {revision: index for index, revision in enumerate(ordered)}
    for required in (AUTOPAY_TABLE_REVISION, TARGET_REVISION):
        if required not in positions:
            raise SchemaError(f"migration {required} is missing from the local chain")
    return positions


def classify_revision(revision: str, positions: dict[str, int]) -> tuple[str, str]:
    """Classify a schema revision as (outcome, detail) before touching tables."""
    if revision not in positions:
        safe = revision[:40]
        return "error", f"unexpected schema revision {safe!r}; it is not in this checkout's migration chain"
    position = positions[revision]
    if position >= positions[TARGET_REVISION]:
        return "not_applicable", f"migration {TARGET_REVISION} is already applied at revision {revision}"
    if position < positions[AUTOPAY_TABLE_REVISION]:
        return (
            "not_applicable",
            f"autopay_attempts is created by migration {AUTOPAY_TABLE_REVISION}, after revision {revision}",
        )
    return "check", ""


@asynccontextmanager
async def read_only_connection(database_url: str):
    """Yield a connection inside an explicit READ ONLY transaction."""
    engine: AsyncEngine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                await connection.execute(
                    text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
                )
                await connection.execute(
                    text(f"SET LOCAL lock_timeout = {LOCK_TIMEOUT_MS}")
                )
                read_only = (
                    await connection.execute(text("SHOW transaction_read_only"))
                ).scalar()
                if read_only != "on":
                    raise SchemaError("the session is not in a read-only transaction")
                yield connection
    finally:
        await engine.dispose()


async def _schema_revision(connection: AsyncConnection) -> str:
    has_version_table = await connection.scalar(
        text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
    )
    if not has_version_table:
        raise SchemaError("alembic_version is missing; the schema revision cannot be determined")
    revisions = (
        await connection.execute(text("SELECT version_num FROM alembic_version"))
    ).scalars().all()
    if len(revisions) != 1:
        raise SchemaError(
            f"alembic_version must contain exactly one revision, found {len(revisions)}"
        )
    return revisions[0]


async def _table_exists(connection: AsyncConnection) -> bool:
    return bool(
        await connection.scalar(
            text("SELECT to_regclass('public.autopay_attempts') IS NOT NULL")
        )
    )


async def _blocking_counts(connection: AsyncConnection) -> dict[str, int]:
    statuses = ", ".join(f"'{status}'" for status in BLOCKING_STATUSES)
    rows = (
        await connection.execute(
            text(
                "SELECT status, count(*) FROM autopay_attempts "
                f"WHERE status IN ({statuses}) GROUP BY status"
            )
        )
    ).all()
    counts = dict.fromkeys(BLOCKING_STATUSES, 0)
    counts.update({str(status): int(total) for status, total in rows})
    return counts


async def run_check(database_url: str) -> CheckResult:
    try:
        positions = _migration_positions()
        async with read_only_connection(database_url) as connection:
            revision = await _schema_revision(connection)
            outcome, detail = classify_revision(revision, positions)
            table_exists = await _table_exists(connection)
            if outcome == "error":
                return CheckResult(outcome, revision, detail=detail)
            if outcome == "not_applicable":
                position = positions[revision]
                if position >= positions[TARGET_REVISION] and not table_exists:
                    raise SchemaError(
                        f"autopay_attempts is missing at revision {revision}, "
                        "after the revision that creates it"
                    )
                if position < positions[AUTOPAY_TABLE_REVISION] and table_exists:
                    raise SchemaError(
                        f"autopay_attempts exists at revision {revision}, before the revision that creates it"
                    )
                return CheckResult(outcome, revision, detail=detail)
            if not table_exists:
                raise SchemaError(
                    f"autopay_attempts is missing at revision {revision}, "
                    "where the migration chain requires it"
                )
            counts = await _blocking_counts(connection)
            total = sum(counts.values())
            outcome = "blocked" if total else "pass"
            return CheckResult(outcome, revision, counts=counts, detail=detail)
    except SchemaError as exc:
        return CheckResult("error", detail=str(exc))
    except (SQLAlchemyError, OSError) as exc:
        return CheckResult(
            "error", detail=f"database connection or query failed ({type(exc).__name__})"
        )
    except Exception as exc:  # fail closed on anything unexpected, without a traceback
        return CheckResult("error", detail=f"unexpected failure ({type(exc).__name__})")


def render(result: CheckResult) -> str:
    lines = ["MIGRATION 124 PREFLIGHT"]
    if result.revision is not None:
        lines.append(f"schema revision: {result.revision}")
    if result.outcome in {"pass", "blocked"}:
        lines.append("transaction: read-only")
        lines.append(f"blocking attempts: total={sum(result.counts.values())}")
        for status in BLOCKING_STATUSES:
            lines.append(f"  {status}: {result.counts.get(status, 0)}")
    if result.outcome == "pass":
        lines.append("RESULT: PASS - no blocking autopay attempt")
    elif result.outcome == "blocked":
        lines.append("RESULT: BLOCKED - do not start the new backend")
        lines.append(
            "Reconcile the attempts by their normal autopay procedure, then run this check again."
        )
    elif result.outcome == "not_applicable":
        lines.append(f"RESULT: NOT APPLICABLE - {result.detail}")
    else:
        lines.append(f"RESULT: ERROR - {result.detail}")
        lines.append("Treat this as a failed gate: do not start the new backend.")
    return "\n".join(lines)


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SchemaError("DATABASE_URL is not set")
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


def main() -> int:
    try:
        result = asyncio.run(run_check(_database_url()))
    except SchemaError as exc:
        result = CheckResult("error", detail=str(exc))
    print(render(result), flush=True)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
