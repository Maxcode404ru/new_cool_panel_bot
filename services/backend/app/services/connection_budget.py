import logging
from dataclasses import dataclass

from sqlalchemy import text

from app.config import settings
from app.database import AsyncSessionFactory

logger = logging.getLogger(__name__)

DIRECT_CONNECTIONS_PER_WORKER = 2
SCHEDULER_PROCESSES = 1

MAINTENANCE_RESERVE = 10


@dataclass(frozen=True)
class ConnectionBudget:
    workers: int
    pool_size: int
    max_overflow: int
    server_max_connections: int | None
    scheduler_processes: int = SCHEDULER_PROCESSES
    worker_lock_pool_size: int = DIRECT_CONNECTIONS_PER_WORKER

    @property
    def per_worker(self) -> int:
        return self.pool_size + self.max_overflow + max(
            DIRECT_CONNECTIONS_PER_WORKER, self.worker_lock_pool_size
        )

    @property
    def peak(self) -> int:
        return (self.workers + self.scheduler_processes) * self.per_worker

    @property
    def required(self) -> int:
        return self.peak + MAINTENANCE_RESERVE

    @property
    def fits(self) -> bool | None:
        if self.server_max_connections is None:
            return None
        return self.required <= self.server_max_connections


async def read_server_max_connections() -> int | None:
    try:
        async with AsyncSessionFactory() as db:
            value = await db.scalar(text("SHOW max_connections"))
        return int(value)
    except Exception as exc:  # noqa: BLE001 — reporting only
        logger.warning("Could not read PostgreSQL max_connections: %s", exc)
        return None


async def check_connection_budget() -> ConnectionBudget:
    budget = ConnectionBudget(
        workers=max(1, settings.backend_workers),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        server_max_connections=await read_server_max_connections(),
        worker_lock_pool_size=settings.worker_lock_pool_size,
    )

    if budget.server_max_connections is None:
        logger.info(
            "Database connection budget: %d API workers + %d scheduler process "
            "x %d = %d peak connections (server limit unknown)",
            budget.workers, budget.scheduler_processes, budget.per_worker, budget.peak,
        )
        return budget

    if budget.fits:
        logger.info(
            "Database connection budget: %d API workers + %d scheduler process "
            "x %d = %d peak, +%d reserve, server max_connections=%d",
            budget.workers, budget.scheduler_processes, budget.per_worker, budget.peak,
            MAINTENANCE_RESERVE, budget.server_max_connections,
        )
    else:
        logger.error(
            "CONFIGURATION RISK: the database connection budget exceeds the server. "
            "%d API workers + %d scheduler process x (pool %d + overflow %d + %d direct) "
            "= %d peak connections, "
            "plus %d reserved for migrations and maintenance, against "
            "max_connections=%d. Under peak load workers will fail to check out a "
            "connection and requests will time out. Lower DB_POOL_SIZE / "
            "DB_MAX_OVERFLOW / BACKEND_WORKERS, disable the scheduler deployment, or "
            "raise max_connections.",
            budget.workers, budget.scheduler_processes, budget.pool_size, budget.max_overflow,
            DIRECT_CONNECTIONS_PER_WORKER, budget.peak,
            MAINTENANCE_RESERVE, budget.server_max_connections,
        )
    return budget
