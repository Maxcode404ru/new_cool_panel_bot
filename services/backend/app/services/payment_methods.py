from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import PaymentMethod, PaymentMethodOption, PaymentProviderSettings
from app.services import heleket as heleket_svc
from app.services import platega as platega_svc
from app.services import payment_provider_settings as provider_settings_svc
from app.services.payment_method_labels import (
    PAYMENT_METHOD_DISPLAY_NAMES,
    RESERVED_PAYMENT_METHOD_DISPLAY_NAMES,
    canonical_payment_method_key,
    payment_method_display_name,
)

PLATEGA_METHOD_IDS: dict[str, int] = {slug: mid for mid, slug in platega_svc.METHOD_SLUGS.items()}

SUPPORTED_PAYMENT_METHODS: dict[str, frozenset[str]] = {
    "2328pay": frozenset({"crypto"}),
    "anore": frozenset({"sbp", "card_mir", "yoomoney", "crypto"}),
    "cispay": frozenset({"sbp", "card_mir", "crypto"}),
    "rollypay": frozenset({"sbp", "card_mir", "crypto"}),
    "moxin": frozenset({"sbp", "crypto"}),
    "platega": frozenset({"sbp", "card_mir", "crypto"}),
    "heleket": frozenset({"crypto"}),
    "stars": frozenset({"stars"}),
}
PAYMENT_METHOD_KEYS = frozenset().union(*SUPPORTED_PAYMENT_METHODS.values())
RESERVED_PAYMENT_METHOD_KEYS = frozenset(RESERVED_PAYMENT_METHOD_DISPLAY_NAMES)
DEFAULT_PAYMENT_METHOD_NAMES: dict[tuple[str, str], tuple[str, str]] = {
    pair: (label, label) for pair, label in PAYMENT_METHOD_DISPLAY_NAMES.items()
}


class PaymentMethodNotFoundError(LookupError):
    def __init__(self, method_id: int) -> None:
        self.method_id = method_id
        super().__init__(f"Payment method {method_id} not found")


class PaymentMethodOrderConflictError(ValueError):
    pass


def is_supported_payment_method(provider: str, method_key: str) -> bool:
    canonical_key = canonical_payment_method_key(provider, method_key)
    normalized_provider = (provider or "").strip().lower()
    return canonical_key in SUPPORTED_PAYMENT_METHODS.get(normalized_provider, frozenset())


def default_display_names(provider: str, method_key: str) -> tuple[str, str]:
    return DEFAULT_PAYMENT_METHOD_NAMES[(provider, method_key)]


async def is_payment_provider_enabled(db: AsyncSession, provider: str) -> bool:
    provider_settings = await db.get(PaymentProviderSettings, provider)
    return provider_settings is None or provider_settings.enabled


async def list_payment_methods(db: AsyncSession, scope: str | None = None) -> list[PaymentMethod]:
    query = select(PaymentMethod).options(selectinload(PaymentMethod.options))
    if scope is not None:
        query = query.where(PaymentMethod.scope.in_((scope, "both")))
    result = await db.execute(query.order_by(PaymentMethod.priority, PaymentMethod.id))
    return list(result.scalars().unique().all())


async def get_payment_method_by_id(db: AsyncSession, method_id: int) -> PaymentMethod | None:
    result = await db.execute(
        select(PaymentMethod).options(selectinload(PaymentMethod.options)).where(PaymentMethod.id == method_id)
    )
    return result.scalar_one_or_none()


async def get_method_by_provider_key(db: AsyncSession, provider: str, method_key: str) -> PaymentMethod | None:
    canonical_key = canonical_payment_method_key(provider, method_key)
    result = await db.execute(
        select(PaymentMethod)
        .options(selectinload(PaymentMethod.options))
        .where(PaymentMethod.provider == provider, PaymentMethod.method_key == canonical_key)
    )
    return result.scalar_one_or_none()


async def get_enabled_method_by_provider_key(
    db: AsyncSession, provider: str, method_key: str, scope: str
) -> PaymentMethod | None:
    canonical_key = canonical_payment_method_key(provider, method_key)
    result = await db.execute(
        select(PaymentMethod)
        .options(selectinload(PaymentMethod.options))
        .where(
            PaymentMethod.provider == provider,
            PaymentMethod.method_key == canonical_key,
            PaymentMethod.enabled.is_(True),
            PaymentMethod.scope.in_((scope, "both")),
        )
    )
    return result.scalar_one_or_none()


async def get_platega_method(db: AsyncSession, method_id: int) -> PaymentMethod | None:
    method_key = platega_svc.METHOD_SLUGS.get(method_id)
    if method_key is None:
        return None
    return await get_method_by_provider_key(db, "platega", method_key)


async def get_heleket_method(db: AsyncSession) -> PaymentMethod | None:
    return await get_method_by_provider_key(db, "heleket", "crypto")


def find_heleket_option(method: PaymentMethod, currency: str) -> PaymentMethodOption | None:
    normalized = currency.strip().upper()
    exact = next((o for o in method.options if o.option_key.upper() == normalized), None)
    if exact is not None:
        return exact
    return next(
        (o for o in method.options if o.option_key.upper().split(":", 1)[0] == normalized),
        None,
    )


