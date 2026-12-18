"""Durable signed status notifications awaiting an authoritative check."""

import hashlib
import json

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InvoiceCallback, Payment
from app.services.refund_observation_lock import lock_refund_observation


def _fingerprint(payload: dict) -> str:
    signed = {key: value for key, value in payload.items() if key != "sign"}
    return hashlib.sha256(json.dumps(signed, sort_keys=True, separators=(",", ":"),
                                     default=str).encode()).hexdigest()


async def record_status_observation(
    db: AsyncSession, provider: str, external_id: str, order_id: str, status: str, payload: dict,
) -> None:
    # The same identity gate is acquired before the invoice lock by checker.
    await lock_refund_observation(db, provider, external_id)
    await db.execute(insert(InvoiceCallback).values(
        provider=provider, external_id=external_id, fingerprint=_fingerprint(payload),
        payload={"event_type": "status_report", "order_id": order_id, "claimed_status": status},
    ).on_conflict_do_nothing(constraint="uq_invoice_callback_identity"))
    await db.commit()


async def discard_redundant_success(db: AsyncSession, payment: Payment, status: str, payload: dict) -> bool:
    expected_order = payment.external_id if payment.provider == "heleket" else payment.provider_order_id
    successes = {"paid", "paid_over"} if payment.provider == "heleket" else {"paid", "overpaid"}
    if (payment.status != "completed" or payment.provider not in ("heleket", "2328pay")
            or status not in successes or not expected_order or payload.get("order_id") != expected_order):
        return False
    await db.execute(delete(InvoiceCallback).where(
        InvoiceCallback.provider == payment.provider, InvoiceCallback.external_id == payment.external_id,
        InvoiceCallback.fingerprint == _fingerprint(payload),
        InvoiceCallback.payload["event_type"].astext == "status_report",
    ))
    await db.commit()
    return True


async def _status_observations(db: AsyncSession, payment: Payment) -> list[InvoiceCallback]:
    order_id = payment.external_id if payment.provider == "heleket" else payment.provider_order_id
    if payment.provider not in ("heleket", "2328pay") or not payment.external_id or not order_id:
        return []
    return list((await db.scalars(select(InvoiceCallback).where(
        InvoiceCallback.provider == payment.provider,
        InvoiceCallback.external_id == payment.external_id,
        InvoiceCallback.payload["event_type"].astext == "status_report",
        InvoiceCallback.payload["order_id"].astext == order_id,
    ).order_by(InvoiceCallback.id).with_for_update())).all())


async def has_status_observations(db: AsyncSession, payment: Payment) -> bool:
    return bool(await _status_observations(db, payment))


async def resolve_status_observations(db: AsyncSession, payment: Payment, provider_status: str) -> str:
    """Compare signed claims with a fresh API result; caller holds identity gate.

    Contradictions and 2328 holds stay available for manual review. A signed
    final claim followed by a non-final lookup stays queued until confirmed.
    """
    rows = await _status_observations(db, payment)
    if rows and provider_status in ("refund_process", "refund_paid", "refund_fail"):
        return "conflict"
    success = {"paid", "paid_over"} if payment.provider == "heleket" else {"paid", "overpaid"}
    failed = {"fail", "cancel", "system_fail", "wrong_amount", "locked"} if payment.provider == "heleket" else set()
    holds = set() if payment.provider == "heleket" else {"cancel", "aml_lock", "underpaid"}
    nonfinal = ({"check", "process", "confirm_check", "wrong_amount_waiting"}
                if payment.provider == "heleket" else {"pending", "check", "awaiting_confirmation", "underpaid_check"})
    claims = [(row.payload or {}).get("claimed_status") for row in rows]
    final_claims = [claim for claim in claims if claim in success or claim in failed or claim in holds]
    latest = final_claims[-1] if final_claims else None
    # Delivery order alone is not a provider-side version. Preserve mutually
    # incompatible signed terminal claims even when the lookup matches one.
    if any(claim in success for claim in final_claims) and any(claim in failed or claim in holds for claim in final_claims):
        return "conflict"
    if payment.provider == "2328pay":
        # Provider events do not carry a proven monotonic version. Neither
        # arrival order nor a possibly stale GET proves a hold was lifted.
        if provider_status in success and (payment.provider_dispute_status in holds
                                           or any(claim in holds for claim in claims)):
            return "conflict"
        if latest in holds:
            if provider_status != latest:
                return "conflict" if provider_status in success or provider_status in holds else "wait"
            for row in rows:
                await db.delete(row)
            return "clear"
        if latest in success and provider_status in success:
            for row in rows:
                await db.delete(row)
            return "clear"
    for row in rows:
        claim = (row.payload or {}).get("claimed_status")
        if claim in holds:
            return "wait"
        if claim in success:
            if provider_status in failed or provider_status in holds:
                return "conflict"
            if provider_status not in success:
                return "wait"
        elif claim in failed:
            if provider_status in success or (provider_status in failed and provider_status != claim):
                return "conflict"
            if provider_status != claim:
                return "wait"
        elif claim not in nonfinal:
            return "conflict"
    for row in rows:
        await db.delete(row)
    return "clear"


async def has_conflicting_status_observation(db: AsyncSession, payment: Payment) -> bool:
    order_id = payment.external_id if payment.provider == "heleket" else payment.provider_order_id
    successes = {"paid", "paid_over"} if payment.provider == "heleket" else {"paid", "overpaid"}
    nonfinal = ({"check", "process", "confirm_check", "wrong_amount_waiting"}
                if payment.provider == "heleket" else {"pending", "check", "awaiting_confirmation", "underpaid_check"})
    if payment.provider not in ("heleket", "2328pay") or not payment.external_id or not order_id:
        return False
    return await db.scalar(select(InvoiceCallback.id).where(
        InvoiceCallback.provider == payment.provider, InvoiceCallback.external_id == payment.external_id,
        InvoiceCallback.payload["event_type"].astext == "status_report",
        InvoiceCallback.payload["order_id"].astext == order_id,
        InvoiceCallback.payload["claimed_status"].astext.not_in(successes | nonfinal),
    ).limit(1)) is not None
