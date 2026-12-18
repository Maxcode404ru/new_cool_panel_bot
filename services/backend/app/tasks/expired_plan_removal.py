import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionFactory
from app.models import SubscriptionProvisioning, SubscriptionSegment, User
from app.services import remnawave, traffic_reset
from app.services.plan_retention import PLAN_RETENTION
from app.services.renewal_period import current_plan
from app.services.user.identity import compute_remnawave_fields

logger = logging.getLogger(__name__)

EXPIRED_PLAN_RETENTION = PLAN_RETENTION

_PANEL_REMOVE = "remove"
_PANEL_SKIP = "skip"
_PANEL_DEFER = "defer"
_PANEL_MISSING = "missing"
_PANEL_UNAVAILABLE = "unavailable"
_PANEL_RESTORE = "restore"

_RESTORE_ATTEMPTS = 3
_RESTORE_RETRY_DELAYS = (0.5, 1.0)


def _plan_long_expired(user: User, now: datetime) -> bool:
    return (
        user.subscription_expires_at is not None
        and user.subscription_expires_at <= now - PLAN_RETENTION
    )


def _plan_state(user: User) -> tuple:
    return (
        user.current_plan_name,
        user.subscription_expires_at,
        user.subscription_status,
        user.is_banned,
        user.subscription_frozen_at,
        user.remnawave_numeric_id,
        user.subscription_state_locked,
        user.remnawave_restore_pending,
        user.subscription_segments_accounted_at,
        user.device_addon_count,
        user.device_addon_expires_at,
    )


def _panel_expiry(panel_user: dict) -> datetime | None:
    raw = panel_user.get("expireAt")
    if not raw:
        return None
    try:
        value = remnawave.parse_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


async def _panel_decision(user: User, now: datetime) -> tuple[str, dict | None]:
    local_live = user.subscription_expires_at is not None and user.subscription_expires_at > now
    restore_allowed = not user.is_banned and user.subscription_frozen_at is None
    if (
        user.remnawave_restore_pending
        and user.remnawave_numeric_id
        and local_live
        and restore_allowed
    ):
        return _PANEL_RESTORE, None
    locked_local = user.subscription_state_locked
    if not user.remnawave_numeric_id:
        return (_PANEL_REMOVE if _plan_long_expired(user, now) else _PANEL_SKIP), None
    if locked_local and not local_live:
        return (_PANEL_REMOVE if _plan_long_expired(user, now) else _PANEL_SKIP), None

    try:
        panel_user = await remnawave.get_user_by_id(user.remnawave_numeric_id)
    except remnawave.RemnawaveNotFound:
        return (_PANEL_MISSING if _plan_long_expired(user, now) else _PANEL_SKIP), None
    except remnawave.RemnawaveUnavailable as exc:
        logger.error(
            "Expired plan removal stopped for this run: cannot read Remnawave expiries: %s",
            exc,
        )
        return _PANEL_UNAVAILABLE, None
    except remnawave.RemnawaveError as exc:
        logger.warning(
            "Expired plan removal deferred for user %s: cannot read the Remnawave expiry: %s",
            user.id, exc,
        )
        return _PANEL_DEFER, None
    except Exception as exc:
        logger.warning(
            "Expired plan removal deferred for user %s: unexpected Remnawave expiry error: %s",
            user.id, exc,
        )
        return _PANEL_DEFER, None

    panel_disabled = str(panel_user.get("status") or "").upper() == "DISABLED"
    if locked_local:
        decision = _PANEL_RESTORE if panel_disabled and restore_allowed else _PANEL_SKIP
        return decision, panel_user

    panel_expires_at = _panel_expiry(panel_user)
    if panel_expires_at is None:
        logger.warning(
            "Remnawave profile %s has no readable expireAt; removal deferred for user %s",
            user.remnawave_numeric_id, user.id,
        )
        return _PANEL_DEFER, None
    if panel_expires_at > now - PLAN_RETENTION:
        if panel_disabled and local_live and restore_allowed:
            return _PANEL_RESTORE, panel_user
        return _PANEL_SKIP, panel_user
    return _PANEL_REMOVE, panel_user


async def _lock_user(db: AsyncSession, user_id: int) -> User | None:
    return await db.scalar(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )


async def _reload_if_unchanged(db: AsyncSession, user_id: int, snapshot: tuple) -> User | None:
    user = await _lock_user(db, user_id)
    if user is None or _plan_state(user) != snapshot:
        await db.commit()
        return None
    return user


async def _reload_changed_state(
    db: AsyncSession, user_id: int, now: datetime
) -> tuple[User | None, datetime | None]:
    user = await _lock_user(db, user_id)
    if user is None or user.current_plan_name is None:
        await db.commit()
        return None, None
    if user.subscription_expires_at is not None and user.subscription_expires_at > now:
        user.remnawave_restore_pending = True
        await db.commit()
        return user, user.subscription_expires_at
    if user.subscription_frozen_at is not None or user.subscription_state_locked:
        await db.commit()
        return None, None
    return user, None


