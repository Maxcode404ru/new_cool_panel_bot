from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageText
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from handlers import menu
from keyboards.inline import plans_keyboard
from middlewares.i18n import get_translations
from utils.plan_catalog import plan_catalog_pages, plan_catalog_rich_message


def _plan(plan_id=1, **overrides):
    return {
        "id": plan_id, "name": f"Plan {plan_id}", "price": "180.00",
        "traffic_limit_bytes": None, "device_limit": 5, **overrides,
    }


class _RichContent(HTMLParser):
    def __init__(self, body):
        super().__init__(convert_charrefs=True)
        self.text = ""
        self.blocks = 0
        self.stack = []
        self.feed(body)
        assert not self.stack

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            return
        self.blocks += 1
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack.pop() == tag

    def handle_data(self, data):
        self.text += data


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_maximum_backend_locations_fit_and_report_exact_omitted_count(lang):
    locations = [{"name": f"{index:03d}-" + "A" * 124} for index in range(512)]
    plan = _plan(location_categories=[{"name": "Europe", "locations": locations}])
    t = get_translations(lang)
    message = plan_catalog_rich_message([plan], t, "Plans")
    content = _RichContent(message.html)

    assert len(content.text) < 32768
    assert content.blocks < 500
    shown = sum(location["name"] in content.text for location in locations)
    assert 0 < shown < 512
    assert t["plan_catalog_more_locations"].format(count=512 - shown) in content.text


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_new_location_preview_is_bounded_and_counts_omitted(lang):
    from utils.plan_catalog import _locations

    locations = [{"name": f"{i:03d}-" + "<&" * 60, "flag_emoji": "🇬🇧"} for i in range(40)]
    t = get_translations(lang)
    preview = _locations(_plan(locations=locations), t)
    shown = sum(location["name"] in preview for location in locations)
    assert len(preview) <= 512
    assert 0 < shown < len(locations)
    assert t["plan_catalog_more_locations"].format(count=len(locations) - shown) in preview
    html = plan_catalog_rich_message([_plan(locations=locations)], t, "Plans").html
    assert "&lt;&amp;" in html


@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize("character", ["&", "🧭", "<", "Ж"])
def test_every_plan_remains_selectable_with_escaped_or_unicode_location_names(lang, character):
    t = get_translations(lang)
    plans = [_plan(
        index, display_name="PLUS <VIP>",
        location_categories=[{"name": character * 64,
                              "locations": [{"name": character * 128} for _ in range(512)]}],
    ) for index in range(1, 32)]
    pages = plan_catalog_pages(plans, t, "<b>Plans</b>", "Paused<br>Top up")
    selected_ids = []
    assert len(pages) > 1
    if character == "&":
        assert len(pages[0]) < 10
    for index, page in enumerate(pages):
        message = plan_catalog_rich_message(
            page, t, "<b>Plans</b>", "Paused<br>Top up", page=index, page_count=len(pages),
        )
        content = _RichContent(message.html)
        assert len(content.text) <= 32768
        assert content.blocks <= 500
        assert len(message.html.encode("utf-8")) <= 24000
        assert len(page) <= 10
        assert "<VIP>" not in message.html
        assert t["plan_catalog_page"].format(page=index + 1, total=len(pages)) in content.text
        keyboard = plans_keyboard(page, t, page=index, page_count=len(pages))
        selected_ids.extend(int(row[0].callback_data.split(":")[1]) for row in keyboard.inline_keyboard
                            if row[0].callback_data.startswith("plan:"))
    assert selected_ids == list(range(1, 32))


def test_direct_renderer_rejects_unpaginated_catalog():
    with pytest.raises(ValueError, match="bounded pages"):
        plan_catalog_rich_message([_plan(i) for i in range(11)], get_translations("en"), "Plans")


@pytest.fixture
def catalog_flow(monkeypatch):
    plans = [_plan(i, periods=[{"id": 11, "price": "180", "duration_days": 30},
                              {"id": 12, "price": "400", "duration_days": 90}])
             for i in range(1, 24)]
    guards = {
        "get_user_or_error": AsyncMock(return_value={"telegram_id": 777}),
        "maintenance_guard": AsyncMock(return_value=True),
    }
    for name, mock in guards.items():
        monkeypatch.setattr(menu, name, mock)
    monkeypatch.setattr(menu.api, "get_system_status", AsyncMock(return_value={"remnawave_online": True}))
    monkeypatch.setattr(menu.api, "get_plans", AsyncMock(return_value=plans))
    state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=777, user_id=777))
    call = SimpleNamespace(
        data="menu:subscribe", from_user=SimpleNamespace(id=777),
        message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock(),
    )
    return state, call, guards


