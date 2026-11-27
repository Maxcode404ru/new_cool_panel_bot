from utils import helpers


def test_maintenance_text_escapes_backend_message():
    translations = {
        "technical_works": "technical",
        "maintenance_active": "maintenance: {message}",
        "maintenance_plain": "plain: {message}",
        "maintenance_default": "default",
    }

    assert helpers.maintenance_text(
        {"message": "<script>"}, translations
    ) == "maintenance: &lt;script&gt;"
    assert helpers.maintenance_text(
        {"message": "<script>"}, translations, plain=True
    ) == "plain: <script>"


def test_plain_error_text_does_not_leave_html_markup_for_maintenance():
    from services.api import ApiHttpError

    translations = {
        "technical_works": "<b>technical</b>",
        "maintenance_plain": "plain: {message}",
        "maintenance_default": "default",
        "error_generic": "error",
    }

    assert helpers.plain_error_text(
        translations, exc=ApiHttpError(503, "/api/payments", "maintenance_active")
    ) == "plain: default"


async def test_maintenance_guard_renders_backend_message_and_back_button(monkeypatch):
    class _Message:
        def __init__(self):
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append((text, kwargs))

    async def active_maintenance(lang):
        assert lang == "ru"
        return {"active": True, "message": "Платежи временно отключены."}

    monkeypatch.setattr(helpers.api, "get_maintenance", active_maintenance)
    target = _Message()
    translations = {
        "technical_works": "technical",
        "maintenance_active": "maintenance: {message}",
        "maintenance_plain": "plain: {message}",
        "maintenance_default": "default",
        "btn_back": "Back",
    }

    assert await helpers.maintenance_guard(target, translations, "ru", "menu:topup") is False
    text, kwargs = target.answers[0]
    assert text == "maintenance: Платежи временно отключены."
    assert kwargs["reply_markup"].inline_keyboard[0][0].text == "Back"
