import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Broadcast, BroadcastDelivery, MediaAsset
from app.models.broadcast import BROADCAST_DELIVERED_STATUSES
from app.services import telegram_user_messages
from app.services.broadcast import delete_orphan_media, markdown_to_telegram_html
from app.services.telegram_user_messages import MessageResult

logger = logging.getLogger(__name__)

DELETED_PLACEHOLDER = "🗑 <b>Новость удалена</b>\n\nЭта новость больше не актуальна."
DELETE_WINDOW = timedelta(hours=47)
PAGE_SIZE = 200


@dataclass(frozen=True)
class _PendingDelivery:
    delivery_id: int
    broadcast_id: int
    chat_id: int
    message_id: int
    has_media: bool
    delivered_media_asset_id: int | None
    delivered_at: datetime
    revision: int
    body_markdown: str
    media_asset_id: int | None
    deleted: bool


@dataclass
class _SyncStats:
    edited: int = 0
    deleted: int = 0
    replaced: int = 0
    unreachable: int = 0
    failed: int = 0


class _MediaCache:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._assets: dict[int, tuple[str, bytes] | None] = {}
        self._file_ids: dict[int, str] = {}

    async def asset(self, media_asset_id: int) -> tuple[str, bytes] | None:
        if media_asset_id not in self._assets:
            asset = await self._db.get(MediaAsset, media_asset_id)
            self._assets[media_asset_id] = (asset.kind, asset.data) if asset is not None else None
            if asset is not None:
                self._db.expunge(asset)
            await self._db.commit()
        return self._assets[media_asset_id]

    def file_id(self, media_asset_id: int) -> str | None:
        return self._file_ids.get(media_asset_id)

    def remember(self, media_asset_id: int, file_id: str | None) -> None:
        if file_id:
            self._file_ids[media_asset_id] = file_id


# ─── Telegram calls ──────────────────────────────────────────────────────────


async def _delete_or_replace(item: _PendingDelivery, now: datetime) -> tuple[MessageResult, bool]:
    if now - item.delivered_at < DELETE_WINDOW:
        result = await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.delete_message(item.chat_id, item.message_id)
        )
        if result.outcome != "not_deletable":
            return result, False
    if item.has_media:
        result = await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_caption(item.chat_id, item.message_id, DELETED_PLACEHOLDER)
        )
    else:
        result = await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_text(item.chat_id, item.message_id, DELETED_PLACEHOLDER)
        )
    return result, True


async def _edit(item: _PendingDelivery, media: _MediaCache) -> MessageResult:
    text = markdown_to_telegram_html(item.body_markdown)
    if not item.has_media:
        return await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_text(item.chat_id, item.message_id, text)
        )

    target_media_id = item.media_asset_id
    if target_media_id is None or target_media_id == item.delivered_media_asset_id:
        return await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_caption(item.chat_id, item.message_id, text)
        )

    asset = await media.asset(target_media_id)
    if asset is None:
        return await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_caption(item.chat_id, item.message_id, text)
        )
    kind, data = asset
    file_id = media.file_id(target_media_id)
    if file_id is not None:
        result = await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_media(item.chat_id, item.message_id, kind, text, file_id=file_id)
        )
    else:
        result = await telegram_user_messages.with_rate_limit_retry(
            lambda: telegram_user_messages.edit_media(
                item.chat_id, item.message_id, kind, text,
                data=data, filename=f"broadcast_{item.broadcast_id}",
            )
        )
    media.remember(target_media_id, result.file_id)
    return result


# ─── Persistence ─────────────────────────────────────────────────────────────


