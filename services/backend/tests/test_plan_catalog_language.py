from decimal import Decimal

from app.api.v1 import plans
from app.models import Plan


def _plan(name: str, **overrides) -> Plan:
    values = dict(
        name=name, short_name=name, price=Decimal("299.00"), duration_days=30,
        plan_type="periodic", name_ru=name, name_en=name, device_limit_default=3,
    )
    values.update(overrides)
    return Plan(**values)


async def test_plan_catalog_uses_requested_language_and_fallback_order(db):
    db.add_all([
        _plan(
            "localized", description_ru="Описание RU", description_en="Description EN",
            description="Legacy",
        ),
        _plan("ru_empty", description_ru="", description_en="English fallback", description="Legacy"),
        _plan("legacy", description_ru=None, description_en=None, description="Legacy only"),
        _plan("empty", description_ru=" ", description_en="", description=None),
    ])
    await db.commit()

    ru_result = await plans.get_plans(lang="ru", session=None, db=db)
    ru_by_name = {item.name: item.description for item in ru_result}
    assert ru_by_name == {
        "localized": "Описание RU",
        "ru_empty": "English fallback",
        "legacy": "Legacy only",
        "empty": None,
    }

    en_result = await plans.get_plans(lang="en", session=None, db=db)
    en_by_name = {item.name: item.description for item in en_result}
    assert en_by_name == {
        "localized": "Description EN",
        "ru_empty": "English fallback",
        "legacy": "Legacy only",
        "empty": None,
    }


async def test_plan_catalog_uses_cabinet_language_when_lang_is_omitted(db, make_user):
    db.add(_plan("localized", description_ru="Описание RU", description_en="Description EN"))
    await db.commit()
    user = await make_user(telegram_id=930100001, language_code="en")
    session = {"user_id": user.id, "telegram_id": user.telegram_id, "permissions": []}

    cabinet_result = await plans.get_plans(lang=None, session=session, db=db)
    internal_result = await plans.get_plans(lang=None, session=None, db=db)

    assert cabinet_result[0].description == "Description EN"
    assert internal_result[0].description == "Описание RU"


async def test_plan_catalog_exposes_known_traffic_reset_mode(db):
    db.add_all([
        _plan("global", traffic_reset_mode="global_monthly"),
        _plan("cycle", traffic_reset_mode="billing_cycle_monthly"),
        _plan("none", traffic_reset_mode=None),
        _plan("legacy", traffic_reset_mode="WEEK"),
    ])
    await db.commit()

    result = await plans.get_plans(lang="ru", session=None, db=db)

    modes = {item.name: item.traffic_reset_mode for item in result}
    assert modes == {
        "global": "global_monthly",
        "cycle": "billing_cycle_monthly",
        "none": None,
        "legacy": None,
    }
    assert all("traffic_reset_mode" in item.model_dump() for item in result)
