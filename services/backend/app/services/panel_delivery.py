"""Durable, serialized subscription delivery to Remnawave.

Every panel mutation is first written as a desired snapshot in
``subscription_provisioning`` in the caller's transaction. Dispatch runs
outside that transaction under a PostgreSQL session advisory lock, verifies
that the desired snapshot has not been superseded while the request was in
flight, and only then finishes the intent. A newer local change updates the
same open intent, so a delayed old response is followed by a fresh delivery
of the latest local state instead of overwriting it.
"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database import AsyncSessionFactory
from app.models import Payment, SubscriptionProvisioning, User
from app.services import remnawave

_OPEN_STATUSES = ("prepared", "dispatching", "reconciliation_required")
_LOCK_NAMESPACE = 20261215


class PanelDeliveryError(Exception):
    pass


@dataclass(frozen=True)
class PanelDeliveryOutcome:
    intent_id: int
    status: str
    result: Any = None


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return {"__datetime__": value.isoformat()}
    return value


def _restore(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"__datetime__"}:
            return datetime.fromisoformat(value["__datetime__"])
        return {key: _restore(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_restore(item) for item in value]
    return value


def serialize_push(push: Any, *, plan_snapshot: dict | None = None, require_panel_success: bool = False) -> dict:
    plan = plan_snapshot
    if plan is None and getattr(push, "plan", None) is not None:
        plan = {
            "id": push.plan.id, "name": push.plan.name,
            "config_revision": getattr(push.plan, "config_revision", 0),
            "squad_ids": list(getattr(push.plan, "squad_ids", []) or []),
        }
    return _jsonable({
        "kind": "push",
        "username": push.username,
        "telegram_id": push.telegram_id,
        "email": push.email,
        "expire_at": push.expire_at,
        "traffic_limit_bytes": push.traffic_limit_bytes,
        "fields": dict(push.fields or {}),
        "plan": plan,
        "short_uuid": push.short_uuid,
        "status": push.status,
        "vless_uuid": push.vless_uuid,
        "trojan_password": push.trojan_password,
        "ss_password": push.ss_password,
        "created_at": push.created_at,
        "require_panel_success": require_panel_success,
    })


def serialize_panel_update(kwargs: dict, *, require_panel_success: bool = False) -> dict:
    return _jsonable({"kind": "update", "kwargs": dict(kwargs),
                      "require_panel_success": require_panel_success})


def _deserialize_push(snapshot: dict) -> tuple[Any, SimpleNamespace | None, bool]:
    from app.services.user.provisioning import RemnawavePush

    plan_data = snapshot.get("plan")
    plan = None
    if isinstance(plan_data, dict):
        plan = SimpleNamespace(
            id=plan_data.get("id"), name=plan_data.get("name"),
            config_revision=plan_data.get("config_revision", 0),
            squad_ids=list(plan_data.get("squad_ids") or []),
        )
    push = RemnawavePush(
        username=snapshot.get("username"),
        telegram_id=snapshot.get("telegram_id"),
        email=snapshot.get("email"),
        expire_at=_restore(snapshot.get("expire_at")),
        traffic_limit_bytes=snapshot.get("traffic_limit_bytes"),
        fields=_restore(snapshot.get("fields") or {}),
        plan=plan,
        short_uuid=snapshot.get("short_uuid"),
        status=snapshot.get("status") or "ACTIVE",
        vless_uuid=snapshot.get("vless_uuid"),
        trojan_password=snapshot.get("trojan_password"),
        ss_password=snapshot.get("ss_password"),
        created_at=_restore(snapshot.get("created_at")),
    )
    return push, plan, bool(snapshot.get("require_panel_success"))


def _async_engine_for(db: AsyncSession):
    from sqlalchemy.ext.asyncio import AsyncEngine

    for candidate in (getattr(db, "bind", None), db.get_bind()):
        if isinstance(candidate, AsyncEngine):
            return candidate
        inner = getattr(candidate, "engine", None)
        if isinstance(inner, AsyncEngine):
            return inner
    return None


def _session_factory_for(db: AsyncSession):
    engine = _async_engine_for(db)
    if engine is not None:
        return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return AsyncSessionFactory


async def _prepare_restore_baseline(db: AsyncSession, user: User, baseline: dict) -> dict:
    from app.services.subscription_provisioning import ENTITLEMENT_USER_FIELDS, snapshot_user_entitlement
    from app.services.subscription_segments import snapshot_segments_raw

    clean = _jsonable(baseline)
    current = snapshot_user_entitlement(user)
    changed = [field for field in ENTITLEMENT_USER_FIELDS if clean.get(field) != current.get(field)]
    clean["_restore_fields"] = changed
    if "_balance" in clean:
        if str(clean["_balance"]) == str(user.balance):
            clean.pop("_balance", None)
        else:
            clean["_balance_after"] = str(user.balance)
    if "_segments" in clean:
        current_segments = await snapshot_segments_raw(db, user.id)
        if clean["_segments"] == current_segments:
            clean.pop("_segments", None)
        else:
            clean["_segments_after"] = current_segments
    return clean


async def _prune_restore_baseline(
    db: AsyncSession, user: User, restore_baseline: dict,
    old_entitlement: dict, current_entitlement: dict,
) -> dict:
    from app.services.subscription_provisioning import ENTITLEMENT_USER_FIELDS
    from app.services.subscription_segments import snapshot_segments_raw

    is_composite = isinstance(restore_baseline.get("_rollback_layers"), list)
    layers = [copy.deepcopy(layer) for layer in _baseline_layers(restore_baseline)]
    changed_fields = {
        field for field in ENTITLEMENT_USER_FIELDS
        if old_entitlement.get(field) != current_entitlement.get(field)
    }
    for layer in layers:
        restore_fields = layer.get("_restore_fields")
        if isinstance(restore_fields, list):
            layer["_restore_fields"] = [
                field for field in restore_fields if field not in changed_fields
            ]
        else:
            layer["_restore_fields"] = [
                field for field in ENTITLEMENT_USER_FIELDS if field not in changed_fields
            ]
    expected_balance = None
    for layer in layers:
        if "_balance_after" in layer:
            expected_balance = str(layer["_balance_after"])
    if expected_balance is not None and str(user.balance) != expected_balance:
        for layer in layers:
            layer.pop("_balance", None)
    segment_layers = [layer for layer in layers if "_segments" in layer]
    if segment_layers:
        current_segments = await snapshot_segments_raw(db, user.id)
        expected_segments = segment_layers[-1].get("_segments_after")
        if expected_segments is None or current_segments != expected_segments:
            for layer in layers:
                layer.pop("_segments", None)
    if is_composite:
        pruned = copy.deepcopy(restore_baseline)
        pruned["_rollback_layers"] = layers
        return pruned
    return layers[0] if layers else copy.deepcopy(restore_baseline)


def _baseline_layers(baseline: dict) -> list[dict]:
    if not isinstance(baseline, dict):
        return []
    layers = baseline.get("_rollback_layers")
    if isinstance(layers, list):
        return [layer for layer in layers if isinstance(layer, dict)]
    return [baseline]


def _clean_restore_layer(layer: dict) -> dict:
    cleaned = copy.deepcopy(layer)
    for key in ("_pending_request_snapshot", "_pending_entitlement", "_pending_baseline"):
        cleaned.pop(key, None)
    return cleaned


def _latest_payment_state(layers: list[dict]) -> dict | None:
    for layer in reversed(layers):
        state = layer.get("_payment")
        if isinstance(state, dict):
            return copy.deepcopy(state)
    return None


def _compose_restore_baselines(older: dict, newer: dict) -> dict:
    """Keep every coalesced operation's rollback data in one ordered journal."""
    layers: list[dict] = []
    for layer in (*_baseline_layers(older), *_baseline_layers(newer)):
        cleaned = _clean_restore_layer(layer)
        if layers and layers[-1] == cleaned:
            # Retrying the same staged operation must be idempotent instead of
            # duplicating its rollback layer and breaking later guards.
            continue
        layers.append(cleaned)
    composed = {
        "_restore_on_failure": True,
        "_rollback_layers": layers,
    }
    payment_state = _latest_payment_state(layers)
    if payment_state is not None:
        composed["_payment"] = payment_state
    return composed


