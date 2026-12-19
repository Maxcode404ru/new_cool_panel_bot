import re
import unicodedata
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.config import settings
from app.models import ProjectBranding

DEFAULT_BRAND_NAME = "Prisma VPN"
DEFAULT_BRAND_THEME = "auto"
DEFAULT_BRAND_BACKGROUND = "off"
DEFAULT_BRAND_ACCENTS = {
    "accent_color": "#7f1d1d",
    "accent_mid_color": "#670000",
    "accent_bright_color": "#dc2626",
}
DEFAULT_BRAND_FONT = "geist-sans"
BRAND_THEMES = frozenset({"auto", "light", "dark"})
BRAND_BACKGROUNDS = frozenset({"off", "starfield", "constellation"})
BRAND_FONTS = frozenset({"geist-sans", "geist-mono", "geist-serif", "geist-pixel", "custom"})
BRAND_LINK_HOSTS = frozenset({"t.me", "telegram.me"})
BRAND_LINK_MAX_LENGTH = 256
CUSTOM_FONT_MAX_NAME_LENGTH = 120

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

_qr_logo_data: bytes | None = None
_qr_brand_name: str = DEFAULT_BRAND_NAME
_qr_theme: str = DEFAULT_BRAND_THEME


def set_qr_brand_assets(
    logo_data: bytes | None, name: str | None, theme: str | None = None
) -> None:
    global _qr_logo_data, _qr_brand_name, _qr_theme
    _qr_logo_data = logo_data
    _qr_brand_name = name or DEFAULT_BRAND_NAME
    if theme is not None:
        _qr_theme = theme if theme in BRAND_THEMES else DEFAULT_BRAND_THEME


def get_qr_brand_assets() -> tuple[bytes | None, str]:
    return _qr_logo_data, _qr_brand_name


def get_qr_theme() -> str:
    return _qr_theme


async def refresh_qr_brand_assets(db: AsyncSession) -> None:
    row = await db.scalar(
        select(ProjectBranding)
        .where(ProjectBranding.id == 1)
        .options(undefer(ProjectBranding.logo_data))
    )
    if row is None:
        set_qr_brand_assets(None, DEFAULT_BRAND_NAME, DEFAULT_BRAND_THEME)
        return
    set_qr_brand_assets(row.logo_data, row.name, row.theme)


def _default_appearance() -> dict:
    return {
        "theme": DEFAULT_BRAND_THEME,
        "background": DEFAULT_BRAND_BACKGROUND,
        **DEFAULT_BRAND_ACCENTS,
        "font": DEFAULT_BRAND_FONT,
    }


def normalize_brand_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid_brand_name")
    if any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in value):
        raise ValueError("invalid_brand_name")
    name = value.strip()
    if (
        not name
        or len(name) > 80
        or not any(not char.isspace() and not unicodedata.category(char).startswith("C") for char in name)
    ):
        raise ValueError("invalid_brand_name")
    return name


def normalize_brand_theme(value: str) -> str:
    if not isinstance(value, str) or value not in BRAND_THEMES:
        raise ValueError("invalid_brand_theme")
    return value


def normalize_brand_background(value: str) -> str:
    if not isinstance(value, str) or value not in BRAND_BACKGROUNDS:
        raise ValueError("invalid_brand_background")
    return value


def normalize_brand_font(value: str) -> str:
    if not isinstance(value, str) or value not in BRAND_FONTS:
        raise ValueError("invalid_brand_font")
    return value


