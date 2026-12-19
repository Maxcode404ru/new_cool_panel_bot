"""Remnawave profile snapshots, initial disabled profiles and restore helpers."""

from __future__ import annotations

import copy
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import remnawave
from app.services.user.identity import (
    build_remnawave_username,
    compute_effective_traffic_limit_bytes,
    compute_remnawave_fields,
    fallback_identity_email,
)

logger = logging.getLogger(__name__)

# A planless profile stays DISABLED until a tariff is purchased. Remnawave
# requires expireAt on creation, so use a stable far-future value without
# presenting a paid expiry to the cabinet (local state stays inactive/null).
NO_PLAN_PROFILE_EXPIRE_AT = datetime(2099, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

_SNAPSHOT_DATETIME_KEYS = ("expire_at", "created_at")
_VALID_PROFILE_STATUSES = frozenset({"ACTIVE", "DISABLED", "LIMITED", "EXPIRED"})
_OPEN_INTENT_STATUSES = ("prepared", "dispatching", "reconciliation_required")


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = remnawave.parse_datetime(value)
        except (TypeError, ValueError):
            return None
    else:
        return None
    if parsed is not None and parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _iso_datetime(value: Any) -> str | None:
    parsed = _parse_datetime(value)
    return parsed.isoformat() if parsed is not None else None


def _squad_uuids(value: Any) -> list[str] | None:
    if value is None:
        return None
    return sorted(remnawave.normalize_squad_uuids(value))


def merge_profile_snapshot(previous: dict | None, raw: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe snapshot of the profile fields needed for recreation."""
    snapshot: dict[str, Any] = copy.deepcopy(previous) if isinstance(previous, dict) else {}
    mapping = {
        "username": "username",
        "telegramId": "telegram_id",
        "email": "email",
        "status": "status",
        "shortUuid": "short_uuid",
        "vlessUuid": "vless_uuid",
        "trojanPassword": "trojan_password",
        "ssPassword": "ss_password",
        "trafficLimitBytes": "traffic_limit_bytes",
        "trafficLimitStrategy": "traffic_limit_strategy",
        "hwidDeviceLimit": "hwid_device_limit",
        "description": "description",
        "tag": "tag",
    }
    for source, target in mapping.items():
        if source in raw:
            value = raw.get(source)
            if target == "status" and isinstance(value, str):
                value = value.upper()
            snapshot[target] = value
    if "activeInternalSquads" in raw:
        squads = _squad_uuids(raw.get("activeInternalSquads"))
        if squads is not None:
            snapshot["active_internal_squads"] = squads
    for source, target in (("expireAt", "expire_at"), ("createdAt", "created_at")):
        if source in raw:
            snapshot[target] = _iso_datetime(raw.get(source)) or raw.get(source)
    if "subscriptionUrl" in raw:
        snapshot["subscription_url"] = raw.get("subscriptionUrl")
    return snapshot


def apply_profile_identity(user: User, raw: dict[str, Any]) -> bool:
    """Update local Remnawave identity and the restorable profile snapshot."""
    from app.services.remnawave_profile_cleanup import valid_profile_id

    raw_id = valid_profile_id(raw.get("id"))
    if raw_id is None:
        return False
    changed = False
    if user.remnawave_numeric_id != raw_id:
        user.remnawave_numeric_id = raw_id
        changed = True
    username = raw.get("username")
    if (
        isinstance(username, str) and username
        and user.remnawave_username is None
        and user.id is not None and username == build_remnawave_username(user)
    ):
        user.remnawave_username = username
        changed = True
    if raw.get("shortUuid") is not None and user.remnawave_short_uuid != raw["shortUuid"]:
        user.remnawave_short_uuid = raw["shortUuid"]
        changed = True
    if "subscriptionUrl" in raw and user.subscription_url != raw.get("subscriptionUrl"):
        user.subscription_url = raw.get("subscriptionUrl")
        changed = True
    snapshot = merge_profile_snapshot(user.remnawave_profile_snapshot, raw)
    if snapshot != (user.remnawave_profile_snapshot or {}):
        user.remnawave_profile_snapshot = snapshot
        changed = True
    return changed


def _snapshot_value(snapshot: dict[str, Any], key: str, fallback: Any) -> Any:
    return snapshot[key] if key in snapshot else fallback


async def _contact_email(db: AsyncSession, user: User, snapshot: dict[str, Any]) -> tuple[str | None, int | None]:
    telegram_id = _snapshot_value(snapshot, "telegram_id", user.telegram_id)
    email = _snapshot_value(snapshot, "email", None)
    if email is None and telegram_id is None:
        from app.services.user.accounts import get_preferred_email

        email, _ = await get_preferred_email(db, user)
        if email is None:
            email = fallback_identity_email(user)
    return email, telegram_id


async def _expected_contact(
    db: AsyncSession, user: User, snapshot: dict[str, Any],
) -> tuple[int | None, set[str]]:
    telegram_id = user.telegram_id
    if telegram_id is None:
        snapshot_telegram = snapshot.get("telegram_id")
        if isinstance(snapshot_telegram, int):
            telegram_id = snapshot_telegram
    emails: set[str] = set()
    snapshot_email = snapshot.get("email")
    if isinstance(snapshot_email, str) and snapshot_email.strip():
        emails.add(snapshot_email.strip().lower())
    if user.id is not None and user.telegram_id is None:
        from app.services.user.accounts import get_preferred_email

        preferred, _ = await get_preferred_email(db, user)
        if preferred:
            emails.add(preferred.strip().lower())
        emails.add(fallback_identity_email(user).lower())
    return telegram_id, emails


def profile_matches_contact(
    raw: dict[str, Any],
    *,
    telegram_id: int | None,
    emails: set[str] | frozenset[str] | tuple[str, ...],
    username: str | None = None,
) -> bool:
    """Strictly verify that a panel profile carries this user's contact identity."""
    if username is not None and raw.get("username") not in (None, username):
        return False
    raw_telegram_id = raw.get("telegramId")
    if raw_telegram_id is not None:
        try:
            parsed_telegram_id = int(raw_telegram_id)
        except (TypeError, ValueError):
            return False
        return telegram_id is not None and parsed_telegram_id == telegram_id
    raw_email = raw.get("email")
    if isinstance(raw_email, str) and raw_email.strip():
        return raw_email.strip().lower() in emails
    return False


def _numeric_id_match_allowed(
    raw: dict[str, Any], *, telegram_id: int | None, emails: set[str],
) -> bool:
    raw_telegram_id = raw.get("telegramId")
    if raw_telegram_id is not None:
        try:
            parsed_telegram_id = int(raw_telegram_id)
        except (TypeError, ValueError):
            return False
        return telegram_id is not None and parsed_telegram_id == telegram_id
    raw_email = raw.get("email")
    if isinstance(raw_email, str) and raw_email.strip() and emails:
        return raw_email.strip().lower() in emails
    return True


async def build_restore_create_kwargs(db: AsyncSession, user: User) -> dict[str, Any]:
    """Build create_user kwargs from the saved snapshot, falling back to local plan state."""
    snapshot = user.remnawave_profile_snapshot if isinstance(user.remnawave_profile_snapshot, dict) else {}
    from app.services.renewal_period import current_plan

    plan = await current_plan(db, user)
    fields = compute_remnawave_fields(plan, user) if plan is not None else {}
    email, telegram_id = await _contact_email(db, user, snapshot)

    username = (
        _snapshot_value(snapshot, "username", None)
        or user.remnawave_username
        or build_remnawave_username(user)
    )
    short_uuid = _snapshot_value(snapshot, "short_uuid", None) or user.remnawave_short_uuid
    now = datetime.now(timezone.utc)
    expire_at = _parse_datetime(snapshot.get("expire_at"))
    if expire_at is None:
        expire_at = user.subscription_expires_at
    if expire_at is None:
        expire_at = NO_PLAN_PROFILE_EXPIRE_AT

    planless = user.current_plan_name is None and user.subscription_expires_at is None
    raw_snapshot_status = snapshot.get("status")
    snapshot_status = (
        raw_snapshot_status.upper() if isinstance(raw_snapshot_status, str) else None
    )
    if snapshot_status in _VALID_PROFILE_STATUSES:
        status = snapshot_status
    else:
        snapshot_status = None
        status = "DISABLED"
    if planless or user.is_banned or user.subscription_frozen_at is not None:
        status = "DISABLED"
    elif snapshot_status is None and user.subscription_status == "active" and expire_at > now:
        status = "ACTIVE"

    squads = _snapshot_value(
        snapshot, "active_internal_squads",
        list(fields.get("active_internal_squads") or []),
    )
    if status == "DISABLED" and (user.is_banned or user.subscription_frozen_at is not None or planless):
        squads = []

    traffic_limit_bytes = _snapshot_value(
        snapshot, "traffic_limit_bytes",
        compute_effective_traffic_limit_bytes(plan, user) if plan is not None
        else user.traffic_limit_override_bytes,
    )
    hwid_device_limit = _snapshot_value(
        snapshot, "hwid_device_limit", fields.get("hwid_device_limit"),
    )
    traffic_limit_strategy = (
        _snapshot_value(snapshot, "traffic_limit_strategy", None)
        or fields.get("traffic_limit_strategy")
        or "NO_RESET"
    )
    description = _snapshot_value(snapshot, "description", fields.get("description"))
    tag = _snapshot_value(snapshot, "tag", fields.get("tag"))

    kwargs: dict[str, Any] = {
        "username": username,
        "expire_at": expire_at,
        "telegram_id": telegram_id,
        "email": email,
        "status": status,
        "traffic_limit_strategy": traffic_limit_strategy,
        "short_uuid": short_uuid,
        "active_internal_squads": list(squads or []),
        "vless_uuid": snapshot.get("vless_uuid"),
        "trojan_password": snapshot.get("trojan_password"),
        "ss_password": snapshot.get("ss_password"),
        "created_at": _parse_datetime(snapshot.get("created_at")),
    }
    if traffic_limit_bytes is not None:
        kwargs["traffic_limit_bytes"] = traffic_limit_bytes
    if hwid_device_limit is not None:
        kwargs["hwid_device_limit"] = hwid_device_limit
    if description is not None:
        kwargs["description"] = description
    if tag is not None:
        kwargs["tag"] = tag
    return kwargs


async def _enqueue_detached_profile_cleanup(
    db: AsyncSession,
    *,
    profile_id: int | None,
    source_user_id: int | None,
    canonical_user_id: int | None,
    profile_username: Any,
) -> None:
    """Fence a contact-matched profile left behind by a merged/deleted user."""
    if profile_id is None:
        return
    from app.services import remnawave_profile_cleanup

    active_owner = await db.scalar(
        select(User.id).where(
            User.remnawave_numeric_id == profile_id,
            User.merged_into_user_id.is_(None),
        ).limit(1)
    )
    if active_owner is not None:
        return
    await remnawave_profile_cleanup.enqueue_created_profile_cleanup(
        db,
        profile_id=profile_id,
        source_user_id=source_user_id,
        canonical_user_id=canonical_user_id,
        profile_username=profile_username if isinstance(profile_username, str) else None,
    )


async def create_initial_disabled_profile(db: AsyncSession, user: User) -> User:
    """Immediately register a newly created DB user as a disabled minimal panel profile."""
    if user.id is None or user.remnawave_numeric_id is not None or user.merged_into_user_id is not None:
        return user
    user_id = user.id
    username = build_remnawave_username(user)
    telegram_id = user.telegram_id
    email, _ = await _contact_email(db, user, {})
    short_uuid = user.remnawave_short_uuid
    # Never hold a DB transaction while talking to Remnawave.
    await db.commit()

    created_raw: dict[str, Any] | None = None
    try:
        created_raw = await remnawave.create_user(
            username=username,
            expire_at=NO_PLAN_PROFILE_EXPIRE_AT,
            telegram_id=telegram_id,
            email=email,
            status="DISABLED",
            traffic_limit_strategy="NO_RESET",
            active_internal_squads=[],
            short_uuid=short_uuid,
        )
    except remnawave.RemnawaveUsernameTaken:
        try:
            existing = await remnawave.find_user_by_username(username)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Initial Remnawave profile lookup failed for user %s: %s",
                user_id, type(exc).__name__,
            )
            return user
        emails = {email.strip().lower()} if isinstance(email, str) and email.strip() else set()
        if existing is not None and profile_matches_contact(
            existing, telegram_id=telegram_id, emails=emails, username=username,
        ):
            created_raw = existing
        else:
            logger.warning("Remnawave username %s is owned by another profile; user %s not linked", username, user_id)
            return user
    except Exception as exc:  # noqa: BLE001 — registration must not fail on panel outage
        logger.warning(
            "Initial Remnawave profile creation for user %s deferred: %s",
            user_id, type(exc).__name__,
        )
        return user

    if created_raw is None:
        return user
    raw = dict(created_raw)
    raw.setdefault("username", username)
    raw.setdefault("telegramId", telegram_id)
    raw.setdefault("email", email)
    raw.setdefault("status", "DISABLED")
    raw.setdefault("shortUuid", short_uuid)
    if "expireAt" not in raw:
        raw["expireAt"] = NO_PLAN_PROFILE_EXPIRE_AT.isoformat()
    if "activeInternalSquads" not in raw:
        raw["activeInternalSquads"] = []

    from app.services import remnawave_profile_cleanup
    from app.services.subscription_segments import lock_accounting

    profile_id = remnawave_profile_cleanup.valid_profile_id(raw.get("id"))
    try:
        await lock_accounting(db)
        row = await db.scalar(
            select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
        )
        if row is None:
            await _enqueue_detached_profile_cleanup(
                db,
                profile_id=profile_id,
                source_user_id=None,
                canonical_user_id=None,
                profile_username=raw.get("username"),
            )
            await db.commit()
            return user

        if row.merged_into_user_id is not None:
            await _enqueue_detached_profile_cleanup(
                db,
                profile_id=profile_id,
                source_user_id=row.id,
                canonical_user_id=row.merged_into_user_id,
                profile_username=raw.get("username"),
            )
            await db.commit()
            return user
        if profile_id is None or await remnawave_profile_cleanup.profile_binding_blocked(
            db, profile_id, user_id=row.id, current_numeric_id=row.remnawave_numeric_id
        ):
            await db.commit()
            logger.warning("Initial Remnawave profile for user %s was not linked", user_id)
            return user
        apply_profile_identity(row, raw)
        await db.commit()
        await db.refresh(row)
        return row
    except Exception:
        await db.rollback()
        raise


async def fetch_panel_index() -> dict[str, dict[int, dict[str, Any]]]:
    by_id: dict[int, dict[str, Any]] = {}
    by_username: dict[str, dict[str, Any]] = {}
    by_short_uuid: dict[str, dict[str, Any]] = {}
    async for page in remnawave.iter_all_users(size=500):
        for raw in page:
            remote_id = raw.get("id")
            if remote_id is not None:
                by_id[remote_id] = raw
            username = raw.get("username")
            if isinstance(username, str) and username:
                by_username[username] = raw
            short_uuid = raw.get("shortUuid")
            if isinstance(short_uuid, str) and short_uuid:
                by_short_uuid[short_uuid] = raw
    return {"id": by_id, "username": by_username, "short_uuid": by_short_uuid}


async def _find_remote_profile(
    db: AsyncSession,
    index: dict[str, dict[int, dict[str, Any]]],
    user: User,
) -> dict[str, Any] | None:
    snapshot = user.remnawave_profile_snapshot if isinstance(user.remnawave_profile_snapshot, dict) else {}
    telegram_id, emails = await _expected_contact(db, user, snapshot)
    rejected_remote_ids: set[Any] = set()

    def _reject(source: str, remote: dict[str, Any]) -> None:
        remote_id = remote.get("id")
        if remote_id is not None and remote_id in rejected_remote_ids:
            return
        if remote_id is not None:
            rejected_remote_ids.add(remote_id)
        logger.warning(
            "Remnawave profile candidate matched by %s for user %s failed ownership validation",
            source, user.id,
        )

    # Prefer the persisted numeric id, then the subscription path, then username.
    if user.remnawave_numeric_id is not None:
        remote = index["id"].get(user.remnawave_numeric_id)
        if remote is not None:
            if _numeric_id_match_allowed(remote, telegram_id=telegram_id, emails=emails):
                return remote
            _reject("numeric_id", remote)
    short_uuid = user.remnawave_short_uuid or snapshot.get("short_uuid")
    if isinstance(short_uuid, str) and short_uuid:
        remote = index["short_uuid"].get(short_uuid)
        if remote is not None:
            if profile_matches_contact(remote, telegram_id=telegram_id, emails=emails):
                return remote
            _reject("short_uuid", remote)
    usernames = [
        user.remnawave_username,
        snapshot.get("username"),
        build_remnawave_username(user) if user.id is not None else None,
    ]
    seen: set[str] = set()
    for username in usernames:
        if not isinstance(username, str) or not username or username in seen:
            continue
        seen.add(username)
        remote = index["username"].get(username)
        if remote is None:
            continue
        if profile_matches_contact(
            remote, telegram_id=telegram_id, emails=emails, username=username,
        ):
            return remote
        _reject("username", remote)
    return None


def _remember_remote(index: dict[str, dict[int, dict[str, Any]]], raw: dict[str, Any]) -> None:
    remote_id = raw.get("id")
    if remote_id is not None:
        index["id"][remote_id] = raw
    username = raw.get("username")
    if isinstance(username, str) and username:
        index["username"][username] = raw
    short_uuid = raw.get("shortUuid")
    if isinstance(short_uuid, str) and short_uuid:
        index["short_uuid"][short_uuid] = raw


async def _lookup_taken_restore_profile(
    exc: remnawave.RemnawaveError, kwargs: dict[str, Any],
) -> dict[str, Any] | None:
    if isinstance(exc, remnawave.RemnawaveUsernameTaken):
        raw = await remnawave.find_user_by_username(kwargs["username"])
        if raw is None and kwargs.get("short_uuid"):
            raw = await remnawave.find_user_by_short_uuid(kwargs["short_uuid"])
        return raw
    if isinstance(exc, remnawave.RemnawaveSubscriptionUuidTaken):
        if kwargs.get("short_uuid"):
            raw = await remnawave.find_user_by_short_uuid(kwargs["short_uuid"])
            if raw is not None:
                return raw
        return await remnawave.find_user_by_username(kwargs["username"])
    return None


async def restore_missing_profiles(
    db: AsyncSession, *, panel_index: dict[str, dict[int, dict[str, Any]]] | None = None,
) -> int:
    """Create every missing panel profile in ascending local user id order.

    Existing profiles are adopted by numeric id, shortUuid or username only when
    their contact identity matches the local user. Creation is serialized with
    panel delivery by the per-user advisory lock and skips users with open
    subscription delivery intents, so a restore cannot race a paid purchase.
    Stored credentials and shortUuid are sent on creation so an existing
    subscription link and client connection keys continue to work when the
    Xray config is unchanged.
    """
    from app.models import SubscriptionProvisioning
    from app.services import panel_delivery

    # Never hold a caller transaction while fetching the panel index.
    await db.commit()
    index = panel_index if panel_index is not None else await fetch_panel_index()
    created = 0
    last_id = 0
    while True:
        users = list((await db.scalars(
            select(User)
            .where(User.id > last_id, User.merged_into_user_id.is_(None))
            .order_by(User.id)
            .limit(100)
        )).all())
        await db.commit()
        if not users:
            return created
        for user in users:
            last_id = user.id
            try:
                lock_conn = await panel_delivery.acquire_user_panel_lock(db, user.id, wait=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Restore skipped user %s: delivery lock unavailable (%s)",
                    user.id, type(exc).__name__,
                )
                continue
            if lock_conn is None:
                continue
            try:
                fresh = await db.scalar(
                    select(User).where(User.id == user.id).execution_options(populate_existing=True)
                )
                open_intent = await db.scalar(
                    select(SubscriptionProvisioning.id).where(
                        SubscriptionProvisioning.user_id == user.id,
                        SubscriptionProvisioning.status.in_(_OPEN_INTENT_STATUSES),
                    ).limit(1)
                )
                await db.commit()
                if fresh is None or fresh.merged_into_user_id is not None or open_intent is not None:
                    continue

                existing_remote = await _find_remote_profile(db, index, fresh)
                await db.commit()
                if existing_remote is not None:
                    from app.services import remnawave_profile_cleanup
                    from app.services.subscription_segments import lock_accounting

                    remote_id = remnawave_profile_cleanup.valid_profile_id(existing_remote.get("id"))
                    await lock_accounting(db)
                    row = await db.scalar(
                        select(User).where(User.id == user.id).with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    if row is None:
                        await _enqueue_detached_profile_cleanup(
                            db,
                            profile_id=remote_id,
                            source_user_id=None,
                            canonical_user_id=None,
                            profile_username=existing_remote.get("username"),
                        )
                    elif row.merged_into_user_id is not None:
                        await _enqueue_detached_profile_cleanup(
                            db,
                            profile_id=remote_id,
                            source_user_id=row.id,
                            canonical_user_id=row.merged_into_user_id,
                            profile_username=existing_remote.get("username"),
                        )
                    elif remote_id is not None and not await remnawave_profile_cleanup.profile_binding_blocked(
                        db, remote_id, user_id=row.id, current_numeric_id=row.remnawave_numeric_id
                    ):
                        apply_profile_identity(row, existing_remote)
                    await db.commit()
                    continue

                from app.services import remnawave_profile_cleanup
                from app.services.subscription_segments import lock_accounting

                kwargs = await build_restore_create_kwargs(db, fresh)
                await db.commit()
                try:
                    raw = await remnawave.create_user(**kwargs)
                except (remnawave.RemnawaveUsernameTaken, remnawave.RemnawaveSubscriptionUuidTaken) as exc:
                    try:
                        raw = await _lookup_taken_restore_profile(exc, kwargs)
                    except Exception as lookup_exc:  # noqa: BLE001
                        logger.warning(
                            "Restore lookup failed for user %s: %s",
                            user.id, type(lookup_exc).__name__,
                        )
                        raw = None
                    expected_emails = (
                        {kwargs["email"].strip().lower()}
                        if isinstance(kwargs.get("email"), str) and kwargs.get("email").strip()
                        else set()
                    )
                    if raw is None or not profile_matches_contact(
                        raw,
                        telegram_id=kwargs.get("telegram_id"),
                        emails=expected_emails,
                        username=kwargs["username"],
                    ):
                        logger.error(
                            "Restore skipped user %s: Remnawave profile collision is not owned by user",
                            user.id,
                        )
                        continue
                except remnawave.RemnawaveUnavailable:
                    raise
                except remnawave.RemnawaveError as exc:
                    logger.error("Restore failed for user %s: %s", user.id, type(exc).__name__)
                    continue
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Restore failed for user %s: %s", user.id, type(exc).__name__)
                    continue

                raw = dict(raw)
                for key in ("username", "telegramId", "status", "shortUuid"):
                    raw.setdefault(key, kwargs.get({
                        "username": "username", "telegramId": "telegram_id",
                        "status": "status", "shortUuid": "short_uuid",
                    }[key]))
                if "expireAt" not in raw:
                    raw["expireAt"] = kwargs["expire_at"].isoformat()
                if "activeInternalSquads" not in raw:
                    raw["activeInternalSquads"] = kwargs.get("active_internal_squads") or []
                await lock_accounting(db)
                row = await db.scalar(
                    select(User).where(User.id == user.id).with_for_update()
                    .execution_options(populate_existing=True)
                )
                profile_id = remnawave_profile_cleanup.valid_profile_id(raw.get("id"))
                if row is None:
                    await _enqueue_detached_profile_cleanup(
                        db,
                        profile_id=profile_id,
                        source_user_id=None,
                        canonical_user_id=None,
                        profile_username=raw.get("username"),
                    )
                    await db.commit()
                elif row.merged_into_user_id is not None:
                    await _enqueue_detached_profile_cleanup(
                        db,
                        profile_id=profile_id,
                        source_user_id=row.id,
                        canonical_user_id=row.merged_into_user_id,
                        profile_username=raw.get("username"),
                    )
                    await db.commit()
                elif (
                    row is not None
                    and profile_id is not None
                    and not await remnawave_profile_cleanup.profile_binding_blocked(
                        db, profile_id, user_id=row.id, current_numeric_id=row.remnawave_numeric_id
                    )
                ):
                    apply_profile_identity(row, raw)
                    await db.commit()
                    created += 1
                    _remember_remote(index, raw)
                else:
                    await db.commit()
            finally:
                await panel_delivery.release_user_panel_lock(lock_conn, user.id)


def snapshot_row_is_fresh(
    row_updated_at: datetime | None,
    snapshot_started_at: datetime | None,
) -> bool:
    """Rows changed at or after the snapshot start must not be overwritten."""
    return (
        row_updated_at is not None
        and snapshot_started_at is not None
        and row_updated_at >= snapshot_started_at
    )


async def sync_remnawave_profiles_for_backup(db: AsyncSession) -> int:
    """Pull current Remnawave profile fields, including subscription path and credentials, into DB."""
    snapshot_started_at = await db.scalar(select(func.clock_timestamp()))
    await db.commit()
    index = await fetch_panel_index()

    from app.services.user.provisioning import _apply_remnawave_data

    updated = 0
    last_id = 0
    while True:
        users = list((await db.scalars(
            select(User)
            .where(
                User.id > last_id,
                User.merged_into_user_id.is_(None),
            )
            .order_by(User.id)
            .limit(500)
        )).all())
        if not users:
            break
        last_id = users[-1].id
        for user in users:
            if snapshot_row_is_fresh(user.updated_at, snapshot_started_at):
                continue
            raw = await _find_remote_profile(db, index, user)
            if raw is None:
                await db.commit()
                continue
            from app.services import remnawave_profile_cleanup
            from app.services.subscription_segments import lock_accounting

            remote_id = remnawave_profile_cleanup.valid_profile_id(raw.get("id"))
            await lock_accounting(db)
            row = await db.scalar(
                select(User).where(User.id == user.id).with_for_update()
                .execution_options(populate_existing=True)
            )
            if (
                row is not None
                and row.merged_into_user_id is None
                and not snapshot_row_is_fresh(row.updated_at, snapshot_started_at)
                and remote_id is not None
                and not await remnawave_profile_cleanup.profile_binding_blocked(
                    db, remote_id, user_id=row.id, current_numeric_id=row.remnawave_numeric_id
                )
            ):
                _apply_remnawave_data(row, raw)
                updated += 1
            await db.commit()
    return updated
