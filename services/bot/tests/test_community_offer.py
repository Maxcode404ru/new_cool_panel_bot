import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageText

from handlers import community_offer
from services import api

ROOT = Path(__file__).resolve().parent.parent


def _translations(language: str = "ru") -> dict:
    return json.loads((ROOT / "locales" / f"{language}.json").read_text(encoding="utf-8"))


def _offer(**changes) -> dict:
    offer = {
        "enabled": True,
        "community_name": "VIP <community>",
        "join_url": "https://t.me/example",
        "discount_percent": 15,
        "is_member": True,
        "benefits": {
            "discount_enabled": True,
            "free_subscription": {"plan_id": 7, "duration_days": 3},
        },
        "free_subscription_claim_status": "available",
    }
    offer.update(changes)
    return offer


@pytest.mark.parametrize(
    ("claim_status", "expected", "unexpected"),
    [
        ("available", "3 дн.", "уже была предоставлена"),
        ("claimed", "уже была предоставлена", "3 дн."),
        ("not_eligible", "Скидка 15%", "бесплатная подписка"),
        (None, "Скидка 15%", "бесплатная подписка"),
    ],
)
def test_active_offer_renders_benefits_from_claim_status(claim_status, expected, unexpected):
    text = community_offer._offer_text(
        "community_offer_active",
        _offer(free_subscription_claim_status=claim_status),
        _translations(),
    )

    assert text is not None
    assert expected in text
    assert unexpected not in text
    assert "VIP &lt;community&gt;" in text


def test_active_subscriber_sees_only_discount_when_free_plan_is_not_eligible():
    text = community_offer._offer_text(
        "community_offer_active",
        _offer(free_subscription_claim_status="not_eligible"),
        _translations("en"),
    )

    assert text is not None
    assert "15%" in text
    assert "free subscription" not in text


def test_free_only_offer_is_rendered_without_a_discount():
    offer = _offer(
        discount_percent=None,
        benefits={
            "discount_enabled": False,
            "free_subscription": {"plan_id": 7, "duration_days": 12},
        },
    )

    text = community_offer._offer_text("community_offer_active", offer, _translations("en"))

    assert text is not None
    assert "12 days" in text
    assert "discount" not in text


def test_invite_describes_free_plan_eligibility_without_promising_days():
    offer = _offer(is_member=False, free_subscription_claim_status=None)

    text = community_offer._offer_text("community_offer_invite", offer, _translations("en"))

    assert text is not None
    assert "15%" in text
    assert "check whether a one-time free subscription is available" in text
    assert "3 days" not in text


def test_legacy_response_remains_discount_only():
    offer = _offer(is_member=False, benefits=None, free_subscription_claim_status=None)

    text = community_offer._offer_text("community_offer_invite", offer, _translations("en"))

    assert text is not None
    assert "15%" in text
    assert "free subscription" not in text


class _Message:
    def __init__(self):
        self.answers = []
        self.edits = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class _UnchangedMessage(_Message):
    async def edit_text(self, text, **kwargs):
        raise TelegramBadRequest(
            method=EditMessageText(chat_id=1, message_id=1, text=text),
            message=(
                "Bad Request: message is not modified: specified new message content "
                "and reply markup are exactly the same as a current content and reply "
                "markup of the message"
            ),
        )


class _FailingMessage(_Message):
    def __init__(self, error: TelegramBadRequest):
        super().__init__()
        self.error = error

    async def edit_text(self, text, **kwargs):
        raise self.error


class _Call:
    def __init__(self, user_id: int = 10):
        self.from_user = SimpleNamespace(id=user_id)
        self.message = _Message()
        self.answers = []

    async def answer(self, text="", show_alert=False, **kwargs):
        self.answers.append((text, show_alert))


async def test_start_shows_offer_when_membership_is_newly_confirmed(monkeypatch):
    initial = _offer(is_member=False, free_subscription_claim_status=None)
    current = _offer(is_member=True, check_available=True)
    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(initial))
    monkeypatch.setattr(api, "check_telegram_community_membership", lambda _: _return(current))
    message = _Message()

    await community_offer.show_start_community_offer(message, 10, _translations())

    assert len(message.answers) == 1
    assert "Скидка 15%" in message.answers[0][0]
    assert "3 дн." in message.answers[0][0]
    assert message.answers[0][1]["reply_markup"] is None


