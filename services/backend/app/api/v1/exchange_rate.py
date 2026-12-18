from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, InternalOrCabinetAuth
from app.models import ExchangeRate
from app.schemas.exchange_rate import ExchangeRateRead
from app.services.exchange_rate import refresh_exchange_rate

router = APIRouter(tags=["exchange-rate"])


@router.get("/exchange-rate", response_model=ExchangeRateRead, dependencies=[InternalOrCabinetAuth])
async def get_exchange_rate(db: AsyncSession = DB):
    row = await db.get(ExchangeRate, 1)
    if not row:
        await refresh_exchange_rate(db)
        row = await db.get(ExchangeRate, 1)
    if not row:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Exchange rate not available yet — CBR unreachable and no cached value",
        )
    return ExchangeRateRead(usd_rub_rate=row.usd_rub_rate, updated_at=row.updated_at)
