from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import statistics
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from diagnostic_output import output_path, write_result

PAGE_SIZE = 500
RSS_SAMPLE_SECONDS = 0.02
MOCK_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
DEFAULT_SCENARIOS = ("stats", "checker", "autopay", "bulk", "remnawave", "http_pool")
SCENARIOS = frozenset(DEFAULT_SCENARIOS)


def _load_source_path(source_root: str | None) -> Path:
    selected = source_root or os.environ.get("PERFORMANCE_SOURCE_ROOT")
    path = Path(selected).resolve() if selected else Path(__file__).resolve().parents[1]
    if path.name == "app" and (path / "__init__.py").exists():
        path = path.parent
    if not (path / "app" / "__init__.py").exists():
        raise SystemExit(f"source root must contain app/: {path}")
    sys.path.insert(0, str(path))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    return path


class SQLCounter:
    def __init__(self) -> None:
        self.count = 0
        self.statements: list[tuple[str, Any]] = []

    def before_cursor_execute(self, _conn, _cursor, statement, parameters, _context, _executemany) -> None:
        self.count += 1
        self.statements.append((str(statement), parameters))


class ProcessSampler:
    def __init__(self) -> None:
        import psutil

        self._process = psutil.Process(os.getpid())
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.rss_start = 0
        self.rss_peak = 0
        self.cpu_start = 0.0
        self.cpu_end = 0.0

    def _sample(self) -> None:
        while not self._stop.is_set():
            try:
                self.rss_peak = max(self.rss_peak, self._process.memory_info().rss)
                times = self._process.cpu_times()
                self.cpu_end = times.user + times.system
            except Exception:
                pass
            self._stop.wait(RSS_SAMPLE_SECONDS)

    def start(self) -> None:
        self.rss_start = self._process.memory_info().rss
        self.rss_peak = self.rss_start
        times = self._process.cpu_times()
        self.cpu_start = times.user + times.system
        self.cpu_end = self.cpu_start
        self._thread = threading.Thread(target=self._sample, name="performance-rss-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, int | float | str]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        self.rss_peak = max(self.rss_peak, self._process.memory_info().rss)
        times = self._process.cpu_times()
        self.cpu_end = times.user + times.system
        return {
            "process_cpu_seconds": round(max(self.cpu_end - self.cpu_start, 0.0), 6),
            "process_rss_start_bytes": int(self.rss_start),
            "process_rss_peak_sampled_bytes": int(self.rss_peak),
            "process_rss_end_bytes": int(self._process.memory_info().rss),
            "rss_sample_interval_ms": int(RSS_SAMPLE_SECONDS * 1000),
            "rss_sampling": "psutil process RSS; short spikes may be missed",
        }


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, timedelta)):
        return value.isoformat() if isinstance(value, datetime) else value.total_seconds()
    if hasattr(value, "as_tuple"):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    return str(value)


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(0.0, min(1.0, fraction)) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(ordered[lower], 6)
    blend = rank - lower
    return round(ordered[lower] * (1 - blend) + ordered[upper] * blend, 6)


def _id_summary(ids: list[int]) -> dict[str, int | str | None]:
    digest = hashlib.sha256()
    total = 0
    xor = 0
    for value in ids:
        digest.update(int(value).to_bytes(8, "big", signed=False))
        total += int(value)
        xor ^= int(value)
    return {
        "count": len(ids),
        "min_id": min(ids) if ids else None,
        "max_id": max(ids) if ids else None,
        "sum_ids": total,
        "xor_ids": xor,
        "ordered_sha256": digest.hexdigest(),
    }


async def _wal_bytes(engine) -> int | None:
    from sqlalchemy import text

    try:
        async with engine.connect() as connection:
            value = await connection.scalar(text("SELECT wal_bytes FROM pg_stat_wal"))
        return int(value) if value is not None else None
    except Exception:
        return None


async def _staging_sizes(engine) -> list[dict[str, int | str]] | None:
    from sqlalchemy import text

    query = text("""
        SELECT c.relname, pg_total_relation_size(c.oid) AS bytes
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = current_schema()
          AND c.relkind IN ('r', 'm', 'p')
          AND (c.relname ILIKE '%stage%' OR c.relname ILIKE '%staging%' OR c.relname ILIKE 'perf_%')
        ORDER BY c.relname
    """)
    try:
        async with engine.connect() as connection:
            rows = (await connection.execute(query)).all()
        return [{"table": str(name), "bytes": int(size)} for name, size in rows]
    except Exception:
        return None


