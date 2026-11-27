from decimal import Decimal

import pytest

from app.services.bedolaga_migration.money import MigrationMoneyOverflow, kopeks_to_rub


def test_basic_conversion_matches_spec_example():
    assert kopeks_to_rub(12345) == Decimal("123.45")


def test_zero():
    assert kopeks_to_rub(0) == Decimal("0.00")


def test_rounds_half_up():
    assert kopeks_to_rub(1) == Decimal("0.01")


def test_overflow_raises_typed_exception():
    huge = 10_000_000_000_00
    with pytest.raises(MigrationMoneyOverflow):
        kopeks_to_rub(huge)


def test_exactly_at_ceiling_is_allowed():
    at_ceiling_kopeks = 999_999_999_999
    assert kopeks_to_rub(at_ceiling_kopeks) == Decimal("9999999999.99")


def test_no_float_in_the_path():
    result = kopeks_to_rub(100_000_000_007)
    assert result == Decimal("1000000000.07")
    assert isinstance(result, Decimal)
