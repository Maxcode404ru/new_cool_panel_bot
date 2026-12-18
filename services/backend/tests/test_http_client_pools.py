import asyncio

import httpx
import pytest

from app.config import settings
from app.services import http_clients, telegram_bots, telegram_notify


@pytest.mark.asyncio
async def test_integration_clients_are_reused_separate_and_closed(monkeypatch):
    limits = []
    timeouts = []
    base_client = httpx.AsyncClient

    class CapturingClient(base_client):
        def __init__(self, *args, **kwargs):
            limits.append(kwargs["limits"])
            timeouts.append(kwargs["timeout"])
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(http_clients.httpx, "AsyncClient", CapturingClient)

    await http_clients.start()
    remnawave = http_clients.remnawave_client()
    telegram = http_clients.telegram_client()

    assert remnawave is http_clients.remnawave_client()
    assert telegram is http_clients.telegram_client()
    assert telegram is not remnawave
    assert len(limits) == 2
    assert all(limit.max_connections == 32 for limit in limits)
    assert all(limit.max_keepalive_connections == 16 for limit in limits)
    assert timeouts == [None, 10.0]

    await http_clients.close()

    assert remnawave.is_closed
    assert telegram.is_closed


async def _clients_in_new_loop():
    clients = (http_clients.remnawave_client(), http_clients.telegram_client())
    await http_clients.close()
    return clients


@pytest.mark.asyncio
async def test_direct_clients_are_scoped_to_the_running_loop():
    def create_clients():
        return asyncio.run(_clients_in_new_loop())

    first = await asyncio.to_thread(create_clients)
    second = await asyncio.to_thread(create_clients)

    assert first[0] is not second[0]
    assert first[1] is not second[1]


@pytest.mark.asyncio
async def test_telegram_token_rotation_uses_the_reused_client(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", "111111:first-token")
    urls = []

    async def record_post(_self, url, **_kwargs):
        urls.append(str(url))
        return httpx.Response(200)

    monkeypatch.setattr(httpx.AsyncClient, "post", record_post)
    client = http_clients.telegram_client()

    await telegram_notify.send_to_user(42, "first")
    monkeypatch.setattr(settings, "bot_token", "222222:second-token")
    await telegram_notify.send_to_user(42, "second")

    assert http_clients.telegram_client() is client
    assert urls == [
        f"{telegram_bots.CLOUD_API_URL}/bot111111:first-token/sendMessage",
        f"{telegram_bots.CLOUD_API_URL}/bot222222:second-token/sendMessage",
    ]
