from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import menu
from services import api


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


async def test_load_plans_caches_by_language(monkeypatch):
    calls = {"count": 0}

    async def fake_get_plans(lang, telegram_id):
        calls["count"] += 1
        return [{"id": 1, "name": "Plan"}]

    monkeypatch.setattr(menu.api, "get_plans", fake_get_plans)
    state = _state()

    assert await menu.load_plans(state, "ru", 777) == [{"id": 1, "name": "Plan"}]
    await menu.load_plans(state, "ru", 777)
    await menu.load_plans(state, "ru", 777)
    assert calls["count"] == 1


async def test_load_plans_refetches_when_language_changes(monkeypatch):
    calls = {"count": 0}

    async def fake_get_plans(lang, telegram_id):
        calls["count"] += 1
        return [{"id": 1, "name": lang}]

    monkeypatch.setattr(menu.api, "get_plans", fake_get_plans)
    state = _state()

    await menu.load_plans(state, "ru", 777)
    await menu.load_plans(state, "en", 777)
    assert calls["count"] == 2


async def test_load_plans_refetches_after_state_is_cleared(monkeypatch):
    """Cleared entry-point state observes later backend catalog changes."""
    calls = {"count": 0}

    async def fake_get_plans(lang, telegram_id):
        calls["count"] += 1
        return [{"id": 1}]

    monkeypatch.setattr(menu.api, "get_plans", fake_get_plans)
    state = _state()

    await menu.load_plans(state, "ru", 777)
    await state.clear()
    await menu.load_plans(state, "ru", 777)
    assert calls["count"] == 2


async def test_load_plans_does_not_reuse_another_users_prices(monkeypatch):
    requested_ids = []

    async def fake_get_plans(lang, telegram_id):
        requested_ids.append(telegram_id)
        return [{"id": 1, "name": str(telegram_id)}]

    monkeypatch.setattr(menu.api, "get_plans", fake_get_plans)
    state = _state()

    await menu.load_plans(state, "ru", 777)
    await menu.load_plans(state, "ru", 888)

    assert requested_ids == [777, 888]


async def test_get_plans_sends_language_and_telegram_id(monkeypatch):
    requested_paths = []

    async def fake_get(path, **_kwargs):
        requested_paths.append(path)
        return [{"id": 1}]

    monkeypatch.setattr(api, "_get", fake_get)

    assert await api.get_plans("ru", 777) == [{"id": 1}]
    assert await api.get_plans(None, 777) == [{"id": 1}]
    assert requested_paths == [
        "/api/plans?lang=ru&telegram_id=777",
        "/api/plans?telegram_id=777",
    ]
