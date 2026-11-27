import asyncio
import logging
from contextlib import asynccontextmanager

from app.services import error_log
from scripts import scheduler as entry


async def test_scheduler_keeps_refreshing_runtime_settings_after_a_failure(db, monkeypatch):
    calls: list[bool] = []
    refreshed_twice = asyncio.Event()

    @asynccontextmanager
    async def _session():
        yield db

    async def _refresh(session, *, import_legacy=True):
        calls.append(import_legacy)
        if len(calls) == 1:
            raise RuntimeError("database restarting")
        refreshed_twice.set()

    monkeypatch.setattr(entry, "AsyncSessionFactory", _session)
    monkeypatch.setattr(entry, "refresh_runtime_settings", _refresh)

    task = asyncio.create_task(entry._keep_runtime_settings_fresh(interval_seconds=0))
    await asyncio.wait_for(refreshed_twice.wait(), timeout=5)
    task.cancel()

    assert calls[:2] == [False, False]


async def test_error_reporter_reports_under_its_category_and_detaches_on_stop(monkeypatch):
    reports = []

    async def _report(**kwargs):
        reports.append(kwargs["category"])

    real_sleep = asyncio.sleep

    async def _no_wait(seconds):
        await real_sleep(0)

    monkeypatch.setattr(error_log.notify, "notify_error_report", _report)
    monkeypatch.setattr(error_log.asyncio, "sleep", _no_wait)
    reporter = error_log._ErrorReporter()
    root_handlers = list(logging.getLogger().handlers)

    reporter.start("Scheduler")
    logging.getLogger("app.tasks.example").error("job failed")
    for _ in range(20):
        if reports:
            break
        await real_sleep(0)
    reporter.stop()

    assert reports and reports[0] == "Scheduler"
    assert logging.getLogger().handlers == root_handlers
