from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CabinetAuth, DB
from app.api.v1.me_common import _get_session_user
from app.models import Payment
from app.schemas.payment import PaymentCheckResponse, PaymentDetailResponse
from app.services import payment_invoice
from app.services.payment_detail import build_payment_detail, parse_payment_uuid, status_page_payment_clause
from app.services.payment_invoice import PaymentCheckStatus

router = APIRouter(prefix="/me/payments", tags=["cabinet", "payments"])

_CHECKABLE_PROVIDERS = {"heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"}


async def _owner_payment(db: AsyncSession, payment_uuid: str, user_id: int) -> Payment:
    parsed = parse_payment_uuid(payment_uuid)
    payment = None
    if parsed is not None:
        payment = await db.scalar(
            select(Payment).where(
                Payment.uuid == parsed, Payment.user_id == user_id, status_page_payment_clause()
            )
        )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_not_found")
    return payment


def _payment_status(payment: Payment) -> str:
    if payment.status in ("creating", "stars_reserved", "stars_approved", "provisioning", "reconciliation"):
        return "processing"
    if payment.status == "pending" and payment.provider_confirmed_status:
        return "processing"
    return payment.status


@router.get("/{payment_uuid}", response_model=PaymentDetailResponse)
async def get_me_payment_detail(
    payment_uuid: str,
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    payment = await _owner_payment(db, payment_uuid, user.id)
    return await build_payment_detail(db, payment, user, include_payment_url=False)


@router.post("/{payment_uuid}/check", response_model=PaymentCheckResponse)
async def check_me_payment_detail(
    payment_uuid: str,
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    payment = await _owner_payment(db, payment_uuid, user.id)
    if payment.provider in _CHECKABLE_PROVIDERS:
        checked = await payment_invoice.check_payment_status(db, payment)
    else:
        checked = PaymentCheckStatus(
            status=_payment_status(payment),
            payment_type=payment.payment_type,
        )
    return PaymentCheckResponse(**asdict(checked))
