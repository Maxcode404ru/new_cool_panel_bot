from middlewares.i18n import get_translations
from utils.plan_catalog import plan_catalog_price_label, plan_catalog_rich_message


def _plan(**overrides):
    plan = {
        "id": 1,
        "name": "PLUS",
        "display_name": "PLUS <VIP>",
        "price": "180.00",
        "discount_percent": 10,
        "traffic_limit_bytes": 10 * 1024 ** 3,
        "device_limit": 5,
        "device_limit_max": 10,
        "location_categories": [{
            "name": "Europe <West>",
            "locations": [{"name": "Frankfurt"}, {"name": "Paris"}],
        }],
        "white_lists_enabled": True,
        "traffic_reset_mode": "global_monthly",
        "periods": [
            {"id": 1, "price": "110.00", "discount_percent": 20},
            {"id": 2, "price": "105.00", "discount_percent": 25},
        ],
    }
    plan.update(overrides)
    return plan


def test_multi_period_catalog_uses_cheapest_effective_price_and_discount():
    t = get_translations("ru")

    assert plan_catalog_price_label(_plan(), t) == "от 105.00 ₽ · Скидка 25%"


def test_single_period_catalog_uses_plan_price_and_discount():
    t = get_translations("en")
    plan = _plan(
        price="99.50",
        discount_percent=30,
        periods=[{"id": 1, "price": "70.00", "discount_percent": 60}],
    )

    assert plan_catalog_price_label(plan, t) == "99.50 ₽ · Discount 30%"


def test_rich_table_localizes_fields_and_escapes_dynamic_names():
    t = get_translations("ru")
    message = plan_catalog_rich_message([_plan()], t, "<b>Тарифы</b>")

    assert message.html is not None
    assert message.skip_entity_detection is True
    assert "<table bordered compact>" in message.html
    assert "PLUS &lt;VIP&gt;" in message.html
    assert "Europe &lt;West&gt;: Frankfurt, Paris" in message.html
    assert "от 105.00 ₽ · Скидка 25%" in message.html
    assert "Устройства" in message.html
    assert "Белые списки" not in message.html
    assert "сброс 1-го числа месяца" in message.html
    assert "<VIP>" not in message.html
    assert "<West>" not in message.html


def test_catalog_ignores_legacy_white_list_field():
    t = get_translations("en")
    message = plan_catalog_rich_message([_plan(white_lists_enabled=False)], t, "Plans")

    assert "White lists" not in message.html
    assert "Europe &lt;West&gt;: Frankfurt, Paris" in message.html
    assert t["plan_catalog_reset_global"] in message.html


def test_catalog_prefers_ordered_locations_and_escapes_names():
    plan = _plan(locations=[
        {"name": "Paris <&>", "flag_emoji": "🇫🇷", "flag_url": "https://example.invalid/flag.svg"},
        {"name": "Berlin", "flag_emoji": "🇩🇪"},
    ])
    message = plan_catalog_rich_message([plan], get_translations("en"), "Plans")
    assert "🇫🇷 Paris &lt;&amp;&gt;, 🇩🇪 Berlin" in message.html
    assert "Europe" not in message.html
    assert "example.invalid" not in message.html


def test_empty_locations_do_not_fall_back_to_legacy_categories():
    t = get_translations("en")
    message = plan_catalog_rich_message([_plan(locations=[])], t, "Plans")
    assert t["plan_catalog_locations_empty"] in message.html
    assert "Frankfurt" not in message.html


def test_catalog_without_white_list_field_keeps_location_and_reset_details():
    t = get_translations("en")
    plan = _plan()
    plan.pop("white_lists_enabled")

    message = plan_catalog_rich_message([plan], t, "Plans")

    assert "White lists" not in message.html
    assert "Europe &lt;West&gt;: Frankfurt, Paris" in message.html
    assert t["plan_catalog_reset_global"] in message.html


def test_catalog_table_handles_unlimited_traffic_and_empty_nullable_fields():
    t = get_translations("en")
    plan = _plan(
        display_name="MAX",
        traffic_limit_bytes=None,
        device_limit=None,
        device_limit_max=None,
        location_categories=[],
        white_lists_enabled=None,
        traffic_reset_mode=None,
        periods=[],
        price="420",
        discount_percent=None,
    )
    message = plan_catalog_rich_message([plan], t, "<b>Plans</b>")

    assert "∞ TB" in message.html
    assert "Locations" in message.html
    assert "White lists" not in message.html
    assert "reset policy not set" in message.html
    assert "from 420.00 ₽" not in message.html
    assert "420.00 ₽" in message.html
