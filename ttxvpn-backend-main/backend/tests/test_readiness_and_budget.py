import pytest

from app.config import settings
from app.services import readiness as readiness_module
from app.services.connection_budget import (
    DIRECT_CONNECTIONS_PER_WORKER,
    MAINTENANCE_RESERVE,
    SCHEDULER_PROCESSES,
    ConnectionBudget,
    check_connection_budget,
)
from app.services.readiness import ReadinessState


def test_default_runtime_configuration_matches_the_documented_baseline(monkeypatch):
    from app.config import Settings

    for variable in (
        "PAYMENT_WEBHOOK_BASE_URL",
        "PAYMENT_CHECK_INTERVAL_MINUTES",
        "PAYMENT_CHECK_MAX_HOURS",
        "PAYMENT_CHECK_COOLDOWN_SECONDS",
        "PAYMENT_RECREATE_COOLDOWN_SECONDS",
        "BALANCE_TOPUP_MAX_AMOUNT",
        "REFERRAL_CASHBACK_PERCENT",
        "REFERRAL_BONUS_MIN_TOPUP",
        "REFERRAL_REFERRER_BONUS",
        "REFERRAL_REFERRED_BONUS",
    ):
        monkeypatch.delenv(variable, raising=False)
    defaults = Settings(_env_file=None)

    assert defaults.backend_workers == 1
    assert defaults.backend_keep_alive_timeout_seconds == 75
    assert defaults.db_pool_size == 10
    assert defaults.db_max_overflow == 30
    assert defaults.db_pool_timeout_seconds == 60.0
    assert defaults.db_pool_recycle_seconds == 600
    assert defaults.worker_lock_pool_size == 8
    assert defaults.shutdown_drain_seconds == 10.0
    assert defaults.shutdown_graceful_timeout == 60.0
    assert defaults.payment_webhook_base_url == "https://payment.example.com"
    assert defaults.payment_check_interval_minutes == 10
    assert defaults.payment_check_max_hours == 24
    assert defaults.payment_check_cooldown_seconds == 60
    assert defaults.payment_recreate_cooldown_seconds == 60
    assert defaults.balance_topup_max_amount == 1_000_000
    assert defaults.referral_cashback_percent == 10.0
    assert defaults.referral_bonus_min_topup == 100
    assert defaults.referral_referrer_bonus == 30
    assert defaults.referral_referred_bonus == 30
    assert defaults.stats_sync_interval_minutes == 240
    assert defaults.remnawave_health_check_interval == 60
    assert defaults.remnawave_node_sync_enabled is True
    assert defaults.remnawave_node_sync_interval_seconds == 3600
    assert defaults.remnawave_session_sync_enabled is False
    assert defaults.remnawave_ip_job_poll_timeout_seconds == 60
    assert defaults.remnawave_session_sync_concurrency == 4
    assert defaults.plan_sync_interval_seconds == 60
    assert defaults.plan_sync_batch_size == 100
    assert defaults.plan_sync_max_attempts == 3
    assert defaults.plan_sync_retry_delay_seconds == 60


@pytest.fixture
def state():
    return ReadinessState()


async def test_a_process_is_not_ready_before_startup_finishes(state):
    ready, reason = await state.readiness()
    assert ready is False
    assert reason == "starting"


async def test_a_started_process_with_a_reachable_database_is_ready(state):
    state.mark_started()
    ready, reason = await state.readiness()
    assert ready is True
    assert reason == "ready"


async def test_draining_reports_unready_but_still_alive(state):
    state.mark_started()
    state.begin_drain()

    ready, reason = await state.readiness()
    assert ready is False
    assert reason == "draining"
    assert state.alive is True


async def test_an_unreachable_database_makes_the_process_unready(state, monkeypatch):
    class _Boom:
        async def __aenter__(self):
            raise OSError("connection refused")

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(readiness_module, "AsyncSessionFactory", lambda: _Boom())
    state.mark_started()

    ready, reason = await state.readiness()
    assert ready is False
    assert reason == "database_unavailable"


async def test_the_database_probe_is_cached_between_calls(state):
    calls = []
    real_factory = readiness_module.AsyncSessionFactory

    def _counting():
        calls.append(1)
        return real_factory()

    readiness_module.AsyncSessionFactory = _counting
    try:
        state.mark_started()
        await state.readiness()
        await state.readiness()
        await state.readiness()
    finally:
        readiness_module.AsyncSessionFactory = real_factory

    assert len(calls) == 1


async def test_liveness_stays_200_while_readiness_reports_503(client):
    readiness_module.readiness.mark_started()
    readiness_module.readiness.begin_drain()
    try:
        live = await client.get("/api/health/live")
        ready = await client.get("/api/health/ready")
    finally:
        readiness_module.readiness._draining = False

    assert live.status_code == 200
    assert live.json() == {"status": "alive"}
    assert ready.status_code == 503
    assert ready.json() == {"status": "unready", "reason": "draining"}


