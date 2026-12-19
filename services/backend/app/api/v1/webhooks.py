import logging
import json
import hashlib
from decimal import Decimal
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.config import settings
from app.models import InvoiceCallback, Payment
from app.services import heleket as heleket_svc
from app.services import payment_disputes
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import pay2328 as pay2328_svc
from app.services import cispay as cispay_svc
from app.services import anore as anore_svc
from app.services import rollypay as rollypay_svc
from app.services.client_address import client_ip as resolve_client_ip
from app.services.payment_checker import mark_payment_check_requested, payment_checker
from app.services.payment_provider_settings import get_provider_snapshot

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])

PAYMENT_WEBHOOK_MAX_BYTES = 65536


async def _read_limited_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > PAYMENT_WEBHOOK_MAX_BYTES:
        raise HTTPException(status_code=413, detail="payment_webhook_too_large")
    raw_body = bytearray()
    async for chunk in request.stream():
        raw_body.extend(chunk)
        if len(raw_body) > PAYMENT_WEBHOOK_MAX_BYTES:
            raise HTTPException(status_code=413, detail="payment_webhook_too_large")
    return bytes(raw_body)


async def _read_json_object(request: Request, invalid_detail: str) -> dict:
    raw_body = await _read_limited_body(request)
    try:
        payload = json.loads(raw_body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=invalid_detail) from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=invalid_detail)
    return payload


async def _queue_status_check(
    db: AsyncSession, payment: Payment, *, claimed_status: str | None, verified_confirmation: bool = False
) -> None:
    mark_payment_check_requested(payment)
    if verified_confirmation:
        payment.provider_confirmed_at = payment.status_check_requested_at
    await db.commit()
    logger.info(
        "Payment webhook queued provider confirmation: payment=%s provider=%s claimed_status=%s",
        payment.id,
        payment.provider,
        claimed_status,
    )
    payment_checker.request_check(payment.id)


async def _store_refund_report(
    db: AsyncSession, provider: str, external_id: str, order_id: str,
    claimed_status: str, payload: dict, payment_id: int | None = None,
) -> bool:
    """Store an authenticated claim, with or without a matched local payment."""
    raw_amount = payload.get("refund_amount")
    amount = str(raw_amount) if isinstance(raw_amount, (str, int, float, Decimal)) and not isinstance(raw_amount, bool) else None
    if amount is not None and len(amount) > 128:
        amount = None
    refund_id = next((payload[key] for key in ("refund_id", "refund_uuid", "refund_txid")
                      if isinstance(payload.get(key), str) and payload[key]), None)
    if refund_id is not None and len(refund_id) > 256:
        refund_id = None
    observation = {"event_type": "refund_report", "payment_id": payment_id, "order_id": order_id,
                   "claimed_status": claimed_status, "reported_refund_amount": amount,
                   "reported_refund_id": refund_id}
    # Hash the complete authenticated event except the signature so that two
    # distinct partial-refund events are not collapsed just because their
    # status and amount happen to match.
    signed_content = {key: value for key, value in payload.items() if key != "sign"}
    fingerprint = hashlib.sha256(json.dumps(signed_content, sort_keys=True, separators=(",", ":"),
                                            default=str).encode()).hexdigest()
    inserted = await db.scalar(insert(InvoiceCallback).values(
        provider=provider, external_id=external_id, fingerprint=fingerprint, payload=observation,
    ).on_conflict_do_nothing(constraint="uq_invoice_callback_identity").returning(InvoiceCallback.id))
    if inserted is None and payment_id is not None:
        existing = await db.scalar(select(InvoiceCallback).where(
            InvoiceCallback.provider == provider, InvoiceCallback.external_id == external_id,
            InvoiceCallback.fingerprint == fingerprint,
        ).with_for_update())
        if existing is None or not isinstance(existing.payload, dict) or existing.payload.get("event_type") != "refund_report":
            raise HTTPException(status_code=409, detail="payment_invoice_identity_conflict")
        prior_id = existing.payload.get("payment_id")
        if prior_id is not None and prior_id != payment_id:
            raise HTTPException(status_code=409, detail="payment_invoice_identity_conflict")
        if prior_id is None:
            existing.payload = {**existing.payload, "payment_id": payment_id}
    return inserted is not None


