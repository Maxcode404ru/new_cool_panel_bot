from decimal import Decimal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, StrictInt, field_serializer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth
from app.services import payment_methods as payment_methods_svc
from app.services import payment_provider_settings as provider_settings_svc
from app.services.payment_method_labels import canonical_payment_method_key

router = APIRouter(prefix="/admin/payment-methods", tags=["admin-payment-methods"])


class AdminPaymentMethodOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    option_key: str
    display_name: str
    enabled: bool
    min_amount_rub: int
    markup_percent: Decimal

    @field_serializer("min_amount_rub")
    def serialize_legacy_minimum(self, _value: int) -> int:
        return 0


class AdminPaymentMethod(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    method_key: str
    display_name_ru: str
    display_name_en: str
    enabled: bool
    scope: str
    priority: int
    min_amount_rub: int
    markup_percent: Decimal
    rate_to_rub: Decimal | None
    options: list[AdminPaymentMethodOption] = []
    delete_supported: bool = True

    @field_serializer("min_amount_rub")
    def serialize_legacy_minimum(self, _value: int) -> int:
        return 0


class AdminPaymentMethodCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    provider: str
    method_key: str
    min_amount_rub: StrictInt = 0
    markup_percent: Decimal
    enabled: bool = True
    scope: str = "both"
    display_name_ru: str | None = None
    display_name_en: str | None = None
    rate_to_rub: Decimal | None = None


class AdminPaymentMethodOrder(BaseModel):
    method_ids: list[StrictInt]


class AdminPaymentMethodUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool | None = None
    scope: str | None = None
    priority: StrictInt | None = None
    min_amount_rub: StrictInt | None = None
    markup_percent: Decimal | None = None
    rate_to_rub: Decimal | None = None
    provider: str | None = None
    display_name_ru: str | None = None
    display_name_en: str | None = None


class AdminPaymentMethodOptionUpdate(BaseModel):
    enabled: bool | None = None
    min_amount_rub: int | None = None
    markup_percent: Decimal | None = None
    display_name: str | None = None


_VALID_SCOPES = ("site", "bot", "both")
_MAX_INT = 2_147_483_647
_MAX_NUMERIC_5_2 = Decimal("999.99")
_MAX_NUMERIC_10_4 = Decimal("999999.9999")


def _unprocessable(detail: str) -> None:
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _has_at_most_scale(value: Decimal, scale: Decimal) -> bool:
    return value == value.quantize(scale)


def _validate_method_values(
    *,
    provider: str,
    method_key: str,
    min_amount_rub: int | None,
    markup_percent: Decimal | None,
    rate_to_rub: Decimal | None,
    scope: str | None,
) -> None:
    method_key = canonical_payment_method_key(provider, method_key) or ""
    if provider not in payment_methods_svc.SUPPORTED_PAYMENT_METHODS:
        _unprocessable("invalid_payment_method_provider")
    if method_key not in payment_methods_svc.PAYMENT_METHOD_KEYS:
        _unprocessable("invalid_payment_method_key")
    if not payment_methods_svc.is_supported_payment_method(provider, method_key):
        _unprocessable("invalid_payment_method_provider")

    if min_amount_rub is None or min_amount_rub < 0 or min_amount_rub > _MAX_INT:
        _unprocessable("invalid_payment_method_amount")
    if (
        markup_percent is None
        or not markup_percent.is_finite()
        or markup_percent < 0
        or markup_percent > _MAX_NUMERIC_5_2
        or not _has_at_most_scale(markup_percent, Decimal("0.01"))
    ):
        _unprocessable("invalid_payment_method_markup")
    if scope is None or scope not in _VALID_SCOPES:
        _unprocessable("invalid_payment_method_scope")

    if rate_to_rub is not None:
        if (
            provider != "stars"
            or not rate_to_rub.is_finite()
            or rate_to_rub <= 0
            or rate_to_rub > _MAX_NUMERIC_10_4
            or not _has_at_most_scale(rate_to_rub, Decimal("0.0001"))
        ):
            _unprocessable("invalid_stars_rate")


def _display_name(value: str | None, default: str, field: str) -> str:
    if value is None:
        return default
    normalized = value.strip()
    if not normalized or len(normalized) > 64:
        _unprocessable(f"invalid_payment_method_{field}")
    return normalized


def _is_duplicate_payment_method(exc: IntegrityError) -> bool:
    return "uq_payment_method_provider_key" in str(exc)


@router.get("", response_model=list[AdminPaymentMethod], dependencies=[AdminAuth])
async def list_admin_payment_methods(db: AsyncSession = DB):
    return await payment_methods_svc.list_payment_methods(db)


@router.post("", response_model=AdminPaymentMethod, dependencies=[AdminAuth])
async def create_admin_payment_method(body: AdminPaymentMethodCreate, db: AsyncSession = DB):
    method_key = canonical_payment_method_key(body.provider, body.method_key) or body.method_key
    _validate_method_values(
        provider=body.provider,
        method_key=method_key,
        min_amount_rub=body.min_amount_rub,
        markup_percent=body.markup_percent,
        rate_to_rub=body.rate_to_rub,
        scope=body.scope,
    )
    existing = await payment_methods_svc.get_method_by_provider_key(db, body.provider, method_key)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="duplicate_payment_method")

    default_ru, default_en = payment_methods_svc.default_display_names(body.provider, method_key)
    try:
        return await payment_methods_svc.create_payment_method(
            db,
            provider=body.provider,
            method_key=method_key,
            display_name_ru=_display_name(body.display_name_ru, default_ru, "name_ru"),
            display_name_en=_display_name(body.display_name_en, default_en, "name_en"),
            enabled=body.enabled,
            scope=body.scope,
            min_amount_rub=0,
            markup_percent=body.markup_percent,
            rate_to_rub=body.rate_to_rub,
        )
    except IntegrityError as exc:
        await db.rollback()
        if _is_duplicate_payment_method(exc):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="duplicate_payment_method") from exc
        raise


