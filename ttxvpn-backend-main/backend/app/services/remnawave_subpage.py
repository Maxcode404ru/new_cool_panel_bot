from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RemnawaveSettings

DEFAULT_SUBSCRIPTION_PAGE_ID = "00000000-0000-0000-0000-000000000000"
SUPPORTED_LOCALES = ("ru", "en")


def supported_locale(value: str | None, fallback: str = "ru") -> str:
    if value in SUPPORTED_LOCALES:
        return value
    return fallback if fallback in SUPPORTED_LOCALES else "ru"


def resolve_config_locale(config: Mapping[str, Any], requested_locale: str) -> str:
    configured = config.get("locales")
    locales = [str(locale) for locale in configured] if isinstance(configured, list) else []
    for locale in (requested_locale, "en", "ru", *locales):
        if locale in locales:
            return locale
    return requested_locale


async def get_subscription_page_id(db: AsyncSession) -> str:
    row = await db.scalar(select(RemnawaveSettings).where(RemnawaveSettings.id == 1))
    return row.subscription_page_id if row and row.subscription_page_id else DEFAULT_SUBSCRIPTION_PAGE_ID


def page_summary(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    page_id = payload.get("uuid")
    name = payload.get("name")
    view_position = payload.get("viewPosition")
    if not isinstance(page_id, str) or not isinstance(name, str) or not isinstance(view_position, int):
        return None
    return {"uuid": page_id, "name": name, "view_position": view_position}
