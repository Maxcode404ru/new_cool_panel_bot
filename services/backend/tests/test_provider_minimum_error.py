import logging

import pytest
from fastapi import HTTPException

from app.services.payment_invoice import _raise_provider_minimum
from app.services.provider_minimum_error import is_explicit_minimum_rejection


@pytest.mark.parametrize("status,message,expected", [
    (400, {"message": "Minimum amount is 50 RUB"}, True),
    (422, {"detail": "Сумма ниже минимальной"}, True),
    (400, {"message": "Amount is below the minimum"}, True),
    (500, {"message": "Minimum amount is 50 RUB"}, False),
    (400, {"message": "merchant balance below minimum"}, False),
    (400, {"message": "minimum amount is not configured"}, False),
    (400, {"message": "invalid amount"}, False),
    (200, {"message": "Minimum amount is 50 RUB"}, False),
])
def test_classifies_only_explicit_provider_minimum(status, message, expected):
    assert is_explicit_minimum_rejection(status, message) is expected


def test_minimum_notice_uses_existing_error_reporting(caplog):
    error = ValueError("payment_amount_below_minimum")
    error.invoice_definitively_rejected = True
    with caplog.at_level(logging.ERROR), pytest.raises(HTTPException) as raised:
        _raise_provider_minimum(error, "Example")
    assert raised.value.status_code == 400
    assert raised.value.detail == "payment_amount_below_minimum"
    assert any("Example rejected invoice amount below the provider minimum" in rec.message for rec in caplog.records)


def test_unconfirmed_minimum_report_does_not_claim_invoice_was_rejected(caplog):
    with caplog.at_level(logging.ERROR):
        assert _raise_provider_minimum(ValueError("payment_amount_below_minimum"), "Example") is None
    assert any("invoice outcome is unresolved" in rec.message for rec in caplog.records)


def test_nested_message_and_business_rejection_are_recognized():
    payload = {"state": 1, "error": {"message": "Minimum amount is 50 RUB"}}
    assert is_explicit_minimum_rejection(200, payload, provider_rejected=True)
    assert not is_explicit_minimum_rejection(200, payload)


async def test_confirmed_rejection_releases_creating_reservation(db, make_user):
    from app.services.payment_invoice import _reserve_plan_invoice
    from app.models import Payment
    from app.services.invoice_dispatch import (
        mark_definitive_rejection, mark_dispatched, track_invoice_dispatch,
    )
    user = await make_user()
    payment = Payment(user_id=user.id, amount=100, currency="RUB", provider="anore",
                      payment_type="balance", status="pending")
    await _reserve_plan_invoice(db, payment, "ttx_rejected")
    with pytest.raises(ValueError):
        async with track_invoice_dispatch(db, payment):
            mark_dispatched()
            mark_definitive_rejection()
            raise ValueError("provider rejected")
    await db.refresh(payment)
    assert payment.status == "failed"
