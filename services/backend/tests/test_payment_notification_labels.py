from decimal import Decimal

from app.services import notify


async def test_moxin_payment_notifications_use_display_name(monkeypatch):
    sent = []

    async def capture(event_key, text, document=None, error_channel=False):
        sent.append((event_key, text))

    monkeypatch.setattr(notify, "_send", capture)

    await notify.notify_balance_topup(
        "Alice", "alice", 123, False, "moxin", Decimal("100.00"),
        Decimal("250.00"), "payment-1", "external-1", "webhook", None, None,
    )
    await notify.notify_payment_failed(
        "Alice", "alice", 123, 2, "moxin", Decimal("100.00"), "expired",
    )

    assert [event_key for event_key, _ in sent] == ["balance_topup", "payment_failed"]
    assert "🏦 Платёжная система: Moxin" in sent[0][1]
    assert "· Moxin" in sent[1][1]
    assert all("Datagio" not in text for _, text in sent)
