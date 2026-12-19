from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import Payment

RollyPayMethodKey = Literal["sbp", "card_mir", "crypto"]
# ``card`` and ``mir_card`` are temporary request aliases for card_mir.
RollyPayRequestMethodKey = Literal[
    "sbp", "card_mir", "crypto", "card", "mir_card"
]


class RollyPayPurchaseRequest(BaseModel):
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    payment_method: RollyPayRequestMethodKey
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class RollyPayBotPurchaseRequest(BaseModel):
    telegram_id: int
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    payment_method: RollyPayRequestMethodKey
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class RollyPayTopupRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    payment_method: RollyPayRequestMethodKey


class RollyPayBotTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    payment_method: RollyPayRequestMethodKey


class RollyPayInvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    transaction_id: str
    order_id: str
    method_key: RollyPayMethodKey
    rub_amount: Decimal
    display_amount: Decimal
    display_currency: Literal["RUB"] = "RUB"
    markup_percent: Decimal
    recreate_after_seconds: int = Field(default=0, ge=0)
    expires_at: datetime | None = None


def rollypay_invoice_response(payment: Payment, result: dict) -> RollyPayInvoiceResponse:
    return RollyPayInvoiceResponse(
        payment_id=payment.id,
        payment_uuid=payment.uuid,
        payment_url=result["url"],
        transaction_id=result["transaction_id"],
        order_id=result["order_id"],
        method_key=result["method_key"],
        rub_amount=result["rub_amount"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
        markup_percent=result["markup_percent"],
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
        expires_at=result.get("expires_at"),
    )
