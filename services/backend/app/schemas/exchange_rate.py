from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class ExchangeRateRead(BaseModel):
    usd_rub_rate: Decimal
    updated_at: datetime
