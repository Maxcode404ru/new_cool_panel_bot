from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CabinetAuth
from app.models import Payment, Plan, PlanPeriod, User
from app.schemas.payment import (
    MoxinInvoiceResponse, MoxinPurchaseRequest, MoxinTopupRequest, moxin_invoice_response,
    HeleketInvoiceResponse,
    PaymentCheckResponse,
    PlategaInvoiceResponse,
    heleket_invoice_response,
    platega_invoice_response,
)
from app.schemas.payment_method import PublicPaymentMethod
from app.services import device_addon, gifts, payment_invoice
from app.services import payment_methods as payment_methods_svc
from app.services import platega as platega_svc
from app.services import user_service
from app.services.user import checkout
from app.services.exchange_rate import compute_payment_usd_fields
from app.services.payment_invoice import check_payment_cooldown
from app.services.payment_provider_settings import require_provider_enabled
from app.services.payment_settings import get_payment_settings
from app.services.plan_labels import localized_plan_name, resolve_language
from app.services.remnawave import RemnawaveSquadNotFound
from app.api.v1.me_common import _get_and_lock_session_user, _get_session_user
from app.api.v1.payment_methods import list_public_site_payment_methods

router = APIRouter(prefix="/me", tags=["cabinet"])


class CabinetHeleketPurchaseRequest(BaseModel):
    plan_id: int
    period_id: int
    currency: str = "USDT"
    device_addon_quantity: int = Field(0, ge=0)
    is_gift: bool = False


class CabinetPlategaPurchaseRequest(BaseModel):
    plan_id: int
    period_id: int
    method_id: int = 2
    device_addon_quantity: int = Field(0, ge=0)
    is_gift: bool = False


class CabinetBalancePurchaseRequest(BaseModel):
    plan_id: int
    period_id: int
    device_addon_quantity: int = Field(0, ge=0)
    is_gift: bool = False


class CabinetBalancePurchaseResponse(BaseModel):
    status: str
    subscription_expires_at: datetime | None
    gift_code: str | None = None


class CabinetDeviceAddonPurchaseRequest(BaseModel):
    quantity: int = Field(default=1, ge=1, le=20)


class CabinetDeviceAddonPurchaseResponse(BaseModel):
    status: str
    price: Decimal
    required_topup: Decimal | None = None
    devices_total: int | None = None
    balance: Decimal


class CabinetBalanceTopupHeleketRequest(BaseModel):
    amount: Decimal
    currency: str = "USDT"


class CabinetBalanceTopupPlategaRequest(BaseModel):
    amount: Decimal
    method_id: int = 2


class CabinetShortfallTopupRequest(BaseModel):
    plan_id: int
    period_id: int | None = None
    payment_method: str
    payment_provider: str
    payment_currency: str | None = Field(default=None, min_length=1, max_length=32)
    promo_code: str | None = None
    device_addon_quantity: int = Field(0, ge=0)
    is_gift: bool = False


async def _load_purchasable_period(
    db: AsyncSession, user: User, plan_id: int, period_id: int, *, is_gift: bool = False
) -> tuple[Plan, PlanPeriod]:
    return await checkout.load_purchasable_plan(
        db, user, plan_id, period_id, periodic_only=True, is_gift=is_gift
    )


async def _quote_purchase(
    db: AsyncSession,
    user: User,
    plan: Plan,
    period: PlanPeriod,
    device_addon_quantity: int,
    community_membership_override: bool | None = None,
    is_gift: bool = False,
) -> user_service.PurchaseQuote:
    if is_gift:
        quote = await gifts.quote_gift_purchase(
            db, user, plan, period, device_addon_quantity, community_membership_override
        )
    else:
        quote = await user_service.quote_subscription_purchase(
            db, user, plan, period, device_addon_quantity, community_membership_override
        )
    if quote.error_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=quote.error_code)
    return quote


async def _prepare_subscription_user(
    db: AsyncSession, session: dict,
) -> tuple[User, bool | None]:
    user = await _get_session_user(db, session)
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    return await _get_and_lock_session_user(db, session), membership_override