async def _measure(
    operation: Callable[[], Awaitable[Any]],
    *,
    engine,
    counter: SQLCounter,
    database_workload: bool = True,
) -> tuple[dict[str, Any], Any]:
    wal_before = await _wal_bytes(engine) if database_workload else None
    counter.count = 0
    counter.statements.clear()
    sampler = ProcessSampler()
    sampler.start()
    wall_started_at = time.time()
    started = time.perf_counter()
    try:
        value = await operation()
    finally:
        elapsed = time.perf_counter() - started
        resources = sampler.stop()
    sql_count = counter.count
    captured_statements = list(counter.statements)
    wal_after = await _wal_bytes(engine) if database_workload else None
    staging = await _staging_sizes(engine) if database_workload else []
    metrics = {
        "wall_started_at": round(wall_started_at, 3),
        "elapsed_seconds": round(elapsed, 6),
        "sql_statements": sql_count,
        "wal_bytes_delta": (
            wal_after - wal_before
            if wal_before is not None and wal_after is not None
            else None
        ),
        "staging_tables": staging,
        "staging_bytes_total": sum(row["bytes"] for row in staging) if staging is not None else None,
        "observed_selects": _summarize_selects(captured_statements),
        **resources,
    }
    return metrics, value, captured_statements


def _summarize_selects(statements: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, dict[str, Any]] = {}
    count = 0
    for statement, _parameters in statements:
        normalized = " ".join(statement.split())
        if not normalized.lower().startswith("select"):
            continue
        count += 1
        fingerprint = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
        tables = sorted({match.lower() for match in re.findall(
            r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", normalized, re.IGNORECASE
        )})
        if fingerprint not in seen:
            seen[fingerprint] = {"sha256_prefix": fingerprint, "tables": tables}
    return {"select_statement_count": count, "unique_selects": list(seen.values())[:30]}


async def _validate_dataset(users: int) -> dict[str, int]:
    from sqlalchemy import func, select

    from app.database import AsyncSessionFactory
    from app.models import AutopayAttempt, Payment, User
    from loadtest_dataset import SYNTHETIC_TELEGRAM_ID_BASE

    lower = SYNTHETIC_TELEGRAM_ID_BASE
    upper = lower + users
    user_ids = select(User.id).where(User.telegram_id >= lower, User.telegram_id < upper)
    async with AsyncSessionFactory() as db:
        total_users = int(await db.scalar(select(func.count()).select_from(User)) or 0)
        synthetic_users = int(await db.scalar(select(func.count()).select_from(User).where(
            User.telegram_id >= lower, User.telegram_id < upper,
        )) or 0)
        payments = int(await db.scalar(select(func.count()).select_from(Payment).where(
            Payment.user_id.in_(user_ids),
        )) or 0)
        attempts = int(await db.scalar(select(func.count()).select_from(AutopayAttempt).where(
            AutopayAttempt.user_id.in_(user_ids),
        )) or 0)
    if total_users != users or synthetic_users != users or payments != users:
        raise SystemExit(
            "isolated dataset does not match --users: "
            f"users={total_users}/{synthetic_users}, payments={payments}, expected={users}; "
            "use --seed to replace synthetic rows in the disposable performance DB"
        )
    return {"users": total_users, "synthetic_users": synthetic_users, "payments": payments, "autopay_attempts": attempts}


async def _run_stats(requests: int) -> dict[str, Any]:
    latencies: list[float] = []
    from app.database import AsyncSessionFactory
    from app.services import stats

    async with AsyncSessionFactory() as db:
        result = None
        for _ in range(requests):
            started = time.perf_counter()
            result = await stats.get_user_stats(db)
            latencies.append(time.perf_counter() - started)
    return {
        "entrypoint": "service:get_user_stats (not an HTTP/ASGI route)",
        "calls": requests,
        "per_call_latency_seconds": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "p99": _percentile(latencies, 0.99),
            "mean": round(statistics.mean(latencies), 6) if latencies else None,
        },
        "value": result,
    }


