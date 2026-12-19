from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ProjectBranding(Base):
    __tablename__ = "project_branding"
    __table_args__ = (CheckConstraint("id = 1", name="ck_project_branding_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(
        String(80), default="Prisma VPN", server_default=text("'Prisma VPN'"), nullable=False
    )
    logo_source_url: Mapped[str | None] = mapped_column(String(2048))
    logo_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_revision_counter: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    theme: Mapped[str] = mapped_column(
        String(16), default="auto", server_default=text("'auto'"), nullable=False
    )
    background: Mapped[str] = mapped_column(
        String(32), default="off", server_default=text("'off'"), nullable=False
    )
    accent_color: Mapped[str] = mapped_column(
        String(7), default="#7f1d1d", server_default=text("'#7f1d1d'"), nullable=False
    )
    accent_mid_color: Mapped[str] = mapped_column(
        String(7), default="#670000", server_default=text("'#670000'"), nullable=False
    )
    accent_bright_color: Mapped[str] = mapped_column(
        String(7), default="#dc2626", server_default=text("'#dc2626'"), nullable=False
    )
    font: Mapped[str] = mapped_column(
        String(16), default="geist-sans", server_default=text("'geist-sans'"), nullable=False
    )
    custom_font_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    custom_font_revision_counter: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", nullable=False
    )
    custom_font_name: Mapped[str | None] = mapped_column(String(120))
    support_url: Mapped[str | None] = mapped_column(String(256))
    news_channel_url: Mapped[str | None] = mapped_column(String(256))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