def _rollback_layer_count(baseline: Any) -> int:
    if not isinstance(baseline, dict) or not baseline.get("_restore_on_failure"):
        return 0
    return len(_baseline_layers(baseline))


def _drop_applied_rollback_layers(baseline: Any, applied_count: int) -> Any:
    """Remove rollback layers confirmed by a successful panel response.

    Layers staged while the request was in flight stay in the journal for the
    next dispatch; already-applied layers must never be restored afterwards.
    """
    if (not isinstance(baseline, dict) or not baseline.get("_restore_on_failure")
            or applied_count <= 0):
        return baseline
    layers = _baseline_layers(baseline)
    remaining = [copy.deepcopy(layer) for layer in layers[applied_count:]]
    pending = {
        key: copy.deepcopy(baseline[key])
        for key in ("_pending_request_snapshot", "_pending_entitlement", "_pending_baseline")
        if key in baseline
    }
    if not remaining:
        updated: dict[str, Any] = {"_restore_on_failure": False}
    elif len(remaining) == 1:
        updated = remaining[0]
        updated["_restore_on_failure"] = True
    else:
        updated = {
            "_restore_on_failure": True,
            "_rollback_layers": remaining,
        }
        payment_state = _latest_payment_state(remaining)
        if payment_state is not None:
            updated["_payment"] = payment_state
    updated.update(pending)
    return updated


def _with_payment_id(baseline: dict, payment: Payment | None) -> dict:
    if (isinstance(baseline, dict) and baseline.get("_restore_on_failure")
            and payment is not None and payment.id is not None):
        updated = copy.deepcopy(baseline)
        if isinstance(updated.get("_rollback_layers"), list) and updated["_rollback_layers"]:
            layer = updated["_rollback_layers"][-1]
            payment_state = dict(layer.get("_payment") or {"was_new": True})
            payment_state["id"] = payment.id
            layer["_payment"] = payment_state
            updated["_payment"] = dict(payment_state)
            return updated
        payment_state = dict(updated.get("_payment") or {"was_new": True})
        payment_state["id"] = payment.id
        updated["_payment"] = payment_state
        return updated
    return baseline


