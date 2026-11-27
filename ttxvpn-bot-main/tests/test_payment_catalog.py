from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers.payment import common as payment_common


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


async def test_load_payment_methods_caches_within_topup_flow(monkeypatch):
    calls = {"count": 0}

    async def fake_get_payment_methods():
        calls["count"] += 1
        return [{"provider": "stars", "method_key": "stars", "min_amount_rub": 100}]

    monkeypatch.setattr(payment_common.api, "get_payment_methods", fake_get_payment_methods)
    state = _state()

    await payment_common._load_payment_methods(state)
    await payment_common._load_payment_methods(state)
    await payment_common._load_payment_methods(state)

    assert calls["count"] == 1


async def test_load_payment_methods_refetches_after_state_is_cleared(monkeypatch):
    calls = {"count": 0}

    async def fake_get_payment_methods():
        calls["count"] += 1
        return [{"provider": "stars", "method_key": "stars", "min_amount_rub": 100}]

    monkeypatch.setattr(payment_common.api, "get_payment_methods", fake_get_payment_methods)
    state = _state()

    await payment_common._load_payment_methods(state)
    await state.clear()
    await payment_common._load_payment_methods(state)

    assert calls["count"] == 2
