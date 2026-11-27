from decimal import ROUND_HALF_UP, Decimal

_NUMERIC_12_2_MAX = Decimal("9999999999.99")


class MigrationMoneyOverflow(Exception):
    def __init__(self, kopeks: int):
        self.kopeks = kopeks
        super().__init__(f"kopeks value {kopeks} overflows Numeric(12,2)")


def kopeks_to_rub(kopeks: int) -> Decimal:
    value = (Decimal(kopeks) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value > _NUMERIC_12_2_MAX:
        raise MigrationMoneyOverflow(kopeks)
    return value
