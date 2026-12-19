from handlers import reply_menu


class _State:
    def __init__(self):
        self.cleared = False

    async def clear(self):
        self.cleared = True


class _Message:
    def __init__(self):
        self.edits = []

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class _Call:
    def __init__(self):
        self.message = _Message()
        self.answers = []

    async def answer(self, text="", **kwargs):
        self.answers.append((text, kwargs))


async def test_information_documents_use_backend_urls(monkeypatch):
    async def get_documents(lang):
        assert lang == "ru"
        return [
            {
                "slug": "terms",
                "name": "Terms",
                "url": "https://docs.example.test/current/terms?lang=ru&source=bot",
            },
            {"slug": "legacy", "name": "Legacy document"},
        ]

    monkeypatch.setattr(reply_menu.api, "get_documents", get_documents)
    call = _Call()
    state = _State()
    translations = {
        "documents_header": "Information",
        "document_item": '<a href="{url}">{name}</a>',
        "documents_empty": "No documents",
        "btn_back": "Back",
    }

    await reply_menu.cb_info_documents(call, state, translations, "ru")

    text, _ = call.message.edits[0]
    assert 'href="https://docs.example.test/current/terms?lang=ru&amp;source=bot"' in text
    assert "Legacy document" not in text
    assert "/information/documents/terms" not in text
    assert state.cleared is True


async def test_information_documents_skip_non_http_backend_urls(monkeypatch):
    async def get_documents(lang):
        return [{"name": "Unsafe", "url": "javascript:alert(1)"}]

    monkeypatch.setattr(reply_menu.api, "get_documents", get_documents)
    call = _Call()
    translations = {
        "documents_header": "Information",
        "document_item": '<a href="{url}">{name}</a>',
        "documents_empty": "No documents",
        "btn_back": "Back",
    }

    await reply_menu.cb_info_documents(call, _State(), translations, "en")

    text, _ = call.message.edits[0]
    assert text == "Information\n\nNo documents"


async def test_information_home_uses_branding_news_channel(monkeypatch):
    async def get_visibility():
        return {"news": True, "faq": False, "documents": False}

    monkeypatch.setattr(reply_menu.api, "get_information_visibility", get_visibility)
    monkeypatch.setattr(
        reply_menu.api, "get_cached_news_url", lambda: "https://t.me/example_news"
    )
    call = _Call()
    translations = {
        "info_header": "Information",
        "btn_info_news": "News",
        "btn_info_faq": "FAQ",
        "btn_info_documents": "Documents",
        "btn_close": "Close",
    }

    await reply_menu.cb_info_home(call, _State(), translations)

    _, kwargs = call.message.edits[0]
    news = kwargs["reply_markup"].inline_keyboard[0][0]
    assert news.url == "https://t.me/example_news"
