"""Retry durable Stars receipts after temporary backend failures."""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from app.models import Payment, StarsReceipt

logger = logging.getLogger(__name__)


async def retry_stars_receipts(session_factory, *, now: datetime | None = None, limit: int = 100) -> None:
    # Imports are deferred because payments imports the periodic checker.
    from app.api.v1.payments import (
        StarsActivateRequest, StarsSettlementRequest, StarsTopupRequest,
        activate_stars, settle_stars, topup_stars,
    )

    now = now or datetime.now(timezone.utc)
    async with session_factory() as db:
        rows = (await db.execute(select(StarsReceipt, Payment.id).outerjoin(
            Payment, and_(Payment.provider == "telegram_stars", Payment.external_id == StarsReceipt.charge_id)
        ).where(
            StarsReceipt.created_at <= now - timedelta(minutes=1),
            or_(StarsReceipt.last_attempted_at.is_(None), StarsReceipt.last_attempted_at <= now - timedelta(minutes=5)),
            or_(
                and_(StarsReceipt.kind == "reservation", or_(Payment.id.is_(None), Payment.status == "pending")),
                and_(StarsReceipt.kind == "subscription", or_(Payment.id.is_(None), Payment.status == "pending")),
                and_(StarsReceipt.kind == "topup", or_(Payment.id.is_(None), Payment.status == "pending")),
            ),
        ).order_by(StarsReceipt.last_attempted_at.asc().nullsfirst(), StarsReceipt.id).limit(limit)
        .with_for_update(of=StarsReceipt, skip_locked=True))).all()
        candidates = [(receipt.id, receipt.kind, receipt.payload, payment_id) for receipt, payment_id in rows]
        for receipt, _ in rows:
            receipt.last_attempted_at = now
        await db.commit()

    for receipt_id, kind, payload, payment_id in candidates:
        try:
            async with session_factory() as db:
                if kind == "reservation":
                    await settle_stars(StarsSettlementRequest.model_validate(payload), db)
                elif kind == "subscription":
                    request = StarsActivateRequest.model_validate(payload)
                    await activate_stars(request, db)
                elif kind == "topup":
                    await topup_stars(StarsTopupRequest.model_validate(payload), db)
                else:
                    logger.warning("Unknown Stars receipt kind %s for receipt %s", kind, receipt_id)
        except HTTPException as exc:
            if exc.detail in ("gift_refunded_to_balance", "payment_refunded_to_balance"):
                logger.info("Stars receipt %s returned to balance", receipt_id)
            else:
                logger.warning("Stars receipt %s remains unresolved (HTTP %s)", receipt_id, exc.status_code)
        except Exception as exc:
            # Keep the durable receipt for retry or administrator inspection.
            logger.warning("Stars receipt %s remains unresolved (%s)", receipt_id, type(exc).__name__)
