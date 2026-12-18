from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminInformationVisibility


@dataclass(frozen=True)
class InformationVisibilitySnapshot:
    news: bool
    faq: bool
    documents: bool


DEFAULT_VISIBILITY = InformationVisibilitySnapshot(news=True, faq=True, documents=True)


async def get_information_visibility(db: AsyncSession) -> InformationVisibilitySnapshot:
    row = await db.get(AdminInformationVisibility, 1)
    if row is None:
        return DEFAULT_VISIBILITY
    return InformationVisibilitySnapshot(news=row.news, faq=row.faq, documents=row.documents)
