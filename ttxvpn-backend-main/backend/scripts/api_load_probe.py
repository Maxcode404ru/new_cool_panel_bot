from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

WARMUP_REQUESTS = 20
DEFAULT_REQUESTS = 100
DEFAULT_CONCURRENCY = 10
AUTH_USER_COUNT = 20
RSS_SAMPLE_SECONDS = 0.02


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


def _latency_summary(values: list[float]) -> dict[str, float | None]:
    return {
        "p50_seconds": _percentile(values, 0.50),
        "p95_seconds": _percentile(values, 0.95),
        "p99_seconds": _percentile(values, 0.99),
        "mean_seconds": round(statistics.mean(values), 6) if values else None,
    }


class SQLCounter:
    def __init__(self) -> None:
        self.count = 0

    def before_cursor_execute(self, *_args) -> None:
        self.count += 1

    def reset(self) -> None:
        self.count = 0


class ProcessSampler:
    def __init__(self) -> None:
        import psutil

        self._process = psutil.Process(os.getpid())
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._rss_start = 0
        self._rss_peak = 0
        self._cpu_start = 0.0
        self._cpu_end = 0.0

    def _sample(self) -> None:
        while not self._stop.is_set():
            try:
                self._rss_peak = max(self._rss_peak, self._process.memory_info().rss)
                times = self._process.cpu_times()
                self._cpu_end = times.user + times.system
            except Exception:
                pass
            self._stop.wait(RSS_SAMPLE_SECONDS)

    def start(self) -> None:
        self._rss_start = self._process.memory_info().rss
        self._rss_peak = self._rss_start
        times = self._process.cpu_times()
        self._cpu_start = times.user + times.system
        self._cpu_end = self._cpu_start
        self._thread = threading.Thread(target=self._sample, name="api-probe-rss", daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, int | float | str]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        self._rss_peak = max(self._rss_peak, self._process.memory_info().rss)
        times = self._process.cpu_times()
        self._cpu_end = times.user + times.system
        return {
            "process_cpu_seconds": round(max(self._cpu_end - self._cpu_start, 0.0), 6),
            "process_rss_start_bytes": int(self._rss_start),
            "process_rss_peak_sampled_bytes": int(self._rss_peak),
            "process_rss_end_bytes": int(self._process.memory_info().rss),
            "rss_sample_interval_ms": int(RSS_SAMPLE_SECONDS * 1000),
            "rss_sampling_note": "psutil RSS sampling can miss short spikes",
        }


class PoolSampler:
    def __init__(self, pool) -> None:
        self._pool = pool
        self._task: asyncio.Task | None = None
        self.peak_checked_out = 0

    def _read_checked_out(self) -> int:
        try:
            return int(self._pool.checkedout())
        except (AttributeError, TypeError):
            return 0

    async def _sample(self) -> None:
        while True:
            self.peak_checked_out = max(self.peak_checked_out, self._read_checked_out())
            await asyncio.sleep(0.005)

    def start(self) -> None:
        self.peak_checked_out = self._read_checked_out()
        self._task = asyncio.create_task(self._sample())

    async def stop(self) -> dict[str, int | None | str]:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        try:
            size = int(self._pool.size())
            max_overflow = int(self._pool._max_overflow)
            capacity = size + max_overflow
        except (AttributeError, TypeError):
            capacity = None
        return {
            "db_pool_peak_checked_out": self.peak_checked_out,
            "db_pool_capacity": capacity,
            "db_pool_checkout_wait_seconds": None,
            "db_pool_checkout_wait_note": "not exposed by public SQLAlchemy pool events",
        }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Exercise real API routes through ASGI with seeded users in an isolated performance database."
    )
    parser.add_argument("--source-root", help="directory containing app/; defaults to the backend root")
    parser.add_argument("--requests", type=int, default=DEFAULT_REQUESTS)
    parser.add_argument("--warmup", type=int, default=WARMUP_REQUESTS)
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    parser.add_argument("--with-background", action="store_true")
    parser.add_argument("--output", type=Path, help="JSON output path; defaults to stdout")
    args = parser.parse_args()
    if args.requests <= 0:
        parser.error("--requests must be greater than zero")
    if args.warmup < 0:
        parser.error("--warmup cannot be negative")
    requests_per_user = math.ceil((args.warmup + args.requests) / AUTH_USER_COUNT)
    if requests_per_user > 120:
        parser.error("the request count must stay below 120 requests per synthetic user to leave room under the default global rate limit")
    if args.concurrency <= 0 or args.concurrency > 50:
        parser.error("--concurrency must be between 1 and 50")
    return args


