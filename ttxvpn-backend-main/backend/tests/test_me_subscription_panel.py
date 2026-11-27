import asyncio

import pytest

from app.services import remnawave
from app.services.remnawave import RemnawaveError


# ─── Helpers ───────────────────────────────────────────────────────────────


async def _panel_user(make_user):
    return await make_user(telegram_id=930500001, remnawave_numeric_id=4242)


def _squad_payload():
    return {"activeInternalSquads": [{"uuid": "sq-1", "name": "Main"}]}


# ─── Panel data ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_subscription_reports_squads_and_device_count(client, make_user, cabinet_auth, monkeypatch):
    user = await _panel_user(make_user)

    async def fake_user(user_id):
        assert user_id == 4242
        return _squad_payload()

    async def fake_devices(user_id):
        assert user_id == 4242
        return [{"hwid": "a"}, {"hwid": "b"}]

    monkeypatch.setattr(remnawave, "get_user_by_id", fake_user)
    monkeypatch.setattr(remnawave, "get_user_hwid_devices", fake_devices)

    response = await client.get("/api/me/subscription", headers=cabinet_auth(user))

    assert response.status_code == 200
    body = response.json()
    assert body["squads"] == [{"id": "sq-1", "name": "Main"}]
    assert body["devices_connected"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["user", "devices"])
async def test_one_panel_failure_keeps_the_other_value(client, make_user, cabinet_auth, monkeypatch, failing):
    user = await _panel_user(make_user)

    async def fake_user(user_id):
        if failing == "user":
            raise RemnawaveError("panel down")
        return _squad_payload()

    async def fake_devices(user_id):
        if failing == "devices":
            raise RemnawaveError("panel down")
        return [{"hwid": "a"}]

    monkeypatch.setattr(remnawave, "get_user_by_id", fake_user)
    monkeypatch.setattr(remnawave, "get_user_hwid_devices", fake_devices)

    response = await client.get("/api/me/subscription", headers=cabinet_auth(user))

    assert response.status_code == 200
    body = response.json()
    assert body["squads"] == ([] if failing == "user" else [{"id": "sq-1", "name": "Main"}])
    assert body["devices_connected"] == (1 if failing == "user" else 0)


@pytest.mark.asyncio
async def test_panel_requests_run_concurrently(client, make_user, cabinet_auth, monkeypatch):
    user = await _panel_user(make_user)
    both_started = asyncio.Event()
    started = 0

    async def _arrive():
        nonlocal started
        started += 1
        if started == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=1)

    async def fake_user(user_id):
        await _arrive()
        return _squad_payload()

    async def fake_devices(user_id):
        await _arrive()
        return []

    monkeypatch.setattr(remnawave, "get_user_by_id", fake_user)
    monkeypatch.setattr(remnawave, "get_user_hwid_devices", fake_devices)

    response = await client.get("/api/me/subscription", headers=cabinet_auth(user))

    assert response.status_code == 200
    assert response.json()["squads"] == [{"id": "sq-1", "name": "Main"}]
