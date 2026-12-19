"""High-level synchronization between ordered terms, holds and panel delivery."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import panel_delivery
from app.services.subscription_segments import (
    GIFT_HOLD_PAUSED,
    accessible_remaining_seconds,
    hold_status_from_segments,
    settle_recipients_for_buyer,
    settle_user_term,
)

logger = logging.getLogger(__name__)


def _state(view: dict) -> dict:
    return {
        "accessible": view.get("accessible"),
        "hold_status": view.get("hold_status"),
        "expires_at": view.get("expires_at"),
        "status": view.get("status"),
        "frozen_at": view.get("frozen_at"),
    }


async def _recipient_states(db: AsyncSession, recipient_ids: set[int]) -> dict[int, dict]:
    if not recipient_ids:
        return {}
    users = (await db.scalars(select(User).where(User.id.in_(recipient_ids)).order_by(User.id)
                              .execution_options(populate_existing=True))).all()
    return {
        user.id: {
            "expires_at": user.subscription_expires_at,
            "status": user.subscription_status,
            "frozen_at": user.subscription_frozen_at,
        }
        for user in users
    }


async def prepare_buyer_hold_transition(
    db: AsyncSession, buyer_id: int, now: datetime | None = None,
) -> dict:
    """Settle elapsed time under the old hold set before a balance/evidence change."""
    now = now or datetime.now(timezone.utc)
    try:
        outcomes = await settle_recipients_for_buyer(db, buyer_id, now, settle_elapsed=True)
    except ValueError as exc:
        logger.warning("Recipient hold preparation deferred for buyer %s: %s", buyer_id, exc)
        return {"now": now, "states": {}, "settled": False}
    recipient_ids = set(outcomes)
    states = await _recipient_states(db, recipient_ids)
    for user_id, (accessible, hold_status, _held) in outcomes.items():
        if user_id in states:
            states[user_id]["accessible"] = accessible
            states[user_id]["hold_status"] = hold_status
    return {"now": now, "states": states, "settled": True}


async def finish_buyer_hold_transition(
    db: AsyncSession, buyer_id: int, before: dict | None, *, now: datetime | None = None,
) -> list[int]:
    """Re-settle affected recipients under the new hold set and stage panel updates."""
    now = now or (before or {}).get("now") or datetime.now(timezone.utc)
    try:
        outcomes = await settle_recipients_for_buyer(db, buyer_id, now, settle_elapsed=True)
    except ValueError as exc:
        logger.warning("Recipient hold synchronization deferred for buyer %s: %s", buyer_id, exc)
        return []
    intent_ids: list[int] = []
    previous = (before or {}).get("states", {})
    for user_id, (accessible, hold_status, _held) in outcomes.items():
        old = previous.get(user_id, {})
        user = await db.scalar(select(User).where(User.id == user_id)
                               .execution_options(populate_existing=True))
        if user is None:
            continue
        if (old.get("expires_at") == user.subscription_expires_at
                and old.get("status") == user.subscription_status
                and old.get("accessible") == accessible
                and old.get("hold_status") == hold_status):
            continue
        intent_id = await stage_user_panel_refresh(db, user, now=now)
        if intent_id is not None:
            intent_ids.append(intent_id)
    return intent_ids


async def sync_buyer_sides(
    db: AsyncSession, buyer_id: int, apply_change, *, now: datetime | None = None,
) -> list[int]:
    """Run a balance/evidence mutation between old-hold and new-hold settlement."""
    now = now or datetime.now(timezone.utc)
    before = await prepare_buyer_hold_transition(db, buyer_id, now)
    result = apply_change()
    if result is not None and hasattr(result, "__await__"):
        result = await result
    intent_ids = await finish_buyer_hold_transition(db, buyer_id, before, now=now)
    return intent_ids


async def stage_user_panel_refresh(
    db: AsyncSession, user: User, *, now: datetime | None = None,
    payment=None, baseline: dict | None = None,
    clear_non_permanent_overrides: bool = False,
) -> int | None:
    """Stage a full desired panel push from the user's current local state."""
    from app.services.renewal_period import current_plan
    from app.services.subscription_provisioning import snapshot_user_entitlement
    from app.services.user.provisioning import prepare_remnawave_push

    now = now or datetime.now(timezone.utc)
    plan = await current_plan(db, user) if user.current_plan_name else None
    if user.remnawave_numeric_id is None and plan is None and user.subscription_expires_at is None:
        return None
    expire_at = user.subscription_expires_at or now
    if user.current_plan_name is None and user.subscription_expires_at is None and user.remnawave_numeric_id is None:
        return None
    push = await prepare_remnawave_push(
        db, user, expire_at,
        traffic_limit_bytes=plan.traffic_limit_bytes if plan is not None else None,
        plan=plan,
        clear_non_permanent_overrides=clear_non_permanent_overrides,
    )
    snapshot = panel_delivery.serialize_push(push)
    entitlement = snapshot_user_entitlement(user)
    intent = await panel_delivery.stage_panel_delivery(
        db, user, snapshot, entitlement=entitlement, baseline=baseline, payment=payment,
    )
    return intent.id


