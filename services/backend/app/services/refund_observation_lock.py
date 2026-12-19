"""Serialize refund observations with invoice settlement by provider identity."""

import hashlib

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import InvoiceCallback, Payment


async def lock_refund_observation(db: AsyncSession, provider: str, external_id: str | None) -> None:
    if provider not in ("heleket", "2328pay") or not external_id:
        return
    digest = hashlib.sha256(f"refund-observation\0{provider}\0{external_id}".encode()).digest()
    key = int.from_bytes(digest[:8], byteorder="big", signed=True)
    await db.execute(select(func.pg_advisory_xact_lock(key)))


async def has_refund_observation(db: AsyncSession, payment: Payment) -> bool:
    order_id = payment.external_id if payment.provider == "heleket" else payment.provider_order_id
    if payment.provider not in ("heleket", "2328pay") or not payment.external_id or not order_id:
        return False
    return await db.scalar(select(InvoiceCallback.id).where(
        InvoiceCallback.provider == payment.provider,
        InvoiceCallback.external_id == payment.external_id,
        InvoiceCallback.payload["event_type"].astext == "refund_report",
        InvoiceCallback.payload["order_id"].astext == order_id,
    ).limit(1)) is not None