@router.patch("/order", response_model=list[AdminPaymentMethod], dependencies=[AdminAuth])
async def reorder_admin_payment_methods(body: AdminPaymentMethodOrder, db: AsyncSession = DB):
    try:
        return await payment_methods_svc.reorder_payment_methods(db, body.method_ids)
    except payment_methods_svc.PaymentMethodNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_method_not_found") from exc
    except payment_methods_svc.PaymentMethodOrderConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="stale_payment_method_order") from exc


@router.patch("/{method_id}", response_model=AdminPaymentMethod, dependencies=[AdminAuth])
async def update_admin_payment_method(method_id: int, body: AdminPaymentMethodUpdate, db: AsyncSession = DB):
    method = await payment_methods_svc.get_payment_method_by_id(db, method_id)
    if not method:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_method_not_found")

    data = body.model_dump(exclude_unset=True)
    data.pop("min_amount_rub", None)
    provider = data.get("provider", method.provider)
    await provider_settings_svc.lock_provider_mutations(db, (method.provider, provider))
    await db.refresh(method)
    provider = data.get("provider", method.provider)
    min_amount_rub = data.get("min_amount_rub", method.min_amount_rub)
    markup_percent = data.get("markup_percent", method.markup_percent)
    rate_to_rub = data.get("rate_to_rub", method.rate_to_rub)
    scope = data.get("scope", method.scope)
    _validate_method_values(
        provider=provider,
        method_key=method.method_key,
        min_amount_rub=min_amount_rub,
        markup_percent=markup_percent,
        rate_to_rub=rate_to_rub,
        scope=scope,
    )
    if "enabled" in data and data["enabled"] is None:
        _unprocessable("invalid_payment_method_enabled")
    if "priority" in data and (data["priority"] is None or data["priority"] < 0):
        _unprocessable("invalid_payment_method_order")
    if "display_name_ru" in data and data["display_name_ru"] is None:
        _unprocessable("invalid_payment_method_name_ru")
    if "display_name_en" in data and data["display_name_en"] is None:
        _unprocessable("invalid_payment_method_name_en")

    if provider != method.provider:
        existing = await payment_methods_svc.get_method_by_provider_key(db, provider, method.method_key)
        if existing is not None and existing.id != method.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="duplicate_payment_method")

    if "provider" in data:
        method.provider = provider
    if provider == "heleket":
        await payment_methods_svc.ensure_heleket_options(db, method)
    for field, value in data.items():
        if field == "provider":
            continue
        if field in ("display_name_ru", "display_name_en"):
            value = value.strip()
            if not value or len(value) > 64:
                _unprocessable(f"invalid_payment_method_name_{field.removeprefix('display_name_')}")
        setattr(method, field, value)

    if not await payment_methods_svc.is_payment_provider_enabled(db, provider):
        method.enabled = False

    try:
        await db.commit()
        await db.refresh(method, attribute_names=["options"])
        return method
    except IntegrityError as exc:
        await db.rollback()
        if _is_duplicate_payment_method(exc):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="duplicate_payment_method") from exc
        raise


@router.delete(
    "/{method_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    dependencies=[AdminAuth],
)
async def delete_admin_payment_method(method_id: int, db: AsyncSession = DB):
    try:
        await payment_methods_svc.delete_payment_method(db, method_id)
    except payment_methods_svc.PaymentMethodNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_method_not_found") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{method_id}/options", response_model=list[AdminPaymentMethodOption], dependencies=[AdminAuth])
async def list_admin_payment_method_options(method_id: int, db: AsyncSession = DB):
    method = await payment_methods_svc.get_payment_method_by_id(db, method_id)
    if not method:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_method_not_found")
    return method.options


@router.patch(
    "/{method_id}/options/{option_id}",
    response_model=AdminPaymentMethodOption,
    dependencies=[AdminAuth],
)
async def update_admin_payment_method_option(
    method_id: int, option_id: int, body: AdminPaymentMethodOptionUpdate, db: AsyncSession = DB
):
    method = await payment_methods_svc.get_payment_method_by_id(db, method_id)
    if not method:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="payment_method_not_found")
    option = next((o for o in method.options if o.id == option_id), None)
    if not option:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment method option not found")

    data = body.model_dump(exclude_unset=True)
    data.pop("min_amount_rub", None)
    for field, value in data.items():
        setattr(option, field, value)

    await db.commit()
    await db.refresh(option)
    return option