class SubscriptionQuoteRequest(BaseModel):
    plan_id: int
    period_id: int
    device_addon_quantity: int = Field(0, ge=0)
    is_gift: bool = False


class SubscriptionQuoteResponse(BaseModel):
    mode: str
    plan_price: Decimal
    discount_percent: int | None
    discount_amount: Decimal
    explicit_addon_price: Decimal
    auto_renew_addon_price: Decimal
    switch_addon_surcharge: Decimal
    total: Decimal
    converted_days: int
    resulting_device_addon_count: int
    promo_code: str | None = None


@router.post("/subscription/quote", response_model=SubscriptionQuoteResponse)
async def quote_me_subscription_purchase(
    body: SubscriptionQuoteRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    membership_override = await checkout.refresh_membership_for_pricing(db, user)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    return SubscriptionQuoteResponse(
        mode=quote.mode,
        plan_price=quote.plan_price,
        discount_percent=quote.discount_percent,
        discount_amount=max(Decimal("0"), period.price - quote.plan_price),
        explicit_addon_price=quote.explicit_addon_price,
        auto_renew_addon_price=quote.auto_renew_addon_price,
        switch_addon_surcharge=quote.switch_addon_surcharge,
        total=quote.total,
        converted_days=quote.converted_days,
        resulting_device_addon_count=quote.resulting_device_addon_count,
        promo_code=quote.discount_code,
    )


@router.post("/subscription/purchase/heleket", response_model=HeleketInvoiceResponse)
async def purchase_me_subscription_heleket(
    body: CabinetHeleketPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "heleket")
    method = await checkout.require_heleket_method(db)
    checkout.require_remnawave_online()

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)
    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)

    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    await check_payment_cooldown(db, user.id, "heleket")

    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    amount, discount_code = quote.total, quote.discount_code
    usd_fields = await compute_payment_usd_fields(db, "heleket", amount)
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="heleket", currency=currency,
        payment_method=currency.lower(), promo_code=discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
        **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=float(amount), currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=float(amount))