async def _run_checker() -> dict[str, Any]:
    from app.services import payment_checker

    if not hasattr(payment_checker, "_run_once") or not hasattr(payment_checker, "check_payment_by_id"):
        raise RuntimeError("payment checker benchmark adapter requires _run_once and check_payment_by_id")
    original = payment_checker.check_payment_by_id
    checked: list[int] = []

    async def mock_check(payment_id: int, *args, **kwargs) -> str:
        checked.append(int(payment_id))
        return "pending"

    payment_checker.check_payment_by_id = mock_check
    try:
        await payment_checker._run_once()
    finally:
        payment_checker.check_payment_by_id = original
    return {
        "entrypoint": "service:payment_checker._run_once with provider check mocked",
        "mocked_provider_checks": _id_summary(checked),
    }


async def _run_autopay() -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.database import AsyncSessionFactory
    from app.models import AutopayAttempt, User
    from app.services import autopay
    from loadtest_dataset import SYNTHETIC_TELEGRAM_ID_BASE

    async with AsyncSessionFactory() as db:
        await autopay.run_tick(db)
        user_count = await db.scalar(select(func.count()).select_from(User).where(
            User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
            User.subscription_status == "active",
            User.autopay_enabled.is_(True),
            User.current_plan_period_id.isnot(None),
            User.subscription_expires_at.isnot(None),
        ))
        pending = await db.scalar(select(func.count()).select_from(AutopayAttempt).where(
            AutopayAttempt.status == "pending",
            AutopayAttempt.scheduled_for > datetime.now(timezone.utc),
        ))
    return {
        "entrypoint": "service:autopay.run_tick (all synthetic attempts pre-seeded and not due)",
        "eligible_users": int(user_count or 0),
        "future_pending_attempts": int(pending or 0),
        "external_calls": 0,
    }


async def _clear_bulk_children(db, job_id: int) -> None:
    from sqlalchemy import delete

    from app.database import Base
    from app.models import BulkActionJob

    target = BulkActionJob.__table__
    for table in Base.metadata.tables.values():
        if table is target:
            continue
        for column in table.columns:
            if any(foreign_key.column.table is target for foreign_key in column.foreign_keys):
                await db.execute(delete(table).where(column == job_id))


async def _reset_bulk_job(job_id: int) -> None:
    from app.database import AsyncSessionFactory
    from app.models import BulkActionJob

    async with AsyncSessionFactory() as db:
        job = await db.get(BulkActionJob, job_id)
        if job is None:
            raise RuntimeError("benchmark bulk job disappeared")
        await _clear_bulk_children(db, job_id)
        job.status = "pending"
        job.matched_count = 0
        job.succeeded_count = 0
        job.failed_count = 0
        job.errors = []
        job.completed_at = None
        await db.commit()