async def _remember_refund_report(
    db: AsyncSession, payment: Payment, claimed_status: str, payload: dict,
) -> bool:
    """Retain authenticated claims separately from confirmed provider state."""
    external_id = payment.external_id
    order_id = payload.get("order_id")
    if not external_id or not isinstance(order_id, str) or not order_id:
        raise HTTPException(status_code=409, detail="payment_invoice_identity_conflict")
    inserted = await _store_refund_report(db, payment.provider, external_id, order_id,
                                          claimed_status, payload, payment.id)
    mark_payment_check_requested(payment)
    return inserted


async def _pre_record_refund_report(
    db: AsyncSession, provider: str, external_id: str, order_id: str, claimed_status: str, payload: dict,
) -> None:
    # Commit the authenticated observation before waiting for a Payment row
    # lock, so invoice recovery can see it while the callback is blocked.
    from app.services.refund_observation_lock import lock_refund_observation

    await lock_refund_observation(db, provider, external_id)
    inserted = await _store_refund_report(db, provider, external_id, order_id, claimed_status, payload)
    await db.commit()
    if inserted:
        logger.error("%s has a reported refund for transaction %s requiring reconciliation", provider, external_id)


async def _flag_refund_report(db: AsyncSession, payment: Payment, claimed_status: str, payload: dict) -> None:
    """Keep a signed refund report for review; the amount is not yet verified."""
    inserted = await _remember_refund_report(db, payment, claimed_status, payload)
    if payment.status == "pending":
        payment.status = "reconciliation"
    if payment.provider_dispute_status is None:
        payment.provider_dispute_status = "refund_reported"
        payment.provider_dispute_at = datetime.now(timezone.utc)
    await db.commit()
    if inserted:
        logger.error("%s payment %s has a reported refund and requires manual reconciliation",
                     payment.provider, payment.id)


async def _remember_creating_invoice_callback(
    db: AsyncSession, provider: str, order_id: str, external_id: str, claimed_status: str,
    *, refund_payload: dict | None = None,
) -> bool:
    """Retain authenticated early callback identity without settling it."""
    rows = (await db.execute(select(Payment).where(
        Payment.provider == provider, Payment.provider_order_id == order_id,
        Payment.status == "creating",
    ).with_for_update())).scalars().all()
    if len(rows) != 1:
        return False
    payment = rows[0]
    if payment.external_id is not None and payment.external_id != external_id:
        raise HTTPException(status_code=409, detail="payment_invoice_identity_conflict")
    payment.external_id = external_id
    mark_payment_check_requested(payment)
    refund_recorded = False
    if refund_payload is not None and claimed_status in ("refund_process", "refund_paid", "refund_fail"):
        refund_recorded = await _remember_refund_report(db, payment, claimed_status, refund_payload)
        if payment.provider_dispute_status is None:
            payment.provider_dispute_status = "refund_reported"
            payment.provider_dispute_at = datetime.now(timezone.utc)
    await db.commit()
    if refund_recorded:
        logger.error("%s payment %s has a reported refund and requires manual reconciliation", provider, payment.id)
    logger.info("Early %s callback retained for creating payment %s (status=%s)",
                provider, payment.id, claimed_status)
    return True


async def _lock_invoice_by_identity(
    db: AsyncSession, provider: str, external_id: str, order_id: str,
) -> Payment | None:
    """Re-read after an invoice may have left `creating` during the first lookup."""
    return await db.scalar(select(Payment).where(
        Payment.provider == provider, Payment.external_id == external_id,
        Payment.provider_order_id == order_id,
    ).with_for_update().execution_options(populate_existing=True))


async def _remember_unmatched_invoice_callback(
    db: AsyncSession, provider: str, external_id: object, payload: dict | None = None,
) -> None:
    # Some providers omit our merchant reference from callbacks. Retain only
    # their authenticated identity while an invoice creation is unresolved.
    if not isinstance(external_id, str) or not external_id or len(external_id) > 256:
        return
    exists = await db.scalar(select(Payment.id).where(
        Payment.provider == provider, Payment.status == "creating",
    ).limit(1))
    if exists is None:
        return
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=True).encode("utf-8")).hexdigest()
    await db.execute(insert(InvoiceCallback).values(provider=provider, external_id=external_id,
                                                    fingerprint=fingerprint, payload=payload)
                     .on_conflict_do_nothing(constraint="uq_invoice_callback_identity"))
    await db.commit()


# ─── Heleket ─────────────────────────────────────────────────────────────────

@router.get(settings.heleket_webhook_path)
async def heleket_webhook_healthcheck():
    return {"ok": True}