def _assert_isolated_database(database_url: str) -> str:
    from urllib.parse import urlsplit

    database_name = urlsplit(database_url).path.rsplit("/", 1)[-1].split("?", 1)[0].lower()
    if "performance" not in database_name or not any(token in database_name for token in ("dev", "test")):
        raise SystemExit(
            "API probe requires an isolated database whose name contains 'performance' and either 'dev' or 'test'."
        )
    return database_name


async def _load_auth_users() -> list[dict[str, Any]]:
    from sqlalchemy import select

    from app.database import AsyncSessionFactory
    from app.models import User
    from app.services import telegram_auth
    from loadtest_dataset import SYNTHETIC_TELEGRAM_ID_BASE, USERNAME_PREFIX

    async with AsyncSessionFactory() as db:
        rows = (await db.execute(
            select(User.id, User.telegram_id)
            .where(
                User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
                User.telegram_id < SYNTHETIC_TELEGRAM_ID_BASE + 100_000,
                User.username.startswith(USERNAME_PREFIX, autoescape=True),
            )
            .order_by(User.id)
            .limit(AUTH_USER_COUNT)
        )).all()
    if len(rows) < AUTH_USER_COUNT:
        raise SystemExit(
            f"API probe needs at least {AUTH_USER_COUNT} seeded synthetic users; found {len(rows)}."
        )
    return [
        {
            "user_id": int(user_id),
            "telegram_id": int(telegram_id),
            "token": telegram_auth.create_session_token(
                user_id=int(user_id), telegram_id=int(telegram_id), permissions=[]
            ),
        }
        for user_id, telegram_id in rows
    ]


async def _assert_background_is_safe() -> dict[str, int | str]:
    from sqlalchemy import func, select

    from app.database import AsyncSessionFactory
    from app.models import AutopayAttempt, Payment, User
    from app.services.payment_settings import get_payment_settings
    from loadtest_dataset import SYNTHETIC_TELEGRAM_ID_BASE, MAX_SYNTHETIC_USERS

    now = datetime.now(timezone.utc)
    synthetic_users = select(User.id).where(
        User.telegram_id >= SYNTHETIC_TELEGRAM_ID_BASE,
        User.telegram_id < SYNTHETIC_TELEGRAM_ID_BASE + MAX_SYNTHETIC_USERS,
    )
    async with AsyncSessionFactory() as db:
        due_attempts = int(await db.scalar(select(func.count()).select_from(AutopayAttempt).where(
            AutopayAttempt.user_id.in_(synthetic_users),
            AutopayAttempt.status == "pending",
            AutopayAttempt.scheduled_for <= now,
        )) or 0)
        recoverable_attempts = int(await db.scalar(select(func.count()).select_from(AutopayAttempt).where(
            AutopayAttempt.user_id.in_(synthetic_users),
            AutopayAttempt.status.in_(("charging", "charged_pending_provision")),
        )) or 0)
        future_attempts = int(await db.scalar(select(func.count()).select_from(AutopayAttempt).where(
            AutopayAttempt.user_id.in_(synthetic_users),
            AutopayAttempt.status == "pending",
            AutopayAttempt.scheduled_for > now,
        )) or 0)
        missing_cycles = int(await db.scalar(select(func.count()).select_from(User).where(
            User.id.in_(synthetic_users),
            User.subscription_status == "active",
            User.autopay_enabled.is_(True),
            User.current_plan_period_id.isnot(None),
            User.subscription_expires_at.isnot(None),
            ~select(AutopayAttempt.id).where(
                AutopayAttempt.user_id == User.id,
                AutopayAttempt.cycle_expires_at == User.subscription_expires_at,
            ).exists(),
        )) or 0)
        payment_settings = await get_payment_settings(db)
        max_age = timedelta(hours=payment_settings.check_max_hours)
        timeout_cutoff = now - max_age
        timeout_candidates = int(await db.scalar(select(func.count()).select_from(Payment).where(
            Payment.user_id.in_(synthetic_users),
            Payment.status == "pending",
            Payment.provider.in_(("heleket", "platega", "moxin", "2328pay")),
            Payment.status_check_requested_at.is_(None),
            Payment.provider_confirmed_status.is_(None),
            func.greatest(Payment.created_at, func.coalesce(Payment.provider_expires_at, Payment.created_at)) < timeout_cutoff,
        )) or 0)
        payment_time_anchor = await db.scalar(select(func.max(Payment.last_checked_at)).where(
            Payment.user_id.in_(synthetic_users),
            Payment.status == "pending",
            Payment.provider.in_(("heleket", "platega", "moxin", "2328pay")),
        ))
    if due_attempts or recoverable_attempts or missing_cycles or timeout_candidates or not future_attempts:
        raise SystemExit(
            "--with-background requires only future pre-seeded autopay attempts and no payment timeouts; "
            f"due={due_attempts}, recoverable={recoverable_attempts}, missing_cycles={missing_cycles}, "
            f"payment_timeouts={timeout_candidates}, future={future_attempts}. Reseed the isolated performance DB."
        )
    if payment_time_anchor is None:
        raise SystemExit("--with-background requires pending synthetic payments with last_checked_at timestamps.")
    return {
        "future_pending_autopay_attempts": future_attempts,
        "due_pending_autopay_attempts": due_attempts,
        "recoverable_autopay_attempts": recoverable_attempts,
        "eligible_users_missing_cycle_attempts": missing_cycles,
        "pending_payment_timeout_candidates": timeout_candidates,
        "payment_checker_time_anchor": payment_time_anchor.isoformat(),
    }


