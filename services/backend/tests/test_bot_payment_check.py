from decimal import Decimal

from app.api.v1 import payments as payments_api
from app.models import Payment
from app.services.payment_invoice import PaymentCheckStatus


async def _pending_payment(db, user):
    payment = Payment(
        user_id=user.id,
        amount=Decimal("100.00"),
        currency="RUB",
        provider="platega",
        status="pending",
        payment_type="balance",
        external_id="platega-check-test",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


async def test_bot_payment_check_hides_payment_from_non_owner(
    db, client, make_user, internal_auth, monkeypatch
):
    owner = await make_user(telegram_id=780100001, balance=Decimal("50.00"))
    other_user = await make_user(telegram_id=780100002, balance=Decimal("25.00"))
    payment = await _pending_payment(db, owner)
    checker_calls = []

    async def _check_payment_status(*args, **kwargs):
        checker_calls.append((args, kwargs))
        return PaymentCheckStatus(status="completed", payment_type="balance")

    monkeypatch.setattr(payments_api.payment_invoice, "check_payment_status", _check_payment_status)

    response = await client.post(
        f"/api/payments/platega/check/{payment.id}?telegram_id={other_user.telegram_id}",
        headers=internal_auth,
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Payment not found"}
    assert checker_calls == []
    await db.refresh(owner)
    await db.refresh(payment)
    assert owner.balance == Decimal("50.00")
    assert payment.status == "pending"


async def test_bot_payment_check_rejects_banned_owner_before_checker(
    db, client, make_user, internal_auth, monkeypatch
):
    owner = await make_user(
        telegram_id=780100003,
        balance=Decimal("50.00"),
        is_banned=True,
        ban_reason="abuse",
    )
    payment = await _pending_payment(db, owner)
    checker_calls = []

    async def _check_payment_status(*args, **kwargs):
        checker_calls.append((args, kwargs))
        return PaymentCheckStatus(status="completed", payment_type="balance")

    monkeypatch.setattr(payments_api.payment_invoice, "check_payment_status", _check_payment_status)

    response = await client.post(
        f"/api/payments/platega/check/{payment.id}?telegram_id={owner.telegram_id}",
        headers=internal_auth,
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "user_banned"}
    assert checker_calls == []
    await db.refresh(owner)
    await db.refresh(payment)
    assert owner.balance == Decimal("50.00")
    assert payment.status == "pending"


async def test_bot_payment_check_rejects_ownerless_payment(
    db, client, make_user, internal_auth, monkeypatch
):
    requester = await make_user(telegram_id=780100007)
    payment = await _pending_payment(db, requester)
    payment.user_id = None
    await db.commit()
    checker_calls = []

    async def _check_payment_status(*args, **kwargs):
        checker_calls.append((args, kwargs))
        return PaymentCheckStatus(status="completed", payment_type="balance")

    monkeypatch.setattr(payments_api.payment_invoice, "check_payment_status", _check_payment_status)

    response = await client.post(
        f"/api/payments/platega/check/{payment.id}?telegram_id={requester.telegram_id}",
        headers=internal_auth,
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Payment not found"}
    assert checker_calls == []
    await db.refresh(payment)
    assert payment.user_id is None
    assert payment.status == "pending"


async def test_bot_payment_check_keeps_valid_owner_status_behavior(
    db, client, make_user, internal_auth, monkeypatch
):
    owner = await make_user(telegram_id=780100004)
    payment = await _pending_payment(db, owner)
    checker_calls = []

    async def _check_payment_status(check_db, checked_payment):
        checker_calls.append((check_db, checked_payment.id))
        return PaymentCheckStatus(status="pending", payment_type="balance")

    monkeypatch.setattr(payments_api.payment_invoice, "check_payment_status", _check_payment_status)

    response = await client.post(
        f"/api/payments/platega/check/{payment.id}?telegram_id={owner.telegram_id}",
        headers=internal_auth,
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "pending",
        "retry_after": None,
        "payment_type": "balance",
        "reason": None,
    }
    assert checker_calls == [(db, payment.id)]


async def test_bot_payment_check_requires_telegram_id_and_internal_auth(
    db, client, make_user, internal_auth
):
    owner = await make_user(telegram_id=780100005)
    payment = await _pending_payment(db, owner)
    path = f"/api/payments/platega/check/{payment.id}"

    missing_owner = await client.post(path, headers=internal_auth)
    unauthenticated = await client.post(f"{path}?telegram_id={owner.telegram_id}")

    assert missing_owner.status_code == 422
    assert unauthenticated.status_code == 403
    assert unauthenticated.json() == {"detail": "Forbidden"}


async def test_bot_payment_check_preserves_unsupported_provider_response(
    client, internal_auth
):
    response = await client.post(
        "/api/payments/unsupported/check/1?telegram_id=780100006",
        headers=internal_auth,
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Unsupported provider"}
