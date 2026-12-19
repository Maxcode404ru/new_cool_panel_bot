from sqlalchemy import BigInteger, ForeignKey, Index, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


# Legacy per-plan location tables. Migration 111 leaves them in place for
# rollback compatibility, but runtime plan locations now come from
# SquadLocation. No new code should read or write these models.
class PlanLocationCategory(Base):
    __tablename__ = "plan_location_categories"
    __table_args__ = (Index("ix_plan_location_categories_plan_id", "plan_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    locations: Mapped[list["PlanLocation"]] = relationship(
        viewonly=True, order_by="PlanLocation.position"
    )


class PlanLocation(Base):
    __tablename__ = "plan_locations"
    __table_args__ = (Index("ix_plan_locations_plan_id", "plan_id"), Index("ix_plan_locations_category_id", "category_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), nullable=False)
    category_id: Mapped[int] = mapped_column(ForeignKey("plan_location_categories.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon_source_url: Mapped[str | None] = mapped_column(String(2048))
    icon_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True, deferred_raiseload=True)
    icon_content_type: Mapped[str | None] = mapped_column(String(32))
    icon_revision: Mapped[int | None] = mapped_column(BigInteger)
