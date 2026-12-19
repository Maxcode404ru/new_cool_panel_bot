from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.schemas.payment_method import PublicPaymentMethod, to_public_payment_method
from app.services import payment_methods as payment_methods_svc

router = APIRouter(tags=["payment-methods"])


async def list_public_site_payment_methods(db: AsyncSession) -> list[PublicPaymentMethod]:
    methods = await payment_methods_svc.list_payment_methods(db, scope="site")
    return [to_public_payment_method(m) for m in methods if m.enabled]


@router.get("/payment-methods", response_model=list[PublicPaymentMethod])
async def get_payment_methods(db: AsyncSession = DB):
    return await list_public_site_payment_methods(db)
