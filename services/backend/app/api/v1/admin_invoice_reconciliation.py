"""Operator inspection and explicit reconciliation of unresolved payment and delivery state."""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AdminAuth, DB
from app.models import GiftCode, InvoiceCallback, Payment, SubscriptionProvisioning, User
from app.services import remnawave, remnawave_profiles
from app.services.subscription_segments import lock_accounting
from app.services.user.identity import build_remnawave_username

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/invoice-reconciliations", tags=["admin-payments"])


class UnresolvedInvoice(BaseModel):
    id: int
    uuid: UUID
    provider: str
    status: str
    provider_confirmed_status: str | None
    provider_dispute_status: str | None
    order_id: str | None
    external_id: str | None
    amount: Decimal
    payment_type: str
    user_id: int | None
    created_at: datetime
    callback_received: bool


class UnmatchedCallback(BaseModel):
    id: int
    provider: str
    external_id: str
    created_at: datetime
    payment_id: int | None = None
    event_type: str | None = None
    claimed_status: str | None = None
    reported_refund_amount: str | None = None
    reported_refund_id: str | None = None
    reported_order_id: str | None = None


class GiftReview(BaseModel):
    id: int
    payment_id: int | None
    purchaser_user_id: int | None
    activated_by_user_id: int | None
    created_at: datetime


@router.get("", response_model=list[UnresolvedInvoice])
async def list_unresolved_invoices(
    session: dict = AdminAuth, db: AsyncSession = DB, limit: int = Query(default=50, ge=1, le=100),
    after_id: int = Query(default=0, ge=0),
):
    rows = (await db.scalars(select(Payment).where(or_(
        Payment.status.in_(("creating", "reconciliation")),
        and_(Payment.provider.in_(("2328pay", "heleket")), Payment.status.in_(("pending", "provisioning", "completed", "failed", "cancelled", "wrong_amount", "refunded")),
             or_(Payment.provider_dispute_status == "refund_reported", exists(select(InvoiceCallback.id).where(
                 InvoiceCallback.provider == Payment.provider, InvoiceCallback.external_id == Payment.external_id,
                 InvoiceCallback.payload["event_type"].astext.in_(("refund_report", "status_report")),
                 or_(
                     and_(Payment.provider == "2328pay", InvoiceCallback.payload["order_id"].astext == Payment.provider_order_id),
                     and_(Payment.provider == "heleket", InvoiceCallback.payload["order_id"].astext == Payment.external_id),
                 ),
             )))),
    ), Payment.id > after_id)
                             .order_by(Payment.id).limit(limit))).all()
    return [UnresolvedInvoice(
        id=row.id, uuid=row.uuid, provider=row.provider, status=row.status,
        provider_confirmed_status=row.provider_confirmed_status, provider_dispute_status=row.provider_dispute_status,
        order_id=row.provider_order_id,
        external_id=row.external_id, amount=row.amount, payment_type=row.payment_type,
        user_id=row.user_id, created_at=row.created_at,
        callback_received=row.status_check_requested_at is not None,
    ) for row in rows]


@router.get("/callbacks", response_model=list[UnmatchedCallback])
async def list_unmatched_invoice_callbacks(
    session: dict = AdminAuth, db: AsyncSession = DB, limit: int = Query(default=50, ge=1, le=100),
    after_id: int = Query(default=0, ge=0),
):
    rows = (await db.scalars(select(InvoiceCallback).where(InvoiceCallback.id > after_id)
                             .order_by(InvoiceCallback.id).limit(limit))).all()
    result = []
    for row in rows:
        report = row.payload if isinstance(row.payload, dict) and row.payload.get("event_type") in ("refund_report", "status_report") else {}
        payment_id = report.get("payment_id")
        claimed_status = report.get("claimed_status")
        refund_amount = report.get("reported_refund_amount")
        refund_id = report.get("reported_refund_id")
        order_id = report.get("order_id")
        result.append(UnmatchedCallback(
            id=row.id, provider=row.provider, external_id=row.external_id, created_at=row.created_at,
            payment_id=payment_id if type(payment_id) is int else None,
            event_type=report.get("event_type"),
            claimed_status=claimed_status if isinstance(claimed_status, str) else None,
            reported_refund_amount=refund_amount if isinstance(refund_amount, str) else None,
            reported_refund_id=refund_id if isinstance(refund_id, str) else None,
            reported_order_id=order_id if isinstance(order_id, str) else None,
        ))
    return result


@router.get("/gifts", response_model=list[GiftReview])
async def list_gifts_requiring_review(
    session: dict = AdminAuth, db: AsyncSession = DB, limit: int = Query(default=50, ge=1, le=100),
    after_id: int = Query(default=0, ge=0),
):
    rows = (await db.scalars(select(GiftCode).where(GiftCode.status == "review", GiftCode.id > after_id)
                             .order_by(GiftCode.id).limit(limit))).all()
    return [GiftReview(id=row.id, payment_id=row.payment_id, purchaser_user_id=row.purchaser_user_id,
                       activated_by_user_id=row.activated_by_user_id, created_at=row.created_at) for row in rows]