def _merge_push_update(push_snapshot: dict, update_snapshot: dict) -> dict:
    merged = copy.deepcopy(push_snapshot)
    kwargs = dict(update_snapshot.get("kwargs") or {})
    fields = dict(merged.get("fields") or {})
    if "remnawave_id" in kwargs:
        kwargs.pop("remnawave_id")
    if "status" in kwargs:
        merged["status"] = kwargs.pop("status")
    if "expire_at" in kwargs:
        merged["expire_at"] = _jsonable(kwargs.pop("expire_at"))
    if "email" in kwargs:
        merged["email"] = kwargs.pop("email")
    if "traffic_limit_bytes" in kwargs:
        merged["traffic_limit_bytes"] = kwargs.pop("traffic_limit_bytes")
    if kwargs.pop("clear_traffic_limit", False):
        merged["traffic_limit_bytes"] = None
    for key in ("traffic_limit_strategy", "hwid_device_limit", "active_internal_squads",
                "description", "tag"):
        if key in kwargs:
            fields[key] = kwargs.pop(key)
    if kwargs:
        # Unknown partial update keys cannot be represented in a full push
        # snapshot; preserving them in the push fields would send invalid
        # kwargs. The callers of partial updates use the known fields above.
        merged["extra_update_kwargs"] = _jsonable(kwargs)
    merged["fields"] = fields
    merged["require_panel_success"] = bool(
        push_snapshot.get("require_panel_success") or update_snapshot.get("require_panel_success")
    )
    return merged


def _merge_snapshots(existing: dict, incoming: dict) -> dict:
    if incoming.get("kind") == "push":
        return copy.deepcopy(incoming)
    if existing.get("kind") == "push" and incoming.get("kind") == "update":
        return _merge_push_update(existing, incoming)
    if existing.get("kind") == "update" and incoming.get("kind") == "update":
        merged = copy.deepcopy(existing)
        merged.setdefault("kwargs", {}).update(copy.deepcopy(incoming.get("kwargs") or {}))
        merged["require_panel_success"] = bool(
            existing.get("require_panel_success") or incoming.get("require_panel_success")
        )
        return merged
    return copy.deepcopy(incoming)


async def stage_panel_delivery(
    db: AsyncSession,
    user: User,
    snapshot: dict,
    *,
    entitlement: dict | None = None,
    baseline: dict | None = None,
    payment: Payment | None = None,
) -> SubscriptionProvisioning:
    """Write/update the single open delivery intent in the caller's transaction."""
    if user.id is None:
        raise PanelDeliveryError("user_not_persisted")
    await _lock_accounting(db)
    await db.flush()
    existing = await db.scalar(select(SubscriptionProvisioning).where(
        SubscriptionProvisioning.user_id == user.id,
        SubscriptionProvisioning.status.in_(_OPEN_STATUSES),
    ).with_for_update().execution_options(populate_existing=True))
    clean_snapshot = _jsonable(snapshot)
    clean_entitlement = _jsonable(entitlement or {})
    if existing is None and payment is not None and payment.id is not None:
        existing = await db.scalar(select(SubscriptionProvisioning).where(
            SubscriptionProvisioning.payment_id == payment.id,
        ).with_for_update().execution_options(populate_existing=True))
        if existing is not None and existing.status == "completed":
            return existing
    if existing is not None and existing.status == "reconciliation_required":
        # Keep the ambiguous attempt fenced until an administrator verifies
        # the remote state. Preserve its original request snapshot and
        # dispatch marker, and store the latest desired state separately for
        # an explicit retry after verification.
        from app.services.subscription_provisioning import snapshot_user_entitlement
        intent_baseline = dict(existing.baseline or {})
        previous_pending = intent_baseline.get("_pending_request_snapshot")
        base_snapshot = previous_pending if isinstance(previous_pending, dict) else existing.request_snapshot
        intent_baseline["_pending_request_snapshot"] = _merge_snapshots(base_snapshot or {}, clean_snapshot)
        old_pending_entitlement = intent_baseline.get("_pending_entitlement")
        current_entitlement = snapshot_user_entitlement(user)
        intent_baseline["_pending_entitlement"] = clean_entitlement or current_entitlement
        if baseline is not None:
            prepared_pending = (
                await _prepare_restore_baseline(db, user, baseline)
                if baseline.get("_restore_on_failure") else _jsonable(baseline)
            )
            prepared_pending = _with_payment_id(prepared_pending, payment)
            existing_pending = intent_baseline.get("_pending_baseline")
            if (isinstance(prepared_pending, dict)
                    and prepared_pending.get("_restore_on_failure")):
                if (isinstance(existing_pending, dict)
                        and existing_pending.get("_restore_on_failure")):
                    intent_baseline["_pending_baseline"] = _compose_restore_baselines(
                        existing_pending, prepared_pending,
                    )
                else:
                    intent_baseline["_pending_baseline"] = prepared_pending
            elif (isinstance(existing_pending, dict)
                  and existing_pending.get("_restore_on_failure")):
                # A later local change without its own rollback journal must not
                # overwrite an earlier paid operation's restorable baseline.
                intent_baseline["_pending_baseline"] = await _prune_restore_baseline(
                    db, user, existing_pending,
                    old_pending_entitlement if isinstance(old_pending_entitlement, dict) else {},
                    current_entitlement,
                )
            else:
                intent_baseline["_pending_baseline"] = prepared_pending
        elif "_pending_baseline" not in intent_baseline:
            # The pending operation did not supply a restorable baseline;
            # never let an admin retry reuse the original stale baseline.
            intent_baseline["_pending_baseline"] = None
        elif (isinstance(intent_baseline.get("_pending_baseline"), dict)
              and intent_baseline["_pending_baseline"].get("_restore_on_failure")):
            intent_baseline["_pending_baseline"] = await _prune_restore_baseline(
                db, user, intent_baseline["_pending_baseline"],
                old_pending_entitlement if isinstance(old_pending_entitlement, dict) else {},
                current_entitlement,
            )
        existing.baseline = intent_baseline
        await db.flush()
        return existing
    if existing is not None and existing.status in ("failed", "completed"):
        existing.status = "prepared"
        existing.dispatch_started_at = None
    if existing is None:
        from app.services.subscription_provisioning import snapshot_user_entitlement

        if baseline is not None:
            prepared_baseline = (
                await _prepare_restore_baseline(db, user, baseline)
                if baseline.get("_restore_on_failure") else _jsonable(baseline)
            )
            prepared_baseline = _with_payment_id(prepared_baseline, payment)
        else:
            prepared_baseline = _jsonable(snapshot_user_entitlement(user))
        existing = SubscriptionProvisioning(
            user_id=user.id,
            payment_id=payment.id if payment is not None else None,
            status="prepared",
            baseline=prepared_baseline,
            entitlement=clean_entitlement,
            request_snapshot=clean_snapshot,
        )
        db.add(existing)
        await db.flush()
        return existing

    from app.services.subscription_provisioning import snapshot_user_entitlement

    current_entitlement = snapshot_user_entitlement(user)
    existing_baseline = existing.baseline if isinstance(existing.baseline, dict) else {}
    if baseline is not None:
        prepared_existing = (
            await _prepare_restore_baseline(db, user, baseline)
            if baseline.get("_restore_on_failure") else _jsonable(baseline)
        )
        prepared_existing = _with_payment_id(prepared_existing, payment)
        if (isinstance(prepared_existing, dict)
                and prepared_existing.get("_restore_on_failure")):
            if existing_baseline.get("_restore_on_failure"):
                existing.baseline = _compose_restore_baselines(
                    existing_baseline, prepared_existing,
                )
            else:
                existing.baseline = prepared_existing
            if payment is not None and payment.id is not None:
                existing.payment_id = payment.id
        elif existing_baseline.get("_restore_on_failure"):
            existing.baseline = await _prune_restore_baseline(
                db, user, existing_baseline, existing.entitlement or {}, current_entitlement,
            )
        else:
            existing.baseline = prepared_existing
            if payment is not None and payment.id is not None:
                existing.payment_id = payment.id
    elif existing_baseline.get("_restore_on_failure"):
        existing.baseline = await _prune_restore_baseline(
            db, user, existing_baseline, existing.entitlement or {}, current_entitlement,
        )
    existing.request_snapshot = _merge_snapshots(existing.request_snapshot or {}, clean_snapshot)
    existing.entitlement = clean_entitlement
    if payment is not None and existing.payment_id is None:
        existing.payment_id = payment.id
    await db.flush()
    return existing


