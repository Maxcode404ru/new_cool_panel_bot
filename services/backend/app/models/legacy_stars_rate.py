from decimal import Decimal

from sqlalchemy import CheckConstraint, Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class LegacyStarsRate(Base):
    __tablename__ = "legacy_stars_rate"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_legacy_stars_rate_singleton"),
        CheckConstraint("rate_to_rub > 0", name="ck_legacy_stars_rate_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rate_to_rub: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
