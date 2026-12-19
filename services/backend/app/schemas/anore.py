from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import Payment

AnoreMethodKey = Literal["sbp", "card_mir", "yoomoney", "crypto"]
# ``card`` and ``mir_card`` are temporary request aliases for card_mir.
AnoreRequestMethodKey = Literal[
    "sbp", "card_mir", "yoomoney", "crypto", "card", "mir_card"
]


class AnorePurchaseRequest(BaseModel):
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    payment_method: AnoreRequestMethodKey
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class AnoreBotPurchaseRequest(BaseModel):
    telegram_id: int
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    payment_method: AnoreRequestMethodKey
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class AnoreTopupRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    payment_method: AnoreRequestMethodKey


class AnoreBotTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    payment_method: AnoreRequestMethodKey


class AnoreInvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    transaction_id: str
    order_id: str
    method_key: AnoreMethodKey
    rub_amount: Decimal
    display_amount: Decimal
    display_currency: Literal["RUB"] = "RUB"
    markup_percent: Decimal
    recreate_after_seconds: int = Field(default=0, ge=0)
    expires_at: datetime | None = None


def anore_invoice_response(payment: Payment, result: dict) -> AnoreInvoiceResponse:
    return AnoreInvoiceResponse(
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
