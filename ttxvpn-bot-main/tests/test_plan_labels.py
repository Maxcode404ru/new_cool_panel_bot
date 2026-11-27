from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import menu
from handlers.payment import common as payment_common
from handlers.start import build_profile_text
from keyboards.inline import plans_keyboard
from middlewares.i18n import get_translations
from utils import helpers

PLAN = {
    "id": 1,
    "name": "STANDARD",
    "display_name": "PLUS",
    "price": "199.00",
    "periods": [
        {"id": 11, "duration_days": 30, "price": "199.00"},
        {"id": 12, "duration_days": 90, "price": "499.00"},
    ],
}


def _state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


def _user(**fields) -> dict:
    return {
        "telegram_id": 777,
        "first_name": "Ann",
        "balance": "0.00",
        "subscription_status": "active",
        "subscription_expires_at": "2026-12-01T00:00:00Z",
        "created_at": "2026-01-01T00:00:00Z",
        **fields,
    }


class _Message:
    def __init__(self):
        self.edits = []
        self.photos = []

    async def edit_text(self, text=None, **kwargs):
        self.edits.append((text, kwargs))

    async def answer_photo(self, **kwargs):
        self.photos.append(kwargs)


class _User:
    id = 777


class _Call:
    def __init__(self, data):
        self.data = data
        self.from_user = _User()
        self.message = _Message()

    async def answer(self, *args, **kwargs):
        pass


# ─── Catalog labels ──────────────────────────────────────────────────────────

def test_catalog_label_prefers_display_name_and_falls_back_to_name():
    assert helpers.plan_display_name(PLAN) == "PLUS"
    assert helpers.plan_display_name({"name": "STANDARD"}) == "STANDARD"
    assert helpers.plan_display_name({"name": "STANDARD", "display_name": None}) == "STANDARD"
    assert helpers.plan_display_name({"name": "STANDARD", "display_name": "  "}) == "STANDARD"


def test_plan_buttons_show_label_and_keep_plan_id_callback():
    button = plans_keyboard([PLAN], get_translations("ru")).inline_keyboard[0][0]
    assert button.text == "PLUS — от 199.00 ₽"
    assert button.callback_data == "plan:1"


async def test_period_screen_shows_escaped_label_and_keeps_period_ids(monkeypatch):
    async def allow(*args, **kwargs):
        return {"telegram_id": 777}

    async def get_plans(lang, telegram_id):
        return [{**PLAN, "display_name": "PLUS <EN>"}]

    monkeypatch.setattr(menu, "get_user_or_error", allow)
    monkeypatch.setattr(menu, "maintenance_guard", allow)
    monkeypatch.setattr(menu.api, "get_plans", get_plans)
    call = _Call("plan:1")

    await menu.cb_plan_selected(call, _state(), get_translations("en"), "en")

    text, kwargs = call.message.edits[-1]
    assert "PLUS &lt;EN&gt;" in text
    callbacks = [row[0].callback_data for row in kwargs["reply_markup"].inline_keyboard[:-1]]
    assert callbacks == ["period:1:11", "period:1:12"]


async def test_renamed_plan_appears_on_next_plan_selection_entry(monkeypatch):
    async def allow(*args, **kwargs):
        return {"telegram_id": 777}

    async def online():
        return {"remnawave_online": True}

    async def get_plans(lang, telegram_id):
        return [{**PLAN, "display_name": "PLUS RENAMED"}]

    monkeypatch.setattr(menu, "get_user_or_error", allow)
    monkeypatch.setattr(menu, "maintenance_guard", allow)
    monkeypatch.setattr(menu.api, "get_system_status", online)
    monkeypatch.setattr(menu.api, "get_plans", get_plans)
    state = _state()
    await state.update_data(plans=[PLAN], plan_language="ru", plan=PLAN)
    call = _Call("menu:subscribe")

    await menu.cb_subscribe(call, state, get_translations("ru"), "ru")

    keyboard = call.message.edits[-1][1]["reply_markup"].inline_keyboard
    assert keyboard[0][0].text == "PLUS RENAMED — от 199.00 ₽"
    assert keyboard[0][0].callback_data == "plan:1"


async def test_invoice_message_uses_escaped_catalog_label():
    call = _Call("pay:2328pay:m:crypto:1")

    await payment_common._send_payment_message(
        call=call,
        t=get_translations("ru"),
        plan={**PLAN, "display_name": "PLUS & Co"},
        plan_id=1,
        provider="2328pay",
        payment_url="https://2328.io/pay/x",
        payment_id=5,
        amount_line="100.00 ₽",
        qr_data=None,
        method_label="2328 Pay",
    )

    assert "PLUS &amp; Co" in call.message.edits[-1][0]


# ─── Current plan label ──────────────────────────────────────────────────────

def test_profile_shows_localized_current_plan_label():
    ru = build_profile_text(_user(current_plan_name="STANDARD", current_plan_display_name="PLUS"), get_translations("ru"))
    en = build_profile_text(_user(current_plan_name="STANDARD", current_plan_display_name="PLUS EN"), get_translations("en"))
    assert "PLUS" in ru and "STANDARD" not in ru
    assert "PLUS EN" in en and "STANDARD" not in en


def test_profile_falls_back_to_plan_key_for_older_backend():
    t = get_translations("ru")
    assert "STANDARD" in build_profile_text(_user(current_plan_name="STANDARD"), t)
    text = build_profile_text(_user(current_plan_name=None, current_plan_display_name=None), t)
    assert t["plan_none"] in text


def test_profile_escapes_current_plan_label():
    text = build_profile_text(_user(current_plan_display_name="<b>PLUS</b>"), get_translations("en"))
    assert "&lt;b&gt;PLUS&lt;/b&gt;" in text