def _request_path(request_index: int, user_index: int) -> str:
    round_index = request_index // AUTH_USER_COUNT
    return "/api/plans" if (round_index + user_index) % 2 == 0 else "/api/me"


async def _request_one(client, users: list[dict[str, Any]], index: int) -> dict[str, Any]:
    user_index = index % len(users)
    user = users[user_index]
    path = _request_path(index, user_index)
    started = time.perf_counter()
    try:
        response = await client.get(path, headers={"Authorization": f"Bearer {user['token']}"})
        elapsed = time.perf_counter() - started
        payload_type = None
        payload_error = None
        try:
            payload = response.json()
            payload_type = "list" if isinstance(payload, list) else "object" if isinstance(payload, dict) else type(payload).__name__
        except (ValueError, json.JSONDecodeError):
            payload_error = "invalid_json"
        expected_type = "list" if path == "/api/plans" else "object"
        return {
            "path": path,
            "status": int(response.status_code),
            "elapsed_seconds": elapsed,
            "payload_type": payload_type,
            "error": payload_error or ("unexpected_payload_type" if response.status_code == 200 and payload_type != expected_type else None),
        }
    except Exception as exc:
        return {
            "path": path,
            "status": None,
            "elapsed_seconds": time.perf_counter() - started,
            "payload_type": None,
            "error": type(exc).__name__,
        }


async def _issue_requests(client, users: list[dict[str, Any]], count: int, start_index: int, concurrency: int) -> list[dict[str, Any]]:
    semaphore = asyncio.Semaphore(concurrency)

    async def run(index: int) -> dict[str, Any]:
        async with semaphore:
            return await _request_one(client, users, index)

    return await asyncio.gather(*(run(start_index + index) for index in range(count)))


