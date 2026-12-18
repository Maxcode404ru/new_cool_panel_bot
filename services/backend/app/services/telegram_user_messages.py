import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import httpx

from app.services.http_clients import telegram_client
from app.services.telegram_bots import user_bot

MessageOutcome = Literal["ok", "gone", "not_deletable", "retry", "failed"]

MEDIA_KINDS = {
    "image": ("sendPhoto", "photo"),
    "gif": ("sendAnimation", "animation"),
    "video": ("sendVideo", "video"),
}

_NOT_MODIFIED_MARKER = "message is not modified"
_NOT_DELETABLE_MARKERS = ("message can't be deleted",)
_GONE_MARKERS = (
    "message to edit not found",
    "message to delete not found",
    "message can't be edited",
    "chat not found",
    "bot was blocked",
    "user is deactivated",
    "peer_id_invalid",
)
_MAX_RETRY_AFTER_SECONDS = 30.0
_RATE_LIMIT_ATTEMPTS = 3


@dataclass(frozen=True)
class MessageResult:
    outcome: MessageOutcome
    message_id: int | None = None
    file_id: str | None = None
    detail: str | None = None
    retry_after: float | None = None


def _file_id(message: dict) -> str | None:
    photos = message.get("photo")
    if isinstance(photos, list) and photos:
        return photos[-1].get("file_id")
    for field_name in ("animation", "video"):
        media = message.get(field_name)
        if isinstance(media, dict):
            return media.get("file_id")
    return None


def _classify(status_code: int, body: dict, raw_text: str) -> MessageResult:
    if status_code == 200 and body.get("ok"):
        result = body.get("result")
        message = result if isinstance(result, dict) else {}
        return MessageResult("ok", message_id=message.get("message_id"), file_id=_file_id(message))

    description = str(body.get("description") or raw_text)[:200]
    lowered = description.lower()
    if status_code == 429:
        retry_after = (body.get("parameters") or {}).get("retry_after")
        return MessageResult(
            "retry", detail=description, retry_after=float(retry_after) if retry_after is not None else None,
        )
    if status_code >= 500:
        return MessageResult("retry", detail=description)
    if _NOT_MODIFIED_MARKER in lowered:
        return MessageResult("ok")
    if any(marker in lowered for marker in _NOT_DELETABLE_MARKERS):
        return MessageResult("not_deletable", detail=description)
    if status_code == 403 or any(marker in lowered for marker in _GONE_MARKERS):
        return MessageResult("gone", detail=description)
    return MessageResult("failed", detail=description)


async def _call(method: str, *, timeout: float = 10.0, **request) -> MessageResult:
    bot = user_bot()
    if bot is None:
        return MessageResult("failed", detail="main bot is not configured")
    try:
        resp = await telegram_client().post(bot.method_url(method), timeout=timeout, **request)
    except httpx.HTTPError as exc:
        return MessageResult("retry", detail=type(exc).__name__)
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    return _classify(resp.status_code, body, resp.text)


async def with_rate_limit_retry(call: Callable[[], Awaitable[MessageResult]]) -> MessageResult:
    result = await call()
    for _ in range(_RATE_LIMIT_ATTEMPTS - 1):
        if result.outcome != "retry" or result.retry_after is None:
            return result
        if result.retry_after > _MAX_RETRY_AFTER_SECONDS:
            return result
        await asyncio.sleep(result.retry_after)
        result = await call()
    return result


# ─── Sending ─────────────────────────────────────────────────────────────────


async def send_text(chat_id: int, text: str, *, disable_notification: bool = False) -> MessageResult:
    payload: dict = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if disable_notification:
        payload["disable_notification"] = True
    return await _call("sendMessage", json=payload)


async def send_media(
    chat_id: int,
    kind: str,
    data: bytes,
    filename: str,
    caption: str,
    *,
    disable_notification: bool = False,
) -> MessageResult:
    method, field_name = MEDIA_KINDS[kind]
    form = {"chat_id": str(chat_id), "caption": caption, "parse_mode": "HTML"}
    if disable_notification:
        form["disable_notification"] = "true"
    return await _call(method, data=form, files={field_name: (filename, data)}, timeout=30.0)


# ─── Editing and deletion ────────────────────────────────────────────────────


async def edit_text(chat_id: int, message_id: int, text: str) -> MessageResult:
    return await _call(
        "editMessageText",
        json={"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML"},
    )


async def edit_caption(chat_id: int, message_id: int, caption: str) -> MessageResult:
    return await _call(
        "editMessageCaption",
        json={"chat_id": chat_id, "message_id": message_id, "caption": caption, "parse_mode": "HTML"},
    )


async def edit_media(
    chat_id: int,
    message_id: int,
    kind: str,
    caption: str,
    *,
    file_id: str | None = None,
    data: bytes | None = None,
    filename: str | None = None,
) -> MessageResult:
    _, media_type = MEDIA_KINDS[kind]
    media = {"type": media_type, "caption": caption, "parse_mode": "HTML"}
    if file_id is not None:
        media["media"] = file_id
        return await _call(
            "editMessageMedia", json={"chat_id": chat_id, "message_id": message_id, "media": media},
        )
    media["media"] = "attach://file"
    form = {"chat_id": str(chat_id), "message_id": str(message_id), "media": json.dumps(media)}
    return await _call("editMessageMedia", data=form, files={"file": (filename, data)}, timeout=30.0)


async def delete_message(chat_id: int, message_id: int) -> MessageResult:
    return await _call("deleteMessage", json={"chat_id": chat_id, "message_id": message_id})
