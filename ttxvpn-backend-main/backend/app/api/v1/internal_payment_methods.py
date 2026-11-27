from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalAuth
from app.schemas.payment_method import PublicPaymentMethod, to_public_payment_method
from app.services import payment_methods as payment_methods_svc

router = APIRouter(prefix="/internal", tags=["internal-payment-methods"])


@router.get("/payment-methods", response_model=list[PublicPaymentMethod], dependencies=[InternalAuth])
async def list_internal_payment_methods(db: AsyncSession = DB):
    methods = await payment_methods_svc.list_payment_methods(db, scope="bot")
    return [to_public_payment_method(m) for m in methods if m.enabled]