@router.post("/subscription/purchase/platega", response_model=PlategaInvoiceResponse)
async def purchase_me_subscription_platega(
    body: CabinetPlategaPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "platega")
    method = await checkout.require_platega_method(db, body.method_id)
    checkout.require_remnawave_online()

    _, markup_pct = payment_methods_svc.effective_min_markup(method, None)

    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    await check_payment_cooldown(db, user.id, "platega")

    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    amount, discount_code = quote.total, quote.discount_code
    payment = checkout.subscription_payment(
        user, plan, period, amount=amount, provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
        promo_code=discount_code, device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=float(amount), method_id=body.method_id,
        invoice_type="subscription",
        tariff_name=localized_plan_name(plan, resolve_language(None, user)),
        markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


@router.post("/subscription/purchase/moxin", response_model=MoxinInvoiceResponse)
async def purchase_me_subscription_moxin(
    body: MoxinPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB,
):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="site")
    checkout.require_remnawave_online("remnawave_unavailable")
    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    await check_payment_cooldown(db, user.id, "moxin")
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    payment = checkout.subscription_payment(
        user, plan, period, amount=quote.total, provider="moxin", currency="RUB",
        payment_method=body.method_key, promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity, gift=body.is_gift,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=quote.total, method_key=body.method_key,
        invoice_type="subscription", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


@router.post("/subscription/purchase/balance", response_model=CabinetBalancePurchaseResponse)
async def purchase_me_subscription_balance(
    body: CabinetBalancePurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    checkout.require_remnawave_online()

    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    if body.is_gift:
        gift = await gifts.purchase_gift_from_balance(
            db, user, plan, period, amount=quote.total, promo_code=quote.discount_code,
            device_addon_quantity=body.device_addon_quantity,
        )
        return CabinetBalancePurchaseResponse(
            status="completed", subscription_expires_at=None, gift_code=gift.code,
        )
    updated_user = await checkout.purchase_from_balance(
        db, user, plan, period, amount=quote.total, promo_code=quote.discount_code,
        device_addon_target=quote.resulting_device_addon_count,
        device_addon_quantity=body.device_addon_quantity,
    )
    return CabinetBalancePurchaseResponse(
        status="completed", subscription_expires_at=updated_user.subscription_expires_at
    )


class CabinetShortfallTopupResponse(BaseModel):
    payment_id: int
    payment_uuid: UUID
    payment_url: str | None = None
    qr_data: str | None = None
    provider: str
    method_key: str
    currency: str
    rub_amount: float
    display_amount: float | None = None
    display_currency: str | None = None
    markup_percent: float
    shortfall_rub: float
    topup_amount_rub: float
    recreate_after_seconds: int = Field(default=0, ge=0)
    expires_at: datetime | None = None


@router.post("/subscription/purchase/topup-shortfall", response_model=CabinetShortfallTopupResponse)
async def purchase_me_subscription_topup_shortfall(
    body: CabinetShortfallTopupRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    if body.payment_provider not in ("heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="provider_not_supported_for_shortfall_topup",
        )
    await require_provider_enabled(db, body.payment_provider)

    checkout.require_remnawave_online()

    user, membership_override = await _prepare_subscription_user(db, session)
    plan, period = await _load_purchasable_period(
        db, user, body.plan_id, body.period_id, is_gift=body.is_gift
    )
    quote = await _quote_purchase(
        db, user, plan, period, body.device_addon_quantity, membership_override,
        is_gift=body.is_gift,
    )
    price = quote.total

    shortfall = price - user.balance
    if shortfall <= 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="sufficient_balance")

    method = await payment_methods_svc.get_enabled_method_by_provider_key(
        db, body.payment_provider, body.payment_method, scope="site"
    )
    if not method:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown or disabled payment method")
    if method.provider not in ("heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="provider_not_supported_for_shortfall_topup"
        )

    await check_payment_cooldown(db, user.id, method.provider, "balance")

    option = None
    currency = "RUB"
    if method.provider == "heleket":
        if body.payment_currency:
            requested_currency = body.payment_currency.strip().upper()
            option = checkout.require_heleket_option(method, requested_currency)
        else:
            enabled_options = [o for o in method.options if o.enabled and o.option_key.upper().split(":", 1)[0] == "USDT"]
            if not enabled_options:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown or disabled payment method"
                )
            option = enabled_options[0]
        currency, networks = payment_methods_svc.heleket_invoice_target(method, option)

    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)
    topup_amount = shortfall
    rub_amount = round(float(topup_amount), 2)

    payment = checkout.topup_payment(
        user,
        amount=Decimal(str(rub_amount)),
        currency=currency,
        provider=method.provider,
        payment_method=method.method_key,
        pending_purchase_plan_id=plan.id,
        pending_purchase_period_id=period.id,
        pending_purchase_promo_code=quote.discount_code,
        pending_purchase_is_gift=body.is_gift,
        pending_purchase_device_addon_quantity=body.device_addon_quantity,
    )
    if method.provider == "heleket":
        usd_fields = await compute_payment_usd_fields(db, "heleket", Decimal(str(rub_amount)))
        for field, value in usd_fields.items():
            setattr(payment, field, value)

    if method.provider == "heleket":
        result = await payment_invoice.create_heleket_invoice(
            db, payment, user=user, amount_rub=rub_amount, currency=currency,
            markup_pct=float(markup_pct), networks=networks,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id,
            payment_uuid=payment.uuid,
            payment_url=result["url"],
            qr_data=result.get("qr_data"),
            provider="heleket",
            method_key=method.method_key,
            currency=currency,
            rub_amount=rub_amount,
            display_amount=result["display_amount"],
            display_currency=currency,
            markup_percent=result["markup_percent"],
            shortfall_rub=float(shortfall),
            topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
        )

    if method.provider == "cispay":
        await checkout.require_topup_within_maximum(db, payment.amount)
        result = await payment_invoice.create_cispay_invoice(
            db,
            payment,
            user=user,
            amount_rub=payment.amount,
            method_key=method.method_key,
            invoice_type="topup",
            tariff_name=None,
            markup_pct=markup_pct,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id,
            payment_uuid=payment.uuid,
            payment_url=result["url"],
            provider="cispay",
            method_key=method.method_key,
            currency="RUB",
            rub_amount=rub_amount,
            display_amount=result["display_amount"],
            display_currency=result["display_currency"],
            markup_percent=markup_pct,
            shortfall_rub=shortfall,
            topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
        )

    if method.provider == "anore":
        await checkout.require_topup_within_maximum(db, payment.amount)
        result = await payment_invoice.create_anore_invoice(
            db, payment, user=user, amount_rub=payment.amount,
            method_key=method.method_key, invoice_type="topup", markup_pct=markup_pct,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id, payment_uuid=payment.uuid,
            payment_url=result["url"], qr_data=result.get("qr_data"),
            provider="anore", method_key=method.method_key, currency="RUB",
            rub_amount=rub_amount, display_amount=result["display_amount"],
            display_currency=result["display_currency"], markup_percent=markup_pct,
            shortfall_rub=shortfall, topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
            expires_at=result.get("expires_at"),
        )

    if method.provider == "rollypay":
        await checkout.require_topup_within_maximum(db, payment.amount)
        result = await payment_invoice.create_rollypay_invoice(
            db, payment, user=user, amount_rub=payment.amount,
            method_key=method.method_key, invoice_type="topup", markup_pct=markup_pct,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id, payment_uuid=payment.uuid,
            payment_url=result["url"], qr_data=result.get("qr_data"),
            provider="rollypay", method_key=method.method_key, currency="RUB",
            rub_amount=rub_amount, display_amount=result["display_amount"],
            display_currency=result["display_currency"], markup_percent=markup_pct,
            shortfall_rub=shortfall, topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
            expires_at=result.get("expires_at"),
        )

    if method.provider == "2328pay":
        await checkout.require_topup_within_maximum(db, payment.amount)
        usd_fields = await compute_payment_usd_fields(db, "2328pay", payment.amount)
        for field, value in usd_fields.items():
            setattr(payment, field, value)
        result = await payment_invoice.create_2328pay_invoice(
            db, payment, user=user, amount_rub=payment.amount,
            invoice_type="topup", markup_pct=markup_pct,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id, payment_uuid=payment.uuid,
            payment_url=result["url"], qr_data=result.get("qr_data"),
            provider="2328pay", method_key="crypto", currency="RUB",
            rub_amount=rub_amount, display_amount=result.get("display_amount"),
            display_currency=result.get("display_currency"), markup_percent=markup_pct,
            shortfall_rub=shortfall, topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
            expires_at=result.get("expires_at"),
        )

    if method.provider == "moxin":
        result = await payment_invoice.create_moxin_invoice(
            db, payment, user=user, amount_rub=payment.amount, method_key=method.method_key,
            invoice_type="topup", markup_pct=markup_pct,
        )
        return CabinetShortfallTopupResponse(
            payment_id=payment.id, payment_uuid=payment.uuid,
            payment_url=result["url"], qr_data=result.get("qr_data"),
            provider="moxin", method_key=method.method_key, currency="RUB",
            rub_amount=rub_amount, display_amount=float(result["display_amount"]),
            display_currency="RUB", markup_percent=float(result["markup_percent"]),
            shortfall_rub=float(shortfall), topup_amount_rub=rub_amount,
            recreate_after_seconds=result.get("recreate_after_seconds", 0),
            expires_at=result.get("expires_at"),
        )

    method_id = payment_methods_svc.PLATEGA_METHOD_IDS.get(method.method_key)
    if method_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown or disabled payment method")
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=rub_amount, method_id=method_id,
        invoice_type="topup", tariff_name=None, markup_pct=float(markup_pct),
    )
    return CabinetShortfallTopupResponse(
        payment_id=payment.id,
        payment_uuid=payment.uuid,
        payment_url=result["url"],
        qr_data=result.get("qr_data"),
        provider="platega",
        method_key=method.method_key,
        currency=result["display_currency"],
        rub_amount=result["rub_amount"],
        display_amount=result["display_amount"],
        display_currency=result["display_currency"],
        markup_percent=result["markup_percent"],
        shortfall_rub=float(shortfall),
        topup_amount_rub=rub_amount,
        recreate_after_seconds=result.get("recreate_after_seconds", 0),
    )


