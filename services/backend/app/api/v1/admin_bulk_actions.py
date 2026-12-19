from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, AdminAuth, resolve_session_user
from app.models import BulkActionJob
from app.services import bulk_actions
from app.services.user_filter import STATUSES

router = APIRouter(prefix="/admin/bulk-actions", tags=["admin-bulk-actions"])


class BulkActionFilter(BaseModel):
    plan_ids: list[int] = []
    privilege_ids: list[int] = []
    campaign_ids: list[int] = []
    statuses: list[str] = []

    def as_dict(self) -> dict:
        return {
            "plan_ids": self.plan_ids or None,
            "privilege_ids": self.privilege_ids or None,
            "campaign_ids": self.campaign_ids or None,
            "statuses": self.statuses or None,
        }


class BulkActionSpec(BaseModel):
    type: str
    params: dict = {}


class BulkActionPreviewResponse(BaseModel):
    matched_count: int


class BulkActionApplyRequest(BaseModel):
    filter: BulkActionFilter
    action: BulkActionSpec


class BulkActionJobOut(BaseModel):
    id: int
    status: str
    matched_count: int
    succeeded_count: int
    failed_count: int
    errors: list[dict]
    created_at: datetime
    completed_at: datetime | None


def _validate_filter(body: BulkActionFilter) -> None:
    for s in body.statuses:
        if s not in STATUSES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown status {s!r} — must be one of {STATUSES}")


def _to_job_out(job: BulkActionJob) -> BulkActionJobOut:
    return BulkActionJobOut(
        id=job.id, status=job.status, matched_count=job.matched_count,
        succeeded_count=job.succeeded_count, failed_count=job.failed_count,
        errors=job.errors or [], created_at=job.created_at, completed_at=job.completed_at,
    )


@router.post("/preview", response_model=BulkActionPreviewResponse, dependencies=[AdminAuth])
async def preview_bulk_action(body: BulkActionFilter, db: AsyncSession = DB):
    _validate_filter(body)
    matched = await bulk_actions.count_matched_users(db, body.as_dict())
    return BulkActionPreviewResponse(matched_count=matched)


@router.post("/apply", response_model=BulkActionJobOut, status_code=status.HTTP_201_CREATED, dependencies=[AdminAuth])
async def apply_bulk_action(
    body: BulkActionApplyRequest, background_tasks: BackgroundTasks,
    db: AsyncSession = DB, session: dict = AdminAuth,
):
    _validate_filter(body.filter)
    if body.action.type not in bulk_actions.ACTION_TYPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"Unknown action type {body.action.type!r} — must be one of {bulk_actions.ACTION_TYPES}"
        )

    actor = await resolve_session_user(db, session)
    job = BulkActionJob(
        filter=body.filter.as_dict(),
        action={"type": body.action.type, "params": body.action.params},
        actor_user_id=actor.id if actor is not None else None,
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    background_tasks.add_task(bulk_actions.run_bulk_action, job.id)
    return _to_job_out(job)


@router.get("/{job_id}", response_model=BulkActionJobOut, dependencies=[AdminAuth])
async def get_bulk_action_job(job_id: int, db: AsyncSession = DB):
    job = await db.get(BulkActionJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulk action job not found")
    return _to_job_out(job)