async def _advisory_lock(engine, user_id: int, *, wait: bool) -> Any:
    connection = await engine.connect()
    try:
        key2 = int(user_id) & 0x7FFFFFFF
        if wait:
            await connection.execute(text("SELECT pg_advisory_lock(:ns, :key)"),
                                     {"ns": _LOCK_NAMESPACE, "key": key2})
        else:
            acquired = await connection.scalar(
                text("SELECT pg_try_advisory_lock(:ns, :key)"), {"ns": _LOCK_NAMESPACE, "key": key2}
            )
            if not acquired:
                await connection.rollback()
                await connection.close()
                return None
        await connection.commit()
        return connection
    except BaseException:
        await connection.close()
        raise


async def _advisory_unlock(connection, user_id: int) -> None:
    try:
        key2 = int(user_id) & 0x7FFFFFFF
        await connection.execute(text("SELECT pg_advisory_unlock(:ns, :key)"),
                                 {"ns": _LOCK_NAMESPACE, "key": key2})
        await connection.commit()
    finally:
        await connection.close()


async def _send_snapshot(snapshot: dict) -> Any:
    from app.services.user import provisioning

    if snapshot.get("kind") == "update":
        kwargs = _restore(snapshot.get("kwargs") or {})
        return await remnawave.update_user(**kwargs)
    push, plan, require_panel_success = _deserialize_push(snapshot)
    proxy = SimpleNamespace(
        id=snapshot.get("_user_id"),
        remnawave_numeric_id=restore_int(snapshot.get("_remnawave_numeric_id")),
        telegram_id=push.telegram_id,
        is_banned=False,
    )
    # send_remnawave_push only reads remnawave_numeric_id and telegram_id from
    # the user object; the rest of the desired state lives in push.
    return await provisioning.send_remnawave_push(
        proxy, push, require_panel_success=require_panel_success,
    )


def restore_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None



async def _lock_accounting(db: AsyncSession) -> None:
    from app.services.subscription_segments import lock_accounting
    await lock_accounting(db)


