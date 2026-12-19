"""A webhook must not disappear as an invoice leaves its creating state."""

import json
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1 import webhooks
from app.models import Payment
from tests import test_anore, test_cispay, test_moxin, test_rollypay, test_webhooks


@pytest.mark.parametrize("provider", ["platega", "cispay", "anore", "moxin", "rollypay"])
@pytest.mark.parametrize("mismatched_order", [False, True])
async def test_invoice_persistence_between_webhook_lookups_keeps_event(
    db, client, make_user, monkeypatch, provider, mismatched_order,
):
    user = await make_user(balance=Decimal("0"))
    if provider == "platega":
        payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider=provider,
                          provider_order_id="platega-race-order", external_id=None, status="creating",
                          payment_type="balance")
        db.add(payment)
        await db.commit()
        external_id = "platega-race-id"
        monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_: True)
    elif provider == "cispay":
        await test_cispay._configure(db)
        payment = await test_cispay._payment(db, user)
        external_id = test_cispay.PAYMENT_ID
    elif provider == "anore":
        await test_anore._configure(db)
        payment = await test_anore._payment(db, user)
        external_id = test_anore.PAYMENT_ID
    elif provider == "rollypay":
        await test_rollypay._configure(db)
        payment = await test_rollypay._payment(db, user)
        external_id = test_rollypay.PAYMENT_ID
    else:
        await test_moxin._configured(db)
        payment = await test_moxin._payment(db, user)
        external_id = test_moxin.LINK_ID
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    payment_id = payment.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    queued = []
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)

    async def raced_reservation(*_args, **_kwargs):
        async with factory() as concurrent:
            current = await concurrent.get(Payment, payment_id, with_for_update=True)
            current.external_id = external_id
            current.status = "pending"
            await concurrent.commit()
        return False

    monkeypatch.setattr(webhooks, "_remember_creating_invoice_callback", raced_reservation)
    if provider == "platega":
        response = await webhooks.platega_webhook(test_webhooks._request(
            {"id": external_id, "payload": "wrong-order" if mismatched_order else "platega-race-order", "status": "CONFIRMED"}, {}
        ), db)
        assert response == {"ok": True}
    elif provider == "cispay":
        payload = test_cispay._webhook_payload(is_sandbox=False)
        if mismatched_order:
            payload["order_id"] = "wrong-order"
        response = await test_cispay._post_webhook(client, payload)
        assert response.status_code == 200
    elif provider == "anore":
        payload = test_anore._webhook_payload(**({"orderId": "wrong-order"} if mismatched_order else {}))
        response = await test_anore._post_webhook(client, payload)
        assert response.status_code == 200
    elif provider == "rollypay":
        payload = test_rollypay._webhook_payload(
            **({"order_id": "wrong-order"} if mismatched_order else {})
        )
        response = await test_rollypay._post_webhook(client, payload)
        assert response.status_code == 200
    else:
        body = json.dumps({"event": "payment.succeeded", "data": {
            "payment_link_id": external_id, "shop_id": 7,
            "order_id": "wrong-order" if mismatched_order else "ttx_order", "status": "paid",
        }}).encode()
        response = await client.post("/api/moxin", content=body, headers={"X-Webhook-Signature": test_moxin._sign(body)})
        assert response.status_code == 200
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == "pending"
    assert (payment.status_check_requested_at is not None) is not mismatched_order
    assert queued == ([] if mismatched_order else [payment_id]) and user.balance == Decimal("0")


async def test_platega_callback_without_reference_is_rechecked_after_invoice_persistence(db, make_user, monkeypatch):
    user = await make_user(balance=Decimal("0"))
    payment = Payment(user_id=user.id, amount=Decimal("100"), currency="RUB", provider="platega",
                      provider_order_id="platega-no-reference", status="creating", payment_type="balance")
    db.add(payment)
    await db.commit()
    payment_id = payment.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    original_execute = db.execute
    queued = []
    changed = False

    async def raced_execute(*args, **kwargs):
        nonlocal changed
        result = await original_execute(*args, **kwargs)
        if not changed:
            changed = True
            async with factory() as concurrent:
                current = await concurrent.get(Payment, payment_id, with_for_update=True)
                current.external_id = "platega-no-reference-id"
                current.status = "pending"
                await concurrent.commit()
        return result

    monkeypatch.setattr(db, "execute", raced_execute)
    monkeypatch.setattr(webhooks.platega_svc, "verify_webhook_headers", lambda *_: True)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    response = await webhooks.platega_webhook(test_webhooks._request(
        {"id": "platega-no-reference-id", "status": "CONFIRMED"}, {}
    ), db)
    assert response == {"ok": True} and queued == [payment_id]
    await db.refresh(user)
    assert user.balance == Decimal("0")


async def test_moxin_callback_without_order_is_rechecked_after_invoice_persistence(db, client, make_user, monkeypatch):
    await test_moxin._configured(db)
    user = await make_user(balance=Decimal("0"))
    payment = await test_moxin._payment(db, user)
    payment.status = "creating"
    payment.external_id = None
    await db.commit()
    payment_id = payment.id
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    queued = []

    async def raced_unmatched(*_args, **_kwargs):
        async with factory() as concurrent:
            current = await concurrent.get(Payment, payment_id, with_for_update=True)
            current.external_id = test_moxin.LINK_ID
            current.status = "pending"
            await concurrent.commit()

    monkeypatch.setattr(webhooks, "_remember_unmatched_invoice_callback", raced_unmatched)
    monkeypatch.setattr(webhooks.payment_checker, "request_check", queued.append)
    body = json.dumps({"event": "payment.succeeded", "data": {
        "payment_link_id": test_moxin.LINK_ID, "shop_id": 7, "status": "paid",
    }}).encode()
    response = await client.post("/api/moxin", content=body, headers={"X-Webhook-Signature": test_moxin._sign(body)})
    assert response.status_code == 200 and queued == [payment_id]
    await db.refresh(user)
    assert user.balance == Decimal("0")
