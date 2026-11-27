from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CabinetAuth, DB
from app.api.v1.me_common import _get_and_lock_session_user
from app.models import Payment
from app.schemas.cispay import (
    CisPayInvoiceResponse,
    CisPayPurchaseRequest,
    CisPayTopupRequest,
    cispay_invoice_response,
)
from app.services import cispay as cispay_svc
from app.services import payment_invoice
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.plan_labels import localized_plan_name, resolve_language
from app.services.user import checkout
from app.api.v1.me_payments import (
    _load_purchasable_period,
    _prepare_subscription_user,
    _quote_purchase,
)

router = APIRouter(prefix="/me", tags=["cabinet"])


@router.post("/subscription/purchase/cispay", response_model=CisPayInvoiceResponse)
async def purchase_me_subscription_cispay(
    body: CisPayPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "cispay")
    method_key = cispay_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_cispay_method(db, method_key, scope="site")
    checkout.require_remnawave_online()
    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(db, user, body.plan_id, body.period_id)
    await check_payment_cooldown(db, user.id, "cispay")
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override
    )
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=quote.total,
        provider="cispay",
        currency="RUB",
        payment_method=method_key,
        promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity,
    )
    result = await payment_invoice.create_cispay_invoice(
        db,
        payment,
        user=user,
        amount_rub=quote.total,
        method_key=method_key,
        invoice_type="subscription",
        tariff_name=localized_plan_name(plan, resolve_language(None, user)),
        markup_pct=method.markup_percent,
    )
    return cispay_invoice_response(payment, result)


@router.post("/balance/topup/cispay", response_model=CisPayInvoiceResponse)
async def topup_me_balance_cispay(
    body: CisPayTopupRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "cispay")
    method_key = cispay_svc.canonical_method_key(body.payment_method)
    method = await checkout.require_cispay_method(db, method_key, scope="site")
    if body.amount < method.min_amount_rub:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="payment_amount_below_minimum")
    await checkout.require_topup_within_maximum(db, body.amount)
    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "cispay", "balance")
    payment = checkout.topup_payment(
        user,
        amount=body.amount,
        provider="cispay",
        currency="RUB",
        payment_method=method_key,
    )
    result = await payment_invoice.create_cispay_invoice(
        db,
        payment,
        user=user,
        amount_rub=body.amount,
        method_key=method_key,
        invoice_type="topup",
        tariff_name=None,
        markup_pct=method.markup_percent,
    )
    return cispay_invoice_response(payment, result)