def normalize_brand_color(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("invalid_brand_accent")
    color = value.strip()
    if not _HEX_COLOR.fullmatch(color):
        raise ValueError("invalid_brand_accent")
    return color.lower()


def normalize_brand_telegram_url(value: str, error_code: str) -> str:
    if not isinstance(value, str):
        raise ValueError(error_code)
    link = value.strip()
    if not link or len(link) > BRAND_LINK_MAX_LENGTH:
        raise ValueError(error_code)
    try:
        parsed = urlsplit(link)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValueError(error_code) from None
    if (
        parsed.scheme != "https"
        or hostname not in BRAND_LINK_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port is not None
        or parsed.path in {"", "/"}
    ):
        raise ValueError(error_code)
    return link


def normalize_custom_font_name(value: str | None) -> str:
    raw_name = (value or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    safe_name = "".join(
        char for char in raw_name if unicodedata.category(char) not in {"Cc", "Cf", "Zl", "Zp"}
    ).strip()
    if not safe_name:
        return "custom-font.woff2"
    return safe_name[:CUSTOM_FONT_MAX_NAME_LENGTH].strip() or "custom-font.woff2"


async def get_project_brand_name(db: AsyncSession) -> str:
    name = await db.scalar(select(ProjectBranding.name).where(ProjectBranding.id == 1))
    return name or DEFAULT_BRAND_NAME


async def get_admin_branding(db: AsyncSession) -> dict:
    result = await db.execute(
        select(
            ProjectBranding.name,
            ProjectBranding.logo_source_url,
            ProjectBranding.logo_revision_counter,
            ProjectBranding.logo_data.is_not(None),
            ProjectBranding.theme,
            ProjectBranding.background,
            ProjectBranding.accent_color,
            ProjectBranding.accent_mid_color,
            ProjectBranding.accent_bright_color,
            ProjectBranding.font,
            ProjectBranding.custom_font_revision_counter,
            ProjectBranding.custom_font_data.is_not(None),
            ProjectBranding.custom_font_name,
            ProjectBranding.support_url,
            ProjectBranding.news_channel_url,
            ProjectBranding.updated_at,
        ).where(ProjectBranding.id == 1)
    )
    row = result.one_or_none()
    if row is None:
        return {
            "name": DEFAULT_BRAND_NAME,
            "logo_source_url": None,
            "logo_revision": None,
            **_default_appearance(),
            "custom_font_revision": None,
            "custom_font_name": None,
            "support_url": None,
            "news_channel_url": None,
            "updated_at": None,
        }
    (
        name,
        source_url,
        revision_counter,
        has_logo,
        theme,
        background,
        accent_color,
        accent_mid_color,
        accent_bright_color,
        font,
        custom_font_revision_counter,
        has_custom_font,
        custom_font_name,
        support_url,
        news_channel_url,
        updated_at,
    ) = row
    return {
        "name": name,
        "logo_source_url": source_url,
        "logo_revision": revision_counter if has_logo else None,
        "theme": theme,
        "background": background,
        "accent_color": accent_color,
        "accent_mid_color": accent_mid_color,
        "accent_bright_color": accent_bright_color,
        "font": font,
        "custom_font_revision": custom_font_revision_counter if has_custom_font else None,
        "custom_font_name": custom_font_name if has_custom_font else None,
        "support_url": support_url,
        "news_channel_url": news_channel_url,
        "updated_at": updated_at,
    }


async def get_public_branding(db: AsyncSession) -> dict:
    public_origin = settings.get_public_https_origin()
    result = await db.execute(
        select(
            ProjectBranding.name,
            ProjectBranding.logo_revision_counter,
            ProjectBranding.logo_data.is_not(None),
            ProjectBranding.theme,
            ProjectBranding.background,
            ProjectBranding.accent_color,
            ProjectBranding.accent_mid_color,
            ProjectBranding.accent_bright_color,
            ProjectBranding.font,
            ProjectBranding.custom_font_revision_counter,
            ProjectBranding.custom_font_data.is_not(None),
            ProjectBranding.support_url,
            ProjectBranding.news_channel_url,
        ).where(ProjectBranding.id == 1)
    )
    row = result.one_or_none()
    if row is None:
        return {
            "name": DEFAULT_BRAND_NAME,
            "logo_url": None,
            "logo_revision": None,
            "public_origin": public_origin,
            **_default_appearance(),
            "custom_font_url": None,
            "custom_font_revision": None,
            "support_url": None,
            "news_channel_url": None,
        }
    (
        name,
        revision_counter,
        has_logo,
        theme,
        background,
        accent_color,
        accent_mid_color,
        accent_bright_color,
        font,
        custom_font_revision_counter,
        has_custom_font,
        support_url,
        news_channel_url,
    ) = row
    logo_revision = revision_counter if has_logo else None
    custom_font_revision = custom_font_revision_counter if has_custom_font else None
    return {
        "name": name,
        "logo_url": f"/api/branding/logo?revision={logo_revision}" if logo_revision is not None else None,
        "logo_revision": logo_revision,
        "public_origin": public_origin,
        "theme": theme,
        "background": background,
        "accent_color": accent_color,
        "accent_mid_color": accent_mid_color,
        "accent_bright_color": accent_bright_color,
        "font": font,
        "custom_font_url": (
            f"/api/branding/font?revision={custom_font_revision}"
            if font == "custom" and custom_font_revision is not None
            else None
        ),
        "custom_font_revision": custom_font_revision,
        "support_url": support_url,
        "news_channel_url": news_channel_url,
    }


async def lock_branding_for_update(db: AsyncSession) -> ProjectBranding:
    result = await db.execute(
        select(ProjectBranding)
        .where(ProjectBranding.id == 1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = ProjectBranding(
            id=1,
            name=DEFAULT_BRAND_NAME,
            logo_data=None,
            logo_revision_counter=0,
            **DEFAULT_BRAND_ACCENTS,
        )
        db.add(row)
        await db.flush()
    return row


async def has_custom_font(db: AsyncSession) -> bool:
    return bool(
        await db.scalar(
            select(ProjectBranding.custom_font_data.is_not(None)).where(ProjectBranding.id == 1)
        )
    )


def set_brand_logo(row: ProjectBranding, source_url: str | None, image_data: bytes | None) -> None:
    row.logo_revision_counter += 1
    row.logo_source_url = source_url
    row.logo_data = image_data
    set_qr_brand_assets(image_data, row.name, row.theme)


def set_custom_font(row: ProjectBranding, font_data: bytes, filename: str | None) -> None:
    row.custom_font_revision_counter += 1
    row.custom_font_data = font_data
    row.custom_font_name = normalize_custom_font_name(filename)
    row.font = "custom"


async def get_brand_logo(db: AsyncSession, revision: int) -> bytes | None:
    result = await db.execute(
        select(ProjectBranding)
        .options(undefer(ProjectBranding.logo_data))
        .where(ProjectBranding.id == 1)
        .execution_options(populate_existing=True)
    )
    row = result.scalar_one_or_none()
    if row is None or row.logo_data is None or row.logo_revision_counter != revision:
        return None
    return row.logo_data


async def get_brand_font(db: AsyncSession, revision: int) -> bytes | None:
    row = (
        await db.execute(
            select(
                ProjectBranding.custom_font_revision_counter,
                ProjectBranding.custom_font_data,
            )
            .where(ProjectBranding.id == 1)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None or row.custom_font_data is None or row.custom_font_revision_counter != revision:
        return None
    return row.custom_font_data