async def test_probes_are_not_rate_limited(client, db):
    from sqlalchemy import select

    from app.models import AdminRateLimitRule, AdminRateLimitSettings, RateLimitCounter
    from app.services.rate_limit import invalidate_policy_cache

    db.add(AdminRateLimitSettings(
        id=1, enabled=True, global_window_seconds=60, global_requests=1, global_burst=0,
    ))
    db.add(AdminRateLimitRule(
        key="public", enabled=True, identity="ip",
        window_seconds=60, requests=1, burst=0, client_types="both",
    ))
    await db.commit()
    invalidate_policy_cache()

    for _ in range(5):
        response = await client.get("/api/health/live")
        assert response.status_code == 200

    counters = (await db.execute(select(RateLimitCounter.rule_key))).scalars().all()
    assert counters == [], "probes must not consume a rate-limit bucket"


def test_the_budget_counts_direct_connections_and_a_maintenance_reserve():
    budget = ConnectionBudget(
        workers=4, pool_size=5, max_overflow=10, server_max_connections=100,
    )
    assert budget.per_worker == 15 + DIRECT_CONNECTIONS_PER_WORKER
    assert budget.scheduler_processes == SCHEDULER_PROCESSES
    assert budget.peak == (4 + SCHEDULER_PROCESSES) * (15 + DIRECT_CONNECTIONS_PER_WORKER)
    assert budget.required == budget.peak + MAINTENANCE_RESERVE
    assert budget.fits is True


def test_the_budget_accounts_for_parallel_worker_locks():
    budget = ConnectionBudget(
        workers=1, pool_size=10, max_overflow=30, server_max_connections=100,
        worker_lock_pool_size=8,
    )
    assert budget.per_worker == 10 + 30 + 8


def test_an_oversized_budget_is_reported_as_not_fitting():
    budget = ConnectionBudget(
        workers=8, pool_size=20, max_overflow=20, server_max_connections=100,
    )
    assert budget.fits is False


def test_an_unknown_server_limit_is_not_treated_as_a_failure():
    budget = ConnectionBudget(
        workers=4, pool_size=5, max_overflow=10, server_max_connections=None,
    )
    assert budget.fits is None


async def test_the_budget_check_reads_the_live_server_limit(monkeypatch):
    monkeypatch.setattr(settings, "backend_workers", 4)
    budget = await check_connection_budget()

    assert budget.server_max_connections is not None
    assert budget.workers == 4


async def test_a_database_failure_is_swallowed_by_the_budget_check(monkeypatch):
    from app.services import connection_budget

    class _Boom:
        async def __aenter__(self):
            raise OSError("connection refused")

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(connection_budget, "AsyncSessionFactory", lambda: _Boom())

    assert await connection_budget.read_server_max_connections() is None
    budget = await check_connection_budget()
    assert budget.fits is None


# ─── Drain on signal ─────────────────────────────────────────────────────────


def test_the_drain_handler_chains_onto_the_existing_one():
    import signal

    from app.services.readiness import install_drain_signal_handlers, readiness

    called = []

    def _previous(signum, frame):
        called.append(signum)

    original = signal.getsignal(signal.SIGTERM)
    readiness._draining = False
    readiness._drain_started_at = None
    signal.signal(signal.SIGTERM, _previous)
    try:
        install_drain_signal_handlers()
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
    finally:
        signal.signal(signal.SIGTERM, original)
        readiness._draining = False
        readiness._drain_started_at = None

    assert called == [signal.SIGTERM], "the original handler must still run"


def test_the_drain_handler_marks_draining_immediately():
    import signal

    from app.services.readiness import install_drain_signal_handlers, readiness

    original = signal.getsignal(signal.SIGTERM)
    readiness._draining = False
    readiness._drain_started_at = None
    signal.signal(signal.SIGTERM, lambda *_: None)
    try:
        install_drain_signal_handlers()
        assert readiness.draining is False
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        assert readiness.draining is True
    finally:
        signal.signal(signal.SIGTERM, original)
        readiness._draining = False
        readiness._drain_started_at = None


def test_the_drain_window_is_not_waited_twice(state):
    assert state.drain_remaining(5.0) == 5.0

    state.begin_drain()
    assert 0.0 <= state.drain_remaining(5.0) <= 5.0
    assert state.drain_remaining(0.0) == 0.0


def test_beginning_a_drain_twice_does_not_restart_the_clock(state):
    import time as _time

    state.begin_drain()
    first = state._drain_started_at
    _time.sleep(0.01)
    state.begin_drain()

    assert state._drain_started_at == first