@router.post(settings.heleket_webhook_path)
async def heleket_webhook(request: Request, db: AsyncSession = DB):
    payload = await _read_json_object(request, "Invalid signature")

    if not heleket_svc.verify_webhook_signature(payload):
        logger.warning(
            "Heleket webhook: invalid signature from %s",
            resolve_client_ip(request),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signature")

    order_id = payload.get("order_id")
    logger.info("Heleket webhook: order=%s claimed_status=%s", order_id, payload.get("status"))
    if (isinstance(order_id, str) and 0 < len(order_id) <= 256
            and payload.get("status") in ("refund_process", "refund_paid", "refund_fail")):
        await _pre_record_refund_report(db, "heleket", order_id, order_id, payload["status"], payload)
    elif (isinstance(order_id, str) and 0 < len(order_id) <= 256
          and isinstance(payload.get("status"), str) and 0 < len(payload["status"]) <= 128):
        from app.services.status_observations import record_status_observation

        await record_status_observation(db, "heleket", order_id, order_id, payload["status"], payload)

    result = await db.execute(
        select(Payment)
        .where(Payment.external_id == order_id, Payment.provider == "heleket")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if not payment:
        logger.warning("Heleket webhook: payment %s not found", order_id)
        return {"ok": True}

    if payload.get("status") in (
        "refund_process", "refund_paid", "refund_fail",
    ):
        await _flag_refund_report(db, payment, payload["status"], payload)
        return {"ok": True}
    if payment.status in ("completed", "failed", "cancelled", "wrong_amount", "refunded"):
        from app.services.status_observations import discard_redundant_success

        await discard_redundant_success(db, payment, payload.get("status"), payload)
        return {"ok": True}

    await _queue_status_check(db, payment, claimed_status=payload.get("status"))

    return {"ok": True}


# ─── Platega ─────────────────────────────────────────────────────────────────

@router.get(settings.platega_webhook_path)
async def platega_webhook_healthcheck():
    return {"ok": True}


@router.post(settings.platega_webhook_path)
async def platega_webhook(request: Request, db: AsyncSession = DB):
    merchant_id = request.headers.get("X-MerchantId")
    secret = request.headers.get("X-Secret")

    if not platega_svc.verify_webhook_headers(merchant_id, secret):
        logger.warning("Platega webhook: invalid headers")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid headers")

    body = await _read_json_object(request, "Invalid payload")
    transaction_id = body.get("id")
    logger.info("Platega webhook: transaction=%s claimed_status=%s", transaction_id, body.get("status"))

    result = await db.execute(
        select(Payment)
        .where(Payment.external_id == transaction_id, Payment.provider == "platega")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if not payment:
        reference = body.get("payload")
        valid_identity = (isinstance(reference, str) and 0 < len(reference) <= 64
                          and isinstance(transaction_id, str) and 0 < len(transaction_id) <= 256)
        if valid_identity:
            if await _remember_creating_invoice_callback(
                db, "platega", reference, transaction_id, str(body.get("status") or "")
            ):
                return {"ok": True}
            payment = await _lock_invoice_by_identity(db, "platega", transaction_id, reference)
        elif isinstance(transaction_id, str) and 0 < len(transaction_id) <= 256 and reference is None:
            # Older callbacks may omit our reference. The external ID is the
            # same lookup used for ordinary Platega events; only a later
            # authenticated provider lookup may settle it.
            payment = await db.scalar(select(Payment).where(
                Payment.provider == "platega", Payment.external_id == transaction_id,
            ).with_for_update().execution_options(populate_existing=True))
        if payment is None:
            await _remember_unmatched_invoice_callback(db, "platega", transaction_id)
            logger.warning("Platega webhook: payment with transaction_id=%s not found", transaction_id)
            return {"ok": True}

    reference = body.get("payload")
    if reference is not None and payment.provider_order_id is not None and reference != payment.provider_order_id:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    claimed_status = body.get("status")
    if payment.status == "creating":
        if body.get("payload") != payment.provider_order_id:
            raise HTTPException(status_code=400, detail="invalid_payment_webhook")
        await _remember_creating_invoice_callback(db, "platega", payment.provider_order_id, transaction_id,
                                                  str(claimed_status or ""))
        return {"ok": True}
    if payment.status == "completed":
        if not payment_disputes.needs_settled_check(payment, claimed_status):
            return {"ok": True}
    elif payment.status in ("failed", "cancelled", "wrong_amount"):
        return {"ok": True}
    elif payment.status == "refunded":
        logger.warning(
            "Platega webhook: payment=%s is already refunded; ignoring claimed_status=%s",
            payment.id, claimed_status,
        )
        return {"ok": True}

    await _queue_status_check(db, payment, claimed_status=claimed_status)

    return {"ok": True}


# ─── Moxin ────────────────────────────────────────────────────────────────

@router.get("/api/moxin")
async def moxin_webhook_healthcheck():
    return {"ok": True}


@router.post("/api/moxin")
async def moxin_webhook(request: Request, db: AsyncSession = DB):
    raw_body = await _read_limited_body(request)
    try:
        credentials = await moxin_svc.get_credentials(db)
    except moxin_svc.MoxinError as exc:
        raise HTTPException(status_code=503, detail="moxin_configuration_error") from exc
    signature = request.headers.get("X-Webhook-Signature")
    if not moxin_svc.verify_webhook_signature(raw_body, signature, credentials.webhook_secret):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook_signature")
    try:
        payload = json.loads(raw_body)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc
    if payload.get("event") != "payment.succeeded":
        return {"ok": True}
    data = payload["data"]
    external_id = data.get("payment_link_id") or data.get("id")
    if not isinstance(external_id, str) or len(external_id) > 256:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    result = await db.execute(
        select(Payment).where(Payment.external_id == external_id, Payment.provider == "moxin")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        evidence = {key: data.get(key) for key in ("payment_link_id", "id", "shop_id", "order_id", "amount", "status")}
        if all(value is None or (type(value) in (str, int, float) and len(str(value)) <= 256)
               for value in evidence.values()):
            await _remember_unmatched_invoice_callback(db, "moxin", external_id, evidence)
            order_id = evidence.get("order_id")
            if isinstance(order_id, str) and 0 < len(order_id) <= 64:
                if await _remember_creating_invoice_callback(db, "moxin", order_id, external_id, "paid"):
                    return {"ok": True}
                payment = await _lock_invoice_by_identity(db, "moxin", external_id, order_id)
            elif order_id is None:
                payment = await db.scalar(select(Payment).where(
                    Payment.provider == "moxin", Payment.external_id == external_id,
                ).with_for_update().execution_options(populate_existing=True))
    if payment is None or payment.status in ("completed", "failed", "wrong_amount"):
        return {"ok": True}
    if data.get("shop_id") != payment.provider_shop_id:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if credentials.auth_mode == "cash":
        if not moxin_svc.signed_webhook_confirms(data, moxin_svc.expected_payment(payment)):
            raise HTTPException(status_code=400, detail="invalid_payment_webhook")
        payment.provider_confirmed_status = moxin_svc.SUCCESS_STATUS
        payment.provider_confirmed_at = datetime.now(timezone.utc)
    await _queue_status_check(db, payment, claimed_status="paid", verified_confirmation=credentials.auth_mode == "cash")
    return {"ok": True}


# ─── 2328 Pay ────────────────────────────────────────────────────────────────

@router.get("/api/2328pay")
async def pay2328_webhook_healthcheck():
    return {"ok": True}


@router.post("/api/2328pay")
async def pay2328_webhook(request: Request, db: AsyncSession = DB):
    raw_body = await _read_limited_body(request)
    try:
        payload = json.loads(raw_body, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc
    try:
        credentials = await pay2328_svc.get_credentials(db)
    except pay2328_svc.Pay2328Error as exc:
        raise HTTPException(status_code=503, detail="2328pay_configuration_error") from exc
    if not pay2328_svc.verify_webhook_signature(payload, credentials.api_key):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook_signature")
    external_id = payload.get("uuid")
    order_id = payload.get("order_id")
    claimed_status = payload.get("payment_status")
    if (
        not isinstance(external_id, str) or not external_id or len(external_id) > 256
        or not isinstance(order_id, str) or not order_id or len(order_id) > 128
        or not isinstance(claimed_status, str)
    ):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if claimed_status in ("refund_process", "refund_paid", "refund_fail"):
        await _pre_record_refund_report(db, "2328pay", external_id, order_id, claimed_status, payload)
    elif 0 < len(claimed_status) <= 128:
        from app.services.status_observations import record_status_observation

        await record_status_observation(db, "2328pay", external_id, order_id, claimed_status, payload)
    result = await db.execute(
        select(Payment).where(Payment.external_id == external_id, Payment.provider == "2328pay")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is not None and payment.status != "creating" and claimed_status in (
        "refund_process", "refund_paid", "refund_fail",
    ):
        if order_id != payment.provider_order_id:
            raise HTTPException(status_code=400, detail="invalid_payment_webhook")
        await _flag_refund_report(db, payment, claimed_status, payload)
        return {"ok": True}
    if payment is None or payment.status in ("completed", "failed", "cancelled", "wrong_amount", "refunded"):
        if payment is not None:
            from app.services.status_observations import discard_redundant_success

            await discard_redundant_success(db, payment, claimed_status, payload)
        if payment is None:
            matched = await _remember_creating_invoice_callback(db, "2328pay", order_id, external_id, claimed_status,
                                                                refund_payload=payload)
            if not matched:
                # The dispatcher may have changed creating -> pending after
                # the first lookup but before the reservation lookup acquired
                # its lock. Re-read the exact identity in a fresh statement.
                payment = await db.scalar(select(Payment).where(
                    Payment.provider == "2328pay", Payment.external_id == external_id,
                    Payment.provider_order_id == order_id,
                ).with_for_update().execution_options(populate_existing=True))
                if payment is not None:
                    terminal = payment.status in ("completed", "failed", "cancelled", "wrong_amount", "refunded")
                    refund_report = claimed_status in ("refund_process", "refund_paid", "refund_fail")
                    if refund_report and payment.status != "creating":
                        await _flag_refund_report(db, payment, claimed_status, payload)
                    elif not terminal:
                        if refund_report:
                            await _flag_refund_report(db, payment, claimed_status, payload)
                            return {"ok": True}
                        await _queue_status_check(db, payment, claimed_status=claimed_status)
        return {"ok": True}
    if order_id != payment.provider_order_id:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if payment.status == "creating":
        await _remember_creating_invoice_callback(db, "2328pay", order_id, external_id, claimed_status,
                                                   refund_payload=payload)
        return {"ok": True}
    await _queue_status_check(db, payment, claimed_status=claimed_status)
    return {"ok": True}


# ─── cisPay ──────────────────────────────────────────────────────────────────

async def cispay_webhook(request: Request, db: AsyncSession = DB):
    raw_body = await _read_limited_body(request)
    try:
        credentials = await cispay_svc.get_credentials(db)
    except cispay_svc.CisPayError as exc:
        raise HTTPException(status_code=503, detail="cispay_configuration_error") from exc
    signature = request.headers.get("X-Signature")
    if not cispay_svc.verify_webhook_signature(raw_body, signature, credentials.api_key):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook_signature")
    try:
        payload = json.loads(raw_body, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc

    event = payload.get("event")
    if event is not None:
        if (
            payload.get("object") == "subscription"
            and isinstance(event, str)
            and event
            and request.headers.get("X-CISPay-Event") == event
        ):
            return {"ok": True}
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")

    try:
        store_id = str(UUID(payload.get("store_id")))
        external_id = str(UUID(payload.get("id")))
    except (AttributeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc
    order_id = payload.get("order_id")
    payment_method = payload.get("payment_method")
    claimed_status = payload.get("status")
    amount = payload.get("amount")
    if (
        store_id != str(UUID(credentials.shop_id))
        or not isinstance(order_id, str) or not order_id or len(order_id) > 255
        or payment_method not in cispay_svc.PAYMENT_METHODS.values()
        or not isinstance(claimed_status, str)
        or claimed_status not in cispay_svc.PUBLIC_STATUSES
        or type(amount) is not int or amount <= 0
        or type(payload.get("is_sandbox")) is not bool
    ):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if payload["is_sandbox"]:
        logger.info("cisPay sandbox webhook ignored for transaction=%s", external_id)
        return {"ok": True}

    result = await db.execute(
        select(Payment)
        .where(
            Payment.external_id == external_id,
            Payment.provider_order_id == order_id,
            Payment.provider == "cispay",
        )
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        if await _remember_creating_invoice_callback(db, "cispay", order_id, external_id, claimed_status):
            return {"ok": True}
        payment = await _lock_invoice_by_identity(db, "cispay", external_id, order_id)
        if payment is None:
            logger.info("cisPay webhook acknowledged for unknown transaction=%s", external_id)
            return {"ok": True}
    if payment.status == "creating":
        await _remember_creating_invoice_callback(db, "cispay", order_id, external_id, claimed_status)
        return {"ok": True}
    expected = cispay_svc.expected_payment(payment)
    if not cispay_svc.webhook_amount_matches(payload, expected):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if expected.payment_method != payment_method:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if payment.status in ("failed", "cancelled", "wrong_amount", "refunded"):
        return {"ok": True}
    if payment.status == "completed":
        if payment_disputes.needs_settled_check(payment, claimed_status):
            await _queue_status_check(db, payment, claimed_status=claimed_status)
        return {"ok": True}
    await _queue_status_check(db, payment, claimed_status=claimed_status)
    return {"ok": True}


# ─── Anore ──────────────────────────────────────────────────────────────────

@router.get("/api/anore")
async def anore_webhook_healthcheck():
    return {"ok": True}


@router.post("/api/anore")
async def anore_webhook(request: Request, db: AsyncSession = DB):
    raw_body = await _read_limited_body(request)
    try:
        credentials = await anore_svc.get_credentials(db)
    except anore_svc.AnoreError as exc:
        raise HTTPException(status_code=503, detail="anore_configuration_error") from exc
    signature = request.headers.get("Anore-Signature")
    if not anore_svc.verify_webhook_signature(
        raw_body, signature, credentials.secret_key
    ):
        logger.warning(
            "Anore webhook rejected: reason=signature client=%s",
            resolve_client_ip(request),
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook_signature")
    try:
        payload = json.loads(raw_body, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        logger.warning(
            "Anore webhook rejected: reason=bad_payload client=%s",
            resolve_client_ip(request),
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc

    event = payload.get("event")
    delivery_id = request.headers.get("Anore-Delivery-Id")
    if (
        not isinstance(event, str)
        or not event
        or request.headers.get("Anore-Event") != event
    ):
        logger.warning(
            "Anore webhook rejected: reason=event_mismatch event=%r delivery=%r",
            (request.headers.get("Anore-Event") or "")[:64],
            (delivery_id or "")[:64],
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if delivery_id is not None and (
        not delivery_id or len(delivery_id) > 128
    ):
        logger.warning(
            "Anore webhook rejected: reason=bad_delivery_id event=%s", event
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if event.startswith("payout."):
        logger.info(
            "Anore payout webhook acknowledged: event=%s delivery=%s",
            event,
            delivery_id or "unknown",
        )
        return {"ok": True}
    if event not in ("payment.succeeded", "payment.expired"):
        logger.info("Anore webhook ignored: event=%s delivery=%s", event, delivery_id)
        return {"ok": True}

    try:
        external_id = str(UUID(payload.get("id")))
    except (AttributeError, TypeError, ValueError) as exc:
        logger.warning(
            "Anore webhook rejected: reason=bad_external_id event=%s delivery=%s",
            event,
            delivery_id or "unknown",
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc
    order_id = payload.get("orderId")
    claimed_status = payload.get("status")
    expected_status = "paid" if event == "payment.succeeded" else "expired"
    if (
        not isinstance(order_id, str)
        or not order_id
        or len(order_id) > 255
        or claimed_status != expected_status
    ):
        logger.warning(
            "Anore webhook rejected: reason=bad_order_or_status event=%s "
            "external_id=%s order_valid=%s claimed_status=%r",
            event,
            external_id,
            isinstance(order_id, str) and 0 < len(order_id) <= 255,
            claimed_status if isinstance(claimed_status, str) else None,
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")

    result = await db.execute(
        select(Payment)
        .where(
            Payment.external_id == external_id,
            Payment.provider_order_id == order_id,
            Payment.provider == "anore",
        )
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        if await _remember_creating_invoice_callback(db, "anore", order_id, external_id, claimed_status):
            return {"ok": True}
        payment = await _lock_invoice_by_identity(db, "anore", external_id, order_id)
        if payment is None:
            logger.info(
                "Anore webhook acknowledged for unknown transaction=%s event=%s",
                external_id,
                event,
            )
            return {"ok": True}
    if payment.status == "creating":
        await _remember_creating_invoice_callback(db, "anore", order_id, external_id, claimed_status)
        return {"ok": True}
    if payment.status in ("completed", "failed", "cancelled", "wrong_amount", "refunded"):
        logger.info(
            "Anore webhook ignored: payment=%s already terminal status=%s event=%s",
            payment.id,
            payment.status,
            event,
        )
        return {"ok": True}
    if delivery_id and payment.provider_webhook_delivery_id == delivery_id:
        logger.info(
            "Anore duplicate webhook ignored: payment=%s event=%s delivery=%s",
            payment.id,
            event,
            delivery_id,
        )
        return {"ok": True}
    expected = anore_svc.expected_payment(payment)
    amount_check = anore_svc.evaluate_amounts(payload, expected)
    if not amount_check.ok:
        logger.warning(
            "Anore webhook amount check failed: reason=%s payment=%s "
            "external_id=%s order_id=%s delivery=%s %s",
            amount_check.reason,
            payment.id,
            external_id,
            order_id,
            delivery_id or "unknown",
            amount_check.detail(expected.amount),
        )
        if delivery_id:
            payment.provider_webhook_delivery_id = delivery_id
        if amount_check.rub_amount is not None:
            payment.provider_rub_amount = amount_check.rub_amount
        await _queue_status_check(db, payment, claimed_status=claimed_status)
        return {"ok": True}
    if amount_check.warning is not None:
        logger.warning(
            "Anore webhook amount advisory: payment=%s external_id=%s "
            "order_id=%s delivery=%s reason=%s %s",
            payment.id,
            external_id,
            order_id,
            delivery_id or "unknown",
            amount_check.warning,
            amount_check.detail(expected.amount),
        )
    logger.info(
        "Anore webhook accepted: payment=%s event=%s delivery=%s",
        payment.id,
        event,
        delivery_id or "unknown",
    )
    if delivery_id:
        payment.provider_webhook_delivery_id = delivery_id
    if amount_check.rub_amount is not None:
        payment.provider_rub_amount = amount_check.rub_amount
    await _queue_status_check(db, payment, claimed_status=claimed_status)
    return {"ok": True}


# ─── RollyPay ───────────────────────────────────────────────────────────────

@router.get("/api/rollypay")
async def rollypay_webhook_healthcheck():
    return {"ok": True}


@router.post("/api/rollypay")
async def rollypay_webhook(request: Request, db: AsyncSession = DB):
    raw_body = await _read_limited_body(request)
    try:
        credentials = await rollypay_svc.get_credentials(db)
    except rollypay_svc.RollyPayError as exc:
        raise HTTPException(status_code=503, detail="rollypay_configuration_error") from exc
    signature = request.headers.get("X-Signature")
    timestamp = request.headers.get("X-Timestamp")
    if not rollypay_svc.verify_webhook_signature(
        raw_body, timestamp, signature, credentials.signing_secret
    ):
        logger.warning("RollyPay webhook rejected: reason=signature client=%s", resolve_client_ip(request))
        raise HTTPException(status_code=400, detail="invalid_payment_webhook_signature")
    try:
        payload = json.loads(raw_body, parse_float=Decimal)
        if not isinstance(payload, dict):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        logger.warning("RollyPay webhook rejected: reason=bad_payload client=%s", resolve_client_ip(request))
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc

    test_flag = payload.get("test", False)
    if type(test_flag) is not bool:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    test_header = request.headers.get("X-Test-Mode")
    if test_flag or (isinstance(test_header, str) and test_header.strip().lower() == "true"):
        logger.info("RollyPay test webhook ignored: event=%s", payload.get("event_type"))
        return {"ok": True}

    event_type = payload.get("event_type")
    if not isinstance(event_type, str) or not event_type or len(event_type) > 64:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if event_type.startswith("payout."):
        logger.info("RollyPay payout webhook acknowledged: event=%s", event_type)
        return {"ok": True}
    expected_status = rollypay_svc.WEBHOOK_EVENT_STATUSES.get(event_type)
    if expected_status is None:
        logger.info("RollyPay webhook ignored: event=%s", event_type)
        return {"ok": True}
    claimed_status = payload.get("status")
    if claimed_status != expected_status:
        logger.warning(
            "RollyPay webhook rejected: reason=status_mismatch event=%s status=%r",
            event_type,
            claimed_status if isinstance(claimed_status, str) else None,
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")

    external_id = payload.get("payment_id")
    order_id = payload.get("order_id")
    if (
        not isinstance(external_id, str) or not external_id or len(external_id) > 256
        or any(char.isspace() for char in external_id)
        or not isinstance(order_id, str) or not order_id or len(order_id) > 255
    ):
        logger.warning(
            "RollyPay webhook rejected: reason=bad_identity event=%s", event_type
        )
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if event_type in ("payment.created", "payment.underpaid"):
        if await _remember_creating_invoice_callback(
            db, "rollypay", order_id, external_id, claimed_status
        ):
            return {"ok": True}
        logger.info("RollyPay webhook informational event ignored: event=%s", event_type)
        return {"ok": True}

    result = await db.execute(
        select(Payment)
        .where(
            Payment.external_id == external_id,
            Payment.provider_order_id == order_id,
            Payment.provider == "rollypay",
        )
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        if await _remember_creating_invoice_callback(
            db, "rollypay", order_id, external_id, claimed_status
        ):
            return {"ok": True}
        payment = await _lock_invoice_by_identity(db, "rollypay", external_id, order_id)
        if payment is None:
            logger.info(
                "RollyPay webhook acknowledged for unknown transaction=%s event=%s",
                external_id,
                event_type,
            )
            return {"ok": True}
    if payment.status == "creating":
        await _remember_creating_invoice_callback(
            db, "rollypay", order_id, external_id, claimed_status
        )
        return {"ok": True}
    if payment.status == "completed":
        if payment_disputes.needs_settled_check(payment, claimed_status):
            await _queue_status_check(db, payment, claimed_status=claimed_status)
        return {"ok": True}
    if payment.status == "refunded":
        logger.info(
            "RollyPay webhook ignored: payment=%s already refunded event=%s",
            payment.id,
            event_type,
        )
        return {"ok": True}
    if payment.status in ("failed", "cancelled", "wrong_amount"):
        if claimed_status != "paid":
            logger.info(
                "RollyPay webhook ignored: payment=%s terminal status=%s event=%s",
                payment.id,
                payment.status,
                event_type,
            )
            return {"ok": True}
        payment.status = "pending"
        payment.terminal_at = None
        payment.completed_at = None
        payment.confirmation_method = None
        payment.provider_confirmed_status = None
        payment.provider_confirmed_at = None
        payment.provider_dispute_status = None
        payment.provider_dispute_at = None
        logger.info(
            "RollyPay late payment reopened: payment=%s external_id=%s",
            payment.id,
            external_id,
        )

    expected = rollypay_svc.expected_payment(payment)
    amount_check = rollypay_svc.evaluate_amounts(payload, expected)
    if not amount_check.ok:
        logger.warning(
            "RollyPay webhook amount check failed: reason=%s payment=%s "
            "external_id=%s order_id=%s event=%s %s",
            amount_check.reason,
            payment.id,
            external_id,
            order_id,
            event_type,
            amount_check.detail(expected.amount),
        )
    logger.info(
        "RollyPay webhook accepted: payment=%s event=%s", payment.id, event_type
    )
    await _queue_status_check(db, payment, claimed_status=claimed_status)
    return {"ok": True}


@router.api_route("/{path:path}", methods=["GET", "POST"])
async def dynamic_payment_webhook(path: str, request: Request, db: AsyncSession = DB):
    configured_path = f"/{path}"
    heleket = await get_provider_snapshot(db, "heleket")
    platega = await get_provider_snapshot(db, "platega")
    moxin = await get_provider_snapshot(db, "moxin")
    pay2328 = await get_provider_snapshot(db, "2328pay")
    cispay = await get_provider_snapshot(db, "cispay")
    anore = await get_provider_snapshot(db, "anore")
    rollypay = await get_provider_snapshot(db, "rollypay")

    if configured_path == heleket.webhook_path:
        if request.method == "GET":
            return await heleket_webhook_healthcheck()
        return await heleket_webhook(request, db)
    if configured_path == platega.webhook_path:
        if request.method == "GET":
            return await platega_webhook_healthcheck()
        return await platega_webhook(request, db)
    if configured_path == moxin.webhook_path:
        if request.method == "GET":
            return await moxin_webhook_healthcheck()
        return await moxin_webhook(request, db)
    if configured_path == pay2328.webhook_path:
        if request.method == "GET":
            return await pay2328_webhook_healthcheck()
        return await pay2328_webhook(request, db)
    if configured_path == cispay.webhook_path:
        if request.method == "GET":
            return {"ok": True}
        return await cispay_webhook(request, db)
    if configured_path == anore.webhook_path:
        if request.method == "GET":
            return await anore_webhook_healthcheck()
        return await anore_webhook(request, db)
    if configured_path == rollypay.webhook_path:
        if request.method == "GET":
            return await rollypay_webhook_healthcheck()
        return await rollypay_webhook(request, db)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