@router.post("/device-addon/purchase", response_model=CabinetDeviceAddonPurchaseResponse)
async def purchase_me_device_addon(
    body: CabinetDeviceAddonPurchaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    checkout.require_remnawave_online()

    user = await _get_and_lock_session_user(db, session)
    plan = await checkout.require_current_plan(db, user)

    try:
        success, reason, price = await user_service.apply_device_addon(db, user, plan, body.quantity)
    except RemnawaveSquadNotFound:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")

    if not success:
        if reason == "insufficient_balance":
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"code": reason, "price": str(price), "required_topup": str(price - user.balance)},
            )
        if reason == "device_addon_unavailable":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)

    return CabinetDeviceAddonPurchaseResponse(
        status="ok",
        price=price,
        devices_total=user_service.compute_remnawave_fields(plan, user)["hwid_device_limit"],
        balance=user.balance,
    )


class DeviceAddonQuoteRequest(BaseModel):
    quantity: int = Field(default=1, ge=1, le=20)


class DeviceAddonQuoteResponse(BaseModel):
    price: Decimal
    error_code: str | None = None


@router.post("/device-addon/quote", response_model=DeviceAddonQuoteResponse)
async def quote_me_device_addon(
    body: DeviceAddonQuoteRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    plan = await checkout.require_current_plan(db, user)
    price, error_code = user_service.price_device_addon_increase(plan, user, body.quantity)
    return DeviceAddonQuoteResponse(price=price, error_code=error_code)


class DeviceAddonDecreaseRequest(BaseModel):
    target_count: int = Field(..., ge=0)


class DeviceAddonDecreaseResponse(BaseModel):
    status: str
    current_count: int
    pending_target: int | None
    effective_from: str = "next_renewal"


@router.post("/device-addon/decrease", response_model=DeviceAddonDecreaseResponse)
async def decrease_me_device_addon(
    body: DeviceAddonDecreaseRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_and_lock_session_user(db, session)
    now = datetime.now(timezone.utc)
    current_count = device_addon.active_addon_count(user, now)
    success, reason = user_service.schedule_device_addon_decrease(user, body.target_count)
    if not success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
    await db.commit()
    return DeviceAddonDecreaseResponse(
        status="ok", current_count=current_count, pending_target=user.device_addon_pending_count,
    )


@router.post("/subscription/payment/{provider}/{payment_id}/check", response_model=PaymentCheckResponse)
async def check_me_subscription_payment(
    provider: str, payment_id: int, session: dict = CabinetAuth, db: AsyncSession = DB
):
    if provider not in ("heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported provider")

    user = await _get_session_user(db, session)
    result = await db.execute(
        select(Payment)
        .where(Payment.id == payment_id, Payment.provider == provider, Payment.user_id == user.id)
    )
    payment = result.scalar_one_or_none()
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")

    checked = await payment_invoice.check_payment_status(db, payment)
    return PaymentCheckResponse(**asdict(checked))


# ─── Balance top-up ──────────────────────────────────────────────────────────

@router.post("/balance/topup/heleket", response_model=HeleketInvoiceResponse)
async def topup_me_balance_heleket(
    body: CabinetBalanceTopupHeleketRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "heleket")
    payment_settings = await get_payment_settings(db)
    method = await checkout.require_heleket_method(db)

    option = checkout.require_heleket_option(method, body.currency)
    currency, networks = payment_methods_svc.heleket_invoice_target(method, option)

    _, markup_pct = payment_methods_svc.effective_min_markup(method, option)
    if body.amount > Decimal(str(payment_settings.balance_topup_max_amount)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Amount above maximum {payment_settings.balance_topup_max_amount}",
        )

    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "heleket", "balance")

    rub_amount = round(float(body.amount), 2)
    usd_fields = await compute_payment_usd_fields(db, "heleket", Decimal(str(rub_amount)))
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="heleket", currency=currency,
        payment_method=currency.lower(), **usd_fields,
    )
    result = await payment_invoice.create_heleket_invoice(
        db, payment, user=user, amount_rub=rub_amount, currency=currency,
        markup_pct=float(markup_pct), networks=networks,
    )
    return heleket_invoice_response(payment, result, currency=currency, rub_amount=rub_amount)