async def restore_baseline_on_failure(db: AsyncSession, intent: SubscriptionProvisioning) -> bool:
    """Undo local mutation committed with a definitively rejected panel intent.

    Coalesced operations keep an ordered rollback journal; every layer is
    validated before the first mutation so a conflict never leaves a partial
    restore. Returns False if newer local changes make the baseline unsafe to
    apply; callers must then keep the intent fenced for reconciliation.
    """
    from decimal import Decimal

    from sqlalchemy import delete

    from app.models import GiftCode, LegacyProviderIdentity, PromoCode, PromoCodeUse
    from app.services.subscription_provisioning import ENTITLEMENT_USER_FIELDS
    from app.services.subscription_segments import (
        TermSegment, _replace_segment_terms, snapshot_segments_raw,
    )

    baseline = intent.baseline if isinstance(intent.baseline, dict) else {}
    if not baseline.get("_restore_on_failure") or intent.user_id is None:
        return True
    layers = _baseline_layers(baseline)
    if not layers:
        return True
    user = await db.scalar(select(User).where(User.id == intent.user_id).with_for_update()
                           .execution_options(populate_existing=True))
    if user is None:
        return True

    # Collect and lock side-effect rows deterministically. Duplicate references
    # across layers restore the oldest layer's state once.
    payment_entries: list[tuple[int, dict, int | None]] = []
    for index, layer in enumerate(layers):
        state = layer.get("_payment")
        if isinstance(state, dict):
            payment_id = state.get("id")
            if payment_id is None and len(layers) == 1:
                payment_id = intent.payment_id
            payment_entries.append((index, state, payment_id))
    if any(entry[2] is None for entry in payment_entries):
        return False

    payment_by_id: dict[int, tuple[int, dict]] = {}
    for index, state, payment_id in payment_entries:
        if payment_id is not None and payment_id not in payment_by_id:
            payment_by_id[payment_id] = (index, state)
    payments: dict[int, Payment] = {}
    for payment_id in sorted(payment_by_id):
        payment = await db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update()
                                  .execution_options(populate_existing=True))
        if payment is None:
            return False
        if not (payment.status == "completed"
                and payment.provider_dispute_status is None
                and payment.status_check_requested_at is None):
            return False
        payments[payment_id] = payment

    gifts_by_id: dict[int, tuple[int, dict]] = {}
    for index, layer in enumerate(layers):
        gift_state = layer.get("_gift")
        if (isinstance(gift_state, dict) and gift_state.get("id") is not None
                and gift_state["id"] not in gifts_by_id):
            gifts_by_id[gift_state["id"]] = (index, gift_state)
    gifts: dict[int, GiftCode] = {}
    for gift_id in sorted(gifts_by_id):
        gift_state = gifts_by_id[gift_id][1]
        gift = await db.scalar(select(GiftCode).where(GiftCode.id == gift_id).with_for_update()
                               .execution_options(populate_existing=True))
        if gift is None or gift.status not in ("activating", gift_state.get("status")):
            return False
        gifts[gift_id] = gift

    promos_by_key: dict[tuple[int, int | None], tuple[int, dict]] = {}
    for index, layer in enumerate(layers):
        promo_state = layer.get("_promo_rollback")
        if isinstance(promo_state, dict) and promo_state.get("promo_id") is not None:
            key = (promo_state["promo_id"], promo_state.get("user_id"))
            if key not in promos_by_key:
                promos_by_key[key] = (index, promo_state)
    promos: dict[tuple[int, int | None], PromoCode] = {}
    for key in sorted(promos_by_key, key=lambda item: (item[0], item[1] or 0)):
        promo = await db.scalar(select(PromoCode).where(PromoCode.id == key[0]).with_for_update()
                                .execution_options(populate_existing=True))
        if promo is None:
            return False
        promos[key] = promo

    # Validate balance/segment guards in restore order before mutating anything.
    needs_segments = any("_segments" in layer for layer in layers)
    projected_segments = await snapshot_segments_raw(db, user.id) if needs_segments else None
    projected_balance = Decimal(user.balance)
    for layer in reversed(layers):
        if "_balance" in layer and "_balance_after" in layer:
            if str(projected_balance) != str(layer.get("_balance_after")):
                return False
        if "_balance" in layer:
            projected_balance = Decimal(str(layer["_balance"]))
        if "_segments" in layer and "_segments_after" in layer:
            if projected_segments != layer.get("_segments_after"):
                return False
        if "_segments" in layer and projected_segments is not None:
            projected_segments = copy.deepcopy(layer["_segments"])

    datetime_fields = {
        "subscription_expires_at", "subscription_frozen_at", "subscription_segments_accounted_at",
        "device_addon_expires_at", "traffic_reset_anchor_at", "traffic_reset_last_at", "ban_until",
        "active_discount_expires_at",
    }
    extra_fields_whitelist = frozenset({"autopay_enabled"})
    for index in range(len(layers) - 1, -1, -1):
        layer = layers[index]
        restore_fields = layer.get("_restore_fields")
        if not isinstance(restore_fields, list):
            restore_fields = list(ENTITLEMENT_USER_FIELDS)
        for field in restore_fields:
            if field in layer:
                value = _restore(layer[field])
                if field in datetime_fields and isinstance(value, str):
                    value = datetime.fromisoformat(value)
                setattr(user, field, value)
        extra_fields = layer.get("_extra_fields")
        if isinstance(extra_fields, dict):
            for field, value in extra_fields.items():
                if field in extra_fields_whitelist:
                    setattr(user, field, _restore(value))
        if "_balance" in layer:
            user.balance = Decimal(str(layer["_balance"]))
        if "_segments" in layer:
            terms = tuple(
                TermSegment(int(item["seconds"]), frozenset(int(g) for g in item.get("gift_ids", [])))
                for item in layer["_segments"] if int(item.get("seconds", 0)) > 0
            )
            await _replace_segment_terms(db, user.id, terms)

        for gift_id, (owner, gift_state) in gifts_by_id.items():
            if owner != index:
                continue
            gift = gifts[gift_id]
            gift.status = gift_state.get("status") or gift.status
            gift.activated_by_user_id = gift_state.get("activated_by_user_id")
            gift.activated_at = _restore(gift_state.get("activated_at"))
            gift.activation_payment_id = gift_state.get("activation_payment_id")
            await db.flush()
        for payment_id, (owner, payment_state) in payment_by_id.items():
            if owner != index:
                continue
            payment = payments[payment_id]
            if payment_state.get("was_new"):
                # Restore gift references before deleting a reservation that was
                # committed only to link this intent.
                await db.flush()
                await db.delete(payment)
            else:
                payment.status = payment_state.get("status") or payment.status
                payment.completed_at = _restore(payment_state.get("completed_at"))
                payment.terminal_at = _restore(payment_state.get("terminal_at"))
                payment.confirmation_method = payment_state.get("confirmation_method")
        for key, (owner, promo_state) in promos_by_key.items():
            if owner != index:
                continue
            promo = promos[key]
            await db.execute(delete(PromoCodeUse).where(
                PromoCodeUse.promo_code_id == promo.id,
                PromoCodeUse.user_id == promo_state.get("user_id", user.id),
            ))
            promo.uses_count = max(int(promo.uses_count or 0) - 1, 0)

    legacy_identity_ids: set[int] = set()
    for layer in layers:
        ids = layer.get("_delete_legacy_identity_ids")
        if isinstance(ids, list):
            legacy_identity_ids.update(int(value) for value in ids if isinstance(value, int))
    if legacy_identity_ids:
        await db.execute(delete(LegacyProviderIdentity).where(
            LegacyProviderIdentity.id.in_(legacy_identity_ids),
            LegacyProviderIdentity.user_id == user.id,
        ))
    await db.flush()
    return True

