from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class RemnawaveSyncRun(Base):
    __tablename__ = "remnawave_sync_runs"
    __table_args__ = {"prefixes": ["UNLOGGED"]}

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RemnawavePanelUserStage(Base):
    __tablename__ = "remnawave_panel_user_stage"
    __table_args__ = {"prefixes": ["UNLOGGED"]}

    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    remnawave_user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class RemnawaveHwidDeviceStage(Base):
    __tablename__ = "remnawave_hwid_device_stage"
    __table_args__ = {"prefixes": ["UNLOGGED"]}

    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    row_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    remnawave_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    hwid: Mapped[str] = mapped_column(String(128), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(64))
    os_version: Mapped[str | None] = mapped_column(String(64))
    device_model: Mapped[str | None] = mapped_column(String(128))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    request_ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RemnawaveUserIpStage(Base):
    __tablename__ = "remnawave_user_ip_stage"
    __table_args__ = {"prefixes": ["UNLOGGED"]}

    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    remnawave_user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ip: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
