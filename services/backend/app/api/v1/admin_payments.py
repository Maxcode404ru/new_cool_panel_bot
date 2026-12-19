from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB
from app.models import Payment, User
from app.schemas.payment import AdminPaymentDetailResponse, PaymentCheckResponse
from app.services import payment_invoice
from app.services.payment_detail import build_payment_detail, parse_payment_uuid, status_page_payment_clause
from app.services.payment_invoice import PaymentCheckStatus

router = APIRouter(prefix="/admin/payments", tags=["admin", "payments"])

_CHECKABLE_PROVIDERS = {"heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"}


async def _admin_payment(db: AsyncSession, payment_uuid: str) -> tuple[Payment, User]:
    parsed = parse_payment_uuid(payment_uuid)
    payment = None
    if parsed is not None:
        payment = await db.scalar(
            select(Payment).where(Payment.uuid == parsed, status_page_payment_clause())
        )
    if payment is None or payment.user_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_not_found")
    user = await db.get(User, payment.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_not_found")
    return payment, user


def _payment_status(payment: Payment) -> str:
    if payment.status in ("creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation"):
        return "processing"
    if payment.status == "pending" and payment.provider_confirmed_status:
        return "processing"
    return payment.status


@router.get("/{payment_uuid}", response_model=AdminPaymentDetailResponse, dependencies=[AdminAuth])
async def get_admin_payment_detail(payment_uuid: str, db: AsyncSession = DB):
    payment, user = await _admin_payment(db, payment_uuid)
    return await build_payment_detail(db, payment, user, include_payment_url=True)


@router.post("/{payment_uuid}/check", response_model=PaymentCheckResponse, dependencies=[AdminAuth])
async def check_admin_payment_detail(payment_uuid: str, db: AsyncSession = DB):
    payment, _ = await _admin_payment(db, payment_uuid)
    if payment.provider in _CHECKABLE_PROVIDERS:
        checked = await payment_invoice.check_payment_status(db, payment)
    else:
        checked = PaymentCheckStatus(
            status=_payment_status(payment),
            payment_type=payment.payment_type,
        )
    return PaymentCheckResponse(**asdict(checked))
