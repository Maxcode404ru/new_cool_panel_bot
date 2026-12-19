import html
from urllib.parse import parse_qs, urlsplit

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import DeleteMessage
from aiogram.types import InputMediaPhoto

from handlers import menu
from keyboards.inline import subscription_keyboard
from middlewares.i18n import get_translations
from services import api
from services.api import ApiHttpError

PNG = b"\x89PNG\r\n\x1a\nsynthetic"


class _Response:
    def __init__(self, status=200, body=PNG, headers=None, detail=None):
        self.status = status
        self._body = body
        self.headers = headers or {"Content-Type": "image/png"}
        self._detail = detail

    async def read(self):
        return self._body

    async def json(self):
        return {"detail": self._detail} if self._detail is not None else {}

    async def text(self):
        return str(self._detail or "")


class _Context:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self.response

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Session:
    def __init__(self, response):
        self.response = response
        self.urls = []
        self.options = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        self.options.append(kwargs)
        return _Context(self.response)


async def test_branding_qr_fetches_png_with_urlencoded_data(monkeypatch):
    session = _Session(_Response())
    monkeypatch.setattr(api, "_get_session", lambda: session)
    data = "https://subscription.example/sub?token=a&lang=ru"

    image = await api.get_branding_qr(data)

    assert image == PNG
    parsed = urlsplit(session.urls[0])
    assert parsed.path.endswith("/api/branding/qr")
    assert parse_qs(parsed.query)["data"] == [data]
    assert session.options[0]["allow_redirects"] is False


async def test_branding_qr_rejects_non_png_or_empty_response(monkeypatch):
    for response in (
        _Response(headers={"Content-Type": "text/html"}),
        _Response(body=b""),
    ):
        monkeypatch.setattr(api, "_get_session", lambda response=response: _Session(response))
        with pytest.raises(ApiHttpError) as raised:
            await api.get_branding_qr("https://subscription.example/sub")
        assert raised.value.detail == "unexpected_response"


async def test_branding_qr_propagates_backend_errors(monkeypatch):
    monkeypatch.setattr(
        api,
        "_get_session",
        lambda: _Session(_Response(status=503, detail="service_unavailable")),
    )

    with pytest.raises(ApiHttpError) as raised:
        await api.get_branding_qr("https://subscription.example/sub")

    assert raised.value.status == 503
    assert raised.value.detail == "service_unavailable"


@pytest.mark.parametrize("data", ["", "x" * 2049, None])
async def test_branding_qr_validates_data_length(monkeypatch, data):
    session = _Session(_Response())
    monkeypatch.setattr(api, "_get_session", lambda: session)

    with pytest.raises(ValueError):
        await api.get_branding_qr(data)

    assert session.urls == []


class _Message:
    def __init__(self):
        self.edits = []
        self.media_edits = []
        self.photos = []
        self.answers = []
        self.deleted = 0
        self.delete_error = None
        self.reply_markup_edits = []
        self.photo = None

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))

    async def edit_media(self, **kwargs):
        self.media_edits.append(kwargs)

    async def answer_photo(self, **kwargs):
        self.photos.append(kwargs)

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def edit_reply_markup(self, **kwargs):
        self.reply_markup_edits.append(kwargs.get("reply_markup"))

    async def delete(self):
        self.deleted += 1
        if self.delete_error:
            raise self.delete_error