class StarsReceiptObservationOut(BaseModel):
    id: int
    charge_id: str
    payload: dict
    created_at: datetime
    payment_status: str | None


@router.get("/stars-receipts", response_model=list[StarsReceiptObservationOut])
async def list_stars_receipt_observations(
    session: dict = AdminAuth, db: AsyncSession = DB, limit: int = Query(default=50, ge=1, le=100),
    after_id: int = Query(default=0, ge=0),
):
    from app.models import StarsReceiptObservation

    rows = (await db.execute(select(StarsReceiptObservation, Payment.status).outerjoin(
        Payment, (Payment.provider == "telegram_stars") & (Payment.external_id == StarsReceiptObservation.charge_id)
    ).where(StarsReceiptObservation.id > after_id).order_by(StarsReceiptObservation.id).limit(limit))).all()
    return [StarsReceiptObservationOut(id=observation.id, charge_id=observation.charge_id,
                                       payload=observation.payload, created_at=observation.created_at,
                                       payment_status=payment_status)
            for observation, payment_status in rows]


class SubscriptionDeliveryOut(BaseModel):
    id: int
    user_id: int | None
    payment_id: int | None
    status: str
    dispatch_started_at: datetime | None
    last_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime
    request_snapshot: dict
    entitlement: dict
    pending_request_snapshot: dict | None = None
    pending_entitlement: dict | None = None


class SubscriptionDeliveryResolution(BaseModel):
    action: Literal["complete", "retry", "fail"]
    confirmed_remote_state: Literal[True]
    confirmed_pending_state: bool = False


class PaymentStatusResolution(BaseModel):
    action: Literal["mark_failed", "requeue"]
    confirmed_remote_state: Literal[True]


class PaymentResolutionOut(BaseModel):
    id: int
    status: str


_DELIVERY_SECRET_SNAPSHOT_KEYS = frozenset({
    "vless_uuid", "trojan_password", "ss_password",
})


def _redact_delivery_snapshot(value):
    if isinstance(value, dict):
        return {
            key: _redact_delivery_snapshot(item)
            for key, item in value.items()
            if key not in _DELIVERY_SECRET_SNAPSHOT_KEYS
        }
    if isinstance(value, list):
        return [_redact_delivery_snapshot(item) for item in value]
    return value


def _delivery_out(intent: SubscriptionProvisioning) -> SubscriptionDeliveryOut:
    baseline = intent.baseline if isinstance(intent.baseline, dict) else {}
    pending_snapshot = baseline.get("_pending_request_snapshot")
    pending_entitlement = baseline.get("_pending_entitlement")
    return SubscriptionDeliveryOut(
        id=intent.id, user_id=intent.user_id, payment_id=intent.payment_id,
        status=intent.status, dispatch_started_at=intent.dispatch_started_at,
        last_checked_at=intent.last_checked_at, created_at=intent.created_at,
        updated_at=intent.updated_at,
        request_snapshot=_redact_delivery_snapshot(intent.request_snapshot or {}),
        entitlement=intent.entitlement or {},
        pending_request_snapshot=(
            _redact_delivery_snapshot(pending_snapshot)
            if isinstance(pending_snapshot, dict) else None
        ),
        pending_entitlement=pending_entitlement if isinstance(pending_entitlement, dict) else None,
    )


@router.get("/subscription-deliveries", response_model=list[SubscriptionDeliveryOut])
async def list_subscription_deliveries(
    session: dict = AdminAuth, db: AsyncSession = DB, limit: int = Query(default=50, ge=1, le=100),
    after_id: int = Query(default=0, ge=0),
):
    rows = (await db.scalars(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
        SubscriptionProvisioning.id > after_id,
    ).order_by(SubscriptionProvisioning.id).limit(limit))).all()
    return [_delivery_out(row) for row in rows]


