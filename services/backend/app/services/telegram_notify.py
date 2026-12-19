import asyncio
import html
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.services.file_parts import BoundedFileReader, FilePart, plan_parts, sha256_file
from app.services.http_clients import telegram_client
from app.services.telegram_bots import BotEndpoint, technical_bot, user_bot

logger = logging.getLogger(__name__)

_UNREACHABLE_DESCRIPTION_MARKERS = ("blocked by the user", "chat not found", "user is deactivated")


def parse_chat_target(raw: str | None) -> tuple[int, int | None] | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if ":" in raw:
        chat_id_str, thread_id_str = raw.split(":", 1)
        try:
            return int(chat_id_str), int(thread_id_str)
        except ValueError:
            logger.warning("Invalid chat target %r", raw)
            return None
    try:
        return int(raw), None
    except ValueError:
        logger.warning("Invalid chat target %r", raw)
        return None


@dataclass
class _PendingItem:
    target: tuple[int, int | None]
    text: str
    document: tuple[str, bytes] | None = None
    dedupe_key: str | None = None


@dataclass
class _ChatState:
    queue: deque = field(default_factory=deque)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_states: dict[str, _ChatState] = {}


def _get_state(key: str) -> _ChatState:
    if key not in _states:
        _states[key] = _ChatState()
    return _states[key]


async def _send_once(bot: BotEndpoint, item: _PendingItem) -> bool:
    chat_id, thread_id = item.target
    try:
        client = telegram_client()
        if item.document:
            filename, content = item.document
            data = {"chat_id": str(chat_id), "caption": item.text, "parse_mode": "HTML"}
            if thread_id:
                data["message_thread_id"] = str(thread_id)
            files = {"document": (filename, content)}
            resp = await client.post(
                bot.method_url("sendDocument"), data=data, files=files, timeout=20.0
            )
        else:
            payload: dict = {"chat_id": chat_id, "text": item.text, "parse_mode": "HTML"}
            if thread_id:
                payload["message_thread_id"] = thread_id
            resp = await client.post(bot.method_url("sendMessage"), json=payload, timeout=20.0)

        if resp.status_code == 200 and resp.json().get("ok"):
            return True
        logger.warning("Telegram notify failed [%s]: %s", resp.status_code, resp.text[:300])
        return False
    except Exception as exc:
        logger.warning("Telegram notify exception: %s", exc)
        return False


async def send_to_user(
    telegram_id: int,
    text: str,
    reply_markup: dict | None = None,
    disable_notification: bool = False,
) -> bool:
    bot = user_bot()
    if bot is None:
        return False
    payload: dict = {"chat_id": telegram_id, "text": text, "parse_mode": "HTML"}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if disable_notification:
        payload["disable_notification"] = True
    try:
        response = await telegram_client().post(bot.method_url("sendMessage"), json=payload, timeout=10.0)
        return response.status_code == 200 and bool(response.json().get("ok"))
    except Exception as exc:
        logger.warning("send_to_user(%s) failed: %s", telegram_id, exc)
        return False


async def send_to_chat(raw_target: str, text: str) -> bool:
    bot = technical_bot()
    if bot is None:
        return False
    target = parse_chat_target(raw_target)
    if target is None:
        return False
    return await _send_once(bot, _PendingItem(target=target, text=text))


@dataclass(frozen=True)
class ReachabilityProbe:
    reachable: bool
    classified: bool
    detail: str | None = None


async def probe_user_reachability(telegram_id: int | None) -> ReachabilityProbe:
    if telegram_id is None:
        return ReachabilityProbe(reachable=True, classified=False, detail="Telegram ID is unavailable")
    bot = user_bot()
    if bot is None:
        return ReachabilityProbe(reachable=True, classified=False, detail="main bot is not configured")
    try:
        resp = await telegram_client().post(
            bot.method_url("sendChatAction"),
            json={"chat_id": telegram_id, "action": "typing"},
            timeout=10.0,
        )
        if resp.status_code == 200:
            return ReachabilityProbe(reachable=True, classified=True)
        description = str(resp.json().get("description") or "")[:200]
        if resp.status_code in (400, 403) and any(
            marker in description.lower() for marker in _UNREACHABLE_DESCRIPTION_MARKERS
        ):
            return ReachabilityProbe(reachable=False, classified=True)
        return ReachabilityProbe(
            reachable=True, classified=False, detail=f"HTTP {resp.status_code}: {description or '—'}"
        )
    except Exception as exc:
        logger.warning("check_user_reachable(%s) failed: %s", telegram_id, exc)
        return ReachabilityProbe(reachable=True, classified=False, detail=type(exc).__name__)


async def check_user_reachable(telegram_id: int | None) -> bool:
    return (await probe_user_reachability(telegram_id)).reachable