class _Call:
    def __init__(self):
        self.message = _Message()
        self.answers = []

    async def answer(self, text="", show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


class _State:
    async def clear(self):
        pass


USER = {
    "telegram_id": 777,
    "first_name": "Ann",
    "balance": "50.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-12-09T00:00:00Z",
    "subscription_url": "https://subscription.example/sub?token=a&lang=ru",
    "created_at": "2026-01-01T00:00:00Z",
}


def test_subscription_keyboard_has_show_qr_button():
    markup = subscription_keyboard(get_translations("en"))

    button = markup.inline_keyboard[0][0]
    assert button.text == "Show QR code"
    assert button.callback_data == "menu:connection:qr"


async def test_connection_screen_does_not_request_or_send_qr(monkeypatch):
    async def get_user(*_args, **_kwargs):
        return USER

    async def get_qr(_url):
        raise AssertionError("QR must not be requested before the button is pressed")

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", get_qr)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("en"))

    assert call.message.media_edits == []
    assert call.message.photos == []
    assert call.message.edits
    assert call.answers == [("", False)]


async def test_show_qr_replaces_screen_with_backend_png(monkeypatch):
    fetched = []

    async def get_user(*_args, **_kwargs):
        return USER

    async def get_qr(url):
        fetched.append(url)
        return PNG

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", get_qr)
    call = _Call()

    await menu.cb_connection_qr(call, _State(), get_translations("en"))

    assert fetched == [USER["subscription_url"]]
    media_edit = call.message.media_edits[0]
    media = media_edit["media"]
    assert isinstance(media, InputMediaPhoto)
    assert media.media.data == PNG
    assert media.caption == get_translations("en")["connection_qr_caption"]
    back = media_edit["reply_markup"].inline_keyboard[0][0]
    assert back.text == get_translations("en")["btn_back"]
    assert back.callback_data == "menu:connection"
    assert call.answers == [("", False)]


async def test_back_from_qr_replaces_photo_with_plan_screen(monkeypatch):
    async def get_user(*_args, **_kwargs):
        return USER

    async def get_qr(_url):
        raise AssertionError("Back must not request a new QR")

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", get_qr)
    call = _Call()
    call.message.photo = [object()]

    await menu.cb_connection(call, _State(), get_translations("en"))

    assert call.message.deleted == 1
    text, kwargs = call.message.answers[-1]
    assert html.escape(USER["subscription_url"]) in text
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "menu:connection:qr"
    assert call.answers == [("", False)]


async def test_back_from_undeletable_qr_still_opens_plan_screen(monkeypatch):
    async def get_user(*_args, **_kwargs):
        return USER

    async def get_qr(_url):
        raise AssertionError("Back must not request a new QR")

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", get_qr)
    call = _Call()
    call.message.photo = [object()]
    call.message.delete_error = TelegramBadRequest(
        method=DeleteMessage(chat_id=777, message_id=1),
        message="message can't be deleted for everyone",
    )

    await menu.cb_connection(call, _State(), get_translations("en"))

    assert call.message.deleted == 1
    assert call.message.reply_markup_edits == [None]
    text, kwargs = call.message.answers[-1]
    assert html.escape(USER["subscription_url"]) in text
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "menu:connection:qr"
    assert call.answers == [("", False)]


async def test_qr_failure_keeps_plan_screen_and_shows_alert(monkeypatch):
    async def get_user(*_args, **_kwargs):
        return USER

    async def unavailable(_url):
        raise ConnectionError("backend unavailable")

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", unavailable)
    call = _Call()

    await menu.cb_connection_qr(call, _State(), get_translations("ru"))

    assert call.message.edits == []
    assert call.message.media_edits == []
    assert call.message.photos == []
    assert len(call.answers) == 1
    assert call.answers[0][0]
    assert call.answers[0][1] is True


async def test_inactive_subscription_does_not_request_qr(monkeypatch):
    async def get_user(*_args, **_kwargs):
        return {**USER, "subscription_status": "inactive"}

    async def get_qr(_url):
        raise AssertionError("QR must not be requested without an active link")

    monkeypatch.setattr(menu, "get_user_or_error", get_user)
    monkeypatch.setattr(menu.api, "get_branding_qr", get_qr)
    call = _Call()

    await menu.cb_connection_qr(call, _State(), get_translations("en"))

    assert call.message.media_edits == []
    assert call.message.photos == []
    assert "Subscription inactive" in call.message.edits[-1][0]
    assert call.answers == [("", False)]