async def _rebuild_latest_push(db: AsyncSession, user: User, old_snapshot: dict) -> dict | None:
    from app.models import Plan
    from app.services.user.provisioning import prepare_remnawave_push

    plan_data = old_snapshot.get("plan") if isinstance(old_snapshot, dict) else None
    plan = None
    if isinstance(plan_data, dict) and plan_data.get("id") is not None:
        plan = await db.get(Plan, plan_data["id"])
    if plan is None:
        return None
    expire_at = user.subscription_expires_at or _restore(old_snapshot.get("expire_at"))
    push = await prepare_remnawave_push(
        db, user, expire_at,
        traffic_limit_bytes=plan.traffic_limit_bytes, plan=plan,
    )
    return serialize_push(
        push, plan_snapshot=plan_data,
        require_panel_success=bool(old_snapshot.get("require_panel_success", False)),
    )


def _apply_remote_identity(user: User, provider_result: Any) -> None:
    rw_identity = runtime_result(provider_result)
    if not isinstance(rw_identity, dict):
        return
    from app.services import remnawave_profiles
    remnawave_profiles.apply_profile_identity(user, rw_identity)


async def _profile_identity_allowed(
    db: AsyncSession, user: User, provider_result: Any,
) -> bool:
    if user.merged_into_user_id is not None:
        return False
    rw_identity = runtime_result(provider_result)
    if rw_identity is None:
        return True
    from app.services import remnawave_profile_cleanup

    return await remnawave_profile_cleanup.profile_identity_application_allowed(
        db, user=user, raw=rw_identity,
    )