async def dispatch_panel_intents(db: AsyncSession, intent_ids: list[int]) -> None:
    """Best-effort immediate delivery after the caller committed its transaction."""
    unique_ids = list(dict.fromkeys(intent_ids))
    if not unique_ids:
        return
    factory = panel_delivery._session_factory_for(db)
    for intent_id in unique_ids:
        try:
            outcome = await panel_delivery.dispatch_panel_delivery(
                intent_id, session_factory=factory, wait=False,
            )
            if outcome.status == "reconciliation_required":
                logger.error("Subscription delivery %s requires reconciliation", intent_id)
        except Exception as exc:
            logger.warning("Subscription delivery %s deferred: %s", intent_id, exc)


async def stage_panel_update(
    db: AsyncSession, user: User, kwargs: dict, *, payment=None,
) -> int | None:
    from app.services.subscription_provisioning import snapshot_user_entitlement

    if user.remnawave_numeric_id is None and "remnawave_id" not in kwargs:
        return None
    snapshot = panel_delivery.serialize_panel_update(kwargs)
    intent = await panel_delivery.stage_panel_delivery(
        db, user, snapshot, entitlement=snapshot_user_entitlement(user), payment=payment,
    )
    return intent.id


async def stage_push_for_user(
    db: AsyncSession, user: User, push, *, payment=None, baseline=None,
    require_panel_success: bool = False,
) -> int:
    from app.services.subscription_provisioning import snapshot_user_entitlement

    snapshot = panel_delivery.serialize_push(push, require_panel_success=require_panel_success)
    intent = await panel_delivery.stage_panel_delivery(
        db, user, snapshot, entitlement=snapshot_user_entitlement(user),
        baseline=baseline, payment=payment,
    )
    return intent.id


async def mutate_user_balance(
    db: AsyncSession, user: User, *, delta=None, set_value=None,
    now: datetime | None = None,
) -> list[int]:
    """Change a locked user's RUB balance and synchronize recipient gift holds."""
    from decimal import Decimal
    from app.services.subscription_segments import lock_accounting

    await lock_accounting(db)
    now = now or datetime.now(timezone.utc)
    before = await prepare_buyer_hold_transition(db, user.id, now)
    if set_value is not None:
        user.balance = Decimal(str(set_value))
    else:
        user.balance = Decimal(user.balance) + Decimal(str(delta or 0))
    await db.flush()
    intent_ids = await finish_buyer_hold_transition(db, user.id, before, now=now)
    return intent_ids


async def build_restore_baseline(db: AsyncSession, user: User, *, balance_override=None) -> dict:
    from app.services.subscription_provisioning import snapshot_user_entitlement
    from app.services.subscription_segments import snapshot_segments_raw

    baseline = snapshot_user_entitlement(user)
    baseline["_restore_on_failure"] = True
    baseline["_balance"] = str(balance_override if balance_override is not None else user.balance)
    baseline["_segments"] = await snapshot_segments_raw(db, user.id)
    return baseline


async def settle_user_hold_status(db: AsyncSession, user: User) -> str | None:
    from app.services.subscription_segments import gift_hold_status_for_user
    return await gift_hold_status_for_user(db, user)