@router.post("/subscription-deliveries/{intent_id}/resolve", response_model=SubscriptionDeliveryOut)
async def resolve_subscription_delivery(
    intent_id: int,
    body: SubscriptionDeliveryResolution,
    session: dict = AdminAuth,
    db: AsyncSession = DB,
):
    preview = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.id == intent_id
    ))
    if preview is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="subscription_delivery_not_found")
    baseline_preview = preview.baseline if isinstance(preview.baseline, dict) else {}
    pending_preview = baseline_preview.get("_pending_request_snapshot")
    if body.action == "complete" and isinstance(pending_preview, dict) and not body.confirmed_pending_state:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="subscription_delivery_pending_state")
    target_snapshot = (
        pending_preview if body.action == "retry" and isinstance(pending_preview, dict)
        else (pending_preview if body.action == "complete" and isinstance(pending_preview, dict)
              else preview.request_snapshot)
    ) or {}
    remote_identity = None
    if (body.action in ("complete", "retry")
            and target_snapshot.get("kind") == "push" and preview.user_id is not None):
        preview_user = await db.get(User, preview.user_id)
        if preview_user is not None:
            username = build_remnawave_username(preview_user)
            await db.rollback()
            try:
                remote_identity = await remnawave.find_user_by_username(username)
            except remnawave.RemnawaveUnavailable as exc:
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                    detail="remnawave_unavailable") from exc
            if remote_identity is None and body.action == "complete":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                    detail="remnawave_profile_missing")
        else:
            await db.rollback()
    else:
        await db.rollback()

    await lock_accounting(db)
    intent = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.id == intent_id
    ).with_for_update().execution_options(populate_existing=True))
    if intent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="subscription_delivery_not_found")
    if intent.status != "reconciliation_required":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="subscription_delivery_not_reconciliation_required")
    if isinstance(remote_identity, dict) and intent.user_id is not None:
        from app.services import remnawave_profile_cleanup

        user = await db.scalar(select(User).where(User.id == intent.user_id).with_for_update()
                               .execution_options(populate_existing=True))
        if user is not None:
            remote_id = remnawave_profile_cleanup.valid_profile_id(remote_identity.get("id"))
            if remote_id is None or user.merged_into_user_id is not None or (
                await remnawave_profile_cleanup.profile_binding_blocked(
                    db, remote_id, user_id=user.id, current_numeric_id=user.remnawave_numeric_id
                )
            ):
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="remnawave_profile_cleanup_conflict",
                )
            remnawave_profiles.apply_profile_identity(user, remote_identity)
            await db.flush()
    from app.services.panel_delivery import restore_baseline_on_failure

    baseline = dict(intent.baseline or {})
    pending_snapshot = baseline.get("_pending_request_snapshot")
    if body.action == "complete":
        if isinstance(pending_snapshot, dict) and not body.confirmed_pending_state:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="subscription_delivery_pending_state")
        intent.status = "completed"
        baseline.pop("_pending_request_snapshot", None)
        baseline.pop("_pending_entitlement", None)
        baseline.pop("_pending_baseline", None)
        intent.baseline = baseline
    elif body.action == "retry":
        if isinstance(pending_snapshot, dict):
            intent.request_snapshot = pending_snapshot
            pending_entitlement = baseline.get("_pending_entitlement")
            if isinstance(pending_entitlement, dict):
                intent.entitlement = pending_entitlement
            pending_baseline = baseline.pop("_pending_baseline", None)
            baseline.pop("_pending_request_snapshot", None)
            baseline.pop("_pending_entitlement", None)
            if isinstance(pending_baseline, dict):
                intent.baseline = pending_baseline
                pending_payment = pending_baseline.get("_payment")
                if isinstance(pending_payment, dict) and pending_payment.get("id") is not None:
                    intent.payment_id = pending_payment["id"]
            else:
                intent.baseline = {"_restore_on_failure": False}
        else:
            intent.baseline = baseline
        intent.status = "prepared"
        intent.dispatch_started_at = None
        intent.last_checked_at = None
    else:
        if isinstance(pending_snapshot, dict):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="subscription_delivery_pending_state")
        restored = await restore_baseline_on_failure(db, intent)
        if not restored:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="subscription_delivery_baseline_conflict")
        intent.status = "failed"
        intent.dispatch_started_at = None
        intent.baseline = baseline
    await db.commit()
    await db.refresh(intent)
    logger.warning("Administrator resolved subscription delivery %s with action=%s", intent_id, body.action)
    return _delivery_out(intent)

@router.post("/{payment_id}/resolve", response_model=PaymentResolutionOut)
async def resolve_unresolved_payment(
    payment_id: int,
    body: PaymentStatusResolution,
    session: dict = AdminAuth,
    db: AsyncSession = DB,
):
    payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update()
                              .execution_options(populate_existing=True))
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_not_found")
    if body.action == "mark_failed":
        if payment.status != "creating":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="payment_not_creating")
        now = datetime.now(timezone.utc)
        payment.status = "failed"
        payment.terminal_at = payment.completed_at = now
        payment.confirmation_method = "admin_reconciliation_failed"
    else:
        if payment.status != "creating":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="payment_not_creating")
        if payment.external_id is None and payment.provider not in ("heleket", "cispay", "2328pay"):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="payment_requeue_requires_external_id")
        payment.last_checked_at = None
        payment.status_check_requested_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(payment)
    logger.warning("Administrator resolved payment %s with action=%s", payment_id, body.action)
    return PaymentResolutionOut(id=payment.id, status=payment.status)
