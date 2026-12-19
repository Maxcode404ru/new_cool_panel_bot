from types import SimpleNamespace

import pytest

from handlers import abuse
from middlewares.i18n import get_translations
from services import api
from services.api import ApiHttpError

ALERT = {
    "id": 9,
    "status": "blocked_until",
    "action": "ban_7d",
}

ORIGINAL = "🚨 <b>Абьюз подписки: превышен лимит IP</b>\n\n👤 User"


class _Message:
    def __init__(self):
        self.html_text = ORIGINAL
        self.text = None
        self.edits = []
        self.answers = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))


class _Call:
    def __init__(self, data="abuse:block7:9", user_id=777):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
        self.message = _Message()
        self.answers = []

    async def answer(self, text="", show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


@pytest.mark.parametrize(
    ("callback_action", "api_action", "duration_days"),
    [
        ("block", "ban", None),
        ("block7", "ban_period", 7),
        ("block30", "ban_period", 30),
        ("reissue", "reissue", None),
        ("dismiss", "dismiss", None),
    ],
)
async def test_abuse_callbacks_map_to_backend_actions(
    monkeypatch, callback_action, api_action, duration_days,
):
    calls = []

    async def act(alert_id, actor_telegram_id, action, duration_days=None):
        calls.append((alert_id, actor_telegram_id, action, duration_days))
        return ALERT

    monkeypatch.setattr(abuse.api, "act_on_abuse_alert", act)
    call = _Call(f"abuse:{callback_action}:9")

    await abuse.cb_abuse_action(call, get_translations("ru"))

    assert calls == [(9, 777, api_action, duration_days)]
    assert call.answers == [("", False)]
    text, kwargs = call.message.edits[0]
    assert ORIGINAL in text
    assert "Действие выполнено" in text
    assert "блокировка на 7 дней" in text
    assert kwargs["reply_markup"] is None


async def test_successful_action_removes_buttons_and_keeps_original_card(monkeypatch):
    async def act(*_args, **_kwargs):
        return {"status": "dismissed", "action": "dismiss"}

    monkeypatch.setattr(abuse.api, "act_on_abuse_alert", act)
    call = _Call("abuse:dismiss:9")

    await abuse.cb_abuse_action(call, get_translations("en"))

    text, kwargs = call.message.edits[0]
    assert text.startswith(ORIGINAL)
    assert "Action completed" in text
    assert "dismiss" in text.lower()
    assert kwargs["reply_markup"] is None


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("admin_access_required", "Недостаточно прав"),
        ("abuse_alert_not_found", "не найдено"),
        ("abuse_alert_not_open", "уже обработано"),
        ("invalid_ban_duration", "Некорректные параметры"),
        ("cannot_ban_owner", "Владельца нельзя заблокировать"),
        ("remnawave_profile_missing", "Remnawave"),
        ("target_user_not_found", "не найден"),
    ],
)
async def test_backend_abuse_errors_are_localized(monkeypatch, detail, expected):
    async def act(*_args, **_kwargs):
        raise ApiHttpError(409, "/api/users/abuse/9/action", detail)

    monkeypatch.setattr(abuse.api, "act_on_abuse_alert", act)
    call = _Call("abuse:block:9")

    await abuse.cb_abuse_action(call, get_translations("ru"))

    assert call.message.edits == []
    assert expected in call.message.answers[-1][0]


async def test_unavailable_backend_uses_standard_localized_error(monkeypatch):
    async def act(*_args, **_kwargs):
        raise ApiHttpError(503, "/api/users/abuse/9/action", "remnawave_unavailable")

    monkeypatch.setattr(abuse.api, "act_on_abuse_alert", act)
    call = _Call("abuse:reissue:9")

    await abuse.cb_abuse_action(call, get_translations("en"))

    assert "temporarily unavailable" in call.message.answers[-1][0]
    assert call.message.edits == []


@pytest.mark.parametrize(
    "data",
    ["abuse:", "abuse:block", "abuse:block:0", "abuse:block:-1", "abuse:block:abc", "abuse:block:1:2"],
)
async def test_malformed_abuse_callback_does_not_call_backend(monkeypatch, data):
    calls = []

    async def act(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(abuse.api, "act_on_abuse_alert", act)
    call = _Call(data)

    await abuse.cb_abuse_action(call, get_translations("en"))

    assert calls == []
    assert call.answers and call.answers[0][1] is True
    assert call.message.edits == []


async def test_abuse_api_sends_actor_and_optional_duration(monkeypatch):
    calls = []

    async def post(path, data, **_kwargs):
        calls.append((path, data))
        return ALERT

    monkeypatch.setattr(api, "_post", post)

    assert await api.act_on_abuse_alert(9, 777, "ban_period", duration_days=30) == ALERT
    assert await api.act_on_abuse_alert(9, 777, "dismiss") == ALERT

    assert calls == [
        ("/api/users/abuse/9/action", {
            "actor_telegram_id": 777,
            "action": "ban_period",
            "duration_days": 30,
        }),
        ("/api/users/abuse/9/action", {
            "actor_telegram_id": 777,
            "action": "dismiss",
        }),
    ]


@pytest.mark.parametrize(
    "args",
    [
        ("ban_period", None),
        ("ban_period", 0),
        ("ban_period", 3651),
        ("unknown", None),
    ],
)
async def test_abuse_api_rejects_invalid_actions(monkeypatch, args):
    async def post(*_args, **_kwargs):
        raise AssertionError("backend must not be called")

    monkeypatch.setattr(api, "_post", post)

    with pytest.raises(ValueError):
        await api.act_on_abuse_alert(9, 777, args[0], duration_days=args[1])
