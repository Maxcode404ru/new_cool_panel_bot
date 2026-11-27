from datetime import datetime, timezone

import pytest

from app.api.v1.health import dependency_probe
from app.services.health import health


@pytest.mark.asyncio
async def test_dependency_probe_reports_remnawave_failure_kind(monkeypatch):
    checked_at = datetime(2026, 9, 19, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(health, "remnawave_probe_completed", True)
    monkeypatch.setattr(health, "remnawave_online", False)
    monkeypatch.setattr(health, "remnawave_last_checked_at", checked_at)
    monkeypatch.setattr(health, "remnawave_last_failure_kind", "dns")
    monkeypatch.setattr(health, "remnawave_consecutive_failures", 3)

    result = await dependency_probe()

    assert result.status == "degraded"
    assert result.remnawave == "down"
    assert result.checked_at == checked_at
    assert result.last_failure_kind == "dns"
    assert result.consecutive_failures == 3
