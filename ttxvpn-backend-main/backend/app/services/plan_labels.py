from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Plan, User
from app.services.renewal_period import current_plan

SUPPORTED_LANGUAGES = ("ru", "en")
DEFAULT_LANGUAGE = "ru"


def resolve_language(lang: str | None, user: User | None) -> str:
    if lang in SUPPORTED_LANGUAGES:
        return lang
    if user is not None and user.language_code in SUPPORTED_LANGUAGES:
        return user.language_code
    return DEFAULT_LANGUAGE


def _first_nonblank(*values: str | None) -> str | None:
    for value in values:
        if value is not None and value.strip():
            return value
    return None


def localized_plan_name(plan: Plan, lang: str) -> str:
    localized = (plan.name_ru, plan.name_en) if lang == "ru" else (plan.name_en, plan.name_ru)
    return _first_nonblank(*localized) or plan.name


def localized_plan_description(plan: Plan, lang: str) -> str | None:
    localized = (plan.description_ru, plan.description_en) if lang == "ru" else (plan.description_en, plan.description_ru)
    return _first_nonblank(*localized, plan.description)


def plan_key_from_names(name_en: str | None, name_ru: str | None) -> str:
    value = _first_nonblank(name_en, name_ru)
    return value.strip() if value else ""


async def current_plan_display_name(db: AsyncSession, user: User, lang: str) -> str | None:
    plan = await current_plan(db, user)
    return localized_plan_name(plan, lang) if plan is not None else None