async def dispatch_panel_delivery(
    intent_id: int,
    *,
    session_factory=None,
    wait: bool = False,
    max_loops: int = 8,
) -> PanelDeliveryOutcome:
    """Dispatch the current open intent for one user, outside database transactions."""
    factory = session_factory or AsyncSessionFactory
    async with factory() as probe:
        row = (await probe.execute(select(SubscriptionProvisioning.user_id)
                                   .where(SubscriptionProvisioning.id == intent_id))).one_or_none()
    if row is None or row.user_id is None:
        return PanelDeliveryOutcome(intent_id, "missing")
    user_id = row.user_id
    from sqlalchemy.ext.asyncio import AsyncEngine

    engine = factory.kw.get("bind") if hasattr(factory, "kw") else None
    if not isinstance(engine, AsyncEngine):
        async with factory() as tmp:
            engine = _async_engine_for(tmp)
    if not isinstance(engine, AsyncEngine):
        raise PanelDeliveryError("async database engine unavailable")
    lock_conn = await _advisory_lock(engine, user_id, wait=wait)
    if lock_conn is None:
        return PanelDeliveryOutcome(intent_id, "busy")
    try:
        for _ in range(max_loops):
            async with factory() as db:
                await _lock_accounting(db)
                intent = await db.scalar(select(SubscriptionProvisioning).where(
                    SubscriptionProvisioning.id == intent_id
                ).with_for_update().execution_options(populate_existing=True))
                if intent is None or intent.user_id != user_id:
                    await db.rollback()
                    return PanelDeliveryOutcome(intent_id, "missing")
                if intent.status in ("completed", "failed"):
                    status = intent.status
                    await db.rollback()
                    return PanelDeliveryOutcome(intent_id, status)
                if intent.status == "reconciliation_required":
                    await db.rollback()
                    return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                snapshot = copy.deepcopy(intent.request_snapshot or {})
                captured_stored = copy.deepcopy(snapshot)
                captured_baseline_layers = _rollback_layer_count(intent.baseline)
                if snapshot.get("kind") == "push":
                    user_row = (await db.execute(select(
                        User.remnawave_numeric_id, User.remnawave_short_uuid,
                    ).where(User.id == user_id))).one_or_none()
                    if user_row is None:
                        intent.status = "failed"
                        await db.commit()
                        return PanelDeliveryOutcome(intent_id, "failed")
                    snapshot["_remnawave_numeric_id"] = user_row.remnawave_numeric_id
                    if not snapshot.get("short_uuid"):
                        snapshot["short_uuid"] = user_row.remnawave_short_uuid
                intent.status = "dispatching"
                intent.dispatch_started_at = datetime.now(timezone.utc)
                intent.last_checked_at = datetime.now(timezone.utc)
                await db.commit()
            try:
                provider_result = await _send_snapshot(snapshot)
            except (remnawave.RemnawaveSquadNotFound, remnawave.RemnawaveNotFound,
                    remnawave.RemnawaveShortUuidTaken) as exc:
                async with factory() as db:
                    await _lock_accounting(db)
                    intent = await db.scalar(select(SubscriptionProvisioning).where(
                        SubscriptionProvisioning.id == intent_id
                    ).with_for_update().execution_options(populate_existing=True))
                    if intent is None:
                        await db.rollback()
                        raise
                    if copy.deepcopy(intent.request_snapshot or {}) != captured_stored:
                        # A newer local change superseded this failed attempt;
                        # retry with the latest snapshot under the same lock.
                        intent.status = "prepared"
                        await db.commit()
                        continue
                    restored = await restore_baseline_on_failure(db, intent)
                    intent.status = "failed" if restored else "reconciliation_required"
                    await db.commit()
                raise
            except remnawave.RemnawaveError as exc:
                ambiguous = isinstance(exc, remnawave.RemnawaveUnavailable)
                async with factory() as db:
                    await _lock_accounting(db)
                    intent = await db.scalar(select(SubscriptionProvisioning).where(
                        SubscriptionProvisioning.id == intent_id
                    ).with_for_update().execution_options(populate_existing=True))
                    if intent is None:
                        await db.rollback()
                        raise
                    changed = copy.deepcopy(intent.request_snapshot or {}) != captured_stored
                    if changed and not ambiguous:
                        intent.status = "prepared"
                        await db.commit()
                        continue
                    if ambiguous:
                        # An interrupted or ambiguous request must be reconciled,
                        # never resent or rolled back automatically. Local state
                        # stays intact for the operator to compare with remote.
                        intent.status = "reconciliation_required"
                        await db.commit()
                        raise
                    # A non-transient panel error is a confirmed rejection:
                    # only this definitive path may undo the local mutation.
                    restored = await restore_baseline_on_failure(db, intent)
                    intent.status = "failed" if restored else "reconciliation_required"
                    await db.commit()
                raise
            except Exception as exc:
                async with factory() as db:
                    await _lock_accounting(db)
                    intent = await db.scalar(select(SubscriptionProvisioning).where(
                        SubscriptionProvisioning.id == intent_id
                    ).with_for_update().execution_options(populate_existing=True))
                    if intent is not None and intent.status == "dispatching":
                        intent.status = "reconciliation_required"
                        await db.commit()
                raise

            async with factory() as db:
                await _lock_accounting(db)
                intent = await db.scalar(select(SubscriptionProvisioning).where(
                    SubscriptionProvisioning.id == intent_id
                ).with_for_update().execution_options(populate_existing=True))
                if intent is None or intent.user_id != user_id:
                    await db.rollback()
                    return PanelDeliveryOutcome(intent_id, "missing")
                if intent.status == "completed":
                    intent.baseline = _drop_applied_rollback_layers(
                        intent.baseline, captured_baseline_layers,
                    )
                    if copy.deepcopy(intent.request_snapshot or {}) != captured_stored:
                        # A late response from an older request arrived after a
                        # newer operation already completed; re-send the latest
                        # desired snapshot to repair any stale remote write.
                        intent.status = "prepared"
                        await db.commit()
                        continue
                    await db.commit()
                    return PanelDeliveryOutcome(intent_id, "completed", provider_result)
                if intent.status == "reconciliation_required":
                    await db.rollback()
                    return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                # The panel confirmed this request succeeded. Retire only the
                # rollback layers included in this dispatch; a newer change
                # staged in flight keeps its own rollback journal for the
                # follow-up request.
                intent.baseline = _drop_applied_rollback_layers(
                    intent.baseline, captured_baseline_layers,
                )
                if copy.deepcopy(intent.request_snapshot or {}) != captured_stored:
                    # Local state changed while the old request was in flight.
                    # Persist the remote identity so the newest state updates
                    # the same profile, but do not apply the stale payload.
                    if snapshot.get("kind") == "push" and not snapshot.get("no_local_apply"):
                        user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                                               .execution_options(populate_existing=True))
                        if user is not None:
                            if not await _profile_identity_allowed(db, user, provider_result):
                                intent.status = "reconciliation_required"
                                await db.commit()
                                return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                            _apply_remote_identity(user, provider_result)
                            await db.flush()
                    intent.status = "prepared"
                    await db.commit()
                    continue
                if snapshot.get("kind") == "push" and not snapshot.get("no_local_apply"):
                    from app.services.user import provisioning as provisioning_svc
                    from app.services.subscription_provisioning import snapshot_user_entitlement

                    user = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                                           .execution_options(populate_existing=True))
                    if user is None:
                        intent.status = "failed"
                        await db.commit()
                        return PanelDeliveryOutcome(intent_id, "failed")
                    push, plan, _ = _deserialize_push(snapshot)
                    if intent.entitlement:
                        snapshot_user = snapshot_user_entitlement(user)
                        changed = any(snapshot_user.get(key) != value for key, value in intent.entitlement.items())
                        if changed:
                            if snapshot.get("kind") == "push" and not snapshot.get("no_local_apply"):
                                if not await _profile_identity_allowed(db, user, provider_result):
                                    intent.status = "reconciliation_required"
                                    await db.commit()
                                    return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                                _apply_remote_identity(user, provider_result)
                                await db.flush()
                            rebuilt = await _rebuild_latest_push(db, user, snapshot)
                            if rebuilt is None:
                                intent.status = "reconciliation_required"
                                await db.commit()
                                return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                            intent.request_snapshot = _jsonable(rebuilt)
                            intent.entitlement = snapshot_user_entitlement(user)
                            intent.status = "prepared"
                            await db.commit()
                            continue
                    if not await _profile_identity_allowed(db, user, provider_result):
                        intent.status = "reconciliation_required"
                        await db.commit()
                        return PanelDeliveryOutcome(intent_id, "reconciliation_required")
                    result = provisioning_svc.RemnawavePushResult(
                        rw_user=runtime_result(provider_result),
                        created=bool(getattr(provider_result, "created", False)),
                    )
                    provisioning_svc.apply_remnawave_push(user, push, result)
                intent.status = "completed"
                intent.payment_id = intent.payment_id
                await db.commit()
                return PanelDeliveryOutcome(intent_id, "completed", provider_result)
        async with factory() as db:
            intent = await db.scalar(select(SubscriptionProvisioning).where(
                SubscriptionProvisioning.id == intent_id
            ).with_for_update().execution_options(populate_existing=True))
            if intent is not None and intent.status != "completed":
                intent.status = "reconciliation_required"
                await db.commit()
        return PanelDeliveryOutcome(intent_id, "reconciliation_required")
    finally:
        await _advisory_unlock(lock_conn, user_id)


