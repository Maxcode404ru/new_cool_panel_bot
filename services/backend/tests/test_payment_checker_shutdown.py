import asyncio
import logging
import signal

import pytest

from app.services import payment_checker as checker_module
from app.services.readiness import install_drain_signal_handlers, readiness


async def test_drain_stops_polling_but_accepts_webhook_confirmation(monkeypatch):
    state = checker_module.PaymentCheckerState()
    polling = asyncio.Event()
    polling_closed = asyncio.Event()
    webhook_started = asyncio.Event()
    release_webhook = asyncio.Event()
    webhook_completed = asyncio.Event()
    calls = []

    async def run_once():
        polling.set()
        try:
            await asyncio.Event().wait()
        finally:
            polling_closed.set()

    async def singleton(name, callback):
        calls.append(name)
        await callback()

    async def confirm(payment_id, confirmation_method):
        assert (payment_id, confirmation_method) == (42, "webhook")
        webhook_started.set()
        await release_webhook.wait()
        webhook_completed.set()

    monkeypatch.setattr(checker_module, "_CHECK_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(checker_module, "_run_once", run_once)
    monkeypatch.setattr(checker_module, "run_singleton", singleton)
    monkeypatch.setattr(checker_module, "check_payment_by_id", confirm)
    state.start()
    try:
        await asyncio.wait_for(polling.wait(), 2)
        state.begin_drain()
        await asyncio.wait_for(polling_closed.wait(), 2)
        state.request_check(42)
        await asyncio.wait_for(webhook_started.wait(), 2)
        assert not webhook_completed.is_set()
        release_webhook.set()
        await asyncio.wait_for(webhook_completed.wait(), 2)
        assert calls == ["payment_checker"]
    finally:
        await state.stop()
    assert state._task is None
    assert not state._immediate_tasks


@pytest.mark.parametrize("periodic", [False, True])
async def test_stop_waits_for_cancelled_tasks_to_release_resources(monkeypatch, periodic):
    state = checker_module.PaymentCheckerState()
    started = asyncio.Event()
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    cleaned = asyncio.Event()

    async def confirm(payment_id, confirmation_method):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleanup_started.set()
            await release_cleanup.wait()
            cleaned.set()

    monkeypatch.setattr(checker_module, "check_payment_by_id", confirm)
    monkeypatch.setattr(checker_module, "_IMMEDIATE_SHUTDOWN_TIMEOUT_SECONDS", 0)
    if periodic:
        async def singleton(name, callback):
            await confirm(43, "auto_check")

        monkeypatch.setattr(checker_module, "_CHECK_INTERVAL_SECONDS", 0)
        monkeypatch.setattr(checker_module, "run_singleton", singleton)
        state.start()
    else:
        state.request_check(43)
    await asyncio.wait_for(started.wait(), 2)
    if periodic:
        state.begin_drain()
        await asyncio.wait_for(cleanup_started.wait(), 2)
    stopping = asyncio.create_task(state.stop())
    try:
        await asyncio.wait_for(cleanup_started.wait(), 2)
        assert not stopping.done()
        release_cleanup.set()
        await asyncio.wait_for(stopping, 2)
    finally:
        release_cleanup.set()
        await state.stop()
    assert cleaned.is_set()
    assert not state._immediate_tasks


async def test_stop_allows_in_flight_webhook_confirmation_to_complete(monkeypatch):
    state = checker_module.PaymentCheckerState()
    started = asyncio.Event()
    release = asyncio.Event()
    completed = asyncio.Event()

    async def confirm(payment_id, confirmation_method):
        started.set()
        await release.wait()
        completed.set()

    monkeypatch.setattr(checker_module, "check_payment_by_id", confirm)
    state.request_check(44)
    await asyncio.wait_for(started.wait(), 2)
    stopping = asyncio.create_task(state.stop())
    try:
        await asyncio.sleep(0)
        assert not stopping.done()
        release.set()
        await asyncio.wait_for(stopping, 2)
    finally:
        release.set()
        await state.stop()
    assert completed.is_set()
    assert not state._immediate_tasks


async def test_sigterm_cancels_periodic_checker_before_lifespan_shutdown(monkeypatch):
    state = checker_module.PaymentCheckerState()
    original_handler = signal.getsignal(signal.SIGTERM)
    was_draining = readiness._draining
    drain_started_at = readiness._drain_started_at
    calls = []

    async def singleton(name, callback):
        calls.append(name)

    monkeypatch.setattr(checker_module, "run_singleton", singleton)
    readiness._draining = False
    readiness.add_drain_callback(state.begin_drain)
    signal.signal(signal.SIGTERM, lambda signum, frame: None)
    state.start()
    try:
        await asyncio.sleep(0)
        install_drain_signal_handlers()
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        await asyncio.sleep(0)
        await state.stop()
        assert readiness.draining
        assert not calls
    finally:
        signal.signal(signal.SIGTERM, original_handler)
        readiness._drain_callbacks.remove(state.begin_drain)
        readiness._draining = was_draining
        readiness._drain_started_at = drain_started_at
        await state.stop()


@pytest.mark.parametrize("failure_stage", ["acquire_lock", "check_pending_payments"])
async def test_loop_records_safe_traceback_and_recovery(monkeypatch, caplog, failure_stage):
    state = checker_module.PaymentCheckerState()
    passes = 0
    finished = asyncio.Event()
    secret = "postgresql://user:do-not-log-this@db/private"

    async def run_once():
        if passes == 1:
            raise RuntimeError(secret)

    async def singleton(name, callback):
        nonlocal passes
        passes += 1
        if passes == 1 and failure_stage == "acquire_lock":
            raise OSError(secret)
        if passes > 2:
            finished.set()
            await asyncio.Event().wait()
        await callback()

    monkeypatch.setattr(checker_module, "_CHECK_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(checker_module, "_run_once", run_once)
    monkeypatch.setattr(checker_module, "run_singleton", singleton)
    with caplog.at_level(logging.INFO, logger=checker_module.__name__):
        state.start()
        try:
            await asyncio.wait_for(finished.wait(), 2)
        finally:
            await state.stop()
    assert f"stage={failure_stage}" in caplog.text
    assert "Traceback" in caplog.text
    assert "in singleton" in caplog.text
    assert "Payment checker recovered after 1 failed pass(es)" in caplog.text
    assert secret not in caplog.text
    assert "do-not-log-this" not in caplog.text


async def test_start_is_idempotent_and_checker_can_restart_after_stop():
    state = checker_module.PaymentCheckerState()
    state.start()
    first = state._task
    try:
        state.start()
        assert state._task is first
    finally:
        await state.stop()
    state.start()
    try:
        assert state._task is not first
        assert not state._draining
    finally:
        await state.stop()


async def test_immediate_queue_is_bounded_and_limits_concurrency(monkeypatch):
    state = checker_module.PaymentCheckerState()
    active = 0
    peak_active = 0
    checked = []
    workers_started = asyncio.Event()
    release_workers = asyncio.Event()

    async def confirm(payment_id, confirmation_method):
        nonlocal active, peak_active
        assert confirmation_method == "webhook"
        active += 1
        peak_active = max(peak_active, active)
        checked.append(payment_id)
        if active == checker_module._IMMEDIATE_WORKER_COUNT:
            workers_started.set()
        try:
            await release_workers.wait()
        finally:
            active -= 1

    monkeypatch.setattr(checker_module, "check_payment_by_id", confirm)

    worker_count = checker_module._IMMEDIATE_WORKER_COUNT
    capacity = checker_module._IMMEDIATE_QUEUE_MAXSIZE + worker_count
    try:
        for payment_id in range(worker_count):
            assert state.request_check(payment_id)
        await asyncio.wait_for(workers_started.wait(), 2)

        for payment_id in range(worker_count, capacity):
            assert state.request_check(payment_id)

        assert not state.request_check(worker_count + 10)
        assert not state.request_check(capacity)
        assert state._immediate_queue.qsize() == checker_module._IMMEDIATE_QUEUE_MAXSIZE
    finally:
        release_workers.set()
        await state.stop()

    assert peak_active == checker_module._IMMEDIATE_WORKER_COUNT
    assert len(checked) == capacity
    assert len(set(checked)) == capacity


async def test_active_webhook_duplicate_requests_one_follow_up_check(monkeypatch):
    state = checker_module.PaymentCheckerState()
    started = asyncio.Event()
    release_first = asyncio.Event()
    calls = []

    async def confirm(payment_id, confirmation_method):
        calls.append((payment_id, confirmation_method))
        if len(calls) == 1:
            started.set()
            await release_first.wait()

    monkeypatch.setattr(checker_module, "check_payment_by_id", confirm)
    assert state.request_check(42)
    await asyncio.wait_for(started.wait(), 2)

    assert not state.request_check(42)
    assert not state.request_check(42)
    release_first.set()
    await state.stop()

    assert calls == [(42, "webhook"), (42, "webhook")]
