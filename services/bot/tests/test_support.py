from handlers import support
from keyboards.inline import support_keyboard

TRANSLATIONS = {
    "btn_support_site": "Open support on the website",
    "btn_support_telegram": "Message us directly",
    "btn_close": "Close",
    "support_header": "{e_support} Support",
    "support_direct_hint": "If the website does not open, message us directly.",
}


def test_support_keyboard_hides_direct_contact_without_branding_link():
    markup = support_keyboard(TRANSLATIONS, None)

    assert [button.text for row in markup.inline_keyboard for button in row] == [
        "Open support on the website",
        "Close",
    ]
    assert all(button.url is None for row in markup.inline_keyboard for button in row)


def test_support_keyboard_uses_branding_direct_contact():
    markup = support_keyboard(TRANSLATIONS, "https://t.me/example_support")

    direct = markup.inline_keyboard[1][0]
    assert direct.text == "Message us directly"
    assert direct.url == "https://t.me/example_support"
    assert markup.inline_keyboard[-1][0].text == "Close"


def test_support_text_mentions_direct_contact_only_when_configured():
    without_contact = support.support_text(TRANSLATIONS, None)
    with_contact = support.support_text(TRANSLATIONS, "https://t.me/example_support")

    assert "Support" in without_contact
    assert TRANSLATIONS["support_direct_hint"] not in without_contact
    assert with_contact == (
        f"{without_contact}\n\n{TRANSLATIONS['support_direct_hint']}"
    )


class _Message:
    def __init__(self):
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))


class _State:
    async def clear(self):
        return None


async def test_support_handler_reads_branding_link(monkeypatch):
    monkeypatch.setattr(
        support.api, "get_cached_support_url", lambda: "https://t.me/backend_support"
    )
    message = _Message()

    await support.kb_support(message, _State(), TRANSLATIONS)

    text, kwargs = message.answers[0]
    assert TRANSLATIONS["support_direct_hint"] in text
    assert kwargs["reply_markup"].inline_keyboard[1][0].url == (
        "https://t.me/backend_support"
    )