async def _adopt_panel_expiry(
    db: AsyncSession, user_id: int, now: datetime, expires_at: datetime
) -> datetime:
    from app.services.subscription_segments import (
        TermSegment, _load_segment_terms, _replace_segment_terms, _scale_segments,
        compute_held_gift_ids, lock_accounting, refresh_user_term_state, settle_user_term,
    )
    from math import ceil
    await lock_accounting(db)
    user = await _lock_user(db, user_id)
    if user is None:
        await db.commit()
        return expires_at
    has_held_gift = False
    try:
        await settle_user_term(db, user_id, now)
        user = await _lock_user(db, user_id)
        seconds = max(ceil((expires_at - now).total_seconds()), 0)
        existing_terms = await _load_segment_terms(db, user_id)
        if existing_terms:
            held = await compute_held_gift_ids(db, {g for s in existing_terms for g in s.gift_ids})
            split = next(
                (index for index, segment in enumerate(existing_terms) if segment.gift_ids & held),
                len(existing_terms),
            )
            accessible = existing_terms[:split]
            preserved = existing_terms[split:]
            accessible_target = max(seconds - sum(segment.seconds for segment in preserved), 0)
            terms = (*_scale_segments(accessible, accessible_target), *preserved)
        else:
            terms = (TermSegment(seconds),) if seconds else ()
            held = frozenset()
        await _replace_segment_terms(db, user_id, terms)
        user.subscription_segments_accounted_at = now
        held = await compute_held_gift_ids(db, {g for s in terms for g in s.gift_ids})
        has_held_gift = any(segment.gift_ids & held for segment in terms)
        await refresh_user_term_state(db, user, terms, held, now)
    except ValueError as exc:
        logger.warning("Could not adapt tracked term for user %s after panel renewal: %s", user_id, exc)
    if not has_held_gift:
        user.subscription_expires_at = expires_at
        if user.subscription_frozen_at is None and not user.subscription_state_locked:
            user.subscription_status = "active" if expires_at > now else "expired"
    effective_expiry = user.subscription_expires_at or expires_at
    user.remnawave_restore_pending = True
    await db.commit()
    return effective_expiry


async def _set_restore_pending(db: AsyncSession, user_id: int, pending: bool) -> None:
    user = await _lock_user(db, user_id)
    if user is not None:
        user.remnawave_restore_pending = pending
    await db.commit()


async def _restore_plan_squads(
    db: AsyncSession,
    user_id: int,
    remnawave_id: int,
    *,
    expire_at: datetime | None = None,
) -> bool:
    user = await db.get(User, user_id, populate_existing=True)
    plan = await current_plan(db, user) if user is not None else None
    if plan is None:
        await _set_restore_pending(db, user_id, False)
        return False
    user.remnawave_restore_pending = True
    await db.commit()
    squads = compute_remnawave_fields(plan, user)["active_internal_squads"]
    effective_expiry = expire_at or user.subscription_expires_at
    panel_status = (
        "DISABLED"
        if (user.is_banned or user.subscription_frozen_at is not None
            or effective_expiry is None or effective_expiry <= datetime.now(timezone.utc))
        else "ACTIVE"
    )
    for attempt in range(_RESTORE_ATTEMPTS):
        try:
            await remnawave.update_user(
                remnawave_id=remnawave_id,
                expire_at=expire_at or user.subscription_expires_at,
                status=panel_status,
                active_internal_squads=squads,
            )
            await _set_restore_pending(db, user_id, False)
            return True
        except remnawave.RemnawaveNotFound:
            await _set_restore_pending(db, user_id, False)
            break
        except remnawave.RemnawaveError as exc:
            if attempt + 1 >= _RESTORE_ATTEMPTS:
                logger.error(
                    "Failed to restore plan squads for user %s after a concurrent renewal: %s",
                    user_id, exc,
                )
                return False
            delay = _RESTORE_RETRY_DELAYS[min(attempt, len(_RESTORE_RETRY_DELAYS) - 1)]
            logger.warning(
                "Restoring plan squads for user %s failed; retrying in %.1fs: %s",
                user_id, delay, exc,
            )
            await asyncio.sleep(delay)
    return False


