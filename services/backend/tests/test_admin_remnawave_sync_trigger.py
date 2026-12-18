import asyncio

import pytest

from app.api.v1 import admin_nodes
from app.services.worker_lock import close_pool, singleton_lock
from app.tasks import remnawave_sync
from app.tasks.scheduler import job_lock_name


@pytest.fixture(autouse=True)
async def _lock_pool():
    yield
    await asyncio.gather(*admin_nodes._manual_sync_tasks)
    await close_pool()


async def test_manual_sync_shares_the_scheduler_lock(monkeypatch):
    release = asyncio.Event()
    runs = 0

    async def _sync():
        nonlocal runs
        runs += 1
        await release.wait()

    monkeypatch.setattr(remnawave_sync, "run_remnawave_sync", _sync)

    first = await admin_nodes.trigger_remnawave_sync()
    second = await admin_nodes.trigger_remnawave_sync()
    release.set()

    assert (first.status, second.status, runs) == ("started", "already_running", 1)


async def test_manual_sync_waits_for_a_scheduled_run_in_another_process(monkeypatch):
    async def _sync():
        raise AssertionError("must not run while the scheduler holds the lock")

    monkeypatch.setattr(remnawave_sync, "run_remnawave_sync", _sync)

    async with singleton_lock(job_lock_name("remnawave_sync")) as acquired:
        assert acquired
        response = await admin_nodes.trigger_remnawave_sync()

    assert response.status == "already_running"