@router.post("/balance/topup/platega", response_model=PlategaInvoiceResponse)
async def topup_me_balance_platega(
    body: CabinetBalanceTopupPlategaRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    await require_provider_enabled(db, "platega")
    payment_settings = await get_payment_settings(db)
    method = await checkout.require_platega_method(db, body.method_id)

    _, markup_pct = payment_methods_svc.effective_min_markup(method, None)
    if body.amount > Decimal(str(payment_settings.balance_topup_max_amount)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Amount above maximum {payment_settings.balance_topup_max_amount}",
        )

    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "platega", "balance")

    rub_amount = round(float(body.amount), 2)
    payment = checkout.topup_payment(
        user, amount=Decimal(str(rub_amount)), provider="platega", currency="RUB",
        payment_method=platega_svc.METHOD_SLUGS.get(body.method_id, str(body.method_id)),
    )
    result = await payment_invoice.create_platega_invoice(
        db, payment, user=user, amount_rub=rub_amount, method_id=body.method_id,
        invoice_type="topup", tariff_name=None, markup_pct=float(markup_pct),
    )
    return platega_invoice_response(payment, result)


@router.post("/balance/topup/moxin", response_model=MoxinInvoiceResponse)
async def topup_me_balance_moxin(
    body: MoxinTopupRequest, session: dict = CabinetAuth, db: AsyncSession = DB,
):
    await require_provider_enabled(db, "moxin")
    method = await checkout.require_moxin_method(db, body.method_key, scope="site")
    await checkout.require_topup_within_maximum(db, body.amount)
    user = await _get_and_lock_session_user(db, session)
    await check_payment_cooldown(db, user.id, "moxin", "balance")
    payment = checkout.topup_payment(
        user, amount=body.amount, provider="moxin", currency="RUB", payment_method=body.method_key,
    )
    result = await payment_invoice.create_moxin_invoice(
        db, payment, user=user, amount_rub=body.amount, method_key=body.method_key,
        invoice_type="topup", markup_pct=method.markup_percent,
    )
    return moxin_invoice_response(payment, result)


