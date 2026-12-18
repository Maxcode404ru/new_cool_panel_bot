import logging
import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PAYMENT_SYSTEM_PROVIDERS, Payment, Plan, User
from app.schemas.payment import AdminPaymentDetailResponse, PaymentDetailResponse
from app.services.payment_checker import TERMINAL_STATUSES
from app.services.payment_method_labels import payment_method_display_name
from app.services.qr import generate_qr_png_b64

logger = logging.getLogger(__name__)

_CANONICAL_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


def parse_payment_uuid(value: str) -> UUID | None:
    return UUID(value) if _CANONICAL_UUID.fullmatch(value) else None


def status_page_payment_clause():
    return Payment.provider.in_(PAYMENT_SYSTEM_PROVIDERS) & (Payment.payment_type != "promo")


def chargeback_refund_clause():
    return (Payment.status == "refunded") & (
        (Payment.provider_dispute_status == "CHARGEBACKED")
        | ((Payment.provider == "rollypay")
           & Payment.provider_dispute_status.in_(("refunded", "chargeback")))
    )


def signed_history_amount(payment: Payment) -> Decimal:
    if payment.status == "refunded" and (
        payment.provider_dispute_status == "CHARGEBACKED"
        or (payment.provider == "rollypay"
            and payment.provider_dispute_status in ("refunded", "chargeback"))
    ):
        return -payment.amount
    return payment.amount


def has_status_page(payment: Payment) -> bool:
    return payment.provider in PAYMENT_SYSTEM_PROVIDERS and payment.payment_type != "promo"


async def build_payment_detail(
    db: AsyncSession,
    payment: Payment,
    user: User,
    *,
    include_payment_url: bool,
) -> PaymentDetailResponse | AdminPaymentDetailResponse:
    plan_id = payment.plan_id or payment.pending_purchase_plan_id
    plan = await db.get(Plan, plan_id) if plan_id is not None else None
    status = payment.status
    if status in ("creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation") or (status == "pending" and payment.provider_confirmed_status):
        status = "processing"

    qr_data = None
    if status not in TERMINAL_STATUSES:
        qr_data = payment.qr_data
        if qr_data is None and payment.payment_url:
            try:
                qr_data = generate_qr_png_b64(payment.payment_url)
            except Exception:
                logger.warning("Failed to generate payment QR for payment %s", payment.id)

    values = {
        "id": payment.id,
        "user_id": user.id,
        "kind": (
            "shortfall" if payment.pending_purchase_plan_id is not None
            else "gift" if payment.payment_type == "gift"
            else "balance" if payment.payment_type == "balance"
            else "subscription"
        ),
        "payment_type": payment.payment_type,
        "provider": payment.provider,
        "amount": payment.amount,
        "display_amount": payment.display_amount,
        "currency": payment.display_currency or payment.currency,
        "status": status,
        "payment_method": payment.payment_method,
        "payment_method_display": payment_method_display_name(
            payment.provider, payment.payment_method
        ),
        "plan_name": plan.name if plan else None,
        "qr_data": qr_data,
        "provider_expires_at": payment.provider_expires_at,
        "created_at": payment.created_at,
        "completed_at": payment.completed_at,
        "has_plan": user.current_plan_name is not None,
    }
    if include_payment_url:
        return AdminPaymentDetailResponse(**values, payment_url=payment.payment_url)
    owner_url = payment.payment_url if status == "pending" else None
    return PaymentDetailResponse(**values, payment_url=owner_url)
