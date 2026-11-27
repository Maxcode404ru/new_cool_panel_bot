import asyncio
from weakref import WeakKeyDictionary

import httpx


MAX_CONNECTIONS = 32
MAX_KEEPALIVE_CONNECTIONS = 16
KEEPALIVE_EXPIRY_SECONDS = 30.0


class _LoopClientPool:
    def __init__(self, *, timeout: float | None = None) -> None:
        self._clients: WeakKeyDictionary[
            asyncio.AbstractEventLoop, httpx.AsyncClient
        ] = WeakKeyDictionary()
        self._timeout = timeout

    def get(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                timeout=self._timeout,
                limits=httpx.Limits(
                    max_connections=MAX_CONNECTIONS,
                    max_keepalive_connections=MAX_KEEPALIVE_CONNECTIONS,
                    keepalive_expiry=KEEPALIVE_EXPIRY_SECONDS,
                ),
            )
            self._clients[loop] = client
        return client

    async def close_current_loop(self) -> None:
        client = self._clients.pop(asyncio.get_running_loop(), None)
        if client is not None and not client.is_closed:
            await client.aclose()


_remnawave_clients = _LoopClientPool()
_telegram_clients = _LoopClientPool(timeout=10.0)


def remnawave_client() -> httpx.AsyncClient:
    return _remnawave_clients.get()


def telegram_client() -> httpx.AsyncClient:
    return _telegram_clients.get()


async def start() -> None:
    remnawave_client()
    telegram_client()


async def close() -> None:
    await _telegram_clients.close_current_loop()
    await _remnawave_clients.close_current_loop()
