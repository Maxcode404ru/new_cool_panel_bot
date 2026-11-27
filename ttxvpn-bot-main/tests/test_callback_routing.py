import json
import pathlib
import re

from handlers import menu
from keyboards.inline import information_keyboard, profile_keyboard

ROOT = pathlib.Path(__file__).resolve().parent.parent

EMITTED = re.compile(r'callback_data=(?:f?")([^"{]*)(?:\{[^"]*)?"')
HANDLED_EQ = re.compile(r'F\.data == "([^"]+)"')
HANDLED_PREFIX = re.compile(r'F\.data\.startswith\("([^"]+)"\)')
HANDLED_SET = re.compile(r"F\.data\.in_\((\w+)\)")


def _keyboards_source() -> str:
    return (ROOT / "keyboards" / "inline.py").read_text(encoding="utf-8")


def _handlers_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "handlers").rglob("*.py")))


def _handled_exact() -> set[str]:
    handlers = _handlers_source()
    exact = set(HANDLED_EQ.findall(handlers))
    for name in HANDLED_SET.findall(handlers):
        block = re.search(rf"{name} = \{{(.*?)\}}", handlers, re.S)
        if block:
            exact |= set(re.findall(r'"([^"]+)"', block.group(1)))
    return exact


def test_every_emitted_callback_has_a_matching_handler():
    """A button that produces no handler is a dead end for the user."""
    handled_exact = _handled_exact()
    prefixes = tuple(HANDLED_PREFIX.findall(_handlers_source()))

    unhandled = []
    for emitted in set(EMITTED.findall(_keyboards_source())):
        if not emitted or emitted in handled_exact or emitted.startswith(prefixes):
            continue
        unhandled.append(emitted)
    assert not unhandled, f"callback_data with no handler: {sorted(unhandled)}"


def test_legacy_device_callbacks_still_resolve():
    """v1.0.0 messages carry these buttons; they must not become no-ops."""
    handled = _handled_exact()
    for legacy in ("devices:addon:buy", "devices:addon:confirm", "devices:addon:decrease"):
        assert legacy in handled, f"{legacy} from v1.0.0 lost its handler"


def test_legacy_profile_refresh_callback_still_resolves():
    assert "menu:refresh" in _handled_exact()


def test_profile_menu_hides_web_cabinet():
    translations = {
        "btn_subscribe": "Buy subscription",
        "btn_renew": "Renew subscription",
        "btn_topup": "Top up balance",
        "btn_promo": "Promo code",
    }

    buttons = [button for row in profile_keyboard(translations).inline_keyboard for button in row]
    assert all(button.web_app is None for button in buttons)


def test_information_menu_hides_disabled_sections():
    translations = {
        "btn_info_news": "News",
        "btn_info_faq": "FAQ",
        "btn_info_documents": "Documents",
        "btn_close": "Close",
    }

    markup = information_keyboard(
        translations,
        {"news": False, "faq": True, "documents": False},
    )

    assert [row[0].text for row in markup.inline_keyboard] == ["FAQ", "Close"]


class _User:
    id = 1


class _Message:
    def __init__(self):
        self.edits = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class _Call:
    def __init__(self):
        self.from_user = _User()
        self.message = _Message()
        self.answers = []

    async def answer(self, text="", show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


async def test_legacy_refresh_callback_replaces_menu_and_notifies_removal(monkeypatch):
    translations = json.loads((ROOT / "locales" / "ru.json").read_text(encoding="utf-8"))
    user = {
        "telegram_id": 1,
        "first_name": "User",
        "last_name": None,
        "current_plan_name": None,
        "subscription_status": "inactive",
        "balance": 0,
        "created_at": "2026-01-01T00:00:00+00:00",
    }

    async def fake_get_user(telegram_id):
        assert telegram_id == 1
        return user

    monkeypatch.setattr(menu.api, "get_user", fake_get_user)
    call = _Call()

    await menu.cb_refresh_legacy(call, translations)

    assert len(call.message.edits) == 1
    _, kwargs = call.message.edits[0]
    buttons = [button for row in kwargs["reply_markup"].inline_keyboard for button in row]
    assert all(button.web_app is None for button in buttons)
    assert call.answers == [(translations["toast_refresh_removed"], False)]


def test_superseded_device_addon_callbacks_are_removed_from_active_ui():
    payment = _handlers_source()
    keyboards = _keyboards_source()
    assert "DeviceAddonDecreaseState" not in payment
    assert "device_addon_confirm_keyboard" not in payment
    assert "device_addon_confirm_keyboard" not in keyboards