async def test_start_keeps_discount_only_behavior_for_legacy_backend(monkeypatch):
    initial = _offer(is_member=False, benefits=None, free_subscription_claim_status=None)
    current = _offer(is_member=True, check_available=True, benefits=None)
    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(initial))
    monkeypatch.setattr(api, "check_telegram_community_membership", lambda _: _return(current))
    message = _Message()

    await community_offer.show_start_community_offer(message, 10, _translations())

    assert message.answers == []


async def test_manual_check_shows_current_offer_without_waiting_for_backend_notice(monkeypatch):
    initial = _offer(is_member=False, free_subscription_claim_status=None)
    current = _offer(is_member=True, check_available=True, free_subscription_claim_status="claimed")
    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(initial))
    monkeypatch.setattr(api, "check_telegram_community_membership", lambda _: _return(current))
    call = _Call()

    await community_offer.cb_check_community_offer(call, _translations())

    assert len(call.message.edits) == 1
    text, kwargs = call.message.edits[0]
    assert "Скидка 15%" in text
    assert "уже была предоставлена" in text
    assert "отдельным сообщением" not in text
    assert kwargs["reply_markup"] is None


async def test_manual_check_acknowledges_unchanged_offer_message(monkeypatch):
    offer = _offer(
        is_member=True,
        check_available=True,
        free_subscription_claim_status="claimed",
    )
    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(offer))
    monkeypatch.setattr(api, "check_telegram_community_membership", lambda _: _return(offer))
    call = _Call()
    call.message = _UnchangedMessage()

    await community_offer.cb_check_community_offer(call, _translations())

    assert call.answers == [("", False)]


async def test_manual_check_acknowledges_duplicate_unavailable_notice(monkeypatch):
    initial = _offer(is_member=False, free_subscription_claim_status=None)

    async def unavailable(_):
        raise ConnectionError("offline")

    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(initial))
    monkeypatch.setattr(api, "check_telegram_community_membership", unavailable)
    call = _Call()
    call.message = _UnchangedMessage()

    await community_offer.cb_check_community_offer(call, _translations())

    assert call.answers == [(
        _translations()["community_offer_check_unavailable"],
        True,
    )]


async def test_manual_check_keeps_other_telegram_edit_errors(monkeypatch):
    offer = _offer(is_member=True, check_available=True)
    monkeypatch.setattr(api, "get_telegram_community_offer", lambda _: _return(offer))
    monkeypatch.setattr(api, "check_telegram_community_membership", lambda _: _return(offer))
    error = TelegramBadRequest(
        method=EditMessageText(chat_id=1, message_id=1, text="Offer"),
        message="chat not found",
    )
    call = _Call()
    call.message = _FailingMessage(error)

    with pytest.raises(TelegramBadRequest, match="chat not found"):
        await community_offer.cb_check_community_offer(call, _translations())

    assert call.answers == []


async def test_chat_member_updates_keep_forwarding_to_backend(monkeypatch):
    offer = _offer(chat_id="-100123", is_member=None)
    calls = []

    async def get_offer(telegram_id):
        assert telegram_id == 10
        return offer

    async def report_update(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(api, "get_telegram_community_offer", get_offer)
    monkeypatch.setattr(api, "report_telegram_community_member_update", report_update)
    chat_member = SimpleNamespace(
        chat=SimpleNamespace(id=-100123, username=None),
        new_chat_member=SimpleNamespace(
            status="member",
            user=SimpleNamespace(id=10, is_bot=False),
        ),
    )
    event_update = SimpleNamespace(update_id=99)

    await community_offer.on_community_chat_member(chat_member, event_update)

    assert calls == [{
        "telegram_id": 10,
        "chat_id": "-100123",
        "is_member": True,
        "update_id": 99,
    }]


async def _return(value):
    return value
