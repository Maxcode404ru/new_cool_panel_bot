from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RemnawaveSystemStats(Base):
    __tablename__ = "remnawave_system_stats"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    total_users: Mapped[int] = mapped_column(Integer, default=0)
    status_counts: Mapped[dict] = mapped_column(JSON, default=dict)
    nodes_online: Mapped[int] = mapped_column(Integer, default=0)
    nodes_total_bytes_lifetime: Mapped[int | None] = mapped_column(BigInteger)
    online_now: Mapped[int] = mapped_column(Integer, default=0)
    online_last_day: Mapped[int] = mapped_column(Integer, default=0)
    online_last_week: Mapped[int] = mapped_column(Integer, default=0)
    never_online: Mapped[int] = mapped_column(Integer, default=0)
    bandwidth_today_bytes: Mapped[int | None] = mapped_column(BigInteger)
    bandwidth_7d_bytes: Mapped[int | None] = mapped_column(BigInteger)
    bandwidth_30d_bytes: Mapped[int | None] = mapped_column(BigInteger)
    bandwidth_calendar_month_bytes: Mapped[int | None] = mapped_column(BigInteger)
    bandwidth_year_bytes: Mapped[int | None] = mapped_column(BigInteger)
    lifetime_traffic_bytes: Mapped[int | None] = mapped_column(BigInteger)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
