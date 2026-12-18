from contextlib import asynccontextmanager
import hashlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypeVar

import asyncpg

from app.config import settings

logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_pool: asyncpg.Pool | None = None


def _dsn() -> str:
    prefix = "postgresql+asyncpg://"
    if settings.database_url.startswith(prefix):
        return "postgresql://" + settings.database_url[len(prefix):]
    return settings.database_url


def _lock_key(name: str) -> int:
    raw = hashlib.blake2b(name.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(raw, byteorder="big", signed=True)


async def _get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            _dsn(), min_size=0, max_size=settings.worker_lock_pool_size
        )
    return _pool


@asynccontextmanager
async def singleton_lock(name: str) -> AsyncIterator[bool]:
    pool = await _get_pool()
    connection: asyncpg.Connection | None = None
    acquired = False
    key = _lock_key(name)
    try:
        connection = await pool.acquire()
        acquired = bool(await connection.fetchval("SELECT pg_try_advisory_lock($1::bigint)", key))
        if not acquired:
            yield False
            return
        yield True
    finally:
        if connection is not None:
            if acquired:
                try:
                    await connection.fetchval("SELECT pg_advisory_unlock($1::bigint)", key)
                except Exception:
                    logger.warning("Failed to release worker lock %s", name, exc_info=True)
            await pool.release(connection)


async def run_singleton(
    name: str,
    callback: Callable[..., Awaitable[_T]],
    *args,
    **kwargs,
) -> _T | None:
    async with singleton_lock(name) as acquired:
        if not acquired:
            return None
        return await callback(*args, **kwargs)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
