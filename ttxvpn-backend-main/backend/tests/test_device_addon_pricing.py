from decimal import Decimal

from app.services import device_addon


def test_day_price_rounds_up_to_kopeck():
    assert device_addon.device_addon_day_price(Decimal("10.00")) == Decimal("0.34")


def test_calculate_addon_price_ten_days():
    assert device_addon.calculate_addon_price(Decimal("10.00"), 10) == Decimal("3.40")


def test_calculate_addon_price_three_hundred_days():
    assert device_addon.calculate_addon_price(Decimal("10.00"), 300) == Decimal("102.00")


def test_calculate_addon_price_zero_or_negative_days_is_zero():
    assert device_addon.calculate_addon_price(Decimal("10.00"), 0) == Decimal("0")
    assert device_addon.calculate_addon_price(Decimal("10.00"), -5) == Decimal("0")


def test_switch_surcharge_worked_example():
    diff_day_price = device_addon.device_addon_day_price(Decimal("30.00") - Decimal("10.00"))
    assert diff_day_price == Decimal("0.67")
    assert diff_day_price * 30 == Decimal("20.10")
    assert diff_day_price * 30 * 10 == Decimal("201.00")
