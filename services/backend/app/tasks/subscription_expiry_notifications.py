import logging

from app.database import AsyncSessionFactory
from app.services import subscription_expiry

logger = logging.getLogger(__name__)


async def run_subscription_expiry_notifications() -> None:
    async with AsyncSessionFactory() as db:
        sent = await subscription_expiry.send_due_subscription_expiry_notifications(db)
    if sent:
        logger.info("Subscription expiry reminders: sent %d reminder(s)", sent)
