from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CabinetAuth, DB
from app.api.v1.me_common import _get_and_lock_session_user
from app.schemas.anore import (
    AnoreInvoiceResponse,
    AnorePurchaseRequest,
    AnoreTopupRequest,
    anore_invoice_response,
)
from app.services import anore as anore_svc
from app.services import payment_invoice
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.user import checkout
from app.api.v1.me_payments import (
    _load_purchasable_period,
    _prepare_subscription_user,
    _quote_purchase,
)

router = APIRouter(prefix="/me", tags=["cabinet"])


@router.post("/subscription/purchase/anore", response_model=AnoreInvoiceResponse)
async def purchase_me_subscription_anore(
    body: AnorePurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "anore")
    method_key = anore_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_anore_method(db, method_key, scope="site")
    checkout.require_remnawave_online()
    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    await check_payment_cooldown(db, user.id, "anore")
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=quote.total,
        provider="anore",
        currency="RUB",
        payment_method=method_key,
        promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity,
        gift=body.is_gift,
    )
    result = await payment_invoice.create_anore_invoice(
        db,
        payment,
        user=user,
        amount_rub=quote.total,
        method_key=method_key,
        invoice_type="subscription",
        markup_pct=method.markup_percent,
    )
    return anore_invoice_response(payment, result)


@router.post("/balance/topup/anore", response_model=AnoreInvoiceResponse)
async def topup_me_balance_anore(
    body: AnoreTopupRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "anore")
    method_key = anore_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_anore_method(db, method_key, scope="site")
    await checkout.require_topup_within_maximum(db, body.amount)
    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "anore", "balance")
    payment = checkout.topup_payment(
        user,
        amount=body.amount,
        provider="anore",
        currency="RUB",
        payment_method=method_key,
    )
    result = await payment_invoice.create_anore_invoice(
        db,
        payment,
        user=user,
        amount_rub=body.amount,
        method_key=method_key,
        invoice_type="topup",
        markup_pct=method.markup_percent,
    )
    return anore_invoice_response(payment, result)