def heleket_invoice_target(method: PaymentMethod, option: PaymentMethodOption) -> tuple[str, list[str] | None]:
    currency, _ = heleket_svc.split_currency_network(option.option_key)
    networks: list[str] = []
    for candidate in method.options:
        if not candidate.enabled:
            continue
        candidate_currency, network = heleket_svc.split_currency_network(candidate.option_key)
        if candidate_currency != currency:
            continue
        if network is None:
            return currency, None
        if network not in networks:
            networks.append(network)
    return currency, networks or None


async def get_stars_method(db: AsyncSession) -> PaymentMethod | None:
    return await get_method_by_provider_key(db, "stars", "stars")


async def get_enabled_method_by_key(db: AsyncSession, method_key: str, scope: str) -> PaymentMethod | None:
    methods = await list_payment_methods(db, scope=scope)
    candidates = [m for m in methods if m.method_key == method_key and m.enabled]
    if not candidates:
        return None
    candidates.sort(key=lambda m: 0 if m.provider == "heleket" else 1)
    return candidates[0]


async def ensure_heleket_options(db: AsyncSession, method: PaymentMethod) -> None:
    if method.provider != "heleket" or method.method_key != "crypto":
        return
    options = method.__dict__.get("options")
    if options is None:
        result = await db.execute(
            select(PaymentMethodOption).where(PaymentMethodOption.payment_method_id == method.id)
        )
        options = list(result.scalars().all())
    if options:
        return
    db.add(
        PaymentMethodOption(
            payment_method_id=method.id,
            option_key="USDT",
            display_name="USDT",
            enabled=True,
            min_amount_rub=method.min_amount_rub,
            markup_percent=method.markup_percent,
        )
    )
    await db.flush()


async def next_payment_method_priority(db: AsyncSession) -> int:
    maximum = await db.scalar(select(func.max(PaymentMethod.priority)))
    return (maximum if maximum is not None else -1) + 1


async def create_payment_method(
    db: AsyncSession,
    *,
    provider: str,
    method_key: str,
    display_name_ru: str,
    display_name_en: str,
    enabled: bool,
    scope: str,
    min_amount_rub: int,
    markup_percent: Decimal,
    rate_to_rub: Decimal | None,
) -> PaymentMethod:
    await provider_settings_svc.lock_provider_mutations(db, (provider,))
    enabled = enabled and await is_payment_provider_enabled(db, provider)
    method = PaymentMethod(
        provider=provider,
        method_key=method_key,
        display_name_ru=display_name_ru,
        display_name_en=display_name_en,
        enabled=enabled,
        scope=scope,
        priority=await next_payment_method_priority(db),
        min_amount_rub=min_amount_rub,
        markup_percent=markup_percent,
        rate_to_rub=rate_to_rub,
    )
    db.add(method)
    await db.flush()
    await ensure_heleket_options(db, method)
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    return method


async def reorder_payment_methods(db: AsyncSession, method_ids: Sequence[int]) -> list[PaymentMethod]:
    await provider_settings_svc.lock_provider_mutations(db, ("payment_methods",))
    result = await db.execute(
        select(PaymentMethod)
        .options(selectinload(PaymentMethod.options))
        .order_by(PaymentMethod.priority, PaymentMethod.id)
        .with_for_update()
    )
    methods = list(result.scalars().unique().all())
    existing_ids = {method.id for method in methods}
    submitted_ids = list(method_ids)

    unknown_id = next((method_id for method_id in submitted_ids if method_id not in existing_ids), None)
    if unknown_id is not None:
        raise PaymentMethodNotFoundError(unknown_id)
    if len(submitted_ids) != len(existing_ids) or len(set(submitted_ids)) != len(existing_ids):
        raise PaymentMethodOrderConflictError("Payment method order is stale or incomplete")

    methods_by_id = {method.id: method for method in methods}
    for priority, method_id in enumerate(submitted_ids):
        methods_by_id[method_id].priority = priority

    await db.commit()
    return await list_payment_methods(db)


async def delete_payment_method(db: AsyncSession, method_id: int) -> None:
    await provider_settings_svc.lock_provider_mutations(db, ("payment_methods",))
    result = await db.execute(
        select(PaymentMethod)
        .options(selectinload(PaymentMethod.options))
        .order_by(PaymentMethod.priority, PaymentMethod.id)
        .with_for_update()
    )
    methods = list(result.scalars().unique().all())
    target = next((method for method in methods if method.id == method_id), None)
    if target is None:
        raise PaymentMethodNotFoundError(method_id)

    await db.delete(target)
    await db.flush()

    priority = 0
    for method in methods:
        if method.id == method_id:
            continue
        method.priority = priority
        priority += 1

    await db.commit()


def effective_min_markup(method: PaymentMethod, option: PaymentMethodOption | None) -> tuple[int, Decimal]:
    if option is not None:
        return 0, option.markup_percent
    return 0, method.markup_percent
