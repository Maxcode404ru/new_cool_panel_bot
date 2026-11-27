from decimal import Decimal

from pydantic import BaseModel

from app.models import PaymentMethod
from app.services.payment_method_labels import payment_method_display_name


class PublicPaymentMethodOption(BaseModel):
    option_key: str
    display_name: str
    min_amount_rub: int


class PublicPaymentMethod(BaseModel):
    provider: str
    method_key: str
    display_name: str
    display_name_ru: str
    display_name_en: str
    min_amount_rub: int
    markup_percent: Decimal
    priority: int
    rate_to_rub: Decimal | None = None
    options: list[PublicPaymentMethodOption] = []


def to_public_payment_method(method: PaymentMethod) -> PublicPaymentMethod:
    enabled_options = [o for o in method.options if o.enabled]
    effective_min_amount = method.min_amount_rub
    if method.provider == "heleket" and enabled_options:
        preferred = next((o for o in enabled_options if o.option_key.upper() == "USDT"), enabled_options[0])
        effective_min_amount = preferred.min_amount_rub

    return PublicPaymentMethod(
        provider=method.provider,
        method_key=method.method_key,
        display_name=payment_method_display_name(method.provider, method.method_key)
        or method.display_name_en,
        display_name_ru=method.display_name_ru,
        display_name_en=method.display_name_en,
        min_amount_rub=effective_min_amount,
        markup_percent=method.markup_percent,
        priority=method.priority,
        rate_to_rub=method.rate_to_rub,
        options=[
            PublicPaymentMethodOption(
                option_key=o.option_key, display_name=o.display_name, min_amount_rub=o.min_amount_rub
            )
            for o in method.options
            if o.enabled
        ],
    )
