from decimal import Decimal

from app.models import PaymentMethod


async def _method(db, provider: str, method_key: str, **overrides) -> PaymentMethod:
    values = dict(
        display_name_ru=f"{method_key} RU",
        display_name_en=f"{method_key} EN",
        enabled=True,
        scope="site",
        priority=0,
        min_amount_rub=100,
        markup_percent=Decimal("0"),
    )
    values.update(overrides)
    method = PaymentMethod(provider=provider, method_key=method_key, **values)
    db.add(method)
    await db.commit()
    await db.refresh(method, attribute_names=["options"])
    return method


async def test_public_payment_methods_alias_matches_the_cabinet_route(client, db):
    await _method(db, "platega", "sbp", priority=20)
    await _method(db, "platega", "card_mir", scope="both", priority=10)
    await _method(db, "platega", "crypto", enabled=False, priority=0)
    await _method(db, "cispay", "sbp", scope="bot", priority=0)

    public = await client.get("/api/payment-methods")
    cabinet = await client.get("/api/me/balance/payment-methods")

    assert public.status_code == cabinet.status_code == 200
    assert public.json() == cabinet.json()
    assert [(item["provider"], item["method_key"]) for item in public.json()] == [
        ("platega", "card_mir"),
        ("platega", "sbp"),
    ]


async def test_public_payment_methods_alias_is_public_and_can_be_empty(client):
    response = await client.get("/api/payment-methods")

    assert response.status_code == 200
    assert response.json() == []
