from app.tasks import scheduler as scheduler_module


def test_scheduler_jobs_have_explicit_names(monkeypatch):
    captured = []

    def fake_add_job(*args, **kwargs):
        captured.append(kwargs)

    monkeypatch.setattr(scheduler_module.scheduler, "add_job", fake_add_job)
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)

    scheduler_module.setup_scheduler()

    names = [job["name"] for job in captured]
    assert names
    assert len(names) == len(set(names))
    assert all(name != "partial" for name in names)
    assert {"remnawave_sync", "remnawave_node_sync", "due_broadcasts"}.issubset(names)


def test_inactive_device_cleanup_runs_hourly_under_its_singleton_lock(monkeypatch):
    from app.tasks.inactive_device_cleanup import run_inactive_device_cleanup

    captured = []
    monkeypatch.setattr(scheduler_module.scheduler, "add_job", lambda *args, **kwargs: captured.append((args, kwargs)))
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)
    scheduler_module.setup_scheduler()
    args, options = next(item for item in captured if item[1]["id"] == "inactive_device_cleanup")
    assert args[1] == "interval"
    assert options["hours"] == 1
    assert args[0].func is scheduler_module.run_singleton
    assert args[0].args == ("scheduler:inactive_device_cleanup", run_inactive_device_cleanup)


def test_balance_hold_sweep_runs_every_minute_under_its_singleton_lock(monkeypatch):
    from app.tasks.balance_hold_sweep import run_balance_hold_sweep

    captured = []
    monkeypatch.setattr(scheduler_module.scheduler, "add_job", lambda *args, **kwargs: captured.append((args, kwargs)))
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)
    scheduler_module.setup_scheduler()
    args, options = next(item for item in captured if item[1]["id"] == "balance_hold_sweep")
    assert args[1] == "interval"
    assert options["minutes"] == 1
    assert args[0].func is scheduler_module.run_singleton
    assert args[0].args == ("scheduler:balance_hold_sweep", run_balance_hold_sweep)


def test_bot_heartbeat_monitor_runs_every_minute_under_its_singleton_lock(monkeypatch):
    from app.tasks.bot_heartbeat_monitor import run_bot_heartbeat_monitor

    captured = []
    monkeypatch.setattr(scheduler_module.scheduler, "add_job", lambda *args, **kwargs: captured.append((args, kwargs)))
    monkeypatch.setattr(scheduler_module.scheduler, "start", lambda: None)
    scheduler_module.setup_scheduler()
    args, options = next(item for item in captured if item[1]["id"] == "bot_heartbeat_monitor")
    assert args[1] == "interval"
    assert options["seconds"] == 60
    assert args[0].func is scheduler_module.run_singleton
    assert args[0].args == ("scheduler:bot_heartbeat_monitor", run_bot_heartbeat_monitor)
