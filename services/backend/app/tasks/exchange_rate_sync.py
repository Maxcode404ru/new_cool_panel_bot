from app.database import AsyncSessionFactory
from app.services.exchange_rate import refresh_exchange_rate


async def run_exchange_rate_sync() -> None:
    async with AsyncSessionFactory() as db:
        await refresh_exchange_rate(db)
