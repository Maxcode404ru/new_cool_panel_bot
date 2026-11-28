import logging
import json
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB
from app.config import settings
from app.models import Payment
from app.services import heleket as heleket_svc
from app.services import payment_disputes
from app.services import platega as platega_svc
from app.services import moxin as moxin_svc
from app.services import pay2328 as pay2328_svc
from app.services import cispay as cispay_svc
from app.services import rollypay
from app.services.secret_store import get_secret
from app.services.secret_encryption import SecretCategory
from app.services.client_address import client_ip as resolve_client_ip
from app.services.payment_checker import payment_checker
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
    db: AsyncSession, payment: Payment, *, claimed_status: str | None
) -> None:
    payment.status_check_requested_at = datetime.now(timezone.utc)
    await db.commit()
    logger.info(
        "Payment webhook queued provider confirmation: payment=%s provider=%s claimed_status=%s",
        payment.id,
        payment.provider,
        claimed_status,
    )
    payment_checker.request_check(payment.id)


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

    result = await db.execute(
        select(Payment)
        .where(Payment.external_id == order_id, Payment.provider == "heleket")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if not payment:
        logger.warning("Heleket webhook: payment %s not found", order_id)
        return {"ok": True}

    if payment.status in ("completed", "failed", "wrong_amount"):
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
        logger.warning("Platega webhook: payment with transaction_id=%s not found", transaction_id)
        return {"ok": True}

    claimed_status = body.get("status")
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
    if payment is None or payment.status in ("completed", "failed", "wrong_amount"):
        return {"ok": True}
    if data.get("shop_id") != payment.provider_shop_id:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if credentials.auth_mode == "cash" and payment.provider_confirmed_status is None:
        if not moxin_svc.signed_webhook_confirms(data, moxin_svc.expected_payment(payment)):
            raise HTTPException(status_code=400, detail="invalid_payment_webhook")
        payment.provider_confirmed_status = moxin_svc.SUCCESS_STATUS
        payment.provider_confirmed_at = datetime.now(timezone.utc)
    await _queue_status_check(db, payment, claimed_status="paid")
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
    result = await db.execute(
        select(Payment).where(Payment.external_id == external_id, Payment.provider == "2328pay")
        .with_for_update()
    )
    payment = result.scalar_one_or_none()
    if payment is None or payment.status in ("completed", "failed", "cancelled", "wrong_amount"):
        return {"ok": True}
    if order_id != payment.provider_order_id:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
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
        logger.info("cisPay webhook acknowledged for unknown transaction=%s", external_id)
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


async def rollypay_webhook(request: Request, db: AsyncSession):
    raw = await _read_limited_body(request)
    signing_secret = await get_secret(db, "rollypay_webhook_secret", SecretCategory.PAYMENTS)
    if not rollypay.verify_webhook_signature(
        raw, request.headers.get("X-Timestamp", ""),
        request.headers.get("X-Signature", ""), signing_secret or "",
    ):
        raise HTTPException(status_code=403, detail="invalid_payment_webhook_signature")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if payload.get("event_type") != "payment.paid" or payload.get("test") is not False:
        return {"ok": True}
    payment_id = payload.get("payment_id")
    order_id = payload.get("order_id")
    if (
        not isinstance(payment_id, str) or not 0 < len(payment_id) <= 104
        or not isinstance(order_id, str) or not 0 < len(order_id) <= 64
    ):
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    try:
        amount = Decimal(str(payload.get("amount")))
    except InvalidOperation as exc:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook") from exc

    payment = await db.scalar(
        select(Payment).where(
            Payment.provider == "rollypay", Payment.external_id == payment_id,
            Payment.provider_order_id == order_id,
        ).with_for_update()
    )
    if payment is None:
        raise HTTPException(status_code=404, detail="payment_not_found")
    if not amount.is_finite() or payload.get("currency") != "RUB" or amount != payment.provider_amount:
        raise HTTPException(status_code=400, detail="invalid_payment_webhook")
    if payment.status in {"pending", "processing"}:
        await _queue_status_check(db, payment, claimed_status="paid")
    return {"ok": True}


@router.api_route("/{path:path}", methods=["GET", "POST"])
async def dynamic_payment_webhook(path: str, request: Request, db: AsyncSession = DB):
    configured_path = f"/{path}"
    heleket = await get_provider_snapshot(db, "heleket")
    platega = await get_provider_snapshot(db, "platega")
    moxin = await get_provider_snapshot(db, "moxin")
    pay2328 = await get_provider_snapshot(db, "2328pay")
    cispay = await get_provider_snapshot(db, "cispay")
    rollypay_snapshot = await get_provider_snapshot(db, "rollypay")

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
    if configured_path == rollypay_snapshot.webhook_path:
        if request.method == "GET":
            return {"ok": True}
        return await rollypay_webhook(request, db)
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
