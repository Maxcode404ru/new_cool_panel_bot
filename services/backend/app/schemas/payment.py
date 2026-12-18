from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import Payment


class HeleketInvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    order_id: str
    heleket_uuid: str
    qr_data: str | None = None
    currency: str
    rub_amount: float
    crypto_amount: float | None = None
    markup_percent: float
    recreate_after_seconds: int = Field(default=0, ge=0)


class PlategaInvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    transaction_id: str
    qr_data: str | None = None
    method_id: int
    method_name: str
    rub_amount: float
    display_amount: float
    display_currency: str
    markup_percent: float
    recreate_after_seconds: int = Field(default=0, ge=0)


class PaymentCheckResponse(BaseModel):
    status: str
    retry_after: int | None = None
    payment_type: str | None = None
    reason: str | None = None


class PaymentDetailResponse(BaseModel):
    id: int
    user_id: int
    kind: Literal["balance", "subscription", "shortfall", "gift"]
    payment_type: Literal["balance", "subscription", "promo", "gift"]
    provider: str
    amount: Decimal
    display_amount: Decimal | None
    currency: str
    status: str
    payment_method: str | None
    payment_method_display: str | None
    plan_name: str | None
    qr_data: str | None
    provider_expires_at: datetime | None
    created_at: datetime
    completed_at: datetime | None
    has_plan: bool
    payment_url: str | None


class AdminPaymentDetailResponse(PaymentDetailResponse):
    pass


def heleket_invoice_response(
    payment: Payment, result: dict, *, currency: str, rub_amount: float
) -> HeleketInvoiceResponse:
    return HeleketInvoiceResponse(
        payment_id=payment.id, payment_uuid=payment.uuid,
        payment_url=result["url"],
        order_id=result.get("order_id") or payment.external_id or f"ttx_{payment.id}",
        heleket_uuid=result.get("uuid", ""),
        qr_data=result.get("qr_data"),
        currency=currency,
        rub_amount=rub_amount,
        crypto_amount=result["display_amount"],
        markup_percent=result["markup_percent"],
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
    )


def platega_invoice_response(payment: Payment, result: dict) -> PlategaInvoiceResponse:
    return PlategaInvoiceResponse(
        payment_id=payment.id, payment_uuid=payment.uuid,
        payment_url=result["url"],
        transaction_id=result["transaction_id"],
        qr_data=result.get("qr_data"),
        method_id=result["method_id"],
        method_name=result["method_name"],
        rub_amount=result["rub_amount"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
        markup_percent=result["markup_percent"],
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
    )


__all__ = [
    "MoxinInvoiceResponse",
    "MoxinPurchaseRequest",
    "MoxinTopupRequest",
    "moxin_invoice_response",
    "HeleketInvoiceResponse",
    "PaymentCheckResponse",
    "PaymentDetailResponse",
    "AdminPaymentDetailResponse",
    "PlategaInvoiceResponse",
    "heleket_invoice_response",
    "platega_invoice_response",
]


class MoxinInvoiceResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str
    payment_link_id: str
    qr_data: str | None = None
    provider: Literal["moxin"] = "moxin"
    method_key: Literal["sbp", "crypto"]
    rub_amount: Decimal
    display_amount: Decimal
    display_currency: Literal["RUB"] = "RUB"
    markup_percent: Decimal
    recreate_after_seconds: int = Field(default=0, ge=0)
    expires_at: datetime | None = None


class MoxinPurchaseRequest(BaseModel):
    plan_id: int = Field(gt=0)
    period_id: int = Field(gt=0)
    method_key: Literal["sbp", "crypto"] = "sbp"
    device_addon_quantity: int = Field(default=0, ge=0)
    is_gift: bool = False


class MoxinTopupRequest(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method_key: Literal["sbp", "crypto"] = "sbp"


def moxin_invoice_response(payment: Payment, result: dict) -> MoxinInvoiceResponse:
    return MoxinInvoiceResponse(
        payment_id=payment.id, payment_uuid=payment.uuid, payment_url=result["url"],
        payment_link_id=result["payment_link_id"], qr_data=result.get("qr_data"),
        method_key=result["method_key"], rub_amount=result["rub_amount"],
        display_amount=result["display_amount"], markup_percent=result["markup_percent"],
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
        expires_at=result.get("expires_at"),
    )