async def _disable_panel_profile(
    remnawave_id: int,
    now: datetime,
    panel_user: dict,
    *,
    ignore_panel_expiry: bool = False,
) -> dict:
    if not panel_user:
        panel_user = await remnawave.get_user_by_id(remnawave_id)
    panel_status = str(panel_user.get("status") or "").upper()
    squads = remnawave.normalize_squad_uuids(panel_user.get("activeInternalSquads"))
    panel_expires_at = _panel_expiry(panel_user)
    if (
        not ignore_panel_expiry
        and panel_expires_at is not None
        and panel_expires_at > now - PLAN_RETENTION
    ):
        return panel_user

    if panel_status == "DISABLED":
        if not squads:
            return panel_user
        panel_user = await remnawave.update_user(
            remnawave_id=remnawave_id,
            status="DISABLED",
            active_internal_squads=[],
        )
        if panel_user.get("status") == "DISABLED":
            return panel_user
        squads = remnawave.normalize_squad_uuids(panel_user.get("activeInternalSquads"))

    if panel_status == "ACTIVE":
        panel_user = await remnawave.update_user(
            remnawave_id=remnawave_id,
            status="DISABLED",
            active_internal_squads=[],
        )
        if panel_user.get("status") == "DISABLED":
            return panel_user
        squads = remnawave.normalize_squad_uuids(panel_user.get("activeInternalSquads"))

    try:
        panel_user = await remnawave.disable_user(remnawave_id)
    except remnawave.RemnawaveAlreadyDisabled:
        panel_user = await remnawave.get_user_by_id(remnawave_id)
    except (remnawave.RemnawaveUnavailable, remnawave.RemnawaveNotFound):
        raise
    except remnawave.RemnawaveError as exc:
        logger.warning(
            "Dedicated disable failed for Remnawave user %s; using the ACTIVE-to-DISABLED transition: %s",
            remnawave_id, exc,
        )
        panel_user = {}

    if "activeInternalSquads" in panel_user:
        squads = remnawave.normalize_squad_uuids(panel_user.get("activeInternalSquads"))
    if panel_user.get("status") == "DISABLED":
        if squads:
            panel_user = await remnawave.update_user(
                remnawave_id=remnawave_id,
                status="DISABLED",
                active_internal_squads=[],
            )
        return panel_user

    for attempt in range(_RESTORE_ATTEMPTS):
        await remnawave.update_user(
            remnawave_id=remnawave_id,
            status="ACTIVE",
            active_internal_squads=[],
        )
        panel_user = await remnawave.update_user(
            remnawave_id=remnawave_id,
            status="DISABLED",
            active_internal_squads=[],
        )
        if panel_user.get("status") == "DISABLED":
            return panel_user
        if attempt + 1 < _RESTORE_ATTEMPTS:
            await asyncio.sleep(_RESTORE_RETRY_DELAYS[min(attempt, len(_RESTORE_RETRY_DELAYS) - 1)])
    raise remnawave.RemnawaveError(
        f"disable user {remnawave_id} did not produce DISABLED status"
    )