def _summarize_requests(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    status_counts: Counter[str] = Counter()
    errors: list[dict[str, Any]] = []
    for row in results:
        by_path[row["path"]].append(row)
        status_counts[str(row["status"] if row["status"] is not None else "transport_error")] += 1
        if row["status"] != 200 or row["error"]:
            errors.append({"path": row["path"], "status": row["status"], "error": row["error"]})
    per_endpoint = {}
    for path, rows in sorted(by_path.items()):
        latencies = [float(row["elapsed_seconds"]) for row in rows]
        endpoint_statuses = Counter(str(row["status"] if row["status"] is not None else "transport_error") for row in rows)
        per_endpoint[path] = {
            "requests": len(rows),
            "status_counts": dict(sorted(endpoint_statuses.items())),
            "latency": _latency_summary(latencies),
        }
    latencies = [float(row["elapsed_seconds"]) for row in results]
    return {
        "requests": len(results),
        "successful_http_200": sum(row["status"] == 200 and row["error"] is None for row in results),
        "status_counts": dict(sorted(status_counts.items())),
        "latency": _latency_summary(latencies),
        "per_endpoint": per_endpoint,
        "error_count": len(errors),
        "errors": errors[:20],
    }


async def _run_checker(anchor: datetime) -> dict[str, Any]:
    from app.services import payment_checker

    if not hasattr(payment_checker, "_run_once") or not hasattr(payment_checker, "check_payment_by_id"):
        raise RuntimeError("background probe requires payment_checker._run_once and check_payment_by_id")
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=timezone.utc)

    original = payment_checker.check_payment_by_id
    original_datetime = payment_checker.datetime
    check_count = 0

    class FrozenDateTime(original_datetime):
        @classmethod
        def now(cls, tz=None):
            return anchor.replace(tzinfo=None) if tz is None else anchor.astimezone(tz)

    async def mock_check(_payment_id: int, *, confirmation_method: str) -> str:
        nonlocal check_count
        check_count += 1
        return "pending"

    payment_checker.check_payment_by_id = mock_check
    payment_checker.datetime = FrozenDateTime
    try:
        await payment_checker._run_once()
    finally:
        payment_checker.check_payment_by_id = original
        payment_checker.datetime = original_datetime
    return {
        "entrypoint": "payment_checker._run_once with check_payment_by_id mocked",
        "mocked_provider_checks": check_count,
        "fixed_time_anchor": anchor.isoformat(),
        "external_calls": 0,
    }


async def _run_autopay() -> dict[str, Any]:
    from app.database import AsyncSessionFactory
    from app.services import autopay

    async with AsyncSessionFactory() as db:
        await autopay.run_tick(db)
    return {
        "entrypoint": "autopay.run_tick with all attempts preflighted as future",
        "completed": True,
        "external_calls": 0,
    }


async def _close_runtime_resources(engine) -> list[str]:
    cleanup_errors = []
    try:
        from app.services import http_clients

        await http_clients.close()
    except ImportError:
        pass
    except Exception as exc:
        cleanup_errors.append(f"http_clients:{type(exc).__name__}")
    try:
        from app.services.worker_lock import close_pool

        await close_pool()
    except ImportError:
        pass
    except Exception as exc:
        cleanup_errors.append(f"worker_lock:{type(exc).__name__}")
    try:
        await engine.dispose()
    except Exception as exc:
        cleanup_errors.append(f"engine:{type(exc).__name__}")
    return cleanup_errors


