from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.schemas.user import UserRead
from app.services import traffic_reset
from app.services.plan_labels import current_plan_display_name, resolve_language
from app.services.renewal_period import current_plan


async def bot_user_read(db: AsyncSession, user: User) -> UserRead:
    user_read = UserRead.model_validate(user)
    from app.services.subscription_segments import gift_hold_status_for_user
    user_read.gift_hold_status = await gift_hold_status_for_user(db, user)
    user_read.current_plan_display_name = await current_plan_display_name(db, user, resolve_language(None, user))
    plan = await current_plan(db, user)
    user_read.traffic_reset_mode = plan.traffic_reset_mode if plan is not None else None
    user_read.traffic_reset_at = traffic_reset.next_traffic_reset_at(user, plan)
    return user_read
