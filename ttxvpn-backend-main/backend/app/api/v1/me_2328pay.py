from fastapi import APIRouter, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CabinetAuth
from app.api.v1.me_common import _get_and_lock_session_user
from app.api.v1.me_payments import (
    _load_purchasable_period,
    _prepare_subscription_user,
    _quote_purchase,
)
from app.schemas.pay2328 import (
    Pay2328CabinetPurchaseRequest,
    Pay2328CabinetTopupRequest,
    Payment2328InvoiceResponse,
    pay2328_invoice_response,
)
from app.services import payment_invoice
from app.services.exchange_rate import compute_payment_usd_fields
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.user import checkout

router = APIRouter(prefix="/me", tags=["cabinet"])


@router.post("/subscription/purchase/2328pay", response_model=Payment2328InvoiceResponse)
async def purchase_me_subscription_2328pay(
    body: Pay2328CabinetPurchaseRequest,
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    await require_provider_enabled(db, "2328pay")
    method = await checkout.require_2328pay_method(db, scope="site")
    checkout.require_remnawave_online()

    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(db, user, body.plan_id, body.period_id)
    await check_payment_cooldown(db, user.id, "2328pay")
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override
    )
    usd_fields = await compute_payment_usd_fields(db, "2328pay", quote.total)
    payment = checkout.subscription_payment(
        user,
        plan,
        period,
        amount=quote.total,
        provider="2328pay",
        currency="RUB",
        payment_method="crypto",
        promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity,
        **usd_fields,
    )
    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=quote.total,
        invoice_type="subscription",
        markup_pct=method.markup_percent,
    )
    return pay2328_invoice_response(payment, result)


@router.post("/balance/topup/2328pay", response_model=Payment2328InvoiceResponse)
async def topup_me_balance_2328pay(
    body: Pay2328CabinetTopupRequest,
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    await require_provider_enabled(db, "2328pay")
    method = await checkout.require_2328pay_method(db, scope="site")
    if body.amount < method.min_amount_rub:
        raise HTTPException(status_code=400, detail="payment_amount_below_minimum")
    await checkout.require_topup_within_maximum(db, body.amount)

    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "2328pay", "balance")
    usd_fields = await compute_payment_usd_fields(db, "2328pay", body.amount)
    payment = checkout.topup_payment(
        user,
        amount=body.amount,
        provider="2328pay",
        currency="RUB",
        payment_method="crypto",
        **usd_fields,
    )
    result = await payment_invoice.create_2328pay_invoice(
        db,
        payment,
        user=user,
        amount_rub=body.amount,
        invoice_type="topup",
        markup_pct=method.markup_percent,
    )
    return pay2328_invoice_response(payment, result)


__all__ = ["router"]