@router.get("/balance/payment-methods", response_model=list[PublicPaymentMethod])
async def get_me_balance_payment_methods(db: AsyncSession = DB):
    return await list_public_site_payment_methods(db)


# ─── Promo codes ────────────────────────────────────────────────────────────

class CabinetPromoApplyRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    confirm: bool = False


def _gift_result_error(result: dict) -> None:
    if result.get("status") != "error":
        return
    reason = result.get("reason")
    if reason in ("plan_unavailable", "gift_review_required"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=reason
        )
    if reason in ("gift_plan_missing", "gift_activation_failed"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)


@router.post("/promo/apply")
async def apply_me_promo(body: CabinetPromoApplyRequest, session: dict = CabinetAuth, db: AsyncSession = DB) -> dict:
    code = body.code.strip().upper()
    user = await _get_and_lock_session_user(db, session)

    result = await user_service.apply_promo_code(db, user, code)
    if result.get("status") == "invalid" and result.get("reason") == "not_found":
        # Promo lookup held the recipient lock. Release it before the gift
        # path locks purchaser and recipient together in a stable order.
        await db.commit()
        user = await _get_session_user(db, session)
        gift_result = await gifts.apply_gift_code(
            db, user, code, confirm=body.confirm
        )
        if gift_result is not None:
            _gift_result_error(gift_result)
            return gift_result
    if result.get("status") == "error":
        if result["reason"] == "plan_unavailable":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="plan_unavailable")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result["reason"])
    return result
