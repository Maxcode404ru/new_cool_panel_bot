import logging

from app.database import AsyncSessionFactory
from app.services.tickets import TICKET_AUTO_CLOSE_HOURS, auto_close_stale_tickets

logger = logging.getLogger(__name__)


async def run_ticket_autoclose() -> None:
    async with AsyncSessionFactory() as db:
        closed = await auto_close_stale_tickets(db)
    if closed:
        logger.info(
            "Auto-closed %d support ticket(s) after %d h without a user message following an admin reply",
            closed,
            TICKET_AUTO_CLOSE_HOURS,
        )
