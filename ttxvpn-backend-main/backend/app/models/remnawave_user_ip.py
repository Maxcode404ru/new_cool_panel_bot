from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RemnawaveUserIp(Base):
    __tablename__ = "remnawave_user_ips"

    id: Mapped[int] = mapped_column(primary_key=True)
    remnawave_user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    ip: Mapped[str] = mapped_column(String(64), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
