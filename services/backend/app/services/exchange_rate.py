import logging
from datetime import datetime, timezone
from decimal import Decimal

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ExchangeRate

logger = logging.getLogger(__name__)

_CBR_JSON_URL = "https://www.cbr-xml-daily.ru/daily_json.js"

_NON_RUB_PROVIDERS = {"heleket", "2328pay"}


async def fetch_cbr_usd_rate() -> Decimal:
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(_CBR_JSON_URL)
        resp.raise_for_status()
    value = resp.json()["Valute"]["USD"]["Value"]
    return Decimal(str(value))


async def refresh_exchange_rate(db: AsyncSession) -> None:
    try:
        rate = await fetch_cbr_usd_rate()
    except Exception as exc:
        logger.error("Could not refresh the USD/RUB rate from the Central Bank: %s", exc)
        return

    row = await db.get(ExchangeRate, 1)
    if row:
        row.usd_rub_rate = rate
        row.updated_at = datetime.now(timezone.utc)
    else:
        db.add(ExchangeRate(id=1, usd_rub_rate=rate, updated_at=datetime.now(timezone.utc)))
    await db.commit()
    logger.info("USD/RUB rate updated: %s", rate)


async def get_cached_rate(db: AsyncSession) -> Decimal | None:
    row = await db.get(ExchangeRate, 1)
    return row.usd_rub_rate if row else None


async def compute_payment_usd_fields(db: AsyncSession, provider: str, rub_amount: Decimal) -> dict:
    if provider not in _NON_RUB_PROVIDERS:
        return {"settles_in_rub": True, "usd_amount": None, "usd_rub_rate_at_payment": None}

    rate = await get_cached_rate(db)
    if rate is None:
        logger.warning(
            "No cached USD/RUB rate; provider %s payment is stored without usd_amount", provider
        )
        return {"settles_in_rub": provider != "2328pay", "usd_amount": None, "usd_rub_rate_at_payment": None}

    usd_amount = (rub_amount / rate).quantize(Decimal("0.01"))
    return {"settles_in_rub": False, "usd_amount": usd_amount, "usd_rub_rate_at_payment": rate}