async def remove_long_expired_plans(db: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    local_cutoff = now - PLAN_RETENTION
    candidate_rows = (await db.execute(
        select(
            User.id,
            User.remnawave_numeric_id,
            User.subscription_state_locked,
            User.subscription_expires_at,
        ).where(
            or_(
                User.current_plan_name.isnot(None),
                and_(
                    User.remnawave_numeric_id.isnot(None),
                    User.subscription_expires_at.isnot(None),
                    User.subscription_expires_at <= local_cutoff,
                    User.remnawave_expiry_cleanup_done.is_(False),
                ),
            ),
        ).order_by(User.id)
    )).all()
    await db.commit()
    candidate_rows = sorted(
        candidate_rows,
        key=lambda row: (
            row.remnawave_numeric_id is not None
            and not (
                row.subscription_state_locked
                and row.subscription_expires_at is not None
                and row.subscription_expires_at <= local_cutoff
            ),
            row.id,
        ),
    )

    removed = 0
    from app.services import panel_delivery

    from app.services.subscription_segments import lock_accounting, settle_user_term

    async def _has_preserved_terms(user_id: int, *, commit: bool = True) -> bool:
        if commit:
            await lock_accounting(db)
        current = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                                  .execution_options(populate_existing=True))
        original_state = None
        if current is not None:
            original_state = (
                current.subscription_status, current.subscription_expires_at,
                current.subscription_frozen_seconds, current.subscription_frozen_at,
                current.subscription_state_locked,
            )
        try:
            _, remaining_terms, effective_held = await settle_user_term(db, user_id, now)
            kept = any(segment.gift_ids & effective_held for segment in remaining_terms)
        except ValueError:
            kept = bool(await db.scalar(select(exists().where(
                SubscriptionSegment.user_id == user_id,
                SubscriptionSegment.remaining_seconds > 0,
            ))))
        if not kept and current is not None and original_state is not None:
            refreshed = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                                        .execution_options(populate_existing=True))
            if refreshed is not None:
                (refreshed.subscription_status, refreshed.subscription_expires_at,
                 refreshed.subscription_frozen_seconds, refreshed.subscription_frozen_at,
                 refreshed.subscription_state_locked) = original_state
        if commit:
            await db.commit()
        return kept

    async def _has_active_delivery(user_id: int) -> bool:
        return bool(await db.scalar(select(exists().where(
            SubscriptionProvisioning.user_id == user_id,
            SubscriptionProvisioning.status.in_(("prepared", "dispatching", "reconciliation_required")),
        ))))

    for user_id, _, _, _ in candidate_rows:
        if await _has_preserved_terms(user_id):
            continue
        panel_lock = await panel_delivery.acquire_user_panel_lock(db, user_id, wait=True)
        try:
            if await _has_preserved_terms(user_id) or await _has_active_delivery(user_id):
                await db.commit()
                continue
            await db.commit()
            user = await _lock_user(db, user_id)
            if user is None:
                await db.commit()
                continue
            remnawave_id = user.remnawave_numeric_id
            snapshot = _plan_state(user)
            await db.commit()
            decision, panel_user = await _panel_decision(user, now)
            if decision == _PANEL_UNAVAILABLE:
                break
            if decision in (_PANEL_SKIP, _PANEL_DEFER):
                continue
            if decision == _PANEL_RESTORE:
                logger.warning(
                    "User %s has a live local subscription but a disabled panel profile; retrying restore",
                    user_id,
                )
                await _restore_plan_squads(
                    db, user_id, remnawave_id, expire_at=user.subscription_expires_at,
                )
                continue
            panel_result = None
            if decision == _PANEL_MISSING:
                logger.warning(
                    "Remnawave profile for user %s (id=%s) not found while removing an expired plan; "
                    "clearing local plan state only",
                    user_id, remnawave_id,
                )
            elif remnawave_id:
                try:
                    panel_result = await _disable_panel_profile(
                        remnawave_id,
                        now,
                        panel_user or {},
                        ignore_panel_expiry=bool(
                            user.subscription_state_locked and _plan_long_expired(user, now)
                        ),
                    )
                except remnawave.RemnawaveNotFound:
                    logger.warning(
                        "Remnawave profile for user %s (id=%s) not found while removing an expired plan; "
                        "clearing local plan state only",
                        user_id, remnawave_id,
                    )
                except remnawave.RemnawaveError as exc:
                    logger.error("Expired plan removal failed for user %s, will retry: %s", user_id, exc)
                    continue

            panel_expires_at = _panel_expiry(panel_result) if panel_result is not None else None
            if panel_expires_at is not None and panel_expires_at > now - PLAN_RETENTION:
                logger.warning(
                    "User %s renewed on the panel while the expired plan was being removed; restoring the profile",
                    user_id,
                )
                effective_expiry = await _adopt_panel_expiry(db, user_id, now, panel_expires_at)
                await _restore_plan_squads(
                    db, user_id, remnawave_id, expire_at=effective_expiry,
                )
                continue

            # Accounting paths take the accounting lock before user rows, so
            # the final reload must take it first as well to avoid deadlocks.
            await lock_accounting(db)
            user = await _reload_if_unchanged(db, user_id, snapshot)
            if user is None:
                await lock_accounting(db)
                user, live_expiry = await _reload_changed_state(db, user_id, now)
                if user is None:
                    continue
                if live_expiry is not None:
                    logger.warning(
                        "User %s renewed or received a live plan while the expired plan was being removed",
                        user_id,
                    )
                    await db.commit()
                    if remnawave_id:
                        await _restore_plan_squads(
                            db, user_id, remnawave_id, expire_at=live_expiry,
                        )
                    continue
                if await _has_preserved_terms(user_id, commit=False):
                    await db.commit()
                    continue
                logger.warning(
                    "User %s changed without a live subscription during expired plan removal; clearing the plan",
                    user_id,
                )
            else:
                if await _has_preserved_terms(user_id, commit=False):
                    await db.commit()
                    continue
            from app.services.subscription_segments import clear_user_segments
            user = await _lock_user(db, user_id)
            if user is None:
                await db.commit()
                continue
            await clear_user_segments(db, user, now)
            had_plan = user.current_plan_name is not None
            user.current_plan_name = None
            user.current_plan_period_id = None
            if had_plan:
                user.subscription_status = "expired"
            else:
                user.subscription_status = "inactive"
                user.subscription_expires_at = None
            user.remnawave_restore_pending = False
            user.remnawave_expiry_cleanup_done = True
            user.device_addon_count = 0
            user.device_addon_expires_at = None
            user.device_addon_pending_count = None
            traffic_reset.clear_traffic_reset_anchor(user)
            await db.commit()
            removed += 1
        finally:
            await panel_delivery.release_user_panel_lock(panel_lock, user_id)
    return removed


async def run_expired_plan_removal() -> None:
    async with AsyncSessionFactory() as db:
        removed = await remove_long_expired_plans(db)
    if removed:
        logger.info("Expired plan removal: cleared the plan of %d user(s) expired for 30+ days", removed)
