from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RemnawaveNode(Base):
    __tablename__ = "remnawave_nodes"

    uuid: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[str] = mapped_column(String(256), nullable=False)
    country_code: Mapped[str] = mapped_column(String(8), nullable=False)
    is_connected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_disabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    xray_version: Mapped[str | None] = mapped_column(String(32))
    node_version: Mapped[str | None] = mapped_column(String(32))
    users_online: Mapped[int] = mapped_column(Integer, default=0)
    uptime_seconds: Mapped[int | None] = mapped_column(BigInteger)
    load_avg_1m: Mapped[float | None] = mapped_column(Float)
    load_avg_5m: Mapped[float | None] = mapped_column(Float)
    load_avg_15m: Mapped[float | None] = mapped_column(Float)
    traffic_used_bytes: Mapped[int | None] = mapped_column(BigInteger)
    traffic_limit_bytes: Mapped[int | None] = mapped_column(BigInteger)
    rx_bytes_per_sec: Mapped[int | None] = mapped_column(BigInteger)
    tx_bytes_per_sec: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
