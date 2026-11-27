from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MigrationItem, MigrationSession

_REOPENABLE_SKIP_CODE = "renewal_period_unresolved"


@dataclass
class RepairClassification:
    bucket_a_ids: list[int] = field(default_factory=list)
    bucket_b_ids: list[int] = field(default_factory=list)
    bucket_c_ids: list[int] = field(default_factory=list)
    bucket_d_ids: list[int] = field(default_factory=list)
    other_ids: list[int] = field(default_factory=list)

    @property
    def reopen_ids(self) -> list[int]:
        return [*self.bucket_a_ids, *self.bucket_b_ids]

    def to_summary(self) -> dict:
        return {
            "bucket_a_reapply_source_priority": len(self.bucket_a_ids),
            "bucket_b_reopen_renewal_period_unresolved_skips": len(self.bucket_b_ids),
            "bucket_c_excluded_untouched": len(self.bucket_c_ids),
            "bucket_d_genuine_conflicts_untouched": len(self.bucket_d_ids),
            "other_untouched": len(self.other_ids),
            "total_will_reopen": len(self.reopen_ids),
        }


async def classify_session_for_repair(db: AsyncSession, session: MigrationSession) -> RepairClassification:
    result = await db.execute(select(MigrationItem).where(MigrationItem.session_id == session.id))
    items = result.scalars().all()

    classification = RepairClassification()
    for item in items:
        if item.status in ("successful", "merged"):
            classification.bucket_a_ids.append(item.id)
        elif item.status == "skipped" and (item.conflict_resolution or {}).get("code") == _REOPENABLE_SKIP_CODE:
            classification.bucket_b_ids.append(item.id)
        elif item.status == "excluded":
            classification.bucket_c_ids.append(item.id)
        elif item.status == "conflict":
            classification.bucket_d_ids.append(item.id)
        else:
            classification.other_ids.append(item.id)
    return classification


async def apply_repair(db: AsyncSession, session: MigrationSession) -> RepairClassification:
    classification = await classify_session_for_repair(db, session)
    if not classification.reopen_ids:
        return classification

    result = await db.execute(select(MigrationItem).where(MigrationItem.id.in_(classification.reopen_ids)))
    for item in result.scalars().all():
        item.status = "pending"
        item.error_code = None
        item.completed_at = None
        item.started_at = None
        item.conflict_resolution = None
        item.warning_codes = []
    await db.commit()
    return classification


async def reopen_items(db: AsyncSession, session: MigrationSession, item_ids: list[int]) -> int:
    if not item_ids:
        return 0
    result = await db.execute(
        select(MigrationItem).where(
            MigrationItem.session_id == session.id,
            MigrationItem.id.in_(item_ids),
            MigrationItem.status.in_(("successful", "merged", "conflict")),
        )
    )
    items = result.scalars().all()
    for item in items:
        item.status = "pending"
        item.error_code = None
        item.completed_at = None
        item.started_at = None
        item.conflict_resolution = None
        item.warning_codes = []
    await db.commit()
    return len(items)