async def _run_probe(args: argparse.Namespace, source_root: Path) -> dict[str, Any]:
    import httpx
    from sqlalchemy import event, func, select

    from app.config import settings
    from app.database import engine
    from app.main import app
    from app.models import User

    database_name = _assert_isolated_database(settings.database_url)
    auth_users = await _load_auth_users()
    async with engine.connect() as connection:
        total_users = int(await connection.scalar(select(func.count()).select_from(User)) or 0)
        synthetic_users = int(await connection.scalar(select(func.count()).select_from(User).where(
            User.telegram_id >= min(user["telegram_id"] for user in auth_users),
            User.telegram_id < min(user["telegram_id"] for user in auth_users) + 100_000,
        )) or 0)
    if total_users != synthetic_users:
        raise SystemExit(
            "API probe requires the isolated performance DB to contain only synthetic load-test users; "
            f"users={total_users}, synthetic={synthetic_users}."
        )
    background_preflight = await _assert_background_is_safe() if args.with_background else None

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 43120)),
        base_url="http://performance.invalid",
        timeout=30.0,
    ) as client:
        warmup = await _issue_requests(client, auth_users, args.warmup, 0, args.concurrency)
        counter = SQLCounter()
        event.listen(engine.sync_engine, "before_cursor_execute", counter.before_cursor_execute)
        counter.reset()
        process_sampler = ProcessSampler()
        pool_sampler = PoolSampler(engine.pool)
        from app.services.pool_metrics import pool_metrics

        checkout_timeouts_before = pool_metrics.checkout_timeouts
        process_sampler.start()
        pool_sampler.start()
        started = time.perf_counter()
        background: dict[str, Any] | None = None
        try:
            request_task = asyncio.create_task(
                _issue_requests(client, auth_users, args.requests, args.warmup, args.concurrency)
            )
            if args.with_background:
                async def run_background() -> tuple[dict[str, Any], dict[str, Any]]:
                    checker_anchor = datetime.fromisoformat(
                        str(background_preflight["payment_checker_time_anchor"])
                    )
                    checker_result, autopay_result = await asyncio.gather(
                        _run_checker(checker_anchor), _run_autopay()
                    )
                    return checker_result, autopay_result

                background_task = asyncio.create_task(run_background())
                request_results, background_results = await asyncio.gather(request_task, background_task)
                background = {"payment_checker": background_results[0], "autopay": background_results[1]}
            else:
                request_results = await request_task
            elapsed = time.perf_counter() - started
        finally:
            elapsed = time.perf_counter() - started
            resources = process_sampler.stop()
            pool_resources = await pool_sampler.stop()
            pool_resources["db_pool_checkout_timeouts"] = max(
                pool_metrics.checkout_timeouts - checkout_timeouts_before, 0
            )
            event.remove(engine.sync_engine, "before_cursor_execute", counter.before_cursor_execute)

    warmup_summary = _summarize_requests(warmup)
    request_summary = _summarize_requests(request_results)
    all_success = warmup_summary["error_count"] == 0 and request_summary["error_count"] == 0
    return {
        "format_version": 1,
        "source_root": str(source_root),
        "app_module": str(Path(sys.modules["app"].__file__).resolve()),
        "database_name": database_name,
        "asgi": {"transport": "httpx.ASGITransport", "lifespan_started": False},
        "configuration": {
            "warmup_requests": args.warmup,
            "measured_requests": args.requests,
            "concurrency": args.concurrency,
            "auth_users": len(auth_users),
            "routes": ["/api/plans", "/api/me"],
            "rate_limit_middleware": "enabled",
            "background_enabled": args.with_background,
        },
        "dataset": {"total_users": total_users, "synthetic_users": synthetic_users},
        "warmup": warmup_summary,
        "measured": {
            **request_summary,
            "elapsed_seconds": round(elapsed, 6),
            "requests_per_second": round(args.requests / elapsed, 6) if elapsed > 0 else None,
            "sql_statements_during_measured_window": counter.count,
            **resources,
            **pool_resources,
        },
        "background_preflight": background_preflight,
        "background": background,
        "cleanup_errors": [],
        "all_requests_returned_expected_200": all_success,
        "measurement_note": (
            "Process CPU/RSS cover the measured window. SQL and DB-pool peak include background work when enabled. "
            "The in-process ASGI probe measures route and middleware behavior without starting app lifespan services."
        ),
    }


async def _run(args: argparse.Namespace, source_root: Path) -> dict[str, Any]:
    from app.database import engine

    result: dict[str, Any] | None = None
    cleanup_errors: list[str] = []
    try:
        result = await _run_probe(args, source_root)
    finally:
        cleanup_errors = await _close_runtime_resources(engine)
    result["cleanup_errors"] = cleanup_errors
    return result


def _write_result(result: dict[str, Any], output: Path | None) -> None:
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(payload)
        return
    output_path = output.resolve()
    working_tree = Path.cwd().resolve()
    if not output_path.is_relative_to(working_tree):
        raise SystemExit(f"output path must stay under the current working directory: {working_tree}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(payload, encoding="utf-8")
    print(f"JSON result: {output_path}")


def main() -> None:
    args = _parse_args()
    source_root = _load_source_path(args.source_root)
    result = asyncio.run(_run(args, source_root))
    _write_result(result, args.output)
    if not result["all_requests_returned_expected_200"]:
        raise SystemExit("API probe observed non-200 responses, transport errors, or unexpected response shapes; see the JSON result.")
    if result["cleanup_errors"]:
        raise SystemExit("API probe cleanup was incomplete; see cleanup_errors in the JSON result.")


if __name__ == "__main__":
    main()