async def _create_bulk_job() -> int:
    from app.database import AsyncSessionFactory
    from app.models import BulkActionJob

    async with AsyncSessionFactory() as db:
        job = BulkActionJob(
            filter={"statuses": ["active"]},
            action={"type": "add_days", "params": {"days": 1}},
            status="pending",
            matched_count=0,
            succeeded_count=0,
            failed_count=0,
            errors=[],
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        return int(job.id)


async def _run_bulk(job_id: int) -> dict[str, Any]:
    from app.database import AsyncSessionFactory
    from app.models import BulkActionJob
    from app.services import bulk_actions

    if not hasattr(bulk_actions, "_apply_one"):
        raise RuntimeError("bulk benchmark adapter requires bulk_actions._apply_one callback boundary")
    original = bulk_actions._apply_one
    seen: list[int] = []

    async def no_op_callback(_db, user, _action) -> None:
        seen.append(int(user.id))
        await _db.commit()

    bulk_actions._apply_one = no_op_callback
    try:
        await bulk_actions.run_bulk_action(job_id)
    finally:
        bulk_actions._apply_one = original

    async with AsyncSessionFactory() as db:
        job = await db.get(BulkActionJob, job_id)
        if job is None:
            raise RuntimeError("bulk job was not persisted")
        summary = {
            "status": job.status,
            "matched_count": int(job.matched_count),
            "succeeded_count": int(job.succeeded_count),
            "failed_count": int(job.failed_count),
        }
    return {
        "entrypoint": "service:bulk_actions.run_bulk_action with user callback replaced by no-op",
        "callback_users": _id_summary(seen),
        "job": summary,
        "user_rows_changed_by_callback": 0,
    }


class _NoopAsyncContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


def _install_remnawave_mocks(users: int):
    from app.services import remnawave
    from app.tasks import remnawave_sync
    from loadtest_dataset import SYNTHETIC_REMNAWAVE_ID_BASE

    patches: list[tuple[Any, str, Any]] = []
    page_calls = 0
    poll_calls = 0
    instant_sleep_original = remnawave_sync.asyncio.sleep

    def patch(obj, attr: str, value) -> None:
        patches.append((obj, attr, getattr(obj, attr)))
        setattr(obj, attr, value)

    async def devices_page(*, start: int = 0, size: int = PAGE_SIZE):
        nonlocal page_calls
        page_calls += 1
        stop = min(start + size, users)
        now = MOCK_NOW.isoformat()
        page = [{
            "userId": SYNTHETIC_REMNAWAVE_ID_BASE + index,
            "hwid": f"perf-hwid-{index:08x}",
            "platform": "linux",
            "osVersion": "synthetic-1",
            "deviceModel": "performance-runner",
            "userAgent": "synthetic-performance-client",
            "requestIp": f"2001:db8::{index + 1:x}",
            "createdAt": now,
            "updatedAt": now,
        } for index in range(start, stop)]
        return page, users

    async def get_nodes():
        return [{
            "uuid": f"perf-node-{index}",
            "name": f"Performance node {index}",
            "isConnected": True,
            "isDisabled": False,
        } for index in range(2)]

    async def trigger(node_uuid: str):
        return f"perf-job-{node_uuid.rsplit('-', 1)[1]}"

    async def poll(job_id: str, client=None):
        nonlocal poll_calls
        poll_calls += 1
        node_index = int(job_id.rsplit("-", 1)[1])
        last_seen = (MOCK_NOW - timedelta(seconds=1 - node_index)).isoformat()
        return {
            "isCompleted": True,
            "isFailed": False,
            "result": {
                "success": True,
                "users": [{
                    "userId": SYNTHETIC_REMNAWAVE_ID_BASE + index,
                    "ips": [{"ip": f"2001:db8::{index + 1:x}", "lastSeen": last_seen}],
                } for index in range(users)],
            },
        }

    async def immediate_sleep(_delay: float) -> None:
        return None

    patch(remnawave, "get_all_hwid_devices_page", devices_page)
    patch(remnawave, "get_all_nodes", get_nodes)
    patch(remnawave, "trigger_fetch_node_connections", trigger)
    patch(remnawave, "get_node_connections_result", poll)
    patch(remnawave, "_client", lambda: _NoopAsyncContext())
    patch(remnawave_sync.asyncio, "sleep", immediate_sleep)

    def restore() -> None:
        for obj, attr, value in reversed(patches):
            setattr(obj, attr, value)

    return remnawave_sync, restore, lambda: {"device_pages": page_calls, "node_polls": poll_calls}


async def _run_remnawave(users: int) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.database import AsyncSessionFactory
    from app.models import RemnawaveUserDevice, RemnawaveUserIp

    module, restore, mock_counts = _install_remnawave_mocks(users)
    try:
        async with AsyncSessionFactory() as db:
            await module._sync_hwid_devices(db)
            published = await module._sync_sessions(db)
    finally:
        restore()

    async with AsyncSessionFactory() as db:
        devices = int(await db.scalar(select(func.count()).select_from(RemnawaveUserDevice)) or 0)
        ips = int(await db.scalar(select(func.count()).select_from(RemnawaveUserIp)) or 0)
    return {
        "entrypoint": "tasks:remnawave_sync._sync_hwid_devices + _sync_sessions with generated node/page mocks",
        "devices_published": devices,
        "ips_published": ips,
        "sessions_published": bool(published),
        "mock_calls": mock_counts(),
        "external_calls": 0,
    }


async def _http_pool_probe(requests: int) -> dict[str, Any]:
    import httpx

    connections = 0
    server_requests = 0

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections, server_requests
        connections += 1
        try:
            while True:
                first = await reader.readline()
                if not first:
                    break
                while True:
                    header = await reader.readline()
                    if header in (b"\r\n", b"\n", b""):
                        break
                server_requests += 1
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    host, port = server.sockets[0].getsockname()[:2]
    url = f"http://{host}:{port}/health"

    async def run_variant(reuse: bool) -> dict[str, Any]:
        nonlocal connections, server_requests
        conn_start = connections
        request_start = server_requests
        latencies: list[float] = []
        created_clients = 0
        if reuse:
            created_clients = 1
            async with httpx.AsyncClient(timeout=5.0, limits=httpx.Limits(
                max_connections=10, max_keepalive_connections=10,
            )) as client:
                for _ in range(requests):
                    started = time.perf_counter()
                    response = await client.get(url)
                    response.raise_for_status()
                    latencies.append(time.perf_counter() - started)
        else:
            for _ in range(requests):
                created_clients += 1
                async with httpx.AsyncClient(timeout=5.0) as client:
                    started = time.perf_counter()
                    response = await client.get(url)
                    response.raise_for_status()
                    latencies.append(time.perf_counter() - started)
        return {
            "client_lifecycle": "one shared AsyncClient" if reuse else "new AsyncClient per request",
            "requests": requests,
            "clients_created": created_clients,
            "server_connections_accepted": connections - conn_start,
            "server_requests_received": server_requests - request_start,
            "request_latency_p50_seconds": _percentile(latencies, 0.50),
            "request_latency_p95_seconds": _percentile(latencies, 0.95),
            "request_latency_mean_seconds": round(statistics.mean(latencies), 6) if latencies else None,
        }

    try:
        fresh = await run_variant(False)
        pooled = await run_variant(True)
    finally:
        server.close()
        await server.wait_closed()
    return {
        "entrypoint": "synthetic local HTTP/1.1 keep-alive probe; not an application endpoint",
        "variants": {"fresh_client": fresh, "shared_client": pooled},
        "external_calls": 0,
    }


async def _reset_for_repeat(name: str, context: dict[str, Any]) -> None:
    if name == "bulk":
        await _reset_bulk_job(int(context["bulk_job_id"]))


async def _run_scenario(name: str, context: dict[str, Any]) -> Any:
    if name == "stats":
        return await _run_stats(int(context["stats_requests"]))
    if name == "checker":
        return await _run_checker()
    if name == "autopay":
        return await _run_autopay()
    if name == "bulk":
        return await _run_bulk(int(context["bulk_job_id"]))
    if name == "remnawave":
        return await _run_remnawave(int(context["users"]))
    if name == "http_pool":
        return await _http_pool_probe(int(context["http_requests"]))
    raise ValueError(f"unknown scenario {name}")


_EXPLAIN_SQL = {
    "user_stats": """
        SELECT count(*) AS total,
               count(*) FILTER (WHERE trial_used IS TRUE) AS trial,
               count(*) FILTER (WHERE subscription_status = 'active') AS active,
               count(*) FILTER (WHERE is_banned IS TRUE) AS banned,
               coalesce(sum(balance), 0) AS total_balance
        FROM users
    """,
    "pending_payment_scan": """
        SELECT id, created_at, last_checked_at, status_check_requested_at,
               provider_confirmed_status, provider_expires_at
        FROM payments
        WHERE status = 'pending'
          AND provider IN ('heleket', 'platega', 'moxin', '2328pay')
        ORDER BY id
        LIMIT 500
    """,
    "autopay_eligible_users": """
        SELECT u.id
        FROM users u
        WHERE u.subscription_status = 'active'
          AND u.autopay_enabled IS TRUE
          AND u.current_plan_period_id IS NOT NULL
          AND u.subscription_expires_at IS NOT NULL
          AND u.telegram_id >= 7000000000
          AND NOT EXISTS (
              SELECT 1 FROM autopay_attempts a
              WHERE a.user_id = u.id AND a.cycle_expires_at = u.subscription_expires_at
          )
    """,
}


async def _collect_explains(engine) -> dict[str, Any]:
    from sqlalchemy import text

    results: dict[str, Any] = {}
    async with engine.connect() as connection:
        for name, sql in _EXPLAIN_SQL.items():
            try:
                value = await connection.scalar(text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"))
                results[name] = value
            except Exception as exc:
                results[name] = {"error_type": type(exc).__name__, "message": str(exc)[:300]}
    return results


def _select_plan_candidates(name: str, statements: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
    candidates = []
    for statement, parameters in statements:
        lower = statement.lower()
        if not lower.lstrip().startswith("select") or " for update" in lower:
            continue
        if name == "stats" and "users" not in lower:
            continue
        if name == "checker" and "payments" not in lower:
            continue
        if name == "autopay" and not ("users" in lower or "autopay_attempts" in lower):
            continue
        if name == "bulk" and "users" not in lower:
            continue
        candidates.append((statement, parameters))

    if name == "autopay":
        candidates.sort(key=lambda item: (
            "autopay_attempts" not in item[0].lower(),
            "not exists" not in item[0].lower(),
        ))

    selected: list[tuple[str, Any]] = []
    seen: set[str] = set()
    for statement, parameters in candidates:
        fingerprint = hashlib.sha256(" ".join(statement.split()).encode("utf-8")).hexdigest()
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        selected.append((statement, parameters))
        if len(selected) >= 2:
            break
    return selected


async def _collect_actual_explains(engine, candidates: dict[str, list[tuple[str, Any]]]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for scenario, queries in candidates.items():
        scenario_results = []
        for index, (statement, parameters) in enumerate(queries, start=1):
            try:
                async with engine.connect() as connection:
                    result = await connection.exec_driver_sql(
                        f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {statement}",
                        parameters,
                    )
                    plan = result.scalar_one()
                scenario_results.append({"query_index": index, "plan": plan})
            except Exception as exc:
                scenario_results.append({
                    "query_index": index,
                    "error_type": type(exc).__name__,
                    "message": str(exc)[:300],
                })
        results[scenario] = scenario_results
    return results


def _aggregate_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    durations = [float(row["elapsed_seconds"]) for row in runs]
    return {
        "runs": runs,
        "elapsed_seconds_for_three_repeats": {
            "observations": durations,
            "median": _percentile(durations, 0.50),
            "min": min(durations) if durations else None,
            "max": max(durations) if durations else None,
            "mean": round(statistics.mean(durations), 6) if durations else None,
        },
        "result_stable_across_repeats": len({json.dumps(row["result"], sort_keys=True, default=_json_default) for row in runs}) <= 1,
    }


async def _run(args, source_root: Path, scenarios: tuple[str, ...]) -> dict[str, Any]:
    from sqlalchemy import event, text

    from app.config import settings
    from app.database import AsyncSessionFactory, engine
    from loadtest_dataset import _guard, seed_data

    _guard(settings.database_url)
    if args.seed:
        async with engine.begin() as connection:
            name = await connection.scalar(text("SELECT current_database()"))
            if not name.startswith("ttxvpn_performance"):
                raise SystemExit("--seed requires a dedicated ttxvpn_performance database")
            real_users = await connection.scalar(text(
                "SELECT count(*) FROM users WHERE telegram_id IS NULL OR telegram_id < 7000000000 "
                "OR username IS NULL OR left(username, 9) <> 'loadtest_'"
            ))
            if real_users:
                raise SystemExit("refusing to reset a benchmark database containing non-synthetic users")
            await connection.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
        seeded = await seed_data(args.users, replace=True)
    else:
        seeded = None
    dataset = await _validate_dataset(args.users)
    if dataset["autopay_attempts"] == 0 and "autopay" in scenarios:
        raise SystemExit("autopay benchmark requires pre-seeded attempts for eligible users; run with --seed")

    counter = SQLCounter()
    event.listen(engine.sync_engine, "before_cursor_execute", counter.before_cursor_execute)
    context: dict[str, Any] = {
        "users": args.users,
        "http_requests": args.http_requests,
        "stats_requests": args.stats_requests,
    }
    if "bulk" in scenarios:
        context["bulk_job_id"] = await _create_bulk_job()

    source_file = Path(sys.modules["app"].__file__).resolve()
    try:
        from sqlalchemy import text

        async with engine.connect() as connection:
            version = await connection.scalar(text("SELECT version()"))
            db_name = await connection.scalar(text("SELECT current_database()"))
        result: dict[str, Any] = {
            "format_version": 1,
            "label": args.label,
            "source_root": str(source_root),
            "app_module": str(source_file),
            "users_requested": args.users,
            "repeats_requested": args.repeats,
            "warmup_runs_per_scenario": 1,
            "database": {"name": db_name, "url_host": settings.database_url.split("@")[-1].split("/")[0]},
            "postgres_version": version,
            "dataset": dataset,
            "seed_result": seeded,
            "scenario_notes": {
                "stats": "service call, not an HTTP/ASGI request",
                "checker": "periodic checker; synthetic due subset; provider check mocked",
                "autopay": "all eligible users have a pre-seeded future attempt; repeat is a no-op",
                "bulk": "service task; stable user snapshot workload; callback is replaced by a no-op",
                "remnawave": "database sync functions with generated paginated HWID and node/IP responses",
                "http_pool": "synthetic local HTTP/1.1 keep-alive probe, no external network",
                "resources": "process CPU and sampled RSS; pg_stat_wal is cluster-wide and may include concurrent databases",
            },
            "scenarios": {},
        }

        for name in scenarios:
            await _reset_for_repeat(name, context)
            await _run_scenario(name, context)
            await _reset_for_repeat(name, context)
            runs = []
            for repeat in range(1, args.repeats + 1):
                await _reset_for_repeat(name, context)
                metrics, value, statements = await _measure(
                    lambda name=name: _run_scenario(name, context),
                    engine=engine,
                    counter=counter,
                    database_workload=name != "http_pool",
                )
                runs.append({"repeat": repeat, **metrics, "result": value})
                if args.capture_explains:
                    context.setdefault("plan_candidates", {}).setdefault(name, _select_plan_candidates(name, statements))
                print(
                    f"{name} repeat {repeat}/{args.repeats}: "
                    f"{metrics['elapsed_seconds']:.3f}s, sql={metrics['sql_statements']}, "
                    f"cpu={metrics['process_cpu_seconds']:.3f}s, "
                    f"rss_peak={metrics['process_rss_peak_sampled_bytes'] / 1024 / 1024:.1f} MiB",
                    file=sys.stderr,
                    flush=True,
                )
            result["scenarios"][name] = _aggregate_runs(runs)

        if args.capture_explains:
            result["explain_analyze_buffers"] = {
                "captured_service_queries": await _collect_actual_explains(
                    engine, context.get("plan_candidates", {})
                ),
                "representative_templates": await _collect_explains(engine),
            }
        return result
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", counter.before_cursor_execute)
        from app.services.worker_lock import close_pool

        await close_pool()
        await engine.dispose()


def _parse_args():
    parser = argparse.ArgumentParser(
        description="Synthetic performance workloads for an isolated development/test database."
    )
    parser.add_argument("--users", type=int, choices=(1_000, 10_000, 100_000), default=1_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenarios", default=",".join(DEFAULT_SCENARIOS),
                        help="comma-separated: " + ", ".join(DEFAULT_SCENARIOS))
    parser.add_argument("--http-requests", type=int, default=100)
    parser.add_argument("--stats-requests", type=int, default=100)
    parser.add_argument("--seed", action="store_true", help="replace and seed exact synthetic rows first")
    parser.add_argument("--skip-explain", action="store_true", help="skip EXPLAIN ANALYZE BUFFERS")
    parser.add_argument("--label", default="unlabeled", help="source label stored in result JSON")
    parser.add_argument("--source-root", help="directory containing app/; defaults to the backend root")
    parser.add_argument("--output", type=output_path, help="write JSON to a file inside the project (default: stdout)")
    args = parser.parse_args()
    if args.repeats != 3:
        parser.error("--repeats must be 3 for comparable measurements")
    if args.http_requests <= 0:
        parser.error("--http-requests must be greater than zero")
    if args.stats_requests <= 0:
        parser.error("--stats-requests must be greater than zero")
    args.capture_explains = not args.skip_explain
    selected = tuple(dict.fromkeys(value.strip() for value in args.scenarios.split(",") if value.strip()))
    unknown = sorted(set(selected) - SCENARIOS)
    if unknown or not selected:
        parser.error(f"unknown or empty scenario list: {unknown or args.scenarios!r}")
    return args, selected


def main() -> None:
    args, scenarios = _parse_args()
    source_root = _load_source_path(args.source_root)
    result = asyncio.run(_run(args, source_root, scenarios))
    write_result(json.dumps(result, ensure_ascii=False, indent=2, default=_json_default) + "\n", args.output)


if __name__ == "__main__":
    main()
