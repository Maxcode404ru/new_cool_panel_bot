from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import Payment


class Payment2328InvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    provider_uuid: str
    qr_data: str | None = None
    provider: Literal["2328pay"] = "2328pay"
    method_key: Literal["crypto"] = "crypto"
    rub_amount: Decimal
    display_amount: Decimal | None = None
    display_currency: str | None = None
    markup_percent: Decimal
    recreate_after_seconds: int = Field(default=0, ge=0)
    expires_at: datetime | None = None


class Pay2328CabinetPurchaseRequest(BaseModel):
    plan_id: int = Field(gt=0)
    period_id: int = Field(gt=0)
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class Pay2328CabinetTopupRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class Pay2328BotPurchaseRequest(BaseModel):
    telegram_id: int
    plan_id: int = Field(gt=0)
    period_id: int | None = Field(default=None, gt=0)
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class Pay2328BotTopupRequest(BaseModel):
    telegram_id: int
    amount_rub: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


def pay2328_invoice_response(payment: Payment, result: dict) -> Payment2328InvoiceResponse:
    return Payment2328InvoiceResponse(
        payment_id=payment.id,
        payment_uuid=payment.uuid,
        payment_url=result["url"],
        provider_uuid=result["payment_uuid"],
        qr_data=result.get("qr_data"),
        rub_amount=result["rub_amount"],
        display_amount=result.get("display_amount"),
        display_currency=result.get("display_currency"),
        markup_percent=result["markup_percent"],
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
        expires_at=result.get("expires_at"),
    )


__all__ = ["Payment2328InvoiceResponse", "pay2328_invoice_response"]
