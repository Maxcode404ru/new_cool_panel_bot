import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Broadcast, BroadcastDelivery, MediaAsset, Notification, User
from app.models.broadcast import BROADCAST_DELIVERED_STATUSES, BROADCAST_PENDING_STATUSES
from app.services import telegram_user_messages, user_notify
from app.services.user_filter import build_user_filter
from app.services.worker_lock import singleton_lock

logger = logging.getLogger(__name__)

TEXT_MAX_LENGTH = 4096
CAPTION_MAX_LENGTH = 1024

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)|_(.+?)_")
_CODE_RE = re.compile(r"`([^`]+?)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_TAG_RE = re.compile(r"<[^>]+>")


class BroadcastError(Exception):
    def __init__(self, status_code: int, detail) -> None:
        super().__init__(detail if isinstance(detail, str) else detail.get("code"))
        self.status_code = status_code
        self.detail = detail


def markdown_to_telegram_html(text: str) -> str:
    escaped = html.escape(text)
    escaped = _LINK_RE.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', escaped)
    escaped = _BOLD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _ITALIC_RE.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", escaped)
    escaped = _CODE_RE.sub(r"<code>\1</code>", escaped)
    return escaped


def visible_length(body_markdown: str) -> int:
    return len(html.unescape(_TAG_RE.sub("", markdown_to_telegram_html(body_markdown))))


def validate_body(body_markdown: str, has_media: bool) -> None:
    max_length = CAPTION_MAX_LENGTH if has_media else TEXT_MAX_LENGTH
    if not body_markdown.strip():
        raise BroadcastError(422, "broadcast_body_required")
    if visible_length(body_markdown) > max_length:
        raise BroadcastError(422, {"code": "broadcast_body_too_long", "max_length": max_length})


def resolve_recipients_filter(target_category: str, target_ref_id: int | None) -> dict:
    if target_category == "all":
        return {}
    if target_category == "campaign":
        return {"campaign_ids": [target_ref_id]}
    if target_category == "privilege":
        return {"privilege_ids": [target_ref_id]}
    return {"statuses": [target_category]}


# ─── Dispatch ────────────────────────────────────────────────────────────────


async def dispatch_claimed_broadcast(db: AsyncSession, broadcast_id: int) -> None:
    async with singleton_lock(f"broadcast:{broadcast_id}") as acquired:
        if not acquired:
            return
        broadcast = await db.get(Broadcast, broadcast_id, populate_existing=True)
        if broadcast is not None and broadcast.status == "sending" and broadcast.deleted_at is None:
            await dispatch_broadcast(db, broadcast)


async def dispatch_broadcast(db: AsyncSession, broadcast: Broadcast) -> None:
    query = build_user_filter(
        **resolve_recipients_filter(broadcast.target_category, broadcast.target_ref_id)
    ).where(User.is_banned.is_(False))
    total_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total_recipients = total_result.scalar_one()

    broadcast.total_recipients = total_recipients
    broadcast.status = "sending"
    await db.commit()

    media: MediaAsset | None = None
    if broadcast.media_asset_id is not None:
        media = await db.get(MediaAsset, broadcast.media_asset_id)
        await db.commit()

    broadcast_id = broadcast.id
    revision = broadcast.revision
    silent = broadcast.silent
    caption = markdown_to_telegram_html(broadcast.body_markdown)

    sent = dnd = blocked = errors = 0
    last_user_id = 0
    page_size = 200
    while True:
        page_query = query.where(User.id > last_user_id).order_by(User.id).limit(page_size)
        users = (await db.execute(page_query)).scalars().all()
        await db.commit()
        if not users:
            break

        for user in users:
            await user_notify.push_notification(db, user, "broadcast", broadcast_id=broadcast_id)

            if user.telegram_id is None:
                continue
            if user.bot_blocked_at is not None:
                blocked += 1
                continue

            chat_id = user.telegram_id
            if media is not None:
                result = await telegram_user_messages.with_rate_limit_retry(
                    lambda: telegram_user_messages.send_media(
                        chat_id, media.kind, media.data, f"broadcast_{broadcast_id}", caption,
                        disable_notification=silent,
                    )
                )
            else:
                result = await telegram_user_messages.with_rate_limit_retry(
                    lambda: telegram_user_messages.send_text(chat_id, caption, disable_notification=silent)
                )

            if result.outcome != "ok" or result.message_id is None:
                errors += 1
                logger.warning(
                    "Broadcast %s: failed to send to user %s: %s", broadcast_id, user.id, result.detail,
                )
                continue

            db.add(BroadcastDelivery(
                broadcast_id=broadcast_id, user_id=user.id, chat_id=chat_id,
                message_id=result.message_id, has_media=media is not None,
                media_asset_id=media.id if media is not None else None, revision=revision,
            ))
            await db.commit()
            sent += 1
            if user.notifications_muted:
                dnd += 1

        last_user_id = users[-1].id
        broadcast.sent_count = sent
        broadcast.dnd_count = dnd
        broadcast.blocked_count = blocked
        broadcast.error_count = errors
        await db.commit()

    broadcast.sent_count = sent
    broadcast.dnd_count = dnd
    broadcast.blocked_count = blocked
    broadcast.error_count = errors
    broadcast.status = "sent"
    broadcast.sent_at = datetime.now(timezone.utc)
    await db.commit()


async def claim_due_broadcasts(db: AsyncSession, now: datetime) -> list[int]:
    result = await db.execute(
        update(Broadcast)
        .where(Broadcast.status == "scheduled", Broadcast.scheduled_at <= now, Broadcast.deleted_at.is_(None))
        .values(status="sending")
        .returning(Broadcast.id)
    )
    claimed = list(result.scalars().all())
    await db.commit()
    return claimed


# ─── Admin edits ─────────────────────────────────────────────────────────────


_PENDING_FIELDS = {"body_markdown", "media_asset_id", "target_category", "target_ref_id", "silent", "scheduled_at"}
_DELIVERED_FIELDS = {"body_markdown", "media_asset_id"}
_NON_NULLABLE_FIELDS = ("body_markdown", "target_category", "silent", "scheduled_at")
_REF_TARGETS = ("campaign", "privilege")


@dataclass(frozen=True)
class BroadcastChanges:
    fields: dict
    telegram_sync_needed: bool
    orphan_media_asset_id: int | None


async def lock_broadcast(db: AsyncSession, broadcast_id: int) -> Broadcast:
    broadcast = await db.scalar(
        select(Broadcast)
        .where(Broadcast.id == broadcast_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if broadcast is None:
        raise BroadcastError(404, "broadcast_not_found")
    return broadcast


async def close_interrupted_broadcast(db: AsyncSession, broadcast_id: int) -> Broadcast:
    async with singleton_lock(f"broadcast:{broadcast_id}") as acquired:
        if not acquired:
            raise BroadcastError(409, "broadcast_dispatch_active")
        broadcast = await lock_broadcast(db, broadcast_id)
        if broadcast.status != "sending" or broadcast.deleted_at is not None:
            raise BroadcastError(409, "broadcast_not_editable")

        broadcast.sent_count = await db.scalar(
            select(func.count(BroadcastDelivery.id)).where(BroadcastDelivery.broadcast_id == broadcast_id)
        )
        broadcast.status = "failed"
        await db.commit()
        return broadcast


def _require_editable(broadcast: Broadcast) -> None:
    if broadcast.deleted_at is not None or broadcast.status == "sending":
        raise BroadcastError(409, "broadcast_not_editable")


async def _require_media(db: AsyncSession, media_asset_id: int) -> None:
    if await db.get(MediaAsset, media_asset_id) is None:
        raise BroadcastError(422, "media_asset_not_found")


async def apply_broadcast_update(
    db: AsyncSession, broadcast: Broadcast, changes: dict, now: datetime,
) -> BroadcastChanges:
    _require_editable(broadcast)
    for field_name in _NON_NULLABLE_FIELDS:
        if field_name in changes and changes[field_name] is None:
            raise BroadcastError(422, f"{field_name}_required")

    delivered = broadcast.status in BROADCAST_DELIVERED_STATUSES
    allowed = _DELIVERED_FIELDS if delivered else _PENDING_FIELDS
    if set(changes) - allowed:
        raise BroadcastError(409, "broadcast_field_locked")

    previous_media_id = broadcast.media_asset_id
    media_asset_id = changes.get("media_asset_id", previous_media_id)
    if "media_asset_id" in changes:
        if delivered and (media_asset_id is None) != (previous_media_id is None):
            raise BroadcastError(409, "broadcast_media_presence_locked")
        if media_asset_id is not None and media_asset_id != previous_media_id:
            await _require_media(db, media_asset_id)

    body_markdown = changes.get("body_markdown", broadcast.body_markdown)
    if "body_markdown" in changes or "media_asset_id" in changes:
        validate_body(body_markdown, media_asset_id is not None)

    if not delivered:
        target_category = changes.get("target_category", broadcast.target_category)
        target_ref_id = changes.get("target_ref_id", broadcast.target_ref_id)
        if "target_category" in changes and "target_ref_id" not in changes and target_category not in _REF_TARGETS:
            target_ref_id = None
        if target_category in _REF_TARGETS and target_ref_id is None:
            raise BroadcastError(422, "broadcast_target_ref_required")
        if target_category not in _REF_TARGETS:
            target_ref_id = None
        changes = {**changes, "target_ref_id": target_ref_id}

        if "scheduled_at" in changes:
            scheduled_at = changes["scheduled_at"]
            if scheduled_at.tzinfo is None:
                raise BroadcastError(422, "scheduled_at_timezone_required")
            if scheduled_at <= now:
                raise BroadcastError(422, "scheduled_at_in_past")

    applied = {key: value for key, value in changes.items() if getattr(broadcast, key) != value}
    if not applied:
        return BroadcastChanges(fields={}, telegram_sync_needed=False, orphan_media_asset_id=None)

    for key, value in applied.items():
        setattr(broadcast, key, value)
    broadcast.edited_at = now
    sync_needed = delivered and bool({"body_markdown", "media_asset_id"} & set(applied))
    if sync_needed:
        broadcast.revision += 1

    orphan = previous_media_id if "media_asset_id" in applied else None
    return BroadcastChanges(fields=applied, telegram_sync_needed=sync_needed, orphan_media_asset_id=orphan)


async def mark_broadcast_deleted(db: AsyncSession, broadcast: Broadcast, now: datetime) -> bool:
    if broadcast.deleted_at is not None:
        return False
    if broadcast.status == "sending":
        raise BroadcastError(409, "broadcast_not_editable")

    media_asset_id = broadcast.media_asset_id
    if broadcast.status in BROADCAST_PENDING_STATUSES:
        await db.delete(broadcast)
        await db.flush()
        await delete_orphan_media(db, media_asset_id)
        return False

    broadcast.deleted_at = now
    await db.execute(
        delete(Notification).where(Notification.type == "broadcast", Notification.broadcast_id == broadcast.id)
    )
    has_deliveries = await db.scalar(
        select(BroadcastDelivery.id).where(BroadcastDelivery.broadcast_id == broadcast.id).limit(1)
    )
    if has_deliveries is None:
        await db.delete(broadcast)
        await db.flush()
        await delete_orphan_media(db, media_asset_id)
        return False
    return True


async def delete_orphan_media(db: AsyncSession, media_asset_id: int | None) -> None:
    if media_asset_id is None:
        return
    still_used = await db.scalar(
        select(Broadcast.id).where(Broadcast.media_asset_id == media_asset_id).limit(1)
    )
    if still_used is None:
        await db.execute(delete(MediaAsset).where(MediaAsset.id == media_asset_id))


async def telegram_pending_counts(db: AsyncSession, broadcast_ids: list[int]) -> dict[int, int]:
    if not broadcast_ids:
        return {}
    result = await db.execute(
        select(BroadcastDelivery.broadcast_id, func.count())
        .join(Broadcast, Broadcast.id == BroadcastDelivery.broadcast_id)
        .where(
            BroadcastDelivery.broadcast_id.in_(broadcast_ids),
            or_(Broadcast.deleted_at.is_not(None), BroadcastDelivery.revision < Broadcast.revision),
        )
        .group_by(BroadcastDelivery.broadcast_id)
    )
    return {broadcast_id: count for broadcast_id, count in result.all()}