async def _load_page(db: AsyncSession, last_id: int, page_size: int) -> list[_PendingDelivery]:
    rows = (
        await db.execute(
            select(BroadcastDelivery, Broadcast)
            .join(Broadcast, Broadcast.id == BroadcastDelivery.broadcast_id)
            .where(
                BroadcastDelivery.id > last_id,
                Broadcast.status.in_(BROADCAST_DELIVERED_STATUSES),
                or_(Broadcast.deleted_at.is_not(None), BroadcastDelivery.revision < Broadcast.revision),
            )
            .order_by(BroadcastDelivery.id)
            .limit(page_size)
            .execution_options(populate_existing=True)
        )
    ).all()
    page = [
        _PendingDelivery(
            delivery_id=delivery.id, broadcast_id=broadcast.id, chat_id=delivery.chat_id,
            message_id=delivery.message_id, has_media=delivery.has_media,
            delivered_media_asset_id=delivery.media_asset_id, delivered_at=delivery.created_at,
            revision=broadcast.revision, body_markdown=broadcast.body_markdown,
            media_asset_id=broadcast.media_asset_id, deleted=broadcast.deleted_at is not None,
        )
        for delivery, broadcast in rows
    ]
    await db.commit()
    return page


async def _record_edit(db: AsyncSession, item: _PendingDelivery, media_applied: bool) -> None:
    values: dict = {"revision": item.revision}
    if media_applied:
        values["media_asset_id"] = item.media_asset_id
    await db.execute(
        update(BroadcastDelivery)
        .where(BroadcastDelivery.id == item.delivery_id, BroadcastDelivery.revision < item.revision)
        .values(**values)
    )
    await db.commit()


async def _record_removal(db: AsyncSession, item: _PendingDelivery) -> None:
    await db.execute(delete(BroadcastDelivery).where(BroadcastDelivery.id == item.delivery_id))
    await db.commit()


async def _finalize_deleted_broadcasts(db: AsyncSession) -> int:
    rows = (
        await db.execute(
            select(Broadcast.id, Broadcast.media_asset_id).where(
                Broadcast.deleted_at.is_not(None),
                ~exists().where(BroadcastDelivery.broadcast_id == Broadcast.id),
            )
        )
    ).all()
    for broadcast_id, media_asset_id in rows:
        await db.execute(delete(Broadcast).where(Broadcast.id == broadcast_id))
        await delete_orphan_media(db, media_asset_id)
        await db.commit()
    return len(rows)


# ─── Pass ────────────────────────────────────────────────────────────────────


async def sync_broadcast_deliveries(db: AsyncSession, page_size: int = PAGE_SIZE) -> None:
    stats = _SyncStats()
    media = _MediaCache(db)
    last_id = 0
    interrupted: MessageResult | None = None

    while interrupted is None:
        page = await _load_page(db, last_id, page_size)
        if not page:
            break
        for item in page:
            now = datetime.now(timezone.utc)
            if item.deleted:
                result, replaced = await _delete_or_replace(item, now)
            else:
                result, replaced = await _edit(item, media), False

            if result.outcome == "retry":
                interrupted = result
                break
            if result.outcome == "failed":
                stats.failed += 1
                logger.warning(
                    "Broadcast %s: Telegram %s failed for delivery %s: %s",
                    item.broadcast_id, "removal" if item.deleted else "edit", item.delivery_id, result.detail,
                )
            elif result.outcome in ("gone", "not_deletable"):
                stats.unreachable += 1
            elif item.deleted:
                stats.replaced += replaced
                stats.deleted += not replaced
            else:
                stats.edited += 1

            if item.deleted:
                await _record_removal(db, item)
            else:
                media_applied = (
                    result.outcome == "ok"
                    and item.has_media
                    and item.media_asset_id is not None
                    and item.media_asset_id != item.delivered_media_asset_id
                )
                await _record_edit(db, item, media_applied)
        if interrupted is None:
            last_id = page[-1].delivery_id

    finalized = await _finalize_deleted_broadcasts(db)

    if interrupted is not None:
        logger.warning(
            "Broadcast Telegram sync paused: Telegram unavailable (%s); pending messages retry on the next run",
            interrupted.detail,
        )
    if stats.edited or stats.deleted or stats.replaced or stats.unreachable or stats.failed or finalized:
        logger.info(
            "Broadcast Telegram sync: edited=%s deleted=%s replaced=%s unreachable=%s failed=%s removed_broadcasts=%s",
            stats.edited, stats.deleted, stats.replaced, stats.unreachable, stats.failed, finalized,
        )
