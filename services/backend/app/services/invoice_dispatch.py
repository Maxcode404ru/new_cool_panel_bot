"""Track whether a provider request may have left this process."""

from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from app.models import Payment

_dispatched: ContextVar[bool | None] = ContextVar("invoice_dispatched", default=None)
_rejected: ContextVar[bool] = ContextVar("invoice_rejected", default=False)
_minimum_rejected: ContextVar[bool] = ContextVar("invoice_minimum_rejected", default=False)


def mark_dispatched() -> None:
    if _dispatched.get() is not None:
        _dispatched.set(True)


def mark_definitive_rejection() -> None:
    if _dispatched.get() is not None:
        _rejected.set(True)


def mark_minimum_rejection() -> None:
    if _dispatched.get() is not None:
        _minimum_rejected.set(True)


@asynccontextmanager
async def track_invoice_dispatch(db, payment):
    payment_id = payment.id if payment.status == "creating" else None
    if payment_id is not None:
        # Fence a stopped/stale dispatcher against recovery before it can send.
        current = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update()
                                  .execution_options(populate_existing=True))
        if current is None or current.status != "creating" or current.invoice_dispatch_started_at is not None:
            raise HTTPException(status_code=409, detail="invoice_creation_unresolved")
        current.invoice_dispatch_started_at = datetime.now(timezone.utc)
        await db.commit()
    token = _dispatched.set(False if payment_id is not None else None)
    rejected_token = _rejected.set(False)
    minimum_token = _minimum_rejected.set(False)
    try:
        yield
    except BaseException as exc:
        # A provider's message alone does not establish that the call had no
        # side effect. Carry the independently established result to the API.
        setattr(exc, "invoice_definitively_rejected", bool(_rejected.get()))
        setattr(exc, "invoice_minimum_rejected", bool(_minimum_rejected.get()))
        if payment_id is not None and (_dispatched.get() is False or _rejected.get()):
            # Nothing was sent: release the durable reservation. Once a send
            # starts, even a timeout or cancellation is an unknown outcome.
            current = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
            if (current is not None and current.status == "creating"
                    and current.status_check_requested_at is None
                    and (current.external_id is None or current.provider == "heleket")):
                current.status = "failed"
                current.terminal_at = datetime.now(timezone.utc)
                await db.commit()
        raise
    finally:
        _dispatched.reset(token)
        _rejected.reset(rejected_token)
        _minimum_rejected.reset(minimum_token)