def _without_runtime(snapshot: dict) -> dict:
    return {key: value for key, value in copy.deepcopy(snapshot).items()
            if not key.startswith("_")}


def runtime_result(provider_result: Any) -> dict | None:
    if isinstance(provider_result, dict):
        return provider_result
    if provider_result is None:
        return None
    return getattr(provider_result, "rw_user", None)


async def process_panel_deliveries(
    session_factory=None, *, now: datetime | None = None, limit: int = 100,
) -> dict[str, int]:
    """Recover prepared intents and fence interrupted dispatches.

    A prepared intent never crossed the dispatch marker, so it is safe to send
    under the per-user advisory lock. A dispatching intent whose worker died is
    moved to reconciliation_required without resending an ambiguous request.
    """
    factory = session_factory or AsyncSessionFactory
    now = now or datetime.now(timezone.utc)
    async with factory() as db:
        rows = (await db.execute(select(
            SubscriptionProvisioning.id, SubscriptionProvisioning.status,
        ).where(SubscriptionProvisioning.status.in_(("prepared", "dispatching")))
          .order_by(SubscriptionProvisioning.id).limit(limit))).all()
    counts = {"dispatched": 0, "reconciled": 0, "busy": 0, "failed": 0}
    for intent_id, status in rows:
        if status == "dispatching":
            async with factory() as db:
                await _lock_accounting(db)
                intent = await db.scalar(select(SubscriptionProvisioning).where(
                    SubscriptionProvisioning.id == intent_id
                ).with_for_update().execution_options(populate_existing=True))
                if intent is None or intent.status != "dispatching":
                    await db.rollback()
                    continue
                user_id = intent.user_id
            if user_id is None:
                continue
            async with factory() as db:
                engine = _async_engine_for(db)
            if engine is None:
                continue
            lock_conn = await _advisory_lock(engine, user_id, wait=False)
            if lock_conn is None:
                counts["busy"] += 1
                continue
            try:
                async with factory() as db:
                    await _lock_accounting(db)
                    intent = await db.scalar(select(SubscriptionProvisioning).where(
                        SubscriptionProvisioning.id == intent_id
                    ).with_for_update().execution_options(populate_existing=True))
                    if intent is not None and intent.status == "dispatching":
                        intent.status = "reconciliation_required"
                        await db.commit()
                        counts["reconciled"] += 1
                    else:
                        await db.rollback()
            finally:
                await _advisory_unlock(lock_conn, user_id)
            continue
        try:
            outcome = await dispatch_panel_delivery(intent_id, session_factory=factory, wait=False)
        except remnawave.RemnawaveError:
            counts["failed"] += 1
            continue
        except Exception:
            counts["failed"] += 1
            continue
        if outcome.status == "completed":
            counts["dispatched"] += 1
        elif outcome.status == "reconciliation_required":
            counts["reconciled"] += 1
        elif outcome.status == "busy":
            counts["busy"] += 1
        elif outcome.status == "failed":
            counts["failed"] += 1
    return counts


async def acquire_user_panel_lock(db: AsyncSession, user_id: int, *, wait: bool = True):
    """Acquire the shared per-user delivery lock using the session's engine."""
    engine = _async_engine_for(db)
    if engine is None:
        raise PanelDeliveryError("database engine unavailable")
    return await _advisory_lock(engine, user_id, wait=wait)


async def release_user_panel_lock(connection, user_id: int) -> None:
    await _advisory_unlock(connection, user_id)
