from datetime import datetime, timezone

from sqlalchemy import Integer, and_, column, exists, func, or_, select, values
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Plan, PlanPeriod, User

_RENEWAL_PERIOD_BATCH_SIZE = 500


def period_for_remaining_days(periods: list[PlanPeriod], remaining_days: float) -> PlanPeriod | None:
    if not periods:
        return None
    ordered = sorted(periods, key=lambda p: (p.duration_days, p.price, p.id))
    covering = next((p for p in ordered if p.duration_days >= remaining_days), None)
    if covering is not None:
        return covering
    longest = ordered[-1].duration_days
    return next(p for p in ordered if p.duration_days == longest)


def remaining_subscription_days(user: User, now: datetime | None = None) -> float:
    if user.subscription_expires_at is None:
        return 0.0
    now = now or datetime.now(timezone.utc)
    return max((user.subscription_expires_at - now).total_seconds() / 86400, 0.0)


async def current_plan(db: AsyncSession, user: User) -> Plan | None:
    if not user.current_plan_name:
        return None
    return await db.scalar(select(Plan).where(Plan.name == user.current_plan_name).order_by(Plan.id).limit(1))


async def resolve_renewal_period(
    db: AsyncSession, user: User, plan: Plan | None, *, now: datetime | None = None
) -> PlanPeriod | None:
    if plan is None or plan.plan_type != "periodic":
        return None
    periods = list((await db.scalars(select(PlanPeriod).where(PlanPeriod.plan_id == plan.id))).all())
    by_id = {period.id: period for period in periods}
    if user.current_plan_period_id in by_id:
        paid_period_id = None
    else:
        paid_period_id = None
        if periods:
            paid_period_id = await db.scalar(
                select(Payment.plan_period_id)
                .where(
                    Payment.user_id == user.id,
                    Payment.plan_id == plan.id,
                    Payment.payment_type == "subscription",
                    Payment.status == "completed",
                    Payment.plan_period_id.isnot(None),
                )
                .order_by(Payment.completed_at.desc())
                .limit(1)
            )

    return _resolve_period_from_loaded_data(
        user, plan, periods, paid_period_id, now or datetime.now(timezone.utc)
    )


async def assign_missing_renewal_periods(db: AsyncSession) -> int:
    stored_matches_plan = exists().where(
        PlanPeriod.id == User.current_plan_period_id,
        PlanPeriod.plan_id == Plan.id,
        Plan.name == User.current_plan_name,
    )
    high_water_id = await db.scalar(select(func.max(User.id)))
    if high_water_id is None:
        return 0

    changed = 0
    last_user_id = 0
    while last_user_id < high_water_id:
        users = (await db.scalars(
            select(User).where(
                User.id > last_user_id,
                User.id <= high_water_id,
                User.subscription_status == "active",
                User.current_plan_name.isnot(None),
                or_(User.current_plan_period_id.is_(None), ~stored_matches_plan),
            ).order_by(User.id).limit(_RENEWAL_PERIOD_BATCH_SIZE)
        )).all()
        if not users:
            break
        last_user_id = users[-1].id

        plans_by_name = await _load_canonical_plans(db, {user.current_plan_name for user in users})
        periodic_plans = {
            plan.id: plan for plan in plans_by_name.values() if plan.plan_type == "periodic"
        }
        periods_by_plan = await _load_periods(db, set(periodic_plans))
        paid_period_ids = await _load_latest_paid_period_ids(
            db,
            [
                (user.id, plan.id)
                for user in users
                if (plan := plans_by_name.get(user.current_plan_name)) is not None
                and plan.plan_type == "periodic"
            ],
        )

        page_changed = False
        for user in users:
            plan = plans_by_name.get(user.current_plan_name)
            periods = periods_by_plan.get(plan.id, []) if plan is not None else []
            period = _resolve_period_from_loaded_data(
                user,
                plan,
                periods,
                paid_period_ids.get((user.id, plan.id)) if plan is not None else None,
                datetime.now(timezone.utc),
            )
            period_id = period.id if period is not None else None
            if period_id != user.current_plan_period_id:
                user.current_plan_period_id = period_id
                changed += 1
                page_changed = True
        if page_changed:
            await db.commit()
    return changed


async def _load_canonical_plans(db: AsyncSession, names: set[str]) -> dict[str, Plan]:
    if not names:
        return {}
    rows = (await db.scalars(
        select(Plan).where(Plan.name.in_(names)).order_by(Plan.id)
    )).all()
    plans: dict[str, Plan] = {}
    for plan in rows:
        plans.setdefault(plan.name, plan)
    return plans


async def _load_periods(db: AsyncSession, plan_ids: set[int]) -> dict[int, list[PlanPeriod]]:
    if not plan_ids:
        return {}
    rows = (await db.scalars(
        select(PlanPeriod).where(PlanPeriod.plan_id.in_(plan_ids))
        .order_by(PlanPeriod.duration_days, PlanPeriod.price, PlanPeriod.id)
    )).all()
    periods: dict[int, list[PlanPeriod]] = {}
    for period in rows:
        periods.setdefault(period.plan_id, []).append(period)
    return periods


async def _load_latest_paid_period_ids(
    db: AsyncSession, user_plan_pairs: list[tuple[int, int]]
) -> dict[tuple[int, int], int]:
    if not user_plan_pairs:
        return {}

    candidate_plans = values(
        column("user_id", Integer), column("plan_id", Integer), name="candidate_plans"
    ).data(user_plan_pairs)
    ranked_payments = (
        select(
            Payment.user_id.label("user_id"),
            Payment.plan_id.label("plan_id"),
            Payment.plan_period_id.label("plan_period_id"),
            func.row_number().over(
                partition_by=(Payment.user_id, Payment.plan_id),
                order_by=Payment.completed_at.desc(),
            ).label("position"),
        )
        .join(
            candidate_plans,
            and_(
                Payment.user_id == candidate_plans.c.user_id,
                Payment.plan_id == candidate_plans.c.plan_id,
            ),
        )
        .where(
            Payment.payment_type == "subscription",
            Payment.status == "completed",
            Payment.plan_period_id.isnot(None),
        )
        .subquery()
    )
    rows = (await db.execute(
        select(ranked_payments.c.user_id, ranked_payments.c.plan_id, ranked_payments.c.plan_period_id)
        .where(ranked_payments.c.position == 1)
    )).all()
    return {(user_id, plan_id): period_id for user_id, plan_id, period_id in rows}


def _resolve_period_from_loaded_data(
    user: User,
    plan: Plan | None,
    periods: list[PlanPeriod],
    paid_period_id: int | None,
    now: datetime,
) -> PlanPeriod | None:
    if plan is None or plan.plan_type != "periodic":
        return None
    if not periods:
        return None
    by_id = {period.id: period for period in periods}
    if user.current_plan_period_id in by_id:
        return by_id[user.current_plan_period_id]
    if paid_period_id in by_id:
        return by_id[paid_period_id]
    return period_for_remaining_days(periods, remaining_subscription_days(user, now))