async def notify(
    key: str,
    raw_target: str,
    text: str,
    document: tuple[str, bytes] | None = None,
    *,
    dedupe_key: str | None = None,
) -> bool:
    bot = technical_bot()
    if bot is None:
        return False

    target = parse_chat_target(raw_target)
    if target is None:
        return False

    state = _get_state(key)
    item = _PendingItem(target=target, text=text, document=document, dedupe_key=dedupe_key)

    async with state.lock:
        if dedupe_key:
            state.queue = deque(
                queued for queued in state.queue if queued.dedupe_key != dedupe_key
            )
        state.queue.append(item)

        while state.queue:
            next_item = state.queue[0]
            ok = await _send_once(bot, next_item)
            if ok:
                state.queue.popleft()
            else:
                return False
        return True


async def discard_pending(key: str, dedupe_key: str) -> None:
    state = _get_state(key)
    async with state.lock:
        state.queue = deque(
            queued for queued in state.queue if queued.dedupe_key != dedupe_key
        )


async def find_inaccessible_chats(bot: BotEndpoint, targets: dict[str, str]) -> list[str]:
    inaccessible: list[str] = []
    client = telegram_client()
    for label, raw_target in targets.items():
        target = parse_chat_target(raw_target)
        if target is None:
            inaccessible.append(label)
            continue
        try:
            response = await client.post(
                bot.method_url("getChat"), json={"chat_id": target[0]}, timeout=10.0
            )
            accessible = response.status_code == 200 and bool(response.json().get("ok"))
        except Exception:
            accessible = False
        if not accessible:
            inaccessible.append(label)
    return inaccessible


# ─── File delivery ──────────────────────────────────────────────────────────

UPLOAD_RETRY_DELAYS_SECONDS = (30, 120)
_UPLOAD_CONNECT_TIMEOUT_SECONDS = 20.0
_CLOUD_UPLOAD_TIMEOUT_SECONDS = 300.0
_LOCAL_UPLOAD_TIMEOUT_SECONDS = 3600.0


async def _upload_part(
    bot: BotEndpoint, target: tuple[int, int | None], part: FilePart, path: Path, caption: str
) -> bool:
    chat_id, thread_id = target
    data = {"chat_id": str(chat_id), "caption": caption, "parse_mode": "HTML"}
    if thread_id:
        data["message_thread_id"] = str(thread_id)
    timeout_seconds = _LOCAL_UPLOAD_TIMEOUT_SECONDS if bot.local_api else _CLOUD_UPLOAD_TIMEOUT_SECONDS
    timeout = httpx.Timeout(timeout_seconds, connect=_UPLOAD_CONNECT_TIMEOUT_SECONDS)
    try:
        with path.open("rb") as handle:
            reader = BoundedFileReader(handle, part.offset, part.length)
            response = await telegram_client().post(
                bot.method_url("sendDocument"),
                data=data,
                files={"document": (part.filename, reader)},
                timeout=timeout,
            )
        if response.status_code == 200 and response.json().get("ok"):
            return True
        logger.warning("Telegram upload of %s failed with HTTP %s", part.filename, response.status_code)
    except Exception as exc:
        logger.warning("Telegram upload of %s failed: %s", part.filename, type(exc).__name__)
    return False


async def _with_retries(attempt) -> bool:
    for delay in (0, *UPLOAD_RETRY_DELAYS_SECONDS):
        if delay:
            await asyncio.sleep(delay)
        if await attempt():
            return True
    return False


async def send_file_to_chat(raw_target: str, caption: str, path: Path) -> bool:
    bot = technical_bot()
    if bot is None:
        return False
    target = parse_chat_target(raw_target)
    if target is None:
        return False

    parts = plan_parts(path, bot.upload_part_bytes)
    for part in parts:
        part_caption = caption if part.total == 1 else f"{caption}\nЧасть {part.index}/{part.total}"
        delivered = await _with_retries(
            lambda part=part, part_caption=part_caption: _upload_part(bot, target, part, path, part_caption)
        )
        if not delivered:
            logger.error(
                "Stopped sending %s to Telegram: part %d of %d was not delivered",
                path.name, part.index, part.total,
            )
            return False
    if len(parts) == 1:
        return True

    checksum = await asyncio.to_thread(sha256_file, path)
    name = html.escape(path.name)
    summary = (
        f"🧩 <b>{name}</b> отправлен частями: {len(parts)}\n"
        f"Склейка: <code>cat {name}.part* &gt; {name}</code>\n"
        f"SHA-256: <code>{checksum}</code>"
    )
    if await _with_retries(lambda: _send_once(bot, _PendingItem(target=target, text=summary))):
        return True
    logger.error("All parts of %s were sent, but the checksum message was not", path.name)
    return False
