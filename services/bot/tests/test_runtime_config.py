from unittest.mock import AsyncMock

import pytest

from services import api, runtime_config


@pytest.fixture(autouse=True)
def _reset_cache(monkeypatch):
    monkeypatch.setattr(runtime_config, "_cached", None)


async def test_load_validates_backend_settings(monkeypatch):
    monkeypatch.setattr(
        api,
        "get_bot_settings",
        AsyncMock(return_value={"stars_min_amount": 7, "heartbeat_interval_seconds": 45}),
    )

    loaded = await runtime_config.load()

    assert loaded.stars_min_amount == 7
    assert loaded.heartbeat_interval_seconds == 45
    assert runtime_config.get() == loaded


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"stars_min_amount": 7},
        {"stars_min_amount": 0, "heartbeat_interval_seconds": 45},
        {"stars_min_amount": True, "heartbeat_interval_seconds": 45},
        {"stars_min_amount": "7", "heartbeat_interval_seconds": 45},
        {"stars_min_amount": 7, "heartbeat_interval_seconds": 4},
        {"stars_min_amount": 7, "heartbeat_interval_seconds": 301},
    ],
)
async def test_load_rejects_incomplete_or_invalid_settings(monkeypatch, payload):
    monkeypatch.setattr(api, "get_bot_settings", AsyncMock(return_value=payload))

    with pytest.raises(api.ApiHttpError) as raised:
        await runtime_config.load()

    assert raised.value.detail == "unexpected_response"
    with pytest.raises(RuntimeError):
        runtime_config.get()


def test_get_requires_successful_load():
    with pytest.raises(RuntimeError):
        runtime_config.get()


async def test_refresh_keeps_last_valid_settings_on_failure(monkeypatch):
    monkeypatch.setattr(
        api,
        "get_bot_settings",
        AsyncMock(return_value={"stars_min_amount": 5, "heartbeat_interval_seconds": 30}),
    )
    await runtime_config.load()
    monkeypatch.setattr(api, "get_bot_settings", AsyncMock(side_effect=api.ApiHttpError(503, "/x")))

    await runtime_config.refresh()

    assert runtime_config.get().stars_min_amount == 5
    assert runtime_config.get().heartbeat_interval_seconds == 30