@pytest.mark.parametrize("lang", ["ru", "en"])
@pytest.mark.parametrize("mode,back", [("subscribe", "menu:back"), ("change", "menu:connection")])
async def test_paging_keeps_personal_catalog_back_target_and_period_selection(catalog_flow, lang, mode, back):
    state, call, _ = catalog_flow
    t = get_translations(lang)
    entry = menu.cb_subscribe if mode == "subscribe" else menu.cb_change_plan
    await entry(call, state, t, lang)
    selected = []
    for index in range(3):
        if index:
            call.data = f"catalog:{mode}:{index}"
            await menu.cb_catalog_page(call, state, t, lang)
        kwargs = call.message.edit_text.call_args.kwargs
        keyboard = kwargs["reply_markup"].inline_keyboard
        assert keyboard[-1][0].callback_data == back
        selected.extend(row[0].callback_data for row in keyboard if row[0].callback_data.startswith("plan:"))
        assert t["plan_catalog_page"].format(page=index + 1, total=3) in kwargs["rich_message"].html
    assert selected == [f"plan:{i}" for i in range(1, 24)]
    menu.api.get_plans.assert_awaited_once_with(lang, 777)

    call.data = f"catalog:{mode}:1"
    await menu.cb_catalog_page(call, state, t, lang)
    assert call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "plan:11"
    call.data = "plan:21"
    await menu.cb_plan_selected(call, state, t, lang)
    keyboard = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert keyboard[0][0].callback_data == "period:21:11"
    assert keyboard[1][0].callback_data == "period:21:12"
    assert (await state.get_data())["plan"]["id"] == 21


async def test_stale_page_without_fsm_reloads_and_clamps_to_last_page(catalog_flow):
    state, call, _ = catalog_flow
    call.data = "catalog:change:99999999"
    await menu.cb_catalog_page(call, state, get_translations("en"), "en")
    keyboard = call.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
    assert keyboard[0][0].callback_data == "plan:21"
    assert keyboard[-1][0].callback_data == "menu:connection"
    menu.api.get_plans.assert_awaited_once_with("en", 777)


@pytest.mark.parametrize("data", ["catalog:", "catalog:bad:1", "catalog:subscribe:-1",
                                      "catalog:subscribe:999999999", "catalog:change:١", "catalog:change:1:2"])
async def test_malformed_page_callbacks_do_not_access_backend(catalog_flow, data):
    state, call, _ = catalog_flow
    call.data = data
    await menu.cb_catalog_page(call, state, get_translations("en"), "en")
    menu.api.get_plans.assert_not_awaited()
    call.answer.assert_awaited_once()


@pytest.mark.parametrize("guard", ["get_user_or_error", "maintenance_guard"])
@pytest.mark.parametrize("entry", ["cb_subscribe", "cb_change_plan", "cb_catalog_page"])
async def test_catalog_entry_points_preserve_access_guards(catalog_flow, guard, entry):
    state, call, guards = catalog_flow
    guards[guard].return_value = None
    call.data = "catalog:subscribe:1"
    await getattr(menu, entry)(call, state, get_translations("en"), "en")
    menu.api.get_plans.assert_not_awaited()
    call.message.edit_text.assert_not_awaited()


async def test_page_handles_backend_failure_with_back_button(catalog_flow):
    state, call, _ = catalog_flow
    menu.api.get_plans.side_effect = ConnectionError("offline")
    call.data = "catalog:change:1"
    await menu.cb_catalog_page(call, state, get_translations("en"), "en")
    kwargs = call.message.edit_text.call_args.kwargs
    assert "rich_message" not in kwargs
    assert kwargs["reply_markup"].inline_keyboard[-1][0].callback_data == "menu:connection"
    call.answer.assert_awaited_once()


@pytest.mark.parametrize("duplicate", [True, False])
async def test_duplicate_page_is_acknowledged_without_hiding_other_telegram_errors(catalog_flow, duplicate):
    state, call, _ = catalog_flow
    call.data = "catalog:subscribe:1"
    call.message.edit_text.side_effect = TelegramBadRequest(
        method=EditMessageText(chat_id=777, message_id=1, text="Plans"),
        message="message is not modified" if duplicate else "chat not found",
    )
    if duplicate:
        await menu.cb_catalog_page(call, state, get_translations("en"), "en")
        call.answer.assert_awaited_once()
    else:
        with pytest.raises(TelegramBadRequest, match="chat not found"):
            await menu.cb_catalog_page(call, state, get_translations("en"), "en")
