from types import SimpleNamespace
from unittest.mock import AsyncMock

from handlers import start
from services import api


TRANSLATIONS = {
    "terms_text": "Confirm the terms.",
    "terms_document_name": "Terms of Service",
    "privacy_document_name": "Privacy Policy",
    "document_item": '• <a href="{url}">{name}</a>',
    "btn_terms_accept": "Agree",
}


class _Message:
    def __init__(self):
        self.text = "/start"
        self.from_user = SimpleNamespace(
            id=123456, username="tester", first_name="Test", last_name="User",
            language_code="en",
        )
        self.answer = AsyncMock()


def _patch_status(monkeypatch):
    monkeypatch.setattr(
        start.api,
        "get_bot_terms_status",
        AsyncMock(return_value={"user_exists": False, "terms_accepted": False, "language_code": None}),
    )
    monkeypatch.setattr(start, "remember_language", lambda *_: None)
    monkeypatch.setattr(
        api, "_branding_public_origin_cache", "https://vpn-dev.example.test"
    )


async def test_terms_gate_uses_backend_document_urls_and_additional_documents(monkeypatch):
    _patch_status(monkeypatch)

    async def get_documents(lang):
        assert lang == "en"
        return [
            {
                "slug": "terms",
                "name": "Backend Terms",
                "url": "https://vpn-dev.example.test/information?tab=documents&document=terms",
            },
            {
                "slug": "extra",
                "name": "Additional policy",
                "url": "https://docs.example.test/extra?lang=en",
            },
            {"slug": "unsafe", "name": "Unsafe", "url": "javascript:alert(1)"},
        ]

    monkeypatch.setattr(start.api, "get_documents", get_documents)
    message = _Message()

    await start.cmd_start(message, TRANSLATIONS)

    text = message.answer.await_args.args[0]
    assert "https://vpn-dev.example.test/information?tab=documents&amp;document=terms" in text
    assert "Backend Terms" in text
    assert "Additional policy" in text
    assert "https://docs.example.test/extra?lang=en" in text
    assert "Unsafe" not in text
    assert "twentur.com/oferta" not in text
    assert "twentur.com/privacy" not in text
    assert "Privacy Policy" in text


async def test_terms_gate_keeps_legal_links_when_documents_unavailable(monkeypatch):
    _patch_status(monkeypatch)

    async def get_documents(_lang):
        raise api.ApiHttpError(404, "/api/information/documents", "information_section_disabled")

    monkeypatch.setattr(start.api, "get_documents", get_documents)
    message = _Message()

    await start.cmd_start(message, TRANSLATIONS)

    text = message.answer.await_args.args[0]
    assert "https://vpn-dev.example.test/information?tab=documents&amp;document=terms" in text
    assert "https://vpn-dev.example.test/information?tab=documents&amp;document=privacy" in text
    assert "Terms of Service" in text
    assert "Privacy Policy" in text
    assert message.answer.await_args.kwargs["reply_markup"] is not None
