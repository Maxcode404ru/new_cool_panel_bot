"""Safe operator inspection and resolution for Remnawave profile cleanup jobs.

Usage (from the backend application directory with DATABASE_URL configured)::

    python -m scripts.remnawave_profile_cleanup list [--status blocked]
    python -m scripts.remnawave_profile_cleanup retry JOB_ID --confirm
    python -m scripts.remnawave_profile_cleanup confirm-absent JOB_ID --confirm
    python -m scripts.remnawave_profile_cleanup cancel JOB_ID --confirm

The script never calls Remnawave and never prints credentials, tokens,
subscription URLs, snapshots or usernames.  ``retry`` only requeues a blocked
intent; the scheduler repeats ownership and remote identity checks before any
DELETE.  ``confirm-absent`` and ``cancel`` require explicit ``--confirm`` after
the operator has independently checked the remote panel state.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.services.remnawave_profile_cleanup import (
    list_cleanup_jobs,
    resolve_blocked_cleanup_job,
    retry_blocked_cleanup_job,
)


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else "-"


def _render(job) -> str:
    return (
        f"id={job.id} profile_id={job.remnawave_profile_id} "
        f"source_user_id={job.source_user_id or '-'} "
        f"canonical_user_id={job.canonical_user_id or '-'} "
        f"reason={job.reason} status={job.status} attempts={job.attempt_count} "
        f"error={job.error_code or '-'} resolution={job.resolution or '-'} "
        f"next_attempt_at={_iso(job.next_attempt_at)} "
        f"last_attempt_at={_iso(job.last_attempt_at)} "
        f"completed_at={_iso(job.completed_at)}"
    )


async def _run(args: argparse.Namespace) -> int:
    engine = create_async_engine(_database_url(), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with factory() as db:
            if args.command == "list":
                jobs = await list_cleanup_jobs(
                    db, after_id=args.after_id, limit=args.limit, status=args.status
                )
                for job in jobs:
                    print(_render(job))
                print(f"count={len(jobs)}")
                return 0
            if not args.confirm:
                print("explicit --confirm is required for this operator action", file=sys.stderr)
                return 2
            if args.command == "retry":
                job = await retry_blocked_cleanup_job(db, args.job_id)
            elif args.command == "confirm-absent":
                job = await resolve_blocked_cleanup_job(
                    db,
                    args.job_id,
                    resolution="operator_confirmed_absent",
                    require_no_active_owner=True,
                )
            elif args.command == "cancel":
                job = await resolve_blocked_cleanup_job(
                    db,
                    args.job_id,
                    resolution="operator_cancelled",
                )
            else:
                return 2
            if job is None:
                print("job is missing or not in blocked status; nothing changed", file=sys.stderr)
                return 1
            print(_render(job))
            return 0
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    list_parser = sub.add_parser("list", help="list safe cleanup job status fields")
    list_parser.add_argument(
        "--status",
        choices=("pending", "dispatching", "completed", "blocked"),
        default=None,
    )
    list_parser.add_argument("--after-id", type=int, default=0)
    list_parser.add_argument("--limit", type=int, default=100)
    for name in ("retry", "confirm-absent", "cancel"):
        action = sub.add_parser(name)
        action.add_argument("job_id", type=int)
        action.add_argument("--confirm", action="store_true")
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        return asyncio.run(_run(args))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — report only the class, never secrets
        print(f"operator command failed ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
