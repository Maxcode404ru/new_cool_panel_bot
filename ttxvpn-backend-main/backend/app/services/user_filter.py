from sqlalchemy import Select, and_, or_, select

from app.models import Plan, User

STATUSES = ("active", "expired", "no_subscription", "trial")


def build_user_filter(
    *,
    plan_ids: list[int] | None = None,
    privilege_ids: list[int] | None = None,
    campaign_ids: list[int] | None = None,
    statuses: list[str] | None = None,
) -> Select:
    query = select(User)
    conditions = []

    if plan_ids:
        plan_names = select(Plan.name).where(Plan.id.in_(plan_ids))
        conditions.append(User.current_plan_name.in_(plan_names))

    if privilege_ids:
        conditions.append(User.privilege_id.in_(privilege_ids))

    if campaign_ids:
        conditions.append(User.campaign_id.in_(campaign_ids))

    if statuses:
        trial_plan_names = select(Plan.name).where(Plan.plan_type == "trial")
        status_conditions = []
        for status_value in statuses:
            if status_value == "active":
                status_conditions.append(
                    and_(User.subscription_status == "active", User.current_plan_name.notin_(trial_plan_names))
                )
            elif status_value == "trial":
                status_conditions.append(
                    and_(User.subscription_status == "active", User.current_plan_name.in_(trial_plan_names))
                )
            elif status_value == "expired":
                status_conditions.append(User.subscription_status == "expired")
            elif status_value == "no_subscription":
                status_conditions.append(User.current_plan_name.is_(None))
        if status_conditions:
            conditions.append(or_(*status_conditions))

    if conditions:
        query = query.where(and_(*conditions))
    return query
